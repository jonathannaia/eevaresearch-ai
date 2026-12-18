"""Repair stored SEC EDGAR stories for two 2026-12-18 fixes.

1. HEADLINES CUT AT AN INITIAL. The 8-K headline is a deletion-only span
   of the filing's dated event sentence, and the sentence splitter took
   the period after a middle initial for a sentence end: "The Board of
   Directors of KLA Corporation appointed Kirsten M" and "The Board of
   Directors of Corning Incorporated elected Mr. Daniel L". The splitter
   now skips initials and abbreviations (filing_display.
   is_abbreviation_word). The card excerpt below such a headline began
   mid-name ("Spears to the Board, ...") because it is the text AFTER
   the headline sentence, so it is rewritten with the headline.

2. 8-K ITEM 5.02 TIERS. Every Item 5.02 was High by document type. It is
   now High only for a CEO or CFO change stated in the filing's dated
   event sentence, Early for an appointment or departure of the
   registrant's own President, Background for any other officer (a
   division or subsidiary President included), a director or a
   compensation arrangement, and Early when the excerpt holds no event
   sentence (filing_signal_tiers.tier_for_edgar_governance).

HOW. Each stored EDGAR story is rebuilt by filing_signal_bridge.
build_filing_signal_story from its own stored filing and candidate, with
the inputs the Daily News worker passes. Only these are taken from the
rebuild:
  - headline and excerpt, when the stored headline is a strict prefix of
    the rebuilt one (a cut span made whole) and the rebuilt headline is
    an extracted span that passes is_grounded_in() against the filing's
    own excerpt. Any other headline difference is left alone.
  - tier, for an Item 5.02 story whose rebuilt tier differs. Its stored
    reasons are kept, with "filing_governance:<why>" added.
Nothing else is touched: companies, themes, dates, field note.

SKIPPED, and printed with the reason: a story whose filing or candidate
is not in the store, or that no longer builds a story; a story with no
stored tier ("[SKIPPED: no stored tier]").

HISTORY IS NEVER EDITED. Each change writes an append-only
editorial_story_revisions row (reason "repair_edgar_governance_and_
headlines") with the old tier, reasons, headline and excerpt, in the
same transaction as the update.

    python -m scripts.repair_edgar_governance_and_headlines
    python -m scripts.repair_edgar_governance_and_headlines --apply

Dry run unless --apply: prints every change old -> new. --apply commits
explicitly, guards each update on the stored headline, excerpt, tier
and reasons it read (a row changed since then aborts the run, nothing
written), then re-reads the changed rows on a fresh connection.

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
from src.data_access.daily_news import filing_event_headline, filing_signal_bridge
from src.data_access.daily_news.filing_signal_tiers import EDGAR_GOVERNANCE_CATEGORY
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db.connection import connect, transaction
from src.logic.filing_display import is_abbreviation_word

EDGAR_SOURCE = "SEC EDGAR"
STORY_ID_PREFIX = f"{filing_signal_bridge.STORY_ID_PREFIX}:{EDGAR_SOURCE}:"
REPAIR_REASON = "repair_edgar_governance_and_headlines"
REPAIR_SOURCE = "edgar_governance_headline_repair"
NO_STORED_TIER = "[SKIPPED: no stored tier]"
_GOVERNANCE_REASON = f"filing_event:{EDGAR_GOVERNANCE_CATEGORY}"
_GOVERNANCE_TAG_PREFIX = "filing_governance:"
_HEADLINE_TAG_PREFIX = "filing_headline:"


@dataclass(frozen=True)
class StoryChange:
    story_id: str
    old_headline: str
    new_headline: str
    old_excerpt: str | None
    new_excerpt: str | None
    old_tier: str
    new_tier: str
    old_reasons_json: str | None
    new_reasons_json: str | None
    companies_json: str | None

    @property
    def headline_changed(self) -> bool:
        return self.old_headline != self.new_headline

    @property
    def tier_changed(self) -> bool:
        return self.old_tier != self.new_tier


@dataclass(frozen=True)
class Skip:
    story_id: str
    reason: str


def parse_story_id(story_id: str) -> tuple[str, str] | None:
    """(cik, accession) from "filing:SEC EDGAR:<cik>:<accession>"."""
    if not story_id.startswith(STORY_ID_PREFIX):
        return None
    parts = story_id[len(STORY_ID_PREFIX):].split(":")
    return (parts[0], parts[1]) if len(parts) == 2 and all(parts) else None


def _reasons(raw: str | None) -> list[str]:
    try:
        value = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


_EXTRACTED = "filing_headline:excerpt"


def _grounded(headline: str, filing_excerpt: str | None) -> bool:
    body = headline.rstrip("\u2026")
    if filing_event_headline.is_grounded_in(body, filing_excerpt or ""):
        return True
    # The registry company prefix ("Company — ") is the one addition the
    # extractor makes; grounding is checked on the body after it.
    return " \u2014 " in body and filing_event_headline.is_grounded_in(
        body.split(" \u2014 ", 1)[1], filing_excerpt or "",
    )


def is_cut_at_abbreviation(headline: str) -> bool:
    """True when a stored extracted headline ends on an initial or an
    abbreviation whose period the old splitter took for a sentence end:
    "... appointed Kirsten M", "... elected Mr. Daniel L"."""
    words = headline.rstrip().split()
    return bool(words) and is_abbreviation_word(words[-1])


def repaired_headline(
    stored: str, rebuilt: str, *, stored_extracted: bool, rebuilt_extracted: bool, filing_excerpt: str | None,
) -> str | None:
    """The rebuilt headline when the stored one is a cut span, else None
    (the stored headline stays). A cut span is a stored extracted
    headline that the rebuilt one extends (a strict prefix of it) or
    that ends on an initial or abbreviation. A rebuilt extracted
    headline must pass is_grounded_in() against the filing's own
    excerpt; when the whole sentence cannot make a headline, the rebuilt
    one is the company-named fallback, which names no text at all."""
    if not stored_extracted or not stored or rebuilt == stored:
        return None
    if not (rebuilt.startswith(stored) or is_cut_at_abbreviation(stored)):
        return None
    if rebuilt_extracted and not _grounded(rebuilt, filing_excerpt):
        return None
    return rebuilt


def plan(rows: list[dict], candidates: dict, *, now: str) -> list:
    """One StoryChange or Skip per stored EDGAR story that changes or
    cannot be rebuilt. Pure: everything it reads is passed in.
    `candidates` maps (cik, accession) to the stored CandidateSignal."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        key = parse_story_id(story_id)
        if key is None:
            continue
        candidate = candidates.get(key)
        if candidate is None:
            planned.append(Skip(story_id, "filing or candidate not in the store"))
            continue
        filing = candidate.filing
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
            planned.append(Skip(story_id, "no longer builds a story; left as it is"))
            continue
        stored_headline = row["headline"] or ""
        stored_reasons = _reasons(row.get("materiality_reasons"))
        new_headline = repaired_headline(
            stored_headline, story.headline,
            stored_extracted=_EXTRACTED in stored_reasons,
            rebuilt_extracted=_EXTRACTED in story.materiality_reasons,
            filing_excerpt=document.excerpt,
        )
        new_tier = row.get("materiality_tier")
        new_reasons = stored_reasons
        if new_headline is not None:
            rebuilt_provenance = [r for r in story.materiality_reasons if r.startswith(_HEADLINE_TAG_PREFIX)]
            new_reasons = [
                rebuilt_provenance[0] if r.startswith(_HEADLINE_TAG_PREFIX) and rebuilt_provenance else r
                for r in new_reasons
            ]
        if _GOVERNANCE_REASON in stored_reasons:
            rebuilt_tags = [r for r in story.materiality_reasons if r.startswith(_GOVERNANCE_TAG_PREFIX)]
            kept = [r for r in new_reasons if not r.startswith(_GOVERNANCE_TAG_PREFIX)]
            new_reasons = kept + rebuilt_tags
            new_tier = story.materiality_tier.value
        if new_headline is None and new_tier == row.get("materiality_tier"):
            continue
        if not row.get("materiality_tier"):
            planned.append(Skip(story_id, NO_STORED_TIER))
            continue
        planned.append(StoryChange(
            story_id=story_id,
            old_headline=stored_headline,
            new_headline=new_headline or stored_headline,
            old_excerpt=row.get("excerpt"),
            new_excerpt=story.excerpt if new_headline else row.get("excerpt"),
            old_tier=row["materiality_tier"],
            new_tier=new_tier,
            old_reasons_json=row.get("materiality_reasons"),
            new_reasons_json=json.dumps(new_reasons) if new_reasons != stored_reasons else row.get("materiality_reasons"),
            companies_json=row.get("matched_companies_json"),
        ))
    return planned


