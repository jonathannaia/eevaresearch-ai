"""Repair stored filing stories for the 2027-01-01 classification fixes.

Each stored filing story (id "filing:<source>:...") is rebuilt by
filing_signal_bridge.build_filing_signal_story from its own stored filing
and candidate, with the inputs the Daily News worker passes. Only what
each fix below names is taken from the rebuild; everything else on the
row (companies, themes, dates) is left alone.

  bare_form_headline   (SEC EDGAR) a stored headline that is only the
        form name ("8-K", "FORM 8-K", "10-Q"): stories stored before the
        event-headline rule (2026-11-25), which upsert never rewrites.
        Headline, excerpt, excerpt origin, field note, tier and reasons
        from the rebuild: an extracted headline that passed its check,
        else the standard fallback.
  kosdaq_grouped_correction   (DART) a [기재정정] supply-contract
        correction whose KOSDAQ grouped-cell 정정사항 table is now read
        (dart_event_fields): headline, tier, reasons and field note from
        the rebuild. The excerpt is kept.
  amendment_no_change   (DART) a correction stored as Watchlist that
        changes no amount and names no counterparty: Background, with
        "filing_amendment:no_amount_or_counterparty_change" added.
  edinet_event_section   (EDINET) a 臨時報告書 whose card quoted the
        提出理由 (the ordinance clause) instead of 【報告内容】: the
        excerpt from the rebuild, only when it is not empty. The tier is
        not changed here.
  field_table_excerpt   (DART) a story whose filing's field table reads
        back whole (dart_field_table, 2027-01-02): the field note becomes
        the rebuilt field-table excerpt (the rows behind the headline,
        values as filed) and "filing_evidence:field_table" is added. Only
        when the stored headline (after the fixes above) is the one the
        rebuild writes, so the rows always back the headline shown. Any
        tier; the tier itself is not changed here.
  no_filing_excerpt   (DART, SEC EDGAR) a High story whose card, after
        the fixes above, has neither an excerpt from the filing nor a
        checked field-table excerpt: Watchlist, with
        "filing_tier_cap:no_filing_excerpt" added. Judged on the stored
        excerpt, which is what the card shows: a rebuild that finds no
        summary for an older row must not demote a card that has one.

SKIPPED, with the reason: a story whose filing or candidate is not in the
store, or that no longer builds a story, or that has no stored tier.

HISTORY IS NEVER EDITED. Each change writes an append-only
editorial_story_revisions row (reason "repair_filing_classification_
leftovers:<fix,...>") with the old tier, reasons, headline, excerpt and
field note, in the same transaction as the update.

    python -m scripts.repair_filing_classification_leftovers
    python -m scripts.repair_filing_classification_leftovers --apply

Dry run unless --apply: prints every change old -> new and the count per
fix. --apply commits explicitly, guards each update on the stored
headline, excerpt, tier, reasons and field note it read (a row changed
since then aborts the run, nothing written), then re-reads the changed
rows on a fresh connection.

Prints story ids, headlines and tiers only: never a connection string,
credential or exception text.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news import (
    dart_field_table, dart_structured_fields, filing_event_headline, filing_signal_bridge,
)
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db.connection import connect, transaction

DART_SOURCE = "OpenDART / DART"
EDGAR_SOURCE = "SEC EDGAR"
EDINET_SOURCE = "EDINET"
SOURCES = (DART_SOURCE, EDGAR_SOURCE, EDINET_SOURCE)
REPAIR_REASON = "repair_filing_classification_leftovers"
REPAIR_SOURCE = "filing_classification_leftovers_repair"

FIX_BARE_FORM = "bare_form_headline"
FIX_GROUPED_CORRECTION = "kosdaq_grouped_correction"
FIX_AMENDMENT_NO_CHANGE = "amendment_no_change"
FIX_EDINET_EVENT_SECTION = "edinet_event_section"
FIX_FIELD_TABLE_EXCERPT = "field_table_excerpt"
FIX_NO_FILING_EXCERPT = "no_filing_excerpt"
FIXES = (
    FIX_BARE_FORM, FIX_GROUPED_CORRECTION, FIX_AMENDMENT_NO_CHANGE, FIX_EDINET_EVENT_SECTION,
    FIX_FIELD_TABLE_EXCERPT, FIX_NO_FILING_EXCERPT,
)

HIGH = "High Signal"
WATCHLIST = "Watchlist"
BACKGROUND = "Background"
NO_STORED_TIER = "no stored tier"

_AMENDMENT_MARKER = "[기재정정]"
_EXTRAORDINARY_REPORT = "臨時報告書"
_CHANGE_READ_TAG = f"filing_amendment:{filing_signal_bridge.AMENDMENT_REASON_CHANGE_READ}"
_NOTHING_READ_TAG = f"filing_amendment:{filing_signal_bridge.AMENDMENT_REASON_NOTHING_READ}"
_NO_EXCERPT_TAG = f"filing_tier_cap:{filing_signal_bridge.TIER_CAP_NO_FILING_EXCERPT}"
_FIELD_TABLE_TAG = dart_field_table.FIELD_TABLE_EVIDENCE_REASON
_STRUCTURED_TAG = f"filing_headline:{filing_event_headline.PROVENANCE_STRUCTURED}"


@dataclass(frozen=True)
class StoryChange:
    story_id: str
    fixes: tuple[str, ...]
    old_headline: str
    new_headline: str
    old_excerpt: str | None
    new_excerpt: str | None
    old_excerpt_origin: str | None
    new_excerpt_origin: str | None
    old_field_note: str | None
    new_field_note: str | None
    old_tier: str
    new_tier: str
    old_reasons_json: str | None
    new_reasons_json: str | None
    companies_json: str | None

    @property
    def revision_reason(self) -> str:
        return f"{REPAIR_REASON}:{','.join(self.fixes)}"


@dataclass(frozen=True)
class Skip:
    story_id: str
    reason: str


def _reasons(raw: str | None) -> list[str]:
    try:
        value = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _with(reasons: list[str], tag: str) -> list[str]:
    return reasons if tag in reasons else reasons + [tag]


def source_of(story_id: str) -> str | None:
    for source in SOURCES:
        if story_id.startswith(f"{filing_signal_bridge.STORY_ID_PREFIX}:{source}:"):
            return source
    return None


def plan_one(row: dict, filing, story) -> StoryChange | None:
    """The change for one stored story, given its filing and its rebuilt
    story (not None). None when nothing changes. Pure."""
    source = source_of(row["id"])
    report = filing.report_nm or ""
    headline = row.get("headline") or ""
    excerpt = row.get("excerpt")
    origin = row.get("excerpt_origin")
    field_note = row.get("field_note")
    tier = row.get("materiality_tier")
    reasons = _reasons(row.get("materiality_reasons"))
    rebuilt_reasons = list(story.materiality_reasons)
    fixes: list[str] = []

    if source == EDGAR_SOURCE and filing_event_headline.is_bare_form_headline(
        headline, form_type=filing.pblntf_ty, report_title=report,
    ):
        headline, excerpt, origin, field_note = story.headline, story.excerpt, story.excerpt_origin, story.field_note
        tier, reasons = story.materiality_tier.value, rebuilt_reasons
        fixes.append(FIX_BARE_FORM)

    if (
        source == DART_SOURCE and _AMENDMENT_MARKER in report
        and _STRUCTURED_TAG in rebuilt_reasons and _CHANGE_READ_TAG in rebuilt_reasons
        and story.headline != headline
    ):
        headline, field_note = story.headline, story.field_note
        tier, reasons = story.materiality_tier.value, rebuilt_reasons
        fixes.append(FIX_GROUPED_CORRECTION)

    if (
        source == DART_SOURCE and _AMENDMENT_MARKER in report and tier == WATCHLIST
        and story.materiality_tier.value == BACKGROUND and _NOTHING_READ_TAG in rebuilt_reasons
    ):
        tier, reasons = BACKGROUND, _with(reasons, _NOTHING_READ_TAG)
        fixes.append(FIX_AMENDMENT_NO_CHANGE)

    if (
        source == EDINET_SOURCE and _EXTRAORDINARY_REPORT in report
        and (story.excerpt or "").strip() and story.excerpt != excerpt
    ):
        excerpt, origin = story.excerpt, story.excerpt_origin
        fixes.append(FIX_EDINET_EVENT_SECTION)

    if (
        source == DART_SOURCE and _FIELD_TABLE_TAG in rebuilt_reasons
        and story.headline == headline and (story.field_note != field_note or _FIELD_TABLE_TAG not in reasons)
    ):
        # Only under the headline the rows were built for: a stored
        # headline the rebuild no longer writes keeps its note, and is
        # then judged below with no field-table evidence.
        field_note, reasons = story.field_note, _with(reasons, _FIELD_TABLE_TAG)
        fixes.append(FIX_FIELD_TABLE_EXCERPT)

    if (
        source in (DART_SOURCE, EDGAR_SOURCE) and tier == HIGH
        and not (excerpt or "").strip() and _FIELD_TABLE_TAG not in reasons
    ):
        tier, reasons = WATCHLIST, _with(reasons, _NO_EXCERPT_TAG)
        fixes.append(FIX_NO_FILING_EXCERPT)

    if not fixes:
        return None
    old_reasons = _reasons(row.get("materiality_reasons"))
    return StoryChange(
        story_id=row["id"], fixes=tuple(fixes),
        old_headline=row.get("headline") or "", new_headline=headline,
        old_excerpt=row.get("excerpt"), new_excerpt=excerpt,
        old_excerpt_origin=row.get("excerpt_origin"), new_excerpt_origin=origin,
        old_field_note=row.get("field_note"), new_field_note=field_note,
        old_tier=row["materiality_tier"], new_tier=tier,
        old_reasons_json=row.get("materiality_reasons"),
        new_reasons_json=json.dumps(reasons) if reasons != old_reasons else row.get("materiality_reasons"),
        companies_json=row.get("matched_companies_json"),
    )


def rebuild(candidate, *, now: str, dividend_history=None):
    """The story the worker would build today from a stored candidate."""
    filing = candidate.filing
    document = filing_signal_bridge.document_context_for(filing, candidate)
    return filing_signal_bridge.build_filing_signal_story(
        filing,
        matched_rules=tuple(candidate.matched_rules),
        retrieved_at=now,
        excerpt=document.excerpt,
        excerpt_translated=document.excerpt_translated,
        item_anchor=document.item_anchor,
        dividend_history=dividend_history,
    )


def plan(rows: list[dict], candidates_by_id: dict, *, now: str, dividend_history=None) -> list:
    """One StoryChange or Skip per stored filing story that changes or
    cannot be rebuilt. Pure: everything it reads is passed in.
    `candidates_by_id` maps a story id to its stored CandidateSignal."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        if source_of(story_id) is None:
            continue
        candidate = candidates_by_id.get(story_id)
        if candidate is None:
            planned.append(Skip(story_id, "filing or candidate not in the store"))
            continue
        story = rebuild(candidate, now=now, dividend_history=dividend_history)
        if story is None:
            planned.append(Skip(story_id, "no longer builds a story; left as it is"))
            continue
        change = plan_one(row, candidate.filing, story)
        if change is None:
            continue
        if not row.get("materiality_tier"):
            planned.append(Skip(story_id, NO_STORED_TIER))
            continue
        planned.append(change)
    return planned


