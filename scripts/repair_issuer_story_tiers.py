"""Re-tier stored issuer-release stories (daily_news_stories) under the
current rules, EVIDENCE_RULES G-H4 (2026-12-16).

What changed in the rules, and why stored rows need this. The tier of an
issuer story is computed once, at ingestion, and never recomputed
(daily_news_pipeline.run_discovery). Three rules changed on 2026-12-16:

  1. High must come from the headline for EVERY issuer source (it was
     opt-in per source). An excerpt-only High is capped at Early.
  2. Awards and honours ("Honoree", "Award(s)", "wins ... award",
     "[... Awards ...]") are Background, unless the headline names money,
     a contract or order, public funding or a quantified business event.
  3. Event appearances (keynote, plenary, panel, fireside chat, "presents
     vision", a named conference) are Background unless the headline
     also carries a quantified business event.

Live examples on Today before the fix: "Samsung and Meritage Homes
Partner To Bring Samsung Appliances..." (High via the partner's "reports
third quarter" boilerplate), "[CES Innovation Awards® 2027 Honoree] UFS
5.0..." and "SK hynix presents vision ... in IEDM 2026 plenary keynote"
(both High via a capacity figure in the product copy).

This script reclassifies every stored story with exactly the inputs
ingestion used: the headline, the first source's excerpt through
_classification_text, its source class, issuer_name_forms(company_name,
ticker) and the source's issuer_bound flag (looked up in the source
registry by company and link host). It prints every story whose tier
would change, old -> new, with the new first reason.

Dry run is the default and writes nothing:

    .venv/bin/python -m scripts.repair_issuer_story_tiers

Most moves are down (High -> Early, High/Early -> Background). Some are
up: headlines the new headline gates recognise ("Equinix Reports
Third-Quarter Results ...", "Intel Announces Proposed $15 Billion Common
Stock Offering") that were Background on their headline before.
--downgrades-only plans and writes the down moves alone.

--apply writes the planned tiers in one transaction, each guarded by the
row's version and old tier (a row changed since it was read aborts the
whole run, nothing written), bumps version and updated_at, and adds a
daily_news_state_transitions row per story (status unchanged) whose
detail records the old tier and reasons, so the change is auditable and
reversible. Then it reads every repaired row back on a fresh connection
and checks it. A second run after --apply is a no-op.

Skipped, never written: a story with no stored tier (the legacy cohort:
scripts/backfill_daily_news_materiality_tiers.py's job), a story with no
source row, and a story whose source cannot be matched to one
issuer_bound value (two registry entries for the same company and host
disagree), since its tier cannot be reproduced exactly.

Prints story ids, companies, headlines and tiers only: never a
connection string, credential or exception text.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news.daily_news_pipeline import _classification_text
from src.data_access.daily_news.materiality_classification import classify_issuer_story, issuer_name_forms
from src.data_access.daily_news.source_registry import (
    RUNTIME_SOURCE_REGISTRY,
    DailyNewsSourceEntry,
    to_daily_news_feed_source,
)
from src.data_access.postgres_state_db.connection import connect
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

REPAIR_TAG = "materiality_repair:g_h4_2026_12_16"

_TIER_ORDER = {
    NewsMaterialityTier.BACKGROUND: 0,
    NewsMaterialityTier.WATCHLIST: 1,
    NewsMaterialityTier.HIGH_SIGNAL: 2,
}
# How the tiers read on screen (src/ui/components/tier_labels.py).
_SHOWN_AS = {
    NewsMaterialityTier.HIGH_SIGNAL: "High",
    NewsMaterialityTier.WATCHLIST: "Early",
    NewsMaterialityTier.BACKGROUND: "Background",
}


@dataclass(frozen=True)
class TierMove:
    story_id: str
    company_name: str
    headline: str
    status: str
    version: int
    old_tier: NewsMaterialityTier
    old_reasons_json: str | None
    new_tier: NewsMaterialityTier
    new_reasons: tuple[str, ...]

    @property
    def new_reasons_json(self) -> str | None:
        return json.dumps(list(self.new_reasons)) if self.new_reasons else None

    @property
    def direction(self) -> str:
        return "down" if _TIER_ORDER[self.new_tier] < _TIER_ORDER[self.old_tier] else "up"


@dataclass(frozen=True)
class Skip:
    story_id: str
    headline: str
    reason: str


def _registry_hosts(entry: DailyNewsSourceEntry) -> tuple[str, ...]:
    return tuple(h.lower() for h in to_daily_news_feed_source(entry).canonical_domains)


def issuer_bound_for(
    company_name: str, url: str, registry: tuple[DailyNewsSourceEntry, ...] = RUNTIME_SOURCE_REGISTRY,
) -> bool | None:
    """The issuer_bound flag ingestion used for this story: the registry
    entries for this company whose domains include the link's host. No
    entry: False (the default). Entries that disagree: None."""
    host = (urlparse(url or "").hostname or "").lower()
    flags = {
        entry.issuer_bound for entry in registry
        if not entry.issuer_agnostic and entry.issuer_name == company_name and host in _registry_hosts(entry)
    }
    if len(flags) > 1:
        return None
    return flags.pop() if flags else False


def plan(rows: list[dict], registry: tuple[DailyNewsSourceEntry, ...] = RUNTIME_SOURCE_REGISTRY) -> list[TierMove | Skip]:
    """One entry per story whose stored tier differs from the current
    rules' tier, or that cannot be reclassified. Pure: no database."""
    out: list[TierMove | Skip] = []
    for row in rows:
        if not row.get("materiality_tier"):
            out.append(Skip(row["id"], row["headline"], "no stored tier (legacy cohort; use the backfill script)"))
            continue
        if not row.get("source_class"):
            out.append(Skip(row["id"], row["headline"], "no source row"))
            continue
        issuer_bound = issuer_bound_for(row["company_name"], row.get("url") or "", registry)
        if issuer_bound is None:
            out.append(Skip(row["id"], row["headline"], "registry entries disagree on issuer_bound"))
            continue
        old_tier = NewsMaterialityTier(row["materiality_tier"])
        new_tier, new_reasons = classify_issuer_story(
            row["headline"], _classification_text(row.get("excerpt_original")), SourceClass(row["source_class"]),
            issuer_names=issuer_name_forms(row["company_name"], row.get("ticker")),
            source_is_issuer_bound=issuer_bound,
        )
        if new_tier is old_tier:
            continue
        out.append(TierMove(
            story_id=row["id"], company_name=row["company_name"], headline=row["headline"],
            status=row["status"], version=row["version"], old_tier=old_tier,
            old_reasons_json=row.get("materiality_reasons"), new_tier=new_tier, new_reasons=new_reasons,
        ))
    return out


