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
excerpt columns are added by schema V33 and old_field_note by V34 (which
also adds the stories' field_note and excerpt_origin columns), and the
script refuses to run --apply below V34.

    python -m scripts.repair_dart_document_stories --retrieved-at-prefix 2026-12-15T08:52
    python -m scripts.repair_dart_document_stories --retrieved-at-prefix 2026-12-15T08:52 --apply

HIGH WITHOUT FIGURES (2026-12-16). --high-without-figures selects every
stored DART story that breaks the bridge's invariant — High with a
headline that carries no figure from the filing (filing_signal_tiers.
tier_with_figures_invariant) — and every story whose headline is a bare
Korean title, trailing spaces and all, as the bridge wrote them before
PR 135 (2026-11-24 and 11-27). Each is rebuilt from its own stored
document exactly as above: a real headline where the document has
figures (Samsung's and SK Hynix's 2026 Q2 results keep High), Early or
Background where it has none. A parent's copy of a subsidiary's filing
is rebuilt too in this mode: the rebuild only re-tiers and re-heads it,
which needs no batch decision. Revisions are recorded with reason
"repair_dart_figures_invariant".

    python -m scripts.repair_dart_document_stories --high-without-figures
    python -m scripts.repair_dart_document_stories --high-without-figures --apply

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
FIGURES_REPAIR_REASON = "repair_dart_figures_invariant"
_HIGH = "High Signal"
_STRUCTURED_PROVENANCE = "filing_headline:structured_fields"
_LABEL_SEPARATOR = " \u2014 "   # the " — " every bridge headline carries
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


def breaks_figures_invariant(row: dict) -> bool:
    """A stored DART story the --high-without-figures mode selects: High
    without a structured (figure-bearing) headline, or headlined with a
    bare title. Pure."""
    if parse_story_id(row["id"]) is None:
        return False
    headline = row.get("headline") or ""
    bare_title = _LABEL_SEPARATOR not in headline or headline != headline.strip()
    high_generic = row.get("materiality_tier") == _HIGH and _STRUCTURED_PROVENANCE not in (row.get("materiality_reasons") or "")
    return bare_title or high_generic


def plan(
    rows: list[dict], filings: dict, candidates: dict, dividend_history: dict, *, now: str,
    include_subsidiary_copies: bool = False,
) -> list:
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
        if not include_subsidiary_copies and filing_signal_bridge.is_dart_subsidiary_filing(filing.report_nm):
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
            "field_note": row.get("field_note"), "excerpt_origin": row.get("excerpt_origin"),
        }
        after_tier = story.materiality_tier.value if story.materiality_tier else None
        after_reasons = json.dumps(list(story.materiality_reasons))
        if (story.headline, story.excerpt, after_tier, story.field_note, story.excerpt_origin) == (
            row["headline"], row["excerpt"], row["materiality_tier"], row.get("field_note"), row.get("excerpt_origin"),
        ):
            planned.append(Skip(story_id, "already matches its document"))
            continue
        planned.append(Repair(story_id, before, story, after_reasons))
    return planned


def select(rows: list[dict], story_ids: list[str], retrieved_at_prefix: str | None, high_without_figures: bool) -> list[dict]:
    """The rows any selector names. Pure."""
    wanted = set(story_ids)
    return [
        row for row in rows
        if row["id"] in wanted
        or (retrieved_at_prefix and str(row.get("retrieved_at") or "").startswith(retrieved_at_prefix))
        or (high_without_figures and breaks_figures_invariant(row))
    ]


def _select_rows(conn, story_ids: list[str], retrieved_at_prefix: str | None, high_without_figures: bool) -> list[dict]:
    rows = conn.execute(
        "SELECT id, headline, excerpt, materiality_tier, materiality_reasons, retrieved_at, "
        "field_note, excerpt_origin "
        "FROM editorial_stories WHERE id LIKE %s ORDER BY id",
        [STORY_ID_PREFIX.replace("%", r"\%") + "%"],
    ).fetchall()
    return select(rows, story_ids, retrieved_at_prefix, high_without_figures)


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
        print(f"      field note {item.before.get('field_note')!r}")
        print(f"             -> {after.field_note!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--story-id", action="append", default=[], help="a DART story id; repeatable")
    parser.add_argument("--retrieved-at-prefix", help="select stories whose retrieved_at starts with this")
    parser.add_argument(
        "--high-without-figures", action="store_true",
        help="select every DART story that is High without a figure in its headline, or headlined with a bare title",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="write the repairs")
    args = parser.parse_args(argv)
    if not args.story_id and not args.retrieved_at_prefix and not args.high_without_figures:
        parser.error(
            "give --story-id, --retrieved-at-prefix and/or --high-without-figures: "
            "this script never repairs every story"
        )
    reason = FIGURES_REPAIR_REASON if args.high_without_figures else REPAIR_REASON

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
              AND column_name IN ('old_headline', 'old_excerpt', 'old_field_note')
            """
        ).fetchone()["n"] == 3
        if args.apply and not has_columns:
            print(
                "editorial_story_revisions.old_headline/old_excerpt/old_field_note are missing: this "
                "database is below schema V34, so a change here could not be recorded. Deploy first, "
                "then re-run.",
                file=sys.stderr,
            )
            return 2

        rows = _select_rows(conn, args.story_id, args.retrieved_at_prefix, args.high_without_figures)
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
        planned = plan(
            rows, filings, candidates, dividend_history, now=now,
            include_subsidiary_copies=args.high_without_figures,
        )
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
                    old_reasons_json, old_headline, old_excerpt, old_field_note
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, row["materiality_tier"], item.after.materiality_tier.value,
                    # Companies are not changed by this repair; written
                    # as-is so the row is complete.
                    companies, companies, reason, REPAIR_SOURCE,
                    row["materiality_reasons"], row["headline"], row["excerpt"], row.get("field_note"),
                ),
            )
            conn.execute(
                "UPDATE editorial_stories SET headline = %s, excerpt = %s, materiality_tier = %s, "
                "materiality_reasons = %s, field_note = %s, excerpt_origin = %s WHERE id = %s",
                (
                    item.after.headline, item.after.excerpt, item.after.materiality_tier.value,
                    item.after_reasons_json, item.after.field_note, item.after.excerpt_origin, item.story_id,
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
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (reason,)
        ).fetchone()["n"]
        print(f"\n  rows read back: {len(read)}   revision rows with reason '{reason}': {revisions}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
