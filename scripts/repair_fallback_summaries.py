"""Remove the stored fallback "summary" from issuer-release stories
(design/EVIDENCE_RULES.md, G-H1; 2026-12-18).

WHY. When a release had no description, the issuer lane stored "The
company published this update through its official Investor Relations
channel." as its summary, and the feed showed it under "Summary ·
{publisher}". That sentence is ours, not the publisher's, and it is
untrue for newsroom feeds. New stories no longer get it (summary_
grounding.generate_summary returns no summary), and the UI no longer
shows it (evidence_labels.publisher_summary_text). This script clears
it from the rows already stored, so the database holds no text that
claims to be the publisher's when it is not.

WHAT CHANGES. For each daily_news_stories row whose eeva_summary is
exactly evidence_labels.LEGACY_FALLBACK_SUMMARY: eeva_summary -> NULL,
is_fallback_summary -> 1 (it says why there is no summary), version + 1,
updated_at. Nothing else: not the headline, tier, reasons, status,
sources or dates. A row with any other summary is never touched.

HISTORY. Each change adds a daily_news_state_transitions row (status
unchanged) whose detail records the tag and the old summary, so the
change is auditable and reversible.

    python -m scripts.repair_fallback_summaries
    python -m scripts.repair_fallback_summaries --apply

Dry run unless --apply. --apply writes in one transaction, each update
guarded by the row's version and its stored summary (a row changed
since it was read aborts the run, nothing written), commits explicitly,
then re-reads the rows on a fresh connection. A second run after
--apply is a no-op.

Prints story ids, companies and headlines only: never a connection
string, credential or exception text.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.logic.evidence_labels import LEGACY_FALLBACK_SUMMARY
from src.data_access.postgres_state_db.connection import connect

REPAIR_TAG = "summary_repair:g_h1_2026_12_18"


@dataclass(frozen=True)
class SummaryRemoval:
    story_id: str
    company_name: str
    headline: str
    status: str
    version: int
    is_fallback_summary: bool


def plan(rows: list[dict]) -> list[SummaryRemoval]:
    """Every row whose stored summary is the legacy fallback sentence.
    Pure."""
    return [
        SummaryRemoval(
            story_id=row["id"], company_name=row["company_name"], headline=row["headline"],
            status=row["status"], version=row["version"],
            is_fallback_summary=bool(row["is_fallback_summary"]),
        )
        for row in rows
        if (row.get("eeva_summary") or "").strip() == LEGACY_FALLBACK_SUMMARY
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="clear the stored fallback sentences")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        rows = conn.execute(
            "SELECT id, company_name, headline, status, version, eeva_summary, is_fallback_summary "
            "FROM daily_news_stories ORDER BY company_name, id"
        ).fetchall()
        removals = plan(rows)
        print(f"stories read: {len(rows)}   fallback summaries to clear: {len(removals)}")
        for company, n in sorted(Counter(r.company_name for r in removals).items()):
            print(f"  {company}: {n}")
        unflagged = [r for r in removals if not r.is_fallback_summary]
        if unflagged:
            print(f"  (of which {len(unflagged)} were not flagged is_fallback_summary; they will be)")
        for r in removals:
            print(f"\n  {r.company_name}: {r.headline}\n    id: {r.story_id}")
        if not args.apply:
            print("\nDRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not removals:
            print("\nnothing to write.")
            return 0

        for r in removals:
            cursor = conn.execute(
                """
                UPDATE daily_news_stories
                SET eeva_summary = NULL, is_fallback_summary = 1, version = version + 1, updated_at = %s
                WHERE id = %s AND version = %s AND eeva_summary = %s
                """,
                (now, r.story_id, r.version, LEGACY_FALLBACK_SUMMARY),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                print(f"\nstory {r.story_id} changed since it was read. Nothing written; re-run the dry run.",
                      file=sys.stderr)
                return 1
            conn.execute(
                "INSERT INTO daily_news_state_transitions (story_id, status, at, detail) VALUES (%s, %s, %s, %s)",
                (r.story_id, r.status, now, f"{REPAIR_TAG}:old_summary:{LEGACY_FALLBACK_SUMMARY}"),
            )
        # Explicit, never implicit.
        conn.commit()
        print(f"\ncommitted: {len(removals)} stories")

    print("\n--- read-back (fresh connection) ---")
    ids = [r.story_id for r in removals]
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        still = verify.execute(
            "SELECT count(*) AS n FROM daily_news_stories WHERE id = ANY(%s) AND eeva_summary IS NOT NULL",
            (ids,),
        ).fetchone()["n"]
        audit = verify.execute(
            "SELECT count(*) AS n FROM daily_news_state_transitions WHERE story_id = ANY(%s) AND detail LIKE %s",
            (ids, f"{REPAIR_TAG}:%"),
        ).fetchone()["n"]
    print(f"  rows cleared: {len(ids) - still} of {len(ids)}   audit rows: {audit}")
    if still:
        print("  READ-BACK FAILED: some rows still carry a summary", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