def fix_counts(planned: list) -> Counter:
    return Counter(fix for p in planned if isinstance(p, StoryChange) for fix in p.fixes)


_SELECT = (
    "SELECT id, headline, excerpt, excerpt_origin, field_note, materiality_tier, materiality_reasons, "
    "matched_companies_json FROM editorial_stories WHERE id LIKE %s ORDER BY id"
)


def _print_plan(planned: list) -> None:
    changes = [p for p in planned if isinstance(p, StoryChange)]
    skips = [p for p in planned if isinstance(p, Skip)]
    counts = fix_counts(planned)
    print(f"stories to change: {len(changes)}   skipped: {len(skips)}")
    print("per fix: " + ", ".join(f"{fix} {counts.get(fix, 0)}" for fix in FIXES))
    moves = Counter((c.old_tier, c.new_tier) for c in changes if c.old_tier != c.new_tier)
    if moves:
        print("tier moves: " + ", ".join(f"{a} -> {b} {n}" for (a, b), n in sorted(moves.items())))
    for c in changes:
        print(f"FIX   {c.story_id}   [{', '.join(c.fixes)}]")
        if c.new_headline != c.old_headline:
            print(f"      headline {c.old_headline!r}")
            print(f"            -> {c.new_headline!r}")
        else:
            print(f"      {c.old_headline}")
        if c.new_excerpt != c.old_excerpt:
            print(f"      excerpt  {(c.old_excerpt or '')[:160]!r}")
            print(f"            -> {(c.new_excerpt or '')[:160]!r}")
        if c.new_field_note != c.old_field_note:
            print(f"      note     {c.old_field_note!r}")
            for line in (c.new_field_note or "").split("\n"):
                print(f"            -> {line}")
        if c.new_tier != c.old_tier:
            print(f"      tier     {c.old_tier} -> {c.new_tier}")
        if c.new_reasons_json != c.old_reasons_json:
            print(f"      reasons  -> {c.new_reasons_json}")
    for s in skips:
        print(f"SKIP  {s.story_id}\n      {s.reason}")


