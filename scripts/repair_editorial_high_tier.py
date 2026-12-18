"""Repair stored editorial (news) stories for three 2026-12-18 High-tier
fixes, applied in this order to each story:

1. ADD-ONLY ALIAS TAGS. "Micron", "AMD" and "Hyosung Heavy" are now
   brand aliases of Micron Technology, Advanced Micro Devices and Hyosung
   Heavy Industries (company_aliases._BRAND_ALIAS_OVERLAY), as "Marvell"
   and "Samsung" became in PR 175. A story gains one of those three
   companies when the editorial pipeline's own matching and admission
   gate (repair_editorial_bare_name_tags.attributed_companies, with the
   story's stored reasons) now attribute it and the story lacks it.
   Nothing is removed. A linked duplicate (stored with no companies by
   design) is never tagged.

2. NO TRACKED COMPANY, NO HIGH. A High story with no company tag after
   step 1 is capped at Watchlist, with the reason
   "no_tracked_company:<first reason>" put first: exactly what
   materiality_classification.cap_without_tracked_company does at
   ingestion. That cap has run on every new story since 2026-11-24; the
   stored High stories without a tag are older than it, or lost their
   last tag to a remove-only repair that left their tier alone
   (repair_editorial_passing_mentions, PR 178; the 2026-12-18 headline-
   actor repair, PR 174).

3. CONSUMER AND GADGET NEWS. A story whose HEADLINE is a hardware leak
   or benchmark, a product review, a retail deal, or a theft story
   (materiality_classification.consumer_gadget_hit) and that is above
   Background goes to Background, with "consumer_gadget:<kind>" put
   first. Headline patterns only, never the publisher.

Only these fields change: matched_companies_json and identified_
companies_json (step 1, additions at the end), materiality_tier and
materiality_reasons (steps 2-3). Headline, excerpt and dates never.

NEVER SELECTED: filing stories (id "filing:..."), which have their own
rules; suppressed stories (status 'suppressed'), which are not shown.
Skipped and listed, never written: a story with no stored tier
("[SKIPPED: no stored tier]"; the revisions table needs one).

    python -m scripts.repair_editorial_high_tier
    python -m scripts.repair_editorial_high_tier --apply

Dry run unless --apply: lists every story that gains a tag, every tier
move and why. --apply writes in one transaction, each update guarded by
the stored companies, tier and reasons it read (a row changed since then
aborts the run, nothing written), each paired with one
editorial_story_revisions row (reason "high_tier_repair:2026_12_18")
holding the old tier, companies and reasons; then re-reads the rows on a
fresh connection. A second run after --apply is a no-op.

Prints story ids, publishers, headlines, tiers and company names only:
never a connection string, credential or exception text.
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
from src.data_access.daily_news.materiality_classification import (
    cap_without_tracked_company,
    consumer_gadget_hit,
)
from src.data_access.postgres_state_db.connection import connect, transaction
from src.models.daily_news_models import NewsMaterialityTier

from scripts.repair_editorial_bare_name_tags import _json_list, attributed_companies, is_linked_duplicate

REPAIR_REASON = "high_tier_repair:2026_12_18"
REVISION_SOURCE = "high_tier_repair"
NO_STORED_TIER = "[SKIPPED: no stored tier]"

#: The companies the 2026-12-18 aliases name. Only these are ever added.
ALIAS_COMPANIES: tuple[str, ...] = (
    "Micron Technology", "Advanced Micro Devices", "Hyosung Heavy Industries Corporation",
)

_BACKGROUND = NewsMaterialityTier.BACKGROUND
_CONSUMER_REASON_PREFIX = "consumer_gadget:"


@dataclass(frozen=True)
class StoryRepair:
    story_id: str
    publisher: str
    headline: str
    old_tier: str | None
    new_tier: str | None
    old_companies: tuple[str, ...]
    added: tuple[str, ...]
    old_reasons: tuple[str, ...]
    new_reasons: tuple[str, ...]
    capped_untagged: bool
    consumer_kind: str | None
    old_companies_json: str | None
    old_identified_json: str | None
    old_reasons_json: str | None

    @property
    def new_companies(self) -> tuple[str, ...]:
        return self.old_companies + self.added

    @property
    def new_identified(self) -> tuple[str, ...]:
        identified = _json_list(self.old_identified_json)
        return identified + tuple(c for c in self.added if c not in identified)

    @property
    def tier_changed(self) -> bool:
        return self.old_tier != self.new_tier


def repair_for(row: dict) -> StoryRepair | None:
    """What this repair changes in one stored story, or None. Pure."""
    if str(row["id"]).startswith("filing:") or row.get("status") == "suppressed":
        return None
    headline = row.get("headline") or ""
    stored = _json_list(row.get("matched_companies_json"))
    reasons = _json_list(row.get("materiality_reasons"))

    # 1. Add-only alias tags.
    added: tuple[str, ...] = ()
    if not is_linked_duplicate(row):
        now = attributed_companies(headline, row.get("excerpt"), reasons)
        added = tuple(c for c in now if c in ALIAS_COMPANIES and c not in stored)
    companies = stored + added

    old_tier_value = row.get("materiality_tier")
    tier = NewsMaterialityTier(old_tier_value) if old_tier_value else None
    new_reasons = reasons
    capped = False
    consumer = None
    if tier is not None:
        # 2. No tracked company, no High.
        capped_tier, new_reasons = cap_without_tracked_company(tier, new_reasons, companies)
        capped = capped_tier is not tier
        tier = capped_tier
        # 3. Consumer and gadget news is Background.
        consumer = consumer_gadget_hit(headline)
        if consumer is not None and tier is not _BACKGROUND:
            tier = _BACKGROUND
            new_reasons = (f"{_CONSUMER_REASON_PREFIX}{consumer}",) + new_reasons
        else:
            consumer = None

    new_tier_value = tier.value if tier is not None else None
    if not added and new_tier_value == old_tier_value:
        return None
    return StoryRepair(
        story_id=row["id"], publisher=row.get("publisher") or "", headline=headline,
        old_tier=old_tier_value, new_tier=new_tier_value,
        old_companies=stored, added=added, old_reasons=reasons, new_reasons=new_reasons,
        capped_untagged=capped, consumer_kind=consumer,
        old_companies_json=row.get("matched_companies_json"),
        old_identified_json=row.get("identified_companies_json"),
        old_reasons_json=row.get("materiality_reasons"),
    )


def plan(rows: list[dict]) -> list[StoryRepair]:
    """One StoryRepair per stored editorial story this repair changes.
    Pure: no database."""
    return [r for r in (repair_for(row) for row in rows) if r is not None]


_SELECT = """
    SELECT id, publisher, headline, excerpt, matched_companies_json, identified_companies_json,
           materiality_tier, materiality_reasons, duplicate_of_story_id, status
    FROM editorial_stories
    WHERE id NOT LIKE 'filing:%%'
    ORDER BY id