_SELECT = (
    "SELECT id, headline, excerpt, materiality_tier, materiality_reasons, matched_companies_json "
    "FROM editorial_stories WHERE id LIKE %s ORDER BY id"
)


def _print_plan(planned: list) -> None:
    changes = [p for p in planned if isinstance(p, StoryChange)]
    skips = [p for p in planned if isinstance(p, Skip)]
    print(f"stories to change: {len(changes)}   "
          f"(headline repaired: {sum(c.headline_changed for c in changes)}, "
          f"tier changed: {sum(c.tier_changed for c in changes)})   skipped: {len(skips)}")
    by_target: dict[str, int] = {}
    for c in changes:
        if c.tier_changed:
            by_target[c.new_tier] = by_target.get(c.new_tier, 0) + 1
    if by_target:
        print("tier changes by new tier: " + ", ".join(f"{tier} {n}" for tier, n in sorted(by_target.items())))
    for c in changes:
        print(f"FIX   {c.story_id}")
        if c.headline_changed:
            print(f"      headline {c.old_headline!r}")
            print(f"            -> {c.new_headline!r}")
            print(f"      excerpt  {c.old_excerpt!r}")
            print(f"            -> {c.new_excerpt!r}")
        else:
            print(f"      {c.old_headline}")
        if c.tier_changed:
            print(f"      tier     {c.old_tier} -> {c.new_tier}   reasons -> {c.new_reasons_json}")
    for s in skips:
        print(f"SKIP  {s.story_id}\n      {s.reason}")