def apply(conn, changes: list[StoryChange], now: str) -> int:
    """Write every change in one transaction, each with a revision row.
    Raises (and writes nothing) if any row changed since it was read."""
    with transaction(conn):
        for c in changes:
            updated = conn.execute(
                "UPDATE editorial_stories SET headline = %s, excerpt = %s, excerpt_origin = %s, field_note = %s, "
                "materiality_tier = %s, materiality_reasons = %s "
                "WHERE id = %s AND headline IS NOT DISTINCT FROM %s AND excerpt IS NOT DISTINCT FROM %s "
                "AND excerpt_origin IS NOT DISTINCT FROM %s AND field_note IS NOT DISTINCT FROM %s "
                "AND materiality_tier IS NOT DISTINCT FROM %s AND materiality_reasons IS NOT DISTINCT FROM %s",
                (
                    c.new_headline, c.new_excerpt, c.new_excerpt_origin, c.new_field_note,
                    c.new_tier, c.new_reasons_json, c.story_id,
                    c.old_headline, c.old_excerpt, c.old_excerpt_origin, c.old_field_note,
                    c.old_tier, c.old_reasons_json,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"story {c.story_id} changed since it was read; nothing written")
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_headline, old_excerpt, old_field_note
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    c.story_id, now, c.old_tier, c.new_tier, c.companies_json, c.companies_json,
                    c.revision_reason, REPAIR_SOURCE, c.old_reasons_json, c.old_headline, c.old_excerpt,
                    c.old_field_note,
                ),
            )
    return len(changes)


