"""Repair stored DART stories for the 2026-12-18 in-group rule and the
Korean counterparty glossary.

WHY, 1: the tier. "DONGJIN SEMICHEM CO., LTD. — ₩76.6bn acquisition of
shares in 혜주동진쎄미켐전자재료유한공사 (as filed) (6.95% of equity;
stake after 100%)" was High. An equity acquisition inside the filer's
own group is Early (Watchlist), but the filing's 회사와 관계 says
해외종속회사 (overseas subsidiary), which the relationship table did not
read. dart_event_fields.relationship_label now drops a location prefix
(해외, 국내), and filing_signal_tiers.tier_for_structured_facts also
treats a target whose filed name contains the filer's own Korean corp
name (동진쎄미켐) as in the group.

WHY, 2: the headline. A Korean counterparty was quoted as filed in an
English headline: "supply contract with 조달청(수요기관:
한국항공우주연구원) (as filed)". korean_counterparty_glossary gives the
official English of recurring public bodies, each with its official
source, and the headline now reads "Public Procurement Service (as
filed: 조달청) for Korea Aerospace Research Institute (as filed:
한국항공우주연구원)". A name not in the glossary stays Korean, as filed.

WHICH ROWS. Every stored DART story is rebuilt by filing_signal_bridge.
build_filing_signal_story from its own stored filing and document, with
the inputs the Daily News worker passes (as repair_dart_headlines
does). Only two changes are taken from the rebuild:
  * the TIER, only when the filing is an equity acquisition that is in
    the group under the new rule and was not under the old one (its
    회사와 관계 was not read before, or only the filer's name shows it),
    and the rebuild is Watchlist where the stored tier is not. A tier
    that differs for any other reason is printed and left alone.
  * the HEADLINE, only for a stored headline with a Korean name "(as
    filed)", and only when the rebuilt headline differs, passed its own
    filed-number check in the bridge, and no longer repeats the report
    title. The "filing_headline:" provenance reason is replaced with
    the rebuild's; every other reason is kept.
Nothing else changes: excerpt, field note, companies, themes, dates.

HISTORY IS NEVER EDITED. Each change writes an editorial_story_revisions
row (reason "repair_dart_group_and_counterparties") with the old tier,
headline and reasons, in the same transaction as the update. --apply
refuses below schema V33 (the old_headline column).

SKIPPED and listed: a story with no stored tier ("[SKIPPED: no stored
tier]"), or whose filing or candidate is not in the store, or that no
longer builds.

    python -m scripts.repair_dart_group_and_counterparties
    python -m scripts.repair_dart_group_and_counterparties --apply

Dry run unless --apply. --apply commits explicitly, guards each update on
the headline, tier and reasons it read (a row changed since then aborts
the run, nothing written), then re-reads the rows on a fresh connection.

Prints story ids, tiers and headlines only: never a connection string,
credential or exception text.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news import dart_structured_fields, filing_event_headline, filing_signal_bridge
from src.data_access.daily_news.dart_structured_fields import EQUITY_ACQUISITION
from src.data_access.daily_news.dart_event_fields import (
    _RELATIONSHIP_RE,
    IN_GROUP_RELATIONSHIPS,
    RELATIONSHIP_LABELS,
    counterparty_names_filer,
    parse_event_fields,
    relationship_label,
)
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db import filing_event_repository as postgres_filing_events
from src.data_access.postgres_state_db.connection import connect
from src.models.daily_news_models import NewsMaterialityTier
from scripts.repair_dart_document_stories import DART_SOURCE, STORY_ID_PREFIX, parse_story_id
from scripts.repair_dart_headlines import _report_title, _reasons_with_provenance

REPAIR_REASON = "repair_dart_group_and_counterparties"
REPAIR_SOURCE = "dart_group_glossary_repair"
NO_STORED_TIER = "[SKIPPED: no stored tier]"
_PROVENANCE_PREFIX = "filing_headline:"
_AS_FILED = "(as filed)"


def in_group_only_under_new_rule(report_nm: str | None, excerpt: str | None, filer_korean_name: str | None) -> bool:
    """True for an equity acquisition that the 2026-12-18 rule puts in
    the filer's group and the old rule did not: its 회사와 관계 is read
    only once a location prefix is dropped, or only the filer's own name
    in the target shows it. The facts are read as the bridge reads them
    (dart_event_fields.parse_event_fields, chosen by the report title).
    Pure."""
    facts = parse_event_fields(report_nm, excerpt)
    if facts is None or facts.template != EQUITY_ACQUISITION:
        return False
    match = _RELATIONSHIP_RE.search(excerpt or "")
    filed = match.group(1) if match else None
    old_rule = RELATIONSHIP_LABELS.get((filed or "").strip()) in IN_GROUP_RELATIONSHIPS
    new_rule = (
        relationship_label(filed) in IN_GROUP_RELATIONSHIPS
        or counterparty_names_filer(facts.counterparty, filer_korean_name)
    )
    return new_rule and not old_rule


@dataclass(frozen=True)
class Change:
    story_id: str
    old_headline: str
    new_headline: str
    old_tier: str
    new_tier: str
    old_reasons_json: str | None
    new_reasons_json: str | None


@dataclass(frozen=True)
class Note:
    story_id: str
    headline: str
    text: str


def plan(rows: list[dict], filings: dict, candidates: dict, dividend_history: dict, *, now: str):
    """Changes, skips and notes (a tier that differs for another reason,
    left alone). Pure: everything it reads is passed in."""
    changes: list[Change] = []
    skips: list[Note] = []
    notes: list[Note] = []
    for row in rows:
        story_id, headline, tier = row["id"], row["headline"] or "", row.get("materiality_tier")
        key = parse_story_id(story_id)
        if key is None:
            continue
        filing, candidate = filings.get(key), candidates.get(key)
        if filing is None or candidate is None:
            if _AS_FILED in headline:
                skips.append(Note(story_id, headline, "filing or candidate not in the store"))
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
            if _AS_FILED in headline:
                skips.append(Note(story_id, headline, "no longer builds a story"))
            continue
        rebuilt_tier = story.materiality_tier.value

        new_tier = tier
        if (
            rebuilt_tier == NewsMaterialityTier.WATCHLIST.value
            and tier != rebuilt_tier
            and in_group_only_under_new_rule(filing.report_nm, document.excerpt, filing.corp_name)
        ):
            new_tier = rebuilt_tier
        elif tier and rebuilt_tier != tier:
            # A rebuild that differs for another reason (a rule changed
            # since the story was stored) is not this repair's to apply.
            notes.append(Note(story_id, headline, f"rebuilt tier {rebuilt_tier}, stored {tier}: not this repair's, left"))

        new_headline = headline
        if (
            _AS_FILED in headline
            and story.headline != headline
            and not filing_event_headline.headline_repeats_report_title(
                story.headline, _report_title(filing, candidate))
        ):
            new_headline = story.headline

        if new_tier == tier and new_headline == headline:
            continue
        if not tier:
            skips.append(Note(story_id, headline, NO_STORED_TIER))
            continue
        new_reasons = row.get("materiality_reasons")
        if new_headline != headline:
            provenance = next((r for r in story.materiality_reasons if r.startswith(_PROVENANCE_PREFIX)), None)
            new_reasons = _reasons_with_provenance(row.get("materiality_reasons"), provenance)
        changes.append(Change(
            story_id, headline, new_headline, tier, new_tier,
            row.get("materiality_reasons"), new_reasons,
        ))
    return changes, skips, notes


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

        rows = [dict(r) for r in conn.execute(
            "SELECT id, headline, materiality_tier, materiality_reasons, matched_companies_json "
            "FROM editorial_stories WHERE id LIKE %s ORDER BY id",
            [STORY_ID_PREFIX.replace("%", r"\%") + "%"],
        ).fetchall()]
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
        changes, skips, notes = plan(rows, filings, candidates, dividend_history, now=now)
        tiers = sum(1 for c in changes if c.new_tier != c.old_tier)
        headlines = sum(1 for c in changes if c.new_headline != c.old_headline)
        print(
            f"DART stories: {len(rows)}   to change: {len(changes)} (tier {tiers}, headline {headlines})   "
            f"skipped: {len(skips)}   other tier differences left alone: {len(notes)}"
        )
        for c in changes:
            print(f"FIX   {c.story_id}")
            if c.new_tier != c.old_tier:
                print(f"      tier: {c.old_tier} -> {c.new_tier}")
            print(f"      {c.old_headline}")
            if c.new_headline != c.old_headline:
                print(f"   -> {c.new_headline}")
        for s in skips:
            print(f"SKIP  {s.story_id}\n      {s.headline}\n      {s.text}")
        for n in notes:
            print(f"NOTE  {n.story_id}\n      {n.headline}\n      {n.text}")
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not changes:
            print("nothing to apply.")
            return 0

        by_id = {r["id"]: r for r in rows}
        for c in changes:
            row = by_id[c.story_id]
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_headline
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    c.story_id, now, c.old_tier, c.new_tier,
                    row["matched_companies_json"], row["matched_companies_json"], REPAIR_REASON, REPAIR_SOURCE,
                    c.old_reasons_json, c.old_headline,
                ),
            )
            updated = conn.execute(
                "UPDATE editorial_stories SET headline = %s, materiality_tier = %s, materiality_reasons = %s "
                "WHERE id = %s AND headline = %s AND materiality_tier = %s "
                "AND materiality_reasons IS NOT DISTINCT FROM %s",
                (c.new_headline, c.new_tier, c.new_reasons_json,
                 c.story_id, c.old_headline, c.old_tier, c.old_reasons_json),
            )
            if updated.rowcount != 1:
                conn.rollback()
                print(f"story {c.story_id} changed since it was read; nothing written.", file=sys.stderr)
                return 1
        conn.commit()
        print(f"committed: {len(changes)} rows (tier {tiers}, headline {headlines})")

    print("\n--- read-back (fresh connection) ---")
    expected = {c.story_id: (c.new_headline, c.new_tier) for c in changes}
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, headline, materiality_tier FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            (list(expected),),
        ).fetchall()
        for r in read:
            ok = (r["headline"], r["materiality_tier"]) == expected[r["id"]]
            print(f"  {'ok ' if ok else 'NOT AS PLANNED'}  {r['id']}  [{r['materiality_tier']}]  {r['headline']}")
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
