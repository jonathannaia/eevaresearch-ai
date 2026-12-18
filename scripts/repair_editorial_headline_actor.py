"""Remove company tags that stored editorial stories got from an
excerpt-only mention, when the headline names a different actor
(2026-12-18).

The bug. "Micron announces $25 billion HBM packaging facility in New
York state" (Tom's Hardware) was tagged SK Hynix. Micron is not a
tracked company; SK Hynix appears only in the excerpt ("... after SK
hynix's $4-billion project"), but within 50 characters of the
excerpt's own verb "announced", so the action-language route of
editorial_admission._admission_attributed_companies() attributed it.

The fix (editorial_admission.py, _HEADLINE_ACTOR_PATTERN): when the
headline opens with a named actor followed by an action verb, a
company that is not in the headline is never attributed through the
action-language route. A company named in the headline keeps its tag,
and so does one the excerpt introduces as the actor's full name
("Texas Instruments Incorporated (TI)" for "TI reports ...").

This script applies the same rule to every stored editorial story:
for each story whose headline names an actor, it removes the matched
companies that companies_vetoed_by_headline_actor() returns. It only
removes tags; it never adds one and never changes a tier.

Dry run is the default and writes nothing:

    python -m scripts.repair_editorial_headline_actor

--apply writes the planned company lists in one transaction. Each
update is guarded by the row's stored company list (a row changed
since it was read aborts the whole run, nothing written) and paired
with an editorial_story_revisions row recording the old and new
companies, so the change is auditable and reversible. A second run
after --apply is a no-op.

Skipped, never written: a story with no stored tier (the revisions
table needs one; such stories are listed so they can be checked by
hand).

Prints story ids, publishers, headlines and company names only:
never a connection string, credential or exception text.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from src.config.settings import get_settings
from src.data_access.daily_news.editorial_admission import companies_vetoed_by_headline_actor
from src.data_access.postgres_state_db.connection import connect, transaction

REPAIR_REASON = "headline_actor_repair:2026_12_18"
REVISION_SOURCE = "headline_actor_repair"


@dataclass(frozen=True)
class CompanyRemoval:
    story_id: str
    publisher: str
    headline: str
    tier: str | None
    old_companies: tuple[str, ...]
    removed: tuple[str, ...]
    old_companies_json: str
    old_reasons_json: str | None

    @property
    def new_companies(self) -> tuple[str, ...]:
        return tuple(c for c in self.old_companies if c not in self.removed)


def plan(rows: list[dict]) -> list[CompanyRemoval]:
    """One entry per stored story that loses at least one company tag
    under the headline-actor rule. Pure: no database."""
    out: list[CompanyRemoval] = []
    for row in rows:
        companies = tuple(json.loads(row["matched_companies_json"] or "[]"))
        if not companies:
            continue
        removed = companies_vetoed_by_headline_actor(row["headline"], row["excerpt"], companies)
        if removed:
            out.append(CompanyRemoval(
                story_id=row["id"], publisher=row["publisher"], headline=row["headline"],
                tier=row["materiality_tier"], old_companies=companies, removed=removed,
                old_companies_json=row["matched_companies_json"],
                old_reasons_json=row["materiality_reasons"],
            ))
    return out


_SELECT = """
    SELECT id, publisher, headline, excerpt, matched_companies_json,
           materiality_tier, materiality_reasons
    FROM editorial_stories
    WHERE matched_companies_json IS NOT NULL AND matched_companies_json <> '[]'
    ORDER BY id
"""


def apply(conn, removals: list[CompanyRemoval]) -> int:
    """Write every removal in one transaction, each paired with a
    revision row. Raises (and writes nothing) if any row changed since
    it was read."""
    written = 0
    with transaction(conn):
        for removal in removals:
            cursor = conn.execute(
                "UPDATE editorial_stories SET matched_companies_json = %s "
                "WHERE id = %s AND matched_companies_json = %s",
                (json.dumps(list(removal.new_companies)), removal.story_id, removal.old_companies_json),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(f"story {removal.story_id} changed since it was read; nothing written")
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    removal.story_id, datetime.now(timezone.utc).isoformat(),
                    removal.tier, removal.tier,
                    removal.old_companies_json, json.dumps(list(removal.new_companies)),
                    REPAIR_REASON, REVISION_SOURCE, removal.old_reasons_json,
                ),
            )
            written += 1
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the removals. Without this the run is read-only.")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    with connect(dsn) as conn:
        rows = [dict(r) for r in conn.execute(_SELECT).fetchall()]
        removals = plan(rows)
        writable = [r for r in removals if r.tier]
        skipped = [r for r in removals if not r.tier]

        print(f"stories with company tags: {len(rows)}")
        print(f"stories that lose a tag:   {len(removals)}  (writable: {len(writable)}, skipped: {len(skipped)})")
        print()
        for r in removals:
            note = "" if r.tier else "   [SKIPPED: no stored tier]"
            print(f"  {r.story_id}  [{r.tier or 'no tier'}]  {r.publisher}{note}")
            print(f"      {r.headline[:110]}")
            print(f"      companies: {list(r.old_companies)} -> {list(r.new_companies)}")
        print()

        if not args.apply:
            print("DRY RUN: nothing written. Re-run with --apply to write.")
            return 0
        if not writable:
            print("nothing to apply.")
            return 0
        written = apply(conn, writable)
        print(f"applied: {written} stories updated, {written} revision rows written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
