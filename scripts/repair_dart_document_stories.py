"""Rebuild DART filing stories that were published before their
documents were read, and update them in place.

WHY. On 2026-12-15 at 08:52 UTC, the first Daily News tick after the 44
Korea-expansion issuers were resolved published five DART stories with
the generic fallback headline ("Facility Investment — 신규시설투자등",
"Supply or Sales Contract — 단일판매ㆍ공급계약체결"): no amount,
counterparty or share of revenue, and no excerpt. The radar worker had
not read their documents yet. Stories are insert-only
(upsert_new_stories skips an id that exists), so without this script
they would keep that headline for good. The bridge now holds such
filings until the document is read (filing_signal_bridge.
document_hold_decision); this repairs the ones published before that.

HOW. Each selected story is rebuilt by filing_signal_bridge.
build_filing_signal_story from its own filing and candidate, with the
same inputs the Daily News worker passes (document_context_for and the
dividend history from every stored DART dividend). Headline, excerpt,
tier and reasons are replaced. Nothing else on the row changes:
not its id, companies, themes, dates or link.

WHAT IS SKIPPED, AND WHY.
  * A story whose document still has not been read. Rebuilding it now
    would give the same generic headline. Re-run once the document is in.
  * A story that rebuilds to exactly what it already says.
  * A story whose filing or candidate is not in the store, or that no
    longer builds at all. It is reported, not deleted.
  * A parent's copy of a subsidiary's filing: whether it duplicates the
    subsidiary's own is decided across the batch, not story by story.

HISTORY IS NEVER EDITED. Each change writes its own append-only
editorial_story_revisions row (reason "repair_dart_document_stories")
with the old tier, reasons, headline and excerpt. The headline and
excerpt columns are added by schema V33, and the script refuses to run
--apply below that.

    python -m scripts.repair_dart_document_stories --retrieved-at-prefix 2026-12-15T08:52
    python -m scripts.repair_dart_document_stories --retrieved-at-prefix 2026-12-15T08:52 --apply

Dry run unless --apply (--dry-run says so explicitly). A selector is
required: --story-id (repeatable) and/or --retrieved-at-prefix. --apply
commits explicitly, then re-reads every changed row on a fresh
connection and prints it. That read-back is the evidence, because a
previous repair here reported success while its transaction had not
committed.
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
from src.data_access.daily_news import dart_structured_fields, filing_signal_bridge
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db import filing_event_repository as postgres_filing_events
from src.data_access.postgres_state_db.connection import connect
from src.models.daily_news_models import EditorialStory

DART_SOURCE = "OpenDART / DART"
STORY_ID_PREFIX = f"{filing_signal_bridge.STORY_ID_PREFIX}:{DART_SOURCE}:"
REPAIR_REASON = "repair_dart_document_stories"
REPAIR_SOURCE = "dart_document_repair"


@dataclass(frozen=True)
class Repair:
    story_id: str
    before: dict
    after: EditorialStory
    after_reasons_json: str


@dataclass(frozen=True)
class Skip:
    story_id: str
    reason: str


def parse_story_id(story_id: str) -> tuple[str, str] | None:
    """(corp_code, rcept_no) from a DART story id, else None."""
    if not story_id.startswith(STORY_ID_PREFIX):
        return None
    parts = story_id[len(STORY_ID_PREFIX):].split(":")
    return (parts[0], parts[1]) if len(parts) == 2 and all(parts) else None


def plan(rows: list[dict], filings: dict, candidates: dict, dividend_history: dict, *, now: str) -> list:
    """One Repair or Skip per story row. Pure: everything it reads is
    passed in, and nothing is written."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        key = parse_story_id(story_id)
        if key is None:
            planned.append(Skip(story_id, "not a DART filing story"))
            continue
        filing, candidate = filings.get(key), candidates.get(key)
        if filing is None or candidate is None:
            planned.append(Skip(story_id, "filing or candidate not in the store"))
            continue
        if filing_signal_bridge.is_dart_subsidiary_filing(filing.report_nm):
            # Whether it duplicates the subsidiary's own filing is a
            # batch decision (subsidiary_copy_decisions), not this one's.
            planned.append(Skip(story_id, "a parent's subsidiary copy; not repaired here"))
            continue
        status = filing_signal_bridge.candidate_document_status(candidate)
        if status != filing_signal_bridge.DOCUMENT_READ:
            planned.append(Skip(
                story_id, f"document not read yet ({candidate.status.value}); re-run once it is",
            ))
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
            planned.append(Skip(story_id, "no longer builds a story; left as it is"))
            continue
        before = {
            "headline": row["headline"], "excerpt": row["excerpt"],
            "tier": row["materiality_tier"], "reasons": row["materiality_reasons"],
        }
        after_tier = story.materiality_tier.value if story.materiality_tier else None
        after_reasons = json.dumps(list(story.materiality_reasons))
        if (story.headline, story.excerpt, after_tier) == (row["headline"], row["excerpt"], row["materiality_tier"]):
            planned.append(Skip(story_id, "already matches its document"))
            continue
        planned.append(Repair(story_id, before, story, after_reasons))
    return planned


