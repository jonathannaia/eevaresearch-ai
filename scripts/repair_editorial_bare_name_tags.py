"""Add the company tags stored editorial stories miss because their
text names the company by its bare name: "Marvell", "Samsung", or a
wholly owned subsidiary's brand, "Solidigm" for SK Hynix (2026-12-18).

WHY. Company matching only knew the legal name and its suffix-stripped
form ("Marvell Technology", "Samsung Electronics", "SK Hynix"). Editorial
headlines almost always say "Marvell" or "Samsung", so "Marvell to buy
Lumentum in $115 billion all-stock deal" and "Samsung expands Taylor,
Texas site to five fabs in up to $133 billion plan" matched no tracked
actor, and the headline-actor veto (PR 174) then removed the excerpt-
only tags they had, leaving them with none. company_aliases.
_BRAND_ALIAS_OVERLAY now holds "Marvell", "Samsung" (guarded against
"Samsung Group" and the other Samsung group companies) and "Solidigm".

HOW. Each stored editorial story is re-matched from its own stored
headline and excerpt and re-run through the same admission gate the
editorial pipeline uses (editorial_admission.assess_admission, with the
story's stored materiality reasons). A company is ADDED when the gate
now attributes it, it is one of the three companies the new aliases
name, and the story does not already carry it.

NEVER A DUPLICATE. A same-story or same-event duplicate is stored with
no companies by design (editorial_pipeline._linked_duplicate): the
story it duplicates carries them. Duplicates are never selected.

ADD-ONLY. Nothing is ever removed: a story keeps every tag it has, in
its order, and gains tags at the end. The tier, reasons, headline and
excerpt are not touched. identified_companies_json (every raw-matched
company) gains the same companies where it lacks them. Filing stories
(id "filing:...") are not editorial matches and are never selected.

REVIEW FIRST. The dry run lists every story that would gain a tag, with
its headline; nothing is applied until the list has been reviewed.

    python -m scripts.repair_editorial_bare_name_tags
    python -m scripts.repair_editorial_bare_name_tags --apply

--apply writes in one transaction, each update guarded by the stored
company list it read (a row changed since then aborts the run, nothing
written), each paired with an editorial_story_revisions row (reason
"bare_name_alias_repair:2026_12_18") with the old and new companies,
then re-reads the rows on a fresh connection. A second run after
--apply is a no-op.

Skipped and listed, never written: a story with no stored tier (the
revisions table needs one).

Prints story ids, publishers, headlines and company names only: never
a connection string, credential or exception text.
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
from src.data_access.daily_news.editorial_admission import assess_admission
from src.data_access.daily_news.editorial_matching import matched_companies_and_themes
from src.data_access.postgres_state_db.connection import connect, transaction

REPAIR_REASON = "bare_name_alias_repair:2026_12_18"
REVISION_SOURCE = "bare_name_alias_repair"

#: The companies the 2026-12-18 aliases name. Only these are ever added:
#: a story that would gain another company does so for some other reason,
#: which this repair is not the place to apply.
ALIAS_COMPANIES: tuple[str, ...] = ("Marvell Technology, Inc.", "Samsung Electronics", "SK Hynix")


@dataclass(frozen=True)
class TagAddition:
    story_id: str
    publisher: str
    headline: str
    tier: str | None
    old_companies: tuple[str, ...]
    added: tuple[str, ...]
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


def _json_list(raw: str | None) -> tuple[str, ...]:
    try:
        value = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return ()
    return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()


_DUPLICATE_REASON_PREFIXES = ("same_story_duplicate_of:", "same_event_duplicate_of:")


def is_linked_duplicate(row: dict) -> bool:
    """A kept-and-linked duplicate carries no companies by design
    (editorial_pipeline._linked_duplicate): its survivor carries them.
    It is never tagged here."""
    if row.get("duplicate_of_story_id"):
        return True
    return any(r.startswith(_DUPLICATE_REASON_PREFIXES) for r in _json_list(row.get("materiality_reasons")))


def attributed_companies(headline: str, excerpt: str | None, reasons: tuple[str, ...]) -> tuple[str, ...]:
    """What the editorial pipeline would tag this text with today: the
    same matching and the same admission gate. () when not admitted."""
    matched, themes = matched_companies_and_themes(headline, excerpt)
    if not matched:
        return ()
    decision = assess_admission(headline, excerpt, matched, themes, reasons)
    return tuple(decision.identified_companies) if decision.admitted else ()


def plan(rows: list[dict]) -> list[TagAddition]:
    """One TagAddition per stored editorial story that gains at least
    one of ALIAS_COMPANIES. Pure: no database."""
    out: list[TagAddition] = []
    for row in rows:
        if str(row["id"]).startswith("filing:") or is_linked_duplicate(row):
            continue
        stored = _json_list(row.get("matched_companies_json"))
        reasons = _json_list(row.get("materiality_reasons"))
        now = attributed_companies(row["headline"] or "", row.get("excerpt"), reasons)
        added = tuple(c for c in now if c in ALIAS_COMPANIES and c not in stored)
        if added:
            out.append(TagAddition(
                story_id=row["id"], publisher=row.get("publisher") or "", headline=row["headline"] or "",
                tier=row.get("materiality_tier"), old_companies=stored, added=added,
                old_companies_json=row.get("matched_companies_json"),
                old_identified_json=row.get("identified_companies_json"),
                old_reasons_json=row.get("materiality_reasons"),
            ))
    return out


_SELECT = """
    SELECT id, publisher, headline, excerpt, matched_companies_json, identified_companies_json,
           materiality_tier, materiality_reasons, duplicate_of_story_id
    FROM editorial_stories
    WHERE id NOT LIKE 'filing:%%'
    ORDER BY id
