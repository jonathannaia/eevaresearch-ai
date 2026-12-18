"""Repair stored editorial (news) stories for the 2026-12-18 commentary
and filler rules (materiality_classification), headline only:

1. PERSONAL-INVESTING AND MARKET-WRAP COLUMNS ("Why I'm buying the
   stock", "Stocks making the biggest moves", "biggest analyst calls",
   "Seoul shares open higher ...") above Background go to Background,
   with "market_column:<kind>" put first (market_column_hit).

2. MARKET-RESEARCH REPORT RELEASES ("<X> Market worth $651.00 billion by
   2032 - Exclusive Report by MarketsandMarkets") above Background go to
   Background, with "research_report:<kind>" put first
   (research_report_hit).

3. OPINION, ANALYSIS, EXPLAINERS, HOBBY PROJECTS, ROUTINE PRODUCT
   LIFECYCLE NOTES, THIRD-PARTY ESTIMATES, PATENTS, STATEMENT-ONLY
   HEADLINES AND RACE/RIVALRY FRAMING are never High: a High story goes
   to Watchlist with "commentary_cap:<kind>:<first reason>" put first
   (cap_commentary). A headline that also reports a concrete company
   action with an amount keeps its tier, except an outlet's analysis or
   opinion label ("[Focus]", "Analysis:", "Op-ed:"), which never does;
   for a third-party estimate only a company's own deal-type action
   counts (materiality_classification.commentary_matches).

Only materiality_tier and materiality_reasons change. Headline, excerpt,
companies and dates never (the revision row records the companies
unchanged on both sides). Nothing is ever raised.

WINDOW: stories published in the last 30 days (--days to change it),
the same window as the read-only snapshot the rules were reviewed on.

NEVER SELECTED: filing stories (id "filing:..." or source_feed_id
"filing-..."), whose tiers come from filing_signal_tiers.py; stories
from a registered regulator, exchange or government source, whose
classification treats them as primary disclosures; suppressed stories
(status 'suppressed'), which are not shown. Issuer releases live in
daily_news_stories and are never read. Skipped and listed, never
written: a story with no stored tier ("[SKIPPED: no stored tier]"; its
tier is classified at read time by the same rules).

    python -m scripts.repair_editorial_commentary_tiers
    python -m scripts.repair_editorial_commentary_tiers --apply

Dry run unless --apply: lists every tier move by rule. --apply writes in
one transaction, each update guarded by the stored tier and reasons it
read (a row changed since then aborts the run, nothing written), each
paired with one editorial_story_revisions row (reason
"commentary_tier_repair:2026_12_18") holding the old tier and reasons;
then re-reads the rows on a fresh connection. A second run after --apply
is a no-op.

Prints story ids, publishers, headlines and tiers only: never a
connection string, credential or exception text.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news.filing_signal_bridge import STORY_ID_PREFIX
from src.data_access.daily_news.materiality_classification import (
    cap_commentary,
    filler_background_reason,
)
from src.data_access.daily_news.source_registry import EDITORIAL_SOURCE_REGISTRY, SourceCategory
from src.data_access.postgres_state_db.connection import connect, transaction
from src.models.daily_news_models import NewsMaterialityTier

from scripts.repair_editorial_bare_name_tags import _json_list

REPAIR_REASON = "commentary_tier_repair:2026_12_18"
REVISION_SOURCE = "commentary_tier_repair"
NO_STORED_TIER = "[SKIPPED: no stored tier]"
DEFAULT_WINDOW_DAYS = 30

_BACKGROUND = NewsMaterialityTier.BACKGROUND
_NEWS_CATEGORIES = (SourceCategory.INDEPENDENT_NEWS,)
_RULE_BY_PREFIX = (("market_column:", 1), ("research_report:", 2), ("commentary_cap:", 3))


@dataclass(frozen=True)
class StoryRepair:
    story_id: str
    publisher: str
    headline: str
    published_at: str
    old_tier: str | None
    new_tier: str | None
    old_reasons: tuple[str, ...]
    new_reasons: tuple[str, ...]
    rule: int
    old_reasons_json: str | None
    companies_json: str


def is_filing(row: dict) -> bool:
    """A filing story, by id or by feed. Never touched."""
    return (
        str(row.get("id") or "").startswith(f"{STORY_ID_PREFIX}:")
        or str(row.get("source_feed_id") or "").startswith("filing-")
    )


def is_primary_source(row: dict) -> bool:
    """A story from a registered regulator, exchange or government
    source. A feed no longer in the registry is news (Business Korea,
    Light Reading)."""
    entry = next((e for e in EDITORIAL_SOURCE_REGISTRY if e.source_id == row.get("source_feed_id")), None)
    return entry is not None and entry.category not in _NEWS_CATEGORIES


def _published(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def in_window(row: dict, now: datetime, days: int) -> bool:
    published = _published(row.get("published_at"))
    return published is not None and published >= now - timedelta(days=days)


def repair_for(row: dict) -> StoryRepair | None:
    """What this repair changes in one stored story, or None. Pure."""
    if is_filing(row) or is_primary_source(row) or row.get("status") == "suppressed":
        return None
    headline = row.get("headline") or ""
    reasons = _json_list(row.get("materiality_reasons"))
    old_tier_value = row.get("materiality_tier")

    filler = filler_background_reason(headline)
    if filler is not None:
        if old_tier_value == _BACKGROUND.value:
            return None
        new_tier_value: str | None = _BACKGROUND.value if old_tier_value else None
        new_reasons = (filler,) + reasons
    else:
        if not old_tier_value:
            return None
        tier, new_reasons = cap_commentary(NewsMaterialityTier(old_tier_value), reasons, headline)
        if tier.value == old_tier_value:
            return None
        new_tier_value = tier.value

    rule = next(n for prefix, n in _RULE_BY_PREFIX if new_reasons[0].startswith(prefix))
    return StoryRepair(
        story_id=row["id"], publisher=row.get("publisher") or "", headline=headline,
        published_at=str(row.get("published_at") or ""),
        old_tier=old_tier_value, new_tier=new_tier_value,
        old_reasons=reasons, new_reasons=new_reasons, rule=rule,
        old_reasons_json=row.get("materiality_reasons"),
        companies_json=row.get("matched_companies_json") or "[]",
    )


def plan(rows: list[dict], now: datetime, days: int = DEFAULT_WINDOW_DAYS) -> list[StoryRepair]:
    """One StoryRepair per stored editorial story in the window this
    repair changes. Pure: no database."""
    return [
        r for r in (repair_for(row) for row in rows if in_window(row, now, days)) if r is not None
    ]


_SELECT = """
    SELECT id, publisher, headline, source_feed_id, published_at,
           materiality_tier, materiality_reasons, matched_companies_json, status
    FROM editorial_stories
    WHERE id NOT LIKE 'filing:%%' AND source_feed_id NOT LIKE 'filing-%%'
    ORDER BY id
