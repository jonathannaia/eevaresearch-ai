"""Rebuild the headline and tier of every stored EDINET story (2026-12-18).

WHY. Until 2026-12-18 every Japanese filing was titled "[document type]
— [its Japanese title]" ("Extraordinary Report — 臨時報告書"), with no
company, no event and no figures, and was tiered by its document type
alone: every extraordinary report, annual, semi-annual report and
securities registration was High, so Hamamatsu Photonics' restricted-
stock grant to its directors (filing:EDINET:E01955:S100ZP3N) sat at the
top of the feed. The bridge now reads the event from the filing itself
(edinet_event_fields: the ordinance clause its 提出理由 cites, the period
from its title, figures from its fields) and titles it "[Company] —
[event]"; an EDINET story with no English text on its card is
Background. Stories are insert-only, so the published rows keep the old
headline and tier unless this script rewrites them.

WHICH ROWS. Every stored story whose id starts "filing:EDINET:" and
that is not a linked duplicate.

HOW. Each story is rebuilt by filing_signal_bridge.
build_filing_signal_story from its own stored filing and candidate,
read the way the Daily News worker reads them (document_context_for),
exactly as scripts/repair_dart_headlines.py does. Taken from the
rebuild: the headline, the tier, and the "filing_headline:" and
"filing_tier_cap:" entries of the reasons (every other stored reason is
kept, in order). The excerpt is FILLED, never replaced: a story stored
with an empty excerpt gets the rebuild's card text (with its origin),
so the stored card and its tier agree; a stored excerpt is left exactly
as it is. Companies, themes, field note and dates are not touched.

SKIPPED, and printed with the reason: a story whose filing or candidate
is not in the store, or that no longer builds.

HISTORY IS NEVER EDITED. Each change writes an append-only
editorial_story_revisions row (reason "repair_edinet_stories") with the
old tier, new tier, old reasons, old headline and old excerpt, in the
same transaction as the update. --apply refuses below schema V33 (the
old_headline column).

    python -m scripts.repair_edinet_stories
    python -m scripts.repair_edinet_stories --apply

Dry run unless --apply: prints every story old -> new (headline and
tier). --apply commits explicitly, guards each update on the stored
headline, tier and excerpt it read (a row changed since then aborts the
run, nothing written), then re-reads the changed rows on a fresh
connection and prints them.

Prints story ids, headlines and tiers only: never a connection string,
credential or exception text.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news import filing_signal_bridge
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db import filing_event_repository as postgres_filing_events
from src.data_access.postgres_state_db.connection import connect

EDINET_SOURCE = "EDINET"
STORY_ID_PREFIX = "filing:EDINET:"
REPAIR_REASON = "repair_edinet_stories"
REPAIR_SOURCE = "edinet_story_repair"
#: The reasons this repair owns; every other stored reason is kept.
_REBUILT_PREFIXES = ("filing_headline:", "filing_tier_cap:")
_DUPLICATE_PREFIXES = ("same_story_duplicate_of:", "same_event_duplicate_of:")


@dataclass(frozen=True)
class StoryChange:
    story_id: str
    old_headline: str
    new_headline: str
    old_tier: str | None
    new_tier: str
    old_reasons_json: str | None
    new_reasons_json: str
    old_excerpt: str | None
    new_excerpt: str | None
    old_excerpt_origin: str | None
    new_excerpt_origin: str | None


@dataclass(frozen=True)
class Skip:
    story_id: str
    headline: str
    reason: str


def parse_story_id(story_id: str) -> tuple[str, str] | None:
    """(EDINET code, document ID) from "filing:EDINET:E01955:S100ZP3N"."""
    if not story_id.startswith(STORY_ID_PREFIX):
        return None
    rest = story_id[len(STORY_ID_PREFIX):]
    corp_code, _, doc_id = rest.partition(":")
    if not corp_code or not doc_id or ":" in doc_id:
        return None
    return corp_code, doc_id


def _stored_reasons(reasons_json: str | None) -> list:
    try:
        reasons = json.loads(reasons_json) if reasons_json else []
    except (TypeError, ValueError):
        return []
    return reasons if isinstance(reasons, list) else []


def is_linked_duplicate(row: dict) -> bool:
    if row.get("duplicate_of_story_id"):
        return True
    return any(
        isinstance(r, str) and r.startswith(_DUPLICATE_PREFIXES) for r in _stored_reasons(row.get("materiality_reasons"))
    )


def reasons_with_rebuilt(reasons_json: str | None, rebuilt: tuple[str, ...]) -> str:
    """The stored reasons with the "filing_headline:" and
    "filing_tier_cap:" entries replaced by the rebuild's. Every other
    entry is kept, in order; the rebuilt ones go where the stored
    provenance was, else at the end."""
    stored = _stored_reasons(reasons_json)
    new = [r for r in rebuilt if r.startswith(_REBUILT_PREFIXES)]
    out: list = []
    placed = False
    for reason in stored:
        if isinstance(reason, str) and reason.startswith(_REBUILT_PREFIXES):
            if not placed:
                out.extend(new)
                placed = True
            continue
        out.append(reason)
    if not placed:
        out.extend(new)
    return json.dumps(out)


def plan(rows: list[dict], filings: dict, candidates: dict, *, now: str) -> list:
    """One StoryChange or Skip per EDINET story that differs from its
    rebuild. Pure: everything it reads is passed in."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        key = parse_story_id(story_id)
        if key is None or is_linked_duplicate(row):
            continue
        filing, candidate = filings.get(key), candidates.get(key)
        if filing is None or candidate is None:
            planned.append(Skip(story_id, row["headline"], "filing or candidate not in the store"))
            continue
        document = filing_signal_bridge.document_context_for(filing, candidate)
        story = filing_signal_bridge.build_filing_signal_story(
            filing,
            matched_rules=tuple(candidate.matched_rules),
            retrieved_at=now,
            excerpt=document.excerpt,
            excerpt_translated=document.excerpt_translated,
            item_anchor=document.item_anchor,
        )
        if story is None:
            planned.append(Skip(story_id, row["headline"], "no longer builds a story; left as it is"))
            continue
        stored_excerpt = row.get("excerpt")
        if (stored_excerpt or "").strip():
            new_excerpt, new_origin = stored_excerpt, row.get("excerpt_origin")
        else:
            new_excerpt, new_origin = story.excerpt, story.excerpt_origin
        new_tier = story.materiality_tier.value
        new_reasons = reasons_with_rebuilt(row.get("materiality_reasons"), story.materiality_reasons)
        if (
            story.headline == row["headline"] and new_tier == row["materiality_tier"]
            and new_reasons == (row.get("materiality_reasons") or "[]") and new_excerpt == stored_excerpt
        ):
            continue
        planned.append(StoryChange(
            story_id=story_id,
            old_headline=row["headline"],
            new_headline=story.headline,
            old_tier=row["materiality_tier"],
            new_tier=new_tier,
            old_reasons_json=row.get("materiality_reasons"),
            new_reasons_json=new_reasons,
            old_excerpt=stored_excerpt,
            new_excerpt=new_excerpt,
            old_excerpt_origin=row.get("excerpt_origin"),
            new_excerpt_origin=new_origin,
        ))
    return planned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the changes. Without this the run is read-only.")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        has_column = conn.execute(
            """
            SELECT count(*) AS n FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'editorial_story_revisions' AND column_name = 'old_headline'
            """
        ).fetchone()["n"] == 1
        if args.apply and not has_column:
            print("editorial_story_revisions.old_headline is missing (schema below V33). Deploy first.", file=sys.stderr)
            return 2

        rows = conn.execute(
            "SELECT id, headline, materiality_tier, materiality_reasons, matched_companies_json, "
            "excerpt, excerpt_origin, duplicate_of_story_id "
            "FROM editorial_stories WHERE id LIKE %s ORDER BY published_at, id",
            [STORY_ID_PREFIX + "%"],
        ).fetchall()
        filings = {
            (f.corp_code, f.rcept_no): f for f in postgres_filing_events.load_filing_events(conn, EDINET_SOURCE)
        }
        candidates = {
            (c.filing.corp_code, c.filing.rcept_no): c
            for c in postgres_candidates.load_candidates(conn, EDINET_SOURCE).values()
        }
        planned = plan(rows, filings, candidates, now=now)
        changes = [p for p in planned if isinstance(p, StoryChange)]
        skips = [p for p in planned if isinstance(p, Skip)]
        tier_moves = sum(1 for c in changes if c.new_tier != c.old_tier)
        headline_changes = sum(1 for c in changes if c.new_headline != c.old_headline)
        excerpt_fills = sum(1 for c in changes if c.new_excerpt != c.old_excerpt)

        print(
            f"EDINET stories: {len(rows)}   to change: {len(changes)} "
            f"(headlines {headline_changes}, tiers {tier_moves}, excerpts filled {excerpt_fills})   "
            f"skipped: {len(skips)}"
        )
        for item in changes:
            print(f"FIX   {item.story_id}")
            print(f"      {item.old_tier or '-'}  {item.old_headline}")
            print(f"   -> {item.new_tier}  {item.new_headline}")
            if item.new_excerpt != item.old_excerpt:
                print("      excerpt: empty -> filled from the stored translation")
        for item in skips:
            print(f"SKIP  {item.story_id}\n      {item.headline}\n      {item.reason}")
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not changes:
            print("nothing to apply.")
            return 0

        by_id = {r["id"]: r for r in rows}
        for item in changes:
            row = by_id[item.story_id]
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_headline, old_excerpt
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, item.old_tier, item.new_tier,
                    row["matched_companies_json"], row["matched_companies_json"], REPAIR_REASON, REPAIR_SOURCE,
                    item.old_reasons_json, item.old_headline, item.old_excerpt,
                ),
            )
            updated = conn.execute(
                "UPDATE editorial_stories SET headline = %s, materiality_tier = %s, materiality_reasons = %s, "
                "excerpt = %s, excerpt_origin = %s "
                "WHERE id = %s AND headline = %s AND materiality_tier IS NOT DISTINCT FROM %s "
                "AND materiality_reasons IS NOT DISTINCT FROM %s AND excerpt IS NOT DISTINCT FROM %s",
                (
                    item.new_headline, item.new_tier, item.new_reasons_json, item.new_excerpt, item.new_excerpt_origin,
                    item.story_id, item.old_headline, item.old_tier, item.old_reasons_json, item.old_excerpt,
                ),
            )
            if updated.rowcount != 1:
                conn.rollback()
                print(f"story {item.story_id} changed since it was read; nothing written.", file=sys.stderr)
                return 1
        conn.commit()
        print(f"committed: {len(changes)} rows")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, materiality_tier, headline, (coalesce(excerpt, '') = '') AS empty_excerpt "
            "FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([c.story_id for c in changes],),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}  {r['materiality_tier']}  {r['headline']}{'  (no excerpt)' if r['empty_excerpt'] else ''}")
        above = verify.execute(
            "SELECT count(*) n FROM editorial_stories WHERE id LIKE %s AND coalesce(excerpt, '') = '' "
            "AND materiality_tier IN ('High Signal', 'Watchlist') AND duplicate_of_story_id IS NULL",
            [STORY_ID_PREFIX + "%"],
        ).fetchone()["n"]
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(
            f"\n  rows read back: {len(read)}   EDINET stories with an empty excerpt above Background: {above}   "
            f"revision rows with reason '{REPAIR_REASON}': {revisions}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