def apply(conn, changes: list[StoryChange], now: str) -> int:
    """Write every change in one transaction, each with a revision row.
    Raises (and writes nothing) if any row changed since it was read."""
    with transaction(conn):
        for c in changes:
            updated = conn.execute(
                "UPDATE editorial_stories SET headline = %s, excerpt = %s, materiality_tier = %s, "
                "materiality_reasons = %s WHERE id = %s AND headline IS NOT DISTINCT FROM %s "
                "AND excerpt IS NOT DISTINCT FROM %s AND materiality_tier IS NOT DISTINCT FROM %s "
                "AND materiality_reasons IS NOT DISTINCT FROM %s",
                (
                    c.new_headline, c.new_excerpt, c.new_tier, c.new_reasons_json, c.story_id,
                    c.old_headline, c.old_excerpt, c.old_tier, c.old_reasons_json,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"story {c.story_id} changed since it was read; nothing written")
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_headline, old_excerpt
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    c.story_id, now, c.old_tier, c.new_tier, c.companies_json, c.companies_json,
                    REPAIR_REASON, REPAIR_SOURCE, c.old_reasons_json, c.old_headline, c.old_excerpt,
                ),
            )
    return len(changes)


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
        rows = [dict(r) for r in conn.execute(_SELECT, [STORY_ID_PREFIX + "%"]).fetchall()]
        candidates = {
            (c.filing.corp_code, c.filing.rcept_no): c
            for c in postgres_candidates.load_candidates(conn, EDGAR_SOURCE).values()
        }
        planned = plan(rows, candidates, now=now)
        changes = [p for p in planned if isinstance(p, StoryChange)]
        print(f"EDGAR stories read: {len(rows)}")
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
            "SELECT count(*) AS n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,),
        ).fetchone()["n"]
    print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
