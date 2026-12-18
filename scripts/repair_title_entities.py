"""Decode the HTML entities stored in feed headlines (2026-12-18).

WHY. Until 2026-12-18 an RSS or Atom title was stored as the feed
carried it after XML parsing, so a title the publisher had escaped
twice kept a literal entity: The Korea Herald's "Samsung&amp;apos;s"
was stored and shown as "Samsung&apos;s", and L3Harris' newsroom feed
gave "Powering America&#039;s Most Advanced Submarines".
rss_atom_client now decodes a title's entities once
(decode_title_entities) when it reads the entry. Both feed lanes take
their headline from that entry title: the editorial lane
(editorial_stories) and the issuer lane (daily_news_stories). Stored
rows keep the entities unless this script rewrites them.

WHICH ROWS. Every headline that holds an HTML entity (&name;, &#N; or
&#xH;):
  * editorial_stories, except filing stories ("filing:" ids are built
    by the bridge from English labels and never carry an entity);
  * daily_news_stories.

HOW. The new headline is rss_atom_client.decode_title_entities of the
stored one: one html.unescape and whitespace collapse, nothing else.
The text is the publisher's own; only its escaping changes. Tier,
reasons, summary, companies, status and dates are not touched. A
headline that decodes to itself is not changed.

SKIPPED and listed "[SKIPPED: no stored tier]", never written: an
editorial story with no stored tier. Its revision row needs one
(editorial_story_revisions.new_tier is NOT NULL), exactly as in
repair_editorial_headline_actor and repair_editorial_bare_name_tags.
Production had 1 such row (editorial-08164e1942cb2cae, 2026-12-18), on
which the first --apply failed and rolled back. daily_news_stories has
no tier in its audit row and is never skipped for this.

HISTORY IS NEVER EDITED. Each change writes an append-only audit row in
the same transaction as the update:
  * editorial_stories: an editorial_story_revisions row (reason
    "repair_title_entities") with the old headline. --apply refuses
    below schema V33 (the old_headline column).
  * daily_news_stories: a daily_news_state_transitions row (status
    unchanged) whose detail is "repair_title_entities:old_headline:"
    and the old headline; the update bumps version and updated_at, as
    every other daily-news repair does.

    python -m scripts.repair_title_entities
    python -m scripts.repair_title_entities --apply

Dry run unless --apply: prints every headline old -> new, per table.
--apply commits explicitly, guards each update on the stored headline
(and, for daily_news_stories, the version) it read (a row changed since
then aborts the run, nothing written), then re-reads the changed rows on
a fresh connection and prints them.

Prints story ids and headlines only: never a connection string,
credential or exception text.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news.rss_atom_client import decode_title_entities
from src.data_access.postgres_state_db.connection import connect

REPAIR_REASON = "repair_title_entities"
REPAIR_SOURCE = "title_entity_repair"
FILING_STORY_PREFIX = "filing:"
EDITORIAL = "editorial_stories"
DAILY_NEWS = "daily_news_stories"
#: The same pattern, in Postgres and in Python, so the rows selected are
#: the rows checked.
ENTITY_PATTERN = r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);"
_ENTITY_RE = re.compile(ENTITY_PATTERN)


@dataclass(frozen=True)
class HeadlineChange:
    table: str
    story_id: str
    old_headline: str
    new_headline: str
    #: The stored tier of an editorial story; None for daily news.
    tier: str | None = None

    @property
    def writable(self) -> bool:
        """False for an editorial story with no stored tier: its
        revision row needs one (new_tier is NOT NULL)."""
        return self.table != EDITORIAL or bool(self.tier)


def plan(rows: list[dict], *, table: str) -> list[HeadlineChange]:
    """One HeadlineChange per row of `table` whose headline holds an
    entity and decodes to something else. Filing stories are never
    selected. Pure."""
    changes: list[HeadlineChange] = []
    for row in rows:
        story_id, headline = row["id"], row["headline"] or ""
        if table == EDITORIAL and story_id.startswith(FILING_STORY_PREFIX):
            continue
        if not _ENTITY_RE.search(headline):
            continue
        decoded = decode_title_entities(headline)
        if decoded and decoded != headline:
            tier = row.get("materiality_tier") if table == EDITORIAL else None
            changes.append(HeadlineChange(table, story_id, headline, decoded, tier))
    return changes


def audit_detail(old_headline: str) -> str:
    """The daily_news_state_transitions detail for one change."""
    return f"{REPAIR_REASON}:old_headline:{old_headline}"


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

        editorial_rows = conn.execute(
            "SELECT id, headline, materiality_tier, materiality_reasons, matched_companies_json "
            "FROM editorial_stories WHERE id NOT LIKE %s AND headline ~ %s ORDER BY published_at, id",
            [FILING_STORY_PREFIX + "%", ENTITY_PATTERN],
        ).fetchall()
        daily_rows = conn.execute(
            "SELECT id, headline, status, version FROM daily_news_stories WHERE headline ~ %s ORDER BY created_at, id",
            [ENTITY_PATTERN],
        ).fetchall()
        planned = plan(editorial_rows, table=EDITORIAL) + plan(daily_rows, table=DAILY_NEWS)
        changes = [c for c in planned if c.writable]
        skipped = [c for c in planned if not c.writable]
        n_editorial = sum(1 for c in changes if c.table == EDITORIAL)
        n_daily = sum(1 for c in changes if c.table == DAILY_NEWS)
        print(
            f"headlines with an HTML entity: editorial_stories {len(editorial_rows)}, "
            f"daily_news_stories {len(daily_rows)}   to decode: editorial_stories {n_editorial}, "
            f"daily_news_stories {n_daily}   skipped: {len(skipped)}"
        )
        for item in planned:
            note = "" if item.writable else "   [SKIPPED: no stored tier]"
            print(f"FIX   {item.table}  {item.story_id}{note}")
            print(f"      {item.old_headline}")
            print(f"   -> {item.new_headline}")
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not changes:
            print("nothing to apply.")
            return 0

        editorial_by_id = {r["id"]: r for r in editorial_rows}
        daily_by_id = {r["id"]: r for r in daily_rows}
        for item in changes:
            if item.table == EDITORIAL:
                row = editorial_by_id[item.story_id]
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
                        row["materiality_reasons"], item.old_headline,
                    ),
                )
                updated = conn.execute(
                    "UPDATE editorial_stories SET headline = %s WHERE id = %s AND headline = %s",
                    (item.new_headline, item.story_id, item.old_headline),
                )
            else:
                row = daily_by_id[item.story_id]
                updated = conn.execute(
                    "UPDATE daily_news_stories SET headline = %s, version = version + 1, updated_at = %s "
                    "WHERE id = %s AND headline = %s AND version = %s",
                    (item.new_headline, now, item.story_id, item.old_headline, row["version"]),
                )
                conn.execute(
                    "INSERT INTO daily_news_state_transitions (story_id, status, at, detail) VALUES (%s, %s, %s, %s)",
                    (item.story_id, row["status"], now, audit_detail(item.old_headline)),
                )
            if updated.rowcount != 1:
                conn.rollback()
                print(f"story {item.story_id} changed since it was read; nothing written.", file=sys.stderr)
                return 1
        conn.commit()
        print(f"committed: {len(changes)} rows (editorial_stories {n_editorial}, daily_news_stories {n_daily})")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        for table, ids in (
            (EDITORIAL, [c.story_id for c in changes if c.table == EDITORIAL]),
            (DAILY_NEWS, [c.story_id for c in changes if c.table == DAILY_NEWS]),
        ):
            for r in verify.execute(
                f"SELECT id, headline FROM {table} WHERE id = ANY(%s) ORDER BY id", (ids,),
            ).fetchall():
                print(f"  {table}  {r['id']}  {r['headline']}")
        left_editorial = verify.execute(
            "SELECT count(*) n FROM editorial_stories WHERE id NOT LIKE %s AND headline ~ %s",
            [FILING_STORY_PREFIX + "%", ENTITY_PATTERN],
        ).fetchone()["n"]
        left_daily = verify.execute(
            "SELECT count(*) n FROM daily_news_stories WHERE headline ~ %s", [ENTITY_PATTERN],
        ).fetchone()["n"]
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        transitions = verify.execute(
            "SELECT count(*) n FROM daily_news_state_transitions WHERE detail LIKE %s", (f"{REPAIR_REASON}:%",)
        ).fetchone()["n"]
        print(
            f"\n  headlines still holding an entity: editorial_stories {left_editorial} "
            f"(of which {len(skipped)} skipped, no stored tier), "
            f"daily_news_stories {left_daily}\n  audit rows: editorial_story_revisions {revisions}, "
            f"daily_news_state_transitions {transitions}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