"""


def apply(conn, additions: list[TagAddition], now: str) -> int:
    """Write every addition in one transaction, each paired with a
    revision row. Raises (and writes nothing) if any row changed since
    it was read."""
    written = 0
    with transaction(conn):
        for item in additions:
            cursor = conn.execute(
                "UPDATE editorial_stories SET matched_companies_json = %s, identified_companies_json = %s "
                "WHERE id = %s AND matched_companies_json IS NOT DISTINCT FROM %s "
                "AND identified_companies_json IS NOT DISTINCT FROM %s",
                (
                    json.dumps(list(item.new_companies)), json.dumps(list(item.new_identified)),
                    item.story_id, item.old_companies_json, item.old_identified_json,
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
                    item.story_id, now, item.tier, item.tier,
                    item.old_companies_json, json.dumps(list(item.new_companies)),
                    REPAIR_REASON, REVISION_SOURCE, item.old_reasons_json,
                ),
            )
            written += 1
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the additions. Without this the run is read-only.")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        rows = [dict(r) for r in conn.execute(_SELECT).fetchall()]
        additions = plan(rows)
        writable = [a for a in additions if a.tier]
        skipped = [a for a in additions if not a.tier]

        print(f"editorial stories read: {len(rows)}")
        print(f"stories that gain a tag: {len(additions)}  (writable: {len(writable)}, skipped: {len(skipped)})")
        for company in ALIAS_COMPANIES:
            print(f"  + {company}: {sum(1 for a in additions if company in a.added)}")
        print()
        for a in additions:
            note = "" if a.tier else "   [SKIPPED: no stored tier]"
            print(f"  {a.story_id}  [{a.tier or 'no tier'}]  {a.publisher}{note}")
            print(f"      {a.headline}")
            print(f"      companies: {list(a.old_companies)} -> {list(a.new_companies)}")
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
    ids = [a.story_id for a in writable]
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, matched_companies_json FROM editorial_stories WHERE id = ANY(%s) ORDER BY id", (ids,),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}  {r['matched_companies_json']}")
        revisions = verify.execute(
            "SELECT count(*) AS n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,),
        ).fetchone()["n"]
    print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