"""


def apply(conn, repairs: list[StoryRepair], now: str) -> int:
    """Write every repair in one transaction, each paired with a revision
    row. Raises (and writes nothing) if any row changed since it was read."""
    with transaction(conn):
        for item in repairs:
            new_reasons_json = (
                json.dumps(list(item.new_reasons)) if item.new_reasons != item.old_reasons else item.old_reasons_json
            )
            new_companies_json = (
                json.dumps(list(item.new_companies)) if item.added else item.old_companies_json
            )
            new_identified_json = (
                json.dumps(list(item.new_identified)) if item.added else item.old_identified_json
            )
            cursor = conn.execute(
                "UPDATE editorial_stories SET matched_companies_json = %s, identified_companies_json = %s, "
                "materiality_tier = %s, materiality_reasons = %s "
                "WHERE id = %s AND matched_companies_json IS NOT DISTINCT FROM %s "
                "AND identified_companies_json IS NOT DISTINCT FROM %s "
                "AND materiality_tier IS NOT DISTINCT FROM %s AND materiality_reasons IS NOT DISTINCT FROM %s",
                (
                    new_companies_json, new_identified_json, item.new_tier, new_reasons_json,
                    item.story_id, item.old_companies_json, item.old_identified_json,
                    item.old_tier, item.old_reasons_json,
                ),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(f"story {item.story_id} changed since it was read; nothing written")
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, item.old_tier, item.new_tier,
                    item.old_companies_json, new_companies_json,
                    REPAIR_REASON, REVISION_SOURCE, item.old_reasons_json,
                ),
            )
    return len(repairs)


def print_plan(repairs: list[StoryRepair]) -> None:
    tagged = [r for r in repairs if r.added]
    capped = [r for r in repairs if r.capped_untagged]
    consumer = [r for r in repairs if r.consumer_kind]
    skipped = [r for r in repairs if not r.old_tier]
    print(f"stories to change: {len(repairs)}   (writable: {len(repairs) - len(skipped)}, skipped: {len(skipped)})")
    print(f"  1. gain a tag: {len(tagged)}")
    for company in ALIAS_COMPANIES:
        print(f"       + {company}: {sum(1 for r in tagged if company in r.added)}")
    print(f"  2. untagged High -> Watchlist: {len(capped)}")
    print(f"  3. consumer/gadget -> Background: {len(consumer)}")
    print()
    for r in repairs:
        note = "   " + NO_STORED_TIER if not r.old_tier else ""
        print(f"  {r.story_id}  {r.publisher}{note}")
        print(f"      {r.headline}")
        if r.added:
            print(f"      companies: {list(r.old_companies)} -> {list(r.new_companies)}")
        if r.tier_changed:
            why = []
            if r.capped_untagged:
                why.append("no tracked company")
            if r.consumer_kind:
                why.append(f"consumer: {r.consumer_kind}")
            print(f"      tier: {r.old_tier} -> {r.new_tier}   ({'; '.join(why)})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the repairs. Without this the run is read-only.")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        rows = [dict(r) for r in conn.execute(_SELECT).fetchall()]
        repairs = plan(rows)
        writable = [r for r in repairs if r.old_tier]
        print(f"editorial stories read: {len(rows)}")
        print_plan(repairs)
        print()
        if not args.apply:
            print("DRY RUN: nothing written. Re-run with --apply to write.")
            return 0
        if not writable:
            print("nothing to apply.")
            return 0
        written = apply(conn, writable, now)
        print(f"applied: {written} stories updated, {written} revision rows written.")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, materiality_tier, matched_companies_json FROM editorial_stories "
            "WHERE id = ANY(%s) ORDER BY id",
            ([r.story_id for r in writable],),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}  [{r['materiality_tier']}]  {r['matched_companies_json']}")
        revisions = verify.execute(
            "SELECT count(*) AS n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,),
        ).fetchone()["n"]
    print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
