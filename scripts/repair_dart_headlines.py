"""Rebuild the headline of every stored DART story that carries the
filing's raw Korean report title (design/EVIDENCE_RULES.md R2;
2026-12-18).

WHY. Until 2026-12-18 a Korean filing with no structured headline was
titled "[document type] — [the filing's own Korean title]", e.g.
"Supply or Sales Contract — [기재정정]단일판매ㆍ공급계약체결": no company
name, and a raw Korean report title in an English headline. The bridge
now titles such a filing "[Company] — [document type]" (with
"(correction)" for a [기재정정] filing and the period of a periodic
report), and uses a structured headline wherever the filing's field
table gives one: filing:OpenDART / DART:00126566:20261204800005 was
stored on 2026-12-04, before the amendment reader existed (PR 165), and
rebuilds as "Hanwha Aerospace Co., Ltd. — contract amended to ₩133.2bn
(from ₩134.9bn)". Stories are insert-only, so the rows already
published keep the old headline unless this script rewrites them.

WHICH ROWS. Every stored DART story whose headline repeats its filing's
report title, or a Korean word of it (filing_event_headline.
headline_repeats_report_title). A Korean counterparty name a structured
headline copies "(as filed)" is not the report title and is not
selected.

HOW. Each selected story is rebuilt by filing_signal_bridge.
build_filing_signal_story from its own stored filing and document, with
the inputs the Daily News worker passes, exactly as scripts/
repair_filing_field_notes.py does. ONLY the headline is taken from the
rebuild, with the "filing_headline:<provenance>" entry of its reasons
so the stored provenance says how the new headline was built. Tier,
excerpt, field note, companies, other reasons and dates are not touched;
a story whose rebuilt tier differs is printed with both tiers, for
review, and keeps its stored tier.

SKIPPED, and printed with the reason: a story whose filing or candidate
is not in the store, that no longer builds, or whose rebuilt headline
still repeats the title. Its headline stays as it is. Also a story with
no stored tier ("[SKIPPED: no stored tier]"): its revision row needs
one.

ALSO SELECTED (2026-12-18): a subsidiary's filing (report title ending
"(종속회사의주요경영사항)") stored with the "[Company] — [document type]"
fallback, which since 2026-12-18 says "(subsidiary)" so the parent is
not read as the one acting: filing:OpenDART / DART:00126380:
20261209800011, "Samsung Electronics — Capital Raise or Dividend
Decision", becomes "... (subsidiary)".

HISTORY IS NEVER EDITED. Each change writes an append-only
editorial_story_revisions row (reason "repair_dart_headlines") with the
old headline and reasons, in the same transaction as the update. The
old_headline column is added by schema V33; --apply refuses below it.

    python -m scripts.repair_dart_headlines
    python -m scripts.repair_dart_headlines --apply

Dry run unless --apply: prints every headline old -> new. --apply
commits explicitly, guards each update on the stored headline it read (a
row changed since then aborts the run, nothing written), then re-reads
the changed rows on a fresh connection and prints them.

Prints story ids and headlines only: never a connection string,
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
from src.data_access.daily_news import dart_structured_fields, filing_event_headline, filing_signal_bridge
from src.data_access.daily_news.filing_signal_tiers import is_dart_subsidiary_filing
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db import filing_event_repository as postgres_filing_events
from src.data_access.postgres_state_db.connection import connect

from scripts.repair_dart_document_stories import DART_SOURCE, STORY_ID_PREFIX, parse_story_id

REPAIR_REASON = "repair_dart_headlines"
REPAIR_SOURCE = "dart_headline_repair"
_PROVENANCE_PREFIX = "filing_headline:"


@dataclass(frozen=True)
class HeadlineChange:
    story_id: str
    old_headline: str
    new_headline: str
    old_reasons_json: str | None
    new_reasons_json: str
    stored_tier: str
    rebuilt_tier: str


@dataclass(frozen=True)
class Skip:
    story_id: str
    headline: str
    reason: str


#: editorial_story_revisions.new_tier is NOT NULL and this repair writes
#: the stored tier there unchanged, so a story with no stored tier is
#: skipped and listed, never written (2026-12-18: repair_title_entities
#: failed on such a row). No filing story in production has no tier.
NO_STORED_TIER = "[SKIPPED: no stored tier]"


def _report_title(filing, candidate) -> str:
    return (getattr(candidate, "title_native", None) or filing.report_nm or "").strip()


def _reasons_with_provenance(reasons_json: str | None, provenance_reason: str | None) -> str:
    """The stored reasons with only the headline-provenance entry
    replaced by the rebuild's. Order and every other entry are kept."""
    try:
        reasons = json.loads(reasons_json) if reasons_json else []
    except (TypeError, ValueError):
        reasons = []
    if not isinstance(reasons, list):
        reasons = []
    replaced = False
    out = []
    for reason in reasons:
        if isinstance(reason, str) and reason.startswith(_PROVENANCE_PREFIX):
            if provenance_reason and not replaced:
                out.append(provenance_reason)
                replaced = True
            continue
        out.append(reason)
    if provenance_reason and not replaced:
        out.append(provenance_reason)
    return json.dumps(out)