"""


def apply(conn, repairs: list[StoryRepair], now: str) -> int:
    """Write every repair in one transaction, each paired with a revision
    row. Raises (and writes nothing) if any row changed since it was read."""
    with transaction(conn):
        for item in repairs:
            cursor = conn.execute(
                "UPDATE editorial_stories SET materiality_tier = %s, materiality_reasons = %s "
                "WHERE id = %s AND materiality_tier IS NOT DISTINCT FROM %s "
                "AND materiality_reasons IS NOT DISTINCT FROM %s",
                (
                    item.new_tier, json.dumps(list(item.new_reasons)),
                    item.story_id, item.old_tier, item.old_reasons_json,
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
                    item.companies_json, item.companies_json, REPAIR_REASON, REVISION_SOURCE, item.old_reasons_json,
                ),
            )
    return len(repairs)


_RULE_TITLES = {
    1: "personal-investing / market-wrap column -> Background",
    2: "market-research report release -> Background",
    3: "commentary (opinion, analysis, explainer, hobby, lifecycle, third-party estimate, patent, "
       "statement only, race framing): High -> Watchlist",
}


def print_plan(repairs: list[StoryRepair]) -> None:
    skipped = [r for r in repairs if not r.old_tier]
    print(f"stories to change: {len(repairs)}   (writable: {len(repairs) - len(skipped)}, skipped: {len(skipped)})")
    for rule, title in _RULE_TITLES.items():
        members = [r for r in repairs if r.rule == rule]
        print(f"\n  rule {rule}. {title}: {len(members)}")
        for r in members:
            note = "   " + NO_STORED_TIER if not r.old_tier else ""
            print(f"    {r.story_id}  {r.published_at[:10]}  {r.publisher}{note}")
            print(f"        {r.headline}")
            print(f"        tier: {r.old_tier} -> {r.new_tier}   ({r.new_reasons[0]})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the repairs. Without this the run is read-only.")
    parser.add_argument("--days", type=int, default=DEFAULT_WINDOW_DAYS,
                        help=f"window by published date (default {DEFAULT_WINDOW_DAYS}).")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now_dt = datetime.now(timezone.utc)
    with connect(dsn) as conn:
        rows = [dict(r) for r in conn.execute(_SELECT).fetchall()]
        repairs = plan(rows, now_dt, args.days)
        writable = [r for r in repairs if r.old_tier]
        print(f"editorial stories read: {len(rows)}   window: last {args.days} days")
        print_plan(repairs)
        print()
        if not args.apply:
            print("DRY RUN: nothing written. Re-run with --apply to write.")
            return 0
        if not writable:
            print("nothing to apply.")
            return 0
        written = apply(conn, writable, now_dt.isoformat())
        print(f"applied: {written} stories updated, {written} revision rows written.")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, materiality_tier, materiality_reasons FROM editorial_stories "
            "WHERE id = ANY(%s) ORDER BY id",
            ([r.story_id for r in writable],),
        ).fetchall()
        expected = {r.story_id: r.new_tier for r in writable}
        mismatched = 0
        for r in read:
            ok = r["materiality_tier"] == expected.get(r["id"])
            mismatched += 0 if ok else 1
            print(f"  {r['id']}  [{r['materiality_tier']}]{'' if ok else '  MISMATCH'}")
        revisions = verify.execute(
            "SELECT count(*) AS n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,),
        ).fetchone()["n"]
    print(f"\n  rows read back: {len(read)}   mismatched: {mismatched}   "
          f"revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0 if mismatched == 0 and len(read) == len(writable) else 1


if __name__ == "__main__":
    sys.exit(main())