def _select_rows(conn, story_ids: list[str], retrieved_at_prefix: str | None) -> list[dict]:
    clauses, params = ["id LIKE %s"], [STORY_ID_PREFIX.replace("%", r"\%") + "%"]
    selectors = []
    if story_ids:
        selectors.append("id = ANY(%s)")
        params.append(story_ids)
    if retrieved_at_prefix:
        selectors.append("retrieved_at LIKE %s")
        params.append(retrieved_at_prefix.replace("%", r"\%") + "%")
    clauses.append("(" + " OR ".join(selectors) + ")")
    return conn.execute(
        "SELECT id, headline, excerpt, materiality_tier, materiality_reasons, retrieved_at "
        f"FROM editorial_stories WHERE {' AND '.join(clauses)} ORDER BY id",
        params,
    ).fetchall()


def _print_plan(planned: list) -> None:
    for item in planned:
        if isinstance(item, Skip):
            print(f"SKIP  {item.story_id}\n      {item.reason}")
            continue
        after = item.after
        print(f"FIX   {item.story_id}")
        print(f"      tier      {item.before['tier']} -> {after.materiality_tier.value if after.materiality_tier else None}")
        print(f"      headline  {item.before['headline']}")
        print(f"             -> {after.headline}")
        print(f"      excerpt   {item.before['excerpt']!r}")
        print(f"             -> {after.excerpt!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--story-id", action="append", default=[], help="a DART story id; repeatable")
    parser.add_argument("--retrieved-at-prefix", help="select stories whose retrieved_at starts with this")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="write the repairs")
    args = parser.parse_args(argv)
    if not args.story_id and not args.retrieved_at_prefix:
        parser.error("give --story-id and/or --retrieved-at-prefix: this script never repairs every story")

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        has_columns = conn.execute(
            """
            SELECT count(*) AS n FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'editorial_story_revisions'
              AND column_name IN ('old_headline', 'old_excerpt')
            """
        ).fetchone()["n"] == 2
        if args.apply and not has_columns:
            print(
                "editorial_story_revisions.old_headline/old_excerpt are missing: this database is "
                "below schema V33, so a change here could not be recorded. Deploy first, then re-run.",
                file=sys.stderr,
            )
            return 2

        rows = _select_rows(conn, args.story_id, args.retrieved_at_prefix)
        filings = {
            (f.corp_code, f.rcept_no): f for f in postgres_filing_events.load_filing_events(conn, DART_SOURCE)
        }
        candidates = {
            (c.filing.corp_code, c.filing.rcept_no): c
            for c in postgres_candidates.load_candidates(conn, DART_SOURCE).values()
        }
        # Every stored dividend, as the worker builds it.
        dividend_history = dart_structured_fields.build_dividend_history([
            entry for key, c in candidates.items() if key in filings
            for entry in [filing_signal_bridge.dividend_entry_for(filings[key], c)] if entry is not None
        ])
        planned = plan(rows, filings, candidates, dividend_history, now=now)
        repairs = [p for p in planned if isinstance(p, Repair)]

        print(f"selected: {len(rows)}   to repair: {len(repairs)}   skipped: {len(planned) - len(repairs)}")
        _print_plan(planned)
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0

        for item in repairs:
            row = next(r for r in rows if r["id"] == item.story_id)
            companies = json.dumps(list(item.after.matched_companies))
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_headline, old_excerpt
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, row["materiality_tier"], item.after.materiality_tier.value,
                    # Companies are not changed by this repair; written
                    # as-is so the row is complete.
                    companies, companies, REPAIR_REASON, REPAIR_SOURCE,
                    row["materiality_reasons"], row["headline"], row["excerpt"],
                ),
            )
            conn.execute(
                "UPDATE editorial_stories SET headline = %s, excerpt = %s, materiality_tier = %s, "
                "materiality_reasons = %s WHERE id = %s",
                (
                    item.after.headline, item.after.excerpt, item.after.materiality_tier.value,
                    item.after_reasons_json, item.story_id,
                ),
            )
        # Explicit, never implicit.
        conn.commit()
        print(f"committed: {len(repairs)} rows")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, headline, materiality_tier FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([r.story_id for r in repairs],),
        ).fetchall()
        for r in read:
            print(f"  [{r['materiality_tier']}] {r['headline']}  {r['id']}")
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
