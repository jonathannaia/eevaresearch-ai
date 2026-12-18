"""Suppress the stored law-firm class-action solicitations (2026-12-18).

WHY. Plaintiff-firm adverts reached the feed as news: "INVESTOR ALERT:
AST SpaceMobile ... Robbins Geller Rudman & Dowd LLP Announces",
"Bronstein, Gewirtz & Grossman LLC Urges ... Investors to Act". The
existing law-firm phrases never matched "investor alert:" (a trailing
\\b after ":" cannot match before a space), the other phrases read the
description, and an anchor quantity (a deadline, a share-price drop)
could re-admit the item. editorial_admission.law_firm_solicitation_title
now drops such an item on its TITLE at ingestion, with no rescue. It
matches the solicitation wording ("INVESTOR ALERT", "Lead Plaintiff
Deadline", "Investors to Act", "LLP Announces", ...), never a firm's
name. Stored rows stay until this script suppresses them.

WHICH ROWS. Every published, non-filing editorial story whose headline
law_firm_solicitation_title matches: originals and their linked
duplicates alike.

HOW. Nothing is deleted. editorial_stories.status (schema V35) is set
to 'suppressed', and the repository never loads a suppressed row, so no
page, count or company filter shows it. Tier, companies, headline and
everything else are untouched. Each change writes an
editorial_story_revisions row (reason "repair_suppress_law_firm_
solicitations", old_status 'published', new_status 'suppressed') in the
same transaction as the update. --apply refuses below schema V35.

SKIPPED and listed "[SKIPPED: no stored tier]", never written: a story
with no stored tier (editorial_story_revisions.new_tier is NOT NULL).

    python -m scripts.repair_suppress_law_firm_solicitations
    python -m scripts.repair_suppress_law_firm_solicitations --apply

Dry run unless --apply: prints every story to suppress, with the pattern
that matched. --apply commits explicitly, guards each update on the
status and headline it read (a row changed since then aborts the run,
nothing written), then re-reads the rows on a fresh connection.

Prints story ids, publishers and headlines only: never a connection
string, credential or exception text.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news.editorial_admission import law_firm_solicitation_title
from src.data_access.postgres_state_db.connection import connect
from src.data_access.postgres_state_db.editorial_story_repository import STATUS_PUBLISHED, STATUS_SUPPRESSED

REPAIR_REASON = "repair_suppress_law_firm_solicitations"
REPAIR_SOURCE = "law_firm_solicitation_repair"
FILING_STORY_PREFIX = "filing:"
NO_STORED_TIER = "[SKIPPED: no stored tier]"


@dataclass(frozen=True)
class Suppression:
    story_id: str
    publisher: str
    headline: str
    tier: str | None
    pattern: str
    duplicate_of: str | None

    @property
    def writable(self) -> bool:
        return bool(self.tier)


def plan(rows: list[dict]) -> list[Suppression]:
    """One Suppression per published, non-filing story whose headline
    is a law-firm solicitation. Pure."""
    out: list[Suppression] = []
    for row in rows:
        if row["id"].startswith(FILING_STORY_PREFIX):
            continue
        if (row.get("status") or STATUS_PUBLISHED) != STATUS_PUBLISHED:
            continue
        pattern = law_firm_solicitation_title(row["headline"] or "")
        if pattern:
            out.append(Suppression(
                row["id"], row["publisher"], row["headline"], row.get("materiality_tier"),
                pattern, row.get("duplicate_of_story_id"),
            ))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="suppress the stories. Without this the run is read-only.")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        has_status = conn.execute(
            """
            SELECT count(*) AS n FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'editorial_stories' AND column_name = 'status'
            """
        ).fetchone()["n"] == 1
        if args.apply and not has_status:
            print("editorial_stories.status is missing (schema below V35). Deploy first.", file=sys.stderr)
            return 2
        status_column = "status" if has_status else f"'{STATUS_PUBLISHED}' AS status"
        rows = conn.execute(
            f"SELECT id, publisher, headline, materiality_tier, materiality_reasons, matched_companies_json, "
            f"duplicate_of_story_id, {status_column} FROM editorial_stories "
            f"WHERE id NOT LIKE %s ORDER BY published_at, id",
            [FILING_STORY_PREFIX + "%"],
        ).fetchall()
        planned = plan([dict(r) for r in rows])
        writable = [s for s in planned if s.writable]
        skipped = [s for s in planned if not s.writable]
        originals = sum(1 for s in writable if s.duplicate_of is None)
        print(
            f"non-filing editorial stories: {len(rows)}   to suppress: {len(writable)} "
            f"({originals} originals, {len(writable) - originals} linked duplicates)   skipped: {len(skipped)}"
        )
        for item in planned:
            note = "" if item.writable else f"   {NO_STORED_TIER}"
            kind = "duplicate" if item.duplicate_of else "original"
            print(f"SUPPRESS  {item.story_id}  [{item.tier or 'no tier'}] {kind}  {item.publisher}  ({item.pattern}){note}")
            print(f"          {item.headline}")
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not writable:
            print("nothing to apply.")
            return 0

        by_id = {r["id"]: r for r in rows}
        for item in writable:
            row = by_id[item.story_id]
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_status, new_status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, item.tier, item.tier,
                    row["matched_companies_json"], row["matched_companies_json"], REPAIR_REASON, REPAIR_SOURCE,
                    row["materiality_reasons"], STATUS_PUBLISHED, STATUS_SUPPRESSED,
                ),
            )
            updated = conn.execute(
                "UPDATE editorial_stories SET status = %s WHERE id = %s AND status = %s AND headline = %s",
                (STATUS_SUPPRESSED, item.story_id, STATUS_PUBLISHED, item.headline),
            )
            if updated.rowcount != 1:
                conn.rollback()
                print(f"story {item.story_id} changed since it was read; nothing written.", file=sys.stderr)
                return 1
        conn.commit()
        print(f"committed: {len(writable)} stories suppressed")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, status FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([s.story_id for s in writable],),
        ).fetchall()
        not_suppressed = [r["id"] for r in read if r["status"] != STATUS_SUPPRESSED]
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(
            f"  rows read back: {len(read)}   suppressed: {len(read) - len(not_suppressed)}   "
            f"not suppressed: {len(not_suppressed)}   revision rows with reason '{REPAIR_REASON}': {revisions}"
        )
        for story_id in not_suppressed:
            print(f"  NOT SUPPRESSED  {story_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
