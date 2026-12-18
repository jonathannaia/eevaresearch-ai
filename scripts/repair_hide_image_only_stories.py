"""Hide stored issuer stories whose feed body has no text: image-only
location or gallery pages, not releases (2026-12-18).

WHY. Samsung's newsroom feed (source samsung-newsroom-rss) published
eight campus location pages on 2026-09-29 — "Samsung Nano City –
Giheung", "Samsung Digital City – Suwon", ... — each a gallery of
images under a title, with no words. The issuer pipeline admitted them
as Samsung Electronics stories. It now drops such an item at ingestion
(daily_news_pipeline.body_has_no_text); this script hides the rows
already stored.

WHICH ROWS. Every daily_news_stories row not already Suppressed whose
every stored source body exists and holds no text once markup, entities
and whitespace are removed — the same test the pipeline applies. A row
with no body at all (most IR feeds carry only a title and a link) is
never selected. On 2026-12-18 production holds exactly the eight
Samsung pages.

WHAT CHANGES. status -> "Suppressed" (NewsStoryStatus.SUPPRESSED, the
status every reader already treats as never shown), version + 1,
updated_at. Nothing is deleted: the row, its sources and its history
stay, and the change is reversible.

HISTORY. Each change adds a daily_news_state_transitions row (status
Suppressed) whose detail records the tag, the reason and the status it
replaced.

    python -m scripts.repair_hide_image_only_stories
    python -m scripts.repair_hide_image_only_stories --apply

Dry run unless --apply. --apply writes in one transaction, each update
guarded by the row's version and status (a row changed since it was
read aborts the run, nothing written), commits explicitly, then re-reads
the rows on a fresh connection. A second run after --apply is a no-op.

Prints story ids, companies, headlines and links only: never a
connection string, credential or exception text.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news.daily_news_pipeline import body_has_no_text
from src.data_access.postgres_state_db.connection import connect
from src.models.daily_news_models import NewsStoryStatus

REPAIR_TAG = "hide_repair:image_only_body_2026_12_18"
SUPPRESSED = NewsStoryStatus.SUPPRESSED.value


@dataclass(frozen=True)
class Hide:
    story_id: str
    company_name: str
    headline: str
    url: str | None
    status: str
    version: int


def plan(stories: list[dict], sources: list[dict]) -> list[Hide]:
    """Every story not already Suppressed whose stored bodies all exist
    and hold no text. Pure."""
    bodies: dict[str, list[dict]] = defaultdict(list)
    for source in sources:
        bodies[source["story_id"]].append(source)
    planned = []
    for story in stories:
        refs = bodies.get(story["id"], [])
        if story["status"] == SUPPRESSED or not refs:
            continue
        if all(body_has_no_text(ref.get("excerpt_original")) for ref in refs):
            planned.append(Hide(
                story_id=story["id"], company_name=story["company_name"], headline=story["headline"],
                url=refs[0].get("url"), status=story["status"], version=story["version"],
            ))
    return planned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="set the selected stories to Suppressed")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        stories = conn.execute(
            "SELECT id, company_name, headline, status, version FROM daily_news_stories ORDER BY company_name, id"
        ).fetchall()
        sources = conn.execute(
            "SELECT story_id, url, excerpt_original FROM daily_news_sources ORDER BY story_id, id"
        ).fetchall()
        hides = plan(stories, sources)
        print(f"stories read: {len(stories)}   image-only stories to hide: {len(hides)}")
        for h in hides:
            print(f"\n  {h.company_name}: {h.headline}\n    id: {h.story_id}   status: {h.status}\n    url: {h.url}")
        if not args.apply:
            print("\nDRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not hides:
            print("\nnothing to write.")
            return 0

        for h in hides:
            cursor = conn.execute(
                """
                UPDATE daily_news_stories
                SET status = %s, version = version + 1, updated_at = %s
                WHERE id = %s AND version = %s AND status = %s
                """,
                (SUPPRESSED, now, h.story_id, h.version, h.status),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                print(f"\nstory {h.story_id} changed since it was read. Nothing written; re-run the dry run.",
                      file=sys.stderr)
                return 1
            conn.execute(
                "INSERT INTO daily_news_state_transitions (story_id, status, at, detail) VALUES (%s, %s, %s, %s)",
                (h.story_id, SUPPRESSED, now,
                 f"{REPAIR_TAG}:not a release, the feed body has no text:old_status:{h.status}"),
            )
        # Explicit, never implicit.
        conn.commit()
        print(f"\ncommitted: {len(hides)} stories")

    print("\n--- read-back (fresh connection) ---")
    ids = [h.story_id for h in hides]
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        hidden = verify.execute(
            "SELECT count(*) AS n FROM daily_news_stories WHERE id = ANY(%s) AND status = %s", (ids, SUPPRESSED),
        ).fetchone()["n"]
        kept = verify.execute(
            "SELECT count(*) AS n FROM daily_news_sources WHERE story_id = ANY(%s)", (ids,),
        ).fetchone()["n"]
        audit = verify.execute(
            "SELECT count(*) AS n FROM daily_news_state_transitions WHERE story_id = ANY(%s) AND detail LIKE %s",
            (ids, f"{REPAIR_TAG}:%"),
        ).fetchone()["n"]
    print(f"  rows suppressed: {hidden} of {len(ids)}   source rows kept: {kept}   audit rows: {audit}")
    if hidden != len(ids):
        print("  READ-BACK FAILED: some rows are not Suppressed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