def _fallback_headline_without_subsidiary(row: dict, filing, candidate) -> bool:
    """A subsidiary's filing ("(종속회사의주요경영사항)") stored with the
    "[Company] — [document type]" fallback from before the fallback said
    "(subsidiary)" (2026-12-18): it reads as the parent's own event."""
    if filing is None or not is_dart_subsidiary_filing(_report_title(filing, candidate)):
        return False
    reasons = row.get("materiality_reasons") or ""
    return "filing_headline:fallback" in reasons and "subsidiary" not in (row["headline"] or "")


def selected(row: dict, filing, candidate) -> bool:
    """True when the stored headline carries the filing's report title,
    or is a subsidiary filing's fallback headline without "(subsidiary)".
    Without the filing, any Hangul outside an "(as filed)" name counts:
    the title cannot be compared, and Korean text is the symptom."""
    headline = row["headline"] or ""
    if filing is not None:
        return (
            filing_event_headline.headline_repeats_report_title(headline, _report_title(filing, candidate))
            or _fallback_headline_without_subsidiary(row, filing, candidate)
        )
    return filing_event_headline.contains_hangul(headline) and "(as filed)" not in headline


def plan(rows: list[dict], filings: dict, candidates: dict, dividend_history: dict, *, now: str) -> list:
    """One HeadlineChange or Skip per selected story. Pure: everything
    it reads is passed in."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        key = parse_story_id(story_id)
        if key is None:
            continue
        filing, candidate = filings.get(key), candidates.get(key)
        if not selected(row, filing, candidate):
            continue
        if not row.get("materiality_tier"):
            planned.append(Skip(story_id, row["headline"], NO_STORED_TIER))
            continue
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
            dividend_history=dividend_history,
        )
        if story is None:
            planned.append(Skip(story_id, row["headline"], "no longer builds a story; headline left as it is"))
            continue
        if filing_event_headline.headline_repeats_report_title(story.headline, _report_title(filing, candidate)):
            planned.append(Skip(story_id, row["headline"], "rebuilt headline still repeats the title"))
            continue
        if story.headline == row["headline"]:
            continue
        provenance = next(
            (r for r in story.materiality_reasons if r.startswith(_PROVENANCE_PREFIX)), None,
        )
        planned.append(HeadlineChange(
            story_id=story_id,
            old_headline=row["headline"],
            new_headline=story.headline,
            old_reasons_json=row.get("materiality_reasons"),
            new_reasons_json=_reasons_with_provenance(row.get("materiality_reasons"), provenance),
            stored_tier=row["materiality_tier"],
            rebuilt_tier=story.materiality_tier.value,
        ))
    return planned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the headlines. Without this the run is read-only.")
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
            "SELECT id, headline, materiality_tier, materiality_reasons, matched_companies_json "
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
        changes = [p for p in planned if isinstance(p, HeadlineChange)]
        skips = [p for p in planned if isinstance(p, Skip)]
        hangul = sum(1 for r in rows if filing_event_headline.contains_hangul(r["headline"]))
        subsidiary = sum(
            1 for r in rows for key in [parse_story_id(r["id"])]
            if key and _fallback_headline_without_subsidiary(r, filings.get(key), candidates.get(key))
        )

        print(
            f"DART stories: {len(rows)}   with Hangul in the headline: {hangul}   "
            f"subsidiary fallbacks without '(subsidiary)': {subsidiary}   "
            f"headlines to rebuild: {len(changes)}   skipped: {len(skips)}"
        )
        for item in changes:
            print(f"FIX   {item.story_id}")
            print(f"      {item.old_headline}")
            print(f"   -> {item.new_headline}")
            if item.rebuilt_tier != item.stored_tier:
                print(f"      note: rebuilt tier {item.rebuilt_tier}, stored {item.stored_tier} (tier NOT changed)")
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
                    old_reasons_json, old_headline
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, row["materiality_tier"], row["materiality_tier"],
                    row["matched_companies_json"], row["matched_companies_json"], REPAIR_REASON, REPAIR_SOURCE,
                    item.old_reasons_json, item.old_headline,
                ),
            )
            updated = conn.execute(
                "UPDATE editorial_stories SET headline = %s, materiality_reasons = %s "
                "WHERE id = %s AND headline = %s AND materiality_reasons IS NOT DISTINCT FROM %s",
                (item.new_headline, item.new_reasons_json, item.story_id, item.old_headline, item.old_reasons_json),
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
            "SELECT id, headline FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([c.story_id for c in changes],),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}  {r['headline']}")
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
