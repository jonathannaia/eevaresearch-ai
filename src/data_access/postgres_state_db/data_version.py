"""One cheap read that says whether any table behind a cached dashboard
read has changed (Today speed pass, design/DECISIONS.md 2026-12-18).

`read_versions(conn)` runs ONE statement and returns, per group of
tables, an opaque token. The token changes whenever a committed write
inserted, updated or deleted a row in any table of the group, whoever
made it: a worker, a repair script with raw SQL, an operator in psql.

Why not max(updated_at) and count(*): several writers never touch an
updated_at column (editorial_stories has none, and the repair scripts
update rows in place), and max() also misses a transaction that commits
AFTER a later-stamped one, so an update could leave both values
unchanged. Instead each table contributes its row count and the sum of
its rows' `xmin`, the id of the transaction that wrote each row version:

  * an insert or a delete changes the count;
  * an update gives the row a new xmin (a new transaction id), so the
    sum changes even when the count does not;
  * the values come from the statement's own MVCC snapshot, so they
    describe exactly the committed state that a read made afterwards
    will see or a newer one, never an older one.

The caller must read the version BEFORE the data it caches under it: a
read made afterwards can only be newer than its key, which costs one
extra refresh next time, never a stale hit.

At production size (about 20,000 rows across these tables) this is a
few milliseconds of sequential scan. No schema change, no trigger, and
nothing is written.
"""
from __future__ import annotations

import psycopg

# Group -> the tables its cached reads come from. Every table that the
# group's repository functions SELECT from is listed (checked by
# tests/test_today_data_version.py against the repository modules).
VERSION_GROUPS: dict[str, tuple[str, ...]] = {
    "issuer_stories": ("daily_news_stories", "daily_news_sources", "daily_news_state_transitions"),
    "editorial_stories": ("editorial_stories", "editorial_story_revisions"),
    "radar": ("candidates", "state_transitions", "filing_events"),
    "coverage": ("instrument_lane_coverage", "instrument_lane_coverage_events"),
    "scan_status": ("provider_scan_status",),
    "themes": ("research_themes", "theme_evidence_items", "theme_company_map_entries", "theme_research_notes"),
}

_TABLES: tuple[str, ...] = tuple(dict.fromkeys(t for tables in VERSION_GROUPS.values() for t in tables))

# Table names are fixed identifiers from VERSION_GROUPS above, never
# input, so composing them into the statement is safe.
_VERSION_SQL = " UNION ALL ".join(
    f"SELECT '{table}' AS table_name, count(*) AS row_count, "
    f"coalesce(sum((xmin::text)::bigint), 0) AS xmin_sum FROM {table}"
    for table in _TABLES
)


def read_versions(conn: psycopg.Connection) -> dict[str, str]:
    """{group: token} for every group in VERSION_GROUPS. Raises on any
    database error (the caller treats that as "version unknown")."""
    rows = conn.execute(_VERSION_SQL).fetchall()
    per_table: dict[str, str] = {}
    for row in rows:
        name = row["table_name"] if isinstance(row, dict) else row[0]
        count = row["row_count"] if isinstance(row, dict) else row[1]
        xmin_sum = row["xmin_sum"] if isinstance(row, dict) else row[2]
        per_table[name] = f"{int(count)}:{int(xmin_sum)}"
    missing = [table for table in _TABLES if table not in per_table]
    if missing:
        raise LookupError("data version read returned no row for some tables")
    return {
        group: "|".join(per_table[table] for table in tables)
        for group, tables in VERSION_GROUPS.items()
    }
