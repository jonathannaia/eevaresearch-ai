"""Rewrite stored DART field notes so each figure is shown as filed
(design/EVIDENCE_RULES.md, R3 and G-H2; 2026-12-18).

WHY. A DART card's field note ("From the filing's field table") said
"Revenue as filed: ₩171,499,500,000,000." for a figure Samsung filed as
1,714,995 in 억원 (₩100 million units): the number had been converted,
and then labelled as the filing's. It also dropped the filing's 약
("about") and never showed operating profit, plan segments or an
amendment's earlier figure, which the headline only rounds. The note
now shows each figure exactly as filed, with its unit, and puts any
conversion after "Eeva's calculation". Stories are insert-only, so the
rows already published keep the old note unless this script rewrites
them.

HOW. Each stored DART story is rebuilt by filing_signal_bridge.
build_filing_signal_story from its own stored filing and document, with
the inputs the Daily News worker passes, exactly as scripts/
repair_dart_document_stories.py does. ONLY field_note is taken from the
rebuild: headline, excerpt, tier, reasons, companies and dates are not
touched. A story whose rebuilt note is the same as the stored one is
left alone.

SKIPPED, and printed with the reason: a story whose filing or candidate
is not in the store, whose document has not been read, or that no
longer builds a story. Its note stays as it is. Also a story with no
stored tier ("[SKIPPED: no stored tier]"): its revision row needs one.

HISTORY IS NEVER EDITED. Each change writes an append-only
editorial_story_revisions row (reason "repair_filing_field_notes")
with the old field note, in the same transaction as the update. The
old_field_note column is added by schema V34; --apply refuses below it.

    python -m scripts.repair_filing_field_notes
    python -m scripts.repair_filing_field_notes --apply

Dry run unless --apply: prints every note old -> new. --apply commits
explicitly, guards each update on the stored note it read (a row
changed since then aborts the run, nothing written), then re-reads the
changed rows on a fresh connection and prints them.

Prints story ids, headlines and field notes only: never a connection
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
from src.data_access.daily_news import dart_structured_fields, filing_signal_bridge
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db import filing_event_repository as postgres_filing_events
from src.data_access.postgres_state_db.connection import connect

from scripts.repair_dart_document_stories import DART_SOURCE, STORY_ID_PREFIX, parse_story_id

REPAIR_REASON = "repair_filing_field_notes"
REPAIR_SOURCE = "field_note_repair"


@dataclass(frozen=True)
class NoteChange:
    story_id: str
    headline: str
    old_note: str | None
    new_note: str | None


@dataclass(frozen=True)
class Skip:
    story_id: str
    reason: str


#: editorial_story_revisions.new_tier is NOT NULL and this repair writes
#: the stored tier there unchanged, so a story with no stored tier is
#: skipped and listed, never written (2026-12-18: repair_title_entities
#: failed on such a row). No filing story in production has no tier.
NO_STORED_TIER = "[SKIPPED: no stored tier]"


def plan(rows: list[dict], filings: dict, candidates: dict, dividend_history: dict, *, now: str) -> list:
    """One NoteChange or Skip per story whose note would change or
    cannot be rebuilt. Pure: everything it reads is passed in."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        key = parse_story_id(story_id)
        if key is None:
            continue
        if not row.get("materiality_tier"):
            planned.append(Skip(story_id, NO_STORED_TIER))
            continue
        filing, candidate = filings.get(key), candidates.get(key)
        if filing is None or candidate is None:
            planned.append(Skip(story_id, "filing or candidate not in the store"))
            continue
        if filing_signal_bridge.candidate_document_status(candidate) != filing_signal_bridge.DOCUMENT_READ:
            planned.append(Skip(story_id, "document not read; note left as it is"))
            continue
        document = filing_signal_bridge.document_context_for(filing, candidate)
        story = filing_signal_bridge.build_filing_signal_story(
            filing,
            matched_rules=tuple(candidate.matched_rules),
            retrieved_at=now,
            excerpt=document.excerpt,
            excerpt_translated=document.excerpt_translated,
            item_anchor=document.item_anchor,
            dividend_history=dividend_history,
        )
        if story is None:
            planned.append(Skip(story_id, "no longer builds a story; note left as it is"))
            continue
        if story.field_note != row.get("field_note"):
            planned.append(NoteChange(story_id, row["headline"], row.get("field_note"), story.field_note))
    return planned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the notes. Without this the run is read-only.")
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
              AND table_name = 'editorial_story_revisions' AND column_name = 'old_field_note'
            """
        ).fetchone()["n"] == 1
        if args.apply and not has_column:
            print("editorial_story_revisions.old_field_note is missing (schema below V34). Deploy first.", file=sys.stderr)
            return 2

        rows = conn.execute(
            "SELECT id, headline, materiality_tier, materiality_reasons, matched_companies_json, field_note "
            "FROM editorial_stories WHERE id LIKE %s ORDER BY id",
            [STORY_ID_PREFIX.replace("%", r"\%") + "%"],
        ).fetchall()
        filings = {
            (f.corp_code, f.rcept_no): f for f in postgres_filing_events.load_filing_events(conn, DART_SOURCE)
        }
        candidates = {
            (c.filing.corp_code, c.filing.rcept_no): c
            for c in postgres_candidates.load_candidates(conn, DART_SOURCE).values()
        }
        dividend_history = dart_structured_fields.build_dividend_history([
            entry for key, c in candidates.items() if key in filings
            for entry in [filing_signal_bridge.dividend_entry_for(filings[key], c)] if entry is not None
        ])
        planned = plan(rows, filings, candidates, dividend_history, now=now)
        changes = [p for p in planned if isinstance(p, NoteChange)]
        skips = [p for p in planned if isinstance(p, Skip)]

        print(f"DART stories: {len(rows)}   notes to rewrite: {len(changes)}   skipped: {len(skips)}")
        for item in changes:
            print(f"FIX   {item.story_id}")
            print(f"      {item.headline}")
            print(f"      note  {item.old_note!r}")
            print(f"         -> {item.new_note!r}")
        for item in skips:
            print(f"SKIP  {item.story_id}\n      {item.reason}")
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
                    old_reasons_json, old_field_note
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, row["materiality_tier"], row["materiality_tier"],
                    row["matched_companies_json"], row["matched_companies_json"], REPAIR_REASON, REPAIR_SOURCE,
                    row["materiality_reasons"], item.old_note,
                ),
            )
            updated = conn.execute(
                "UPDATE editorial_stories SET field_note = %s WHERE id = %s AND field_note IS NOT DISTINCT FROM %s",
                (item.new_note, item.story_id, item.old_note),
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
            "SELECT id, field_note FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([c.story_id for c in changes],),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}  {r['field_note']!r}")
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