def load_inputs(conn) -> tuple[list[dict], dict, object]:
    """Stored filing stories, their candidates by story id, and the DART
    dividend history the worker builds from the same candidates."""
    rows = [dict(r) for r in conn.execute(_SELECT, [f"{filing_signal_bridge.STORY_ID_PREFIX}:%"]).fetchall()]
    candidates_by_id: dict = {}
    dividend_entries = []
    for source in SOURCES:
        for candidate in postgres_candidates.load_candidates(conn, source).values():
            candidates_by_id[filing_signal_bridge.story_id_for(candidate.filing)] = candidate
            if source == DART_SOURCE:
                entry = filing_signal_bridge.dividend_entry_for(candidate.filing, candidate)
                if entry is not None:
                    dividend_entries.append(entry)
    return rows, candidates_by_id, dart_structured_fields.build_dividend_history(dividend_entries)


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
        rows, candidates_by_id, dividend_history = load_inputs(conn)
        planned = plan(rows, candidates_by_id, now=now, dividend_history=dividend_history)
        changes = [p for p in planned if isinstance(p, StoryChange)]
        print(f"filing stories read: {len(rows)}")
        _print_plan(planned)
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not changes:
            print("nothing to apply.")
            return 0
        written = apply(conn, changes, now)
        print(f"committed: {written} stories updated, {written} revision rows written.")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, headline, materiality_tier FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([c.story_id for c in changes],),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}  [{r['materiality_tier']}]  {r['headline']}")
        revisions = verify.execute(
            "SELECT count(*) AS n FROM editorial_story_revisions WHERE reason LIKE %s",
            (f"{REPAIR_REASON}:%",),
        ).fetchone()["n"]
    print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}:*': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