def _select_rows(conn, story_ids: list[str]) -> list[dict]:
    """Every story with its FIRST source row (lowest id), the one
    ingestion classified."""
    sql = """
        SELECT s.id, s.company_name, s.ticker, s.headline, s.status, s.version,
               s.materiality_tier, s.materiality_reasons,
               src.source_class, src.url, src.excerpt_original
        FROM daily_news_stories s
        LEFT JOIN LATERAL (
            SELECT source_class, url, excerpt_original FROM daily_news_sources
            WHERE story_id = s.id ORDER BY id ASC LIMIT 1
        ) src ON TRUE
    """
    if story_ids:
        return conn.execute(sql + " WHERE s.id = ANY(%s) ORDER BY s.company_name, s.id", (story_ids,)).fetchall()
    return conn.execute(sql + " ORDER BY s.company_name, s.id").fetchall()


def _print_plan(rows: list[dict], planned: list[TierMove | Skip]) -> None:
    moves = [p for p in planned if isinstance(p, TierMove)]
    skips = [p for p in planned if isinstance(p, Skip)]
    print(f"stories read: {len(rows)}   tier changes: {len(moves)}   skipped: {len(skips)}")
    counts = Counter((_SHOWN_AS[m.old_tier], _SHOWN_AS[m.new_tier]) for m in moves)
    for (old, new), n in sorted(counts.items()):
        print(f"  {old} -> {new}: {n}")
    for m in moves:
        print(
            f"\n[{_SHOWN_AS[m.old_tier]} -> {_SHOWN_AS[m.new_tier]}] {m.company_name}: {m.headline}\n"
            f"    id: {m.story_id}\n"
            f"    old reasons: {m.old_reasons_json}\n"
            f"    new reasons: {json.dumps(list(m.new_reasons))}"
        )
    for s in skips:
        print(f"\n[skipped: {s.reason}] {s.headline}\n    id: {s.story_id}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--story-id", action="append", default=[], help="limit to this story id; repeatable")
    parser.add_argument(
        "--downgrades-only", action="store_true", help="plan and write only moves to a lower tier",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="write the planned tiers")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        rows = _select_rows(conn, args.story_id)
        planned = plan(rows)
        if args.downgrades_only:
            planned = [p for p in planned if not (isinstance(p, TierMove) and p.direction == "up")]
        moves = [p for p in planned if isinstance(p, TierMove)]
        _print_plan(rows, planned)
        if not args.apply:
            print("\nDRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not moves:
            print("\nnothing to write.")
            return 0

        for m in moves:
            cursor = conn.execute(
                """
                UPDATE daily_news_stories
                SET materiality_tier = %s, materiality_reasons = %s, version = version + 1, updated_at = %s
                WHERE id = %s AND version = %s AND materiality_tier = %s
                """,
                (m.new_tier.value, m.new_reasons_json, now, m.story_id, m.version, m.old_tier.value),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                print(
                    f"\nstory {m.story_id} changed since it was read. Nothing written; re-run the dry run.",
                    file=sys.stderr,
                )
                return 1
            detail = f"{REPAIR_TAG}:{m.old_tier.value}->{m.new_tier.value}:{m.old_reasons_json or '[]'}"
            conn.execute(
                "INSERT INTO daily_news_state_transitions (story_id, status, at, detail) VALUES (%s, %s, %s, %s)",
                (m.story_id, m.status, now, detail),
            )
        # Explicit, never implicit.
        conn.commit()
        print(f"\ncommitted: {len(moves)} stories")

    print("\n--- read-back (fresh connection) ---")
    expected = {m.story_id: m for m in moves}
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, headline, materiality_tier, materiality_reasons FROM daily_news_stories "
            "WHERE id = ANY(%s) ORDER BY id",
            (list(expected),),
        ).fetchall()
        audit = verify.execute(
            "SELECT count(*) AS n FROM daily_news_state_transitions WHERE story_id = ANY(%s) AND detail LIKE %s",
            (list(expected), f"{REPAIR_TAG}:%"),
        ).fetchone()["n"]
    mismatched = [
        r["id"] for r in read
        if r["materiality_tier"] != expected[r["id"]].new_tier.value
        or r["materiality_reasons"] != expected[r["id"]].new_reasons_json
    ]
    for r in read:
        print(f"  [{_SHOWN_AS[NewsMaterialityTier(r['materiality_tier'])]}] {r['headline']}  {r['id']}")
    print(f"\n  rows read back: {len(read)} of {len(expected)}   mismatched: {len(mismatched)}   audit rows: {audit}")
    if len(read) != len(expected) or mismatched:
        print("  READ-BACK FAILED: " + ", ".join(mismatched or ["missing rows"]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
