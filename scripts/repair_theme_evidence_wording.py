"""Reword the published Japan buyback thesis so no analyst text reads as
a quotation, and every ratio Eeva computed says so.

WHY (design/EVIDENCE_RULES.md, G-C2). The thesis "Japan semiconductor
supply chain: buybacks alongside AI-driven capacity investment" was
written by hand from Japanese EDINET filings (scripts/create_theme.py).
Six of its evidence items put an English rendering of the Japanese text
in quotation marks, so it read as the filing's own words; it is Eeva's
rendering. Seven figures (percent of a buyback cap used, return as a
share of free cash flow, the capex increase) and one comparison were
computed by Eeva from the filings, and nothing said so. One more
comparison, Shin-Etsu's "largest buyback relative to its own segment's
forward capex plan of the four", is contradicted by the thesis's own
figures (Kioxia ¥800bn against a ¥450bn plan, 1.78x; Shin-Etsu ¥250bn
against ¥176bn, 1.42x), so it is removed. The page also headed each
item "Observed:", which the UI now replaces with "Analyst note · Eeva's
reading of the filing, not a quotation".

CURRENCY. Every company in this thesis is Japanese, so every figure is
in yen. The dry run counts any "₩" in the thesis's rows and the plan
corrects it to "¥" (JAPAN_THEME_TITLES). None was found on 2026-12-16.

HOW. REWRITES below is the whole change: for each (table, column,
old text, new text) the script replaces that exact old text, wherever
it stands once in a row of the published themes. The quotation marks
come out and the sentence says it is Eeva's rendering; a computed
figure gains "(Eeva's calculation, unverified)". No figure, date,
document id or direction changes. scripts/create_theme.py carries the
same new wording, and tests/test_theme_evidence_wording.py checks the
two agree.

    python -m scripts.repair_theme_evidence_wording
    python -m scripts.repair_theme_evidence_wording --apply

Dry run unless --apply: it prints every row old -> new. --apply updates
each row only where its text is still exactly the old text (compare and
set), commits explicitly, then re-reads every changed row on a fresh
connection and prints it. The theme tables have no revision table, so
keep the dry-run output: it is the record of the old text (which is
also in git, in scripts/create_theme.py before this change).
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.postgres_state_db.connection import connect

RENDERING = "in Eeva's English rendering (not a quotation)"
UNVERIFIED = "Eeva's calculation, unverified"
UNVERIFIED_COMPARISON = "Eeva's comparison, unverified"

#: (table, column, old text, new text). Each old text is copied from
#: the published rows (read 2026-12-16) and must occur exactly once in
#: the row it changes.
REWRITES: tuple[tuple[str, str, str, str], ...] = (
    # --- English renderings of Japanese filings: no quotation marks ---
    (
        "theme_evidence_items", "fact",
        'MD&A: "AI server demand from data centers drove growth of the entire semiconductor [equipment] '
        'market... capex for generative-AI-use semiconductors grew notably."',
        f"MD&A, {RENDERING}: AI server demand from data centers drove growth of the entire semiconductor "
        "[equipment] market... capex for generative-AI-use semiconductors grew notably.",
    ),
    (
        "theme_evidence_items", "fact",
        'MD&A: "The AI-related [semiconductor] segment continued brisk... [we] grew sales of silicon wafers, '
        'photoresist, and mask blanks into that strong market."',
        f"MD&A, {RENDERING}: The AI-related [semiconductor] segment continued brisk... [we] grew sales of "
        "silicon wafers, photoresist, and mask blanks into that strong market.",
    ),
    (
        "theme_evidence_items", "fact",
        'explicitly "expanding production capacity in preparation for increasing memory demand."',
        f"described, {RENDERING}, as expanding production capacity in preparation for increasing memory demand.",
    ),
    (
        "theme_evidence_items", "fact",
        '§事業の状況: "Data-center flash memory demand... is accelerating due to growth in AI training-server '
        'and AI inference-server demand, and is expected to keep growing, centered on AI inference servers."',
        f"§事業の状況, {RENDERING}: Data-center flash memory demand... is accelerating due to growth in AI "
        "training-server and AI inference-server demand, and is expected to keep growing, centered on AI "
        "inference servers.",
    ),
    (
        "theme_evidence_items", "fact",
        '§配当政策: "After considering liquidity and future growth investment, [we] plan to use the resulting '
        'surplus cumulative free cash flow for further growth investment and shareholder returns."',
        f"§配当政策, {RENDERING}: After considering liquidity and future growth investment, [we] plan to use "
        "the resulting surplus cumulative free cash flow for further growth investment and shareholder returns.",
    ),
    (
        "theme_evidence_items", "fact",
        'MD&A: "Due to the increase in electronic components mounted in AI servers and peripheral equipment, '
        'data-center-related demand expanded."',
        f"MD&A, {RENDERING}: Due to the increase in electronic components mounted in AI servers and peripheral "
        "equipment, data-center-related demand expanded.",
    ),
    # --- figures Eeva computed ---
    (
        "theme_evidence_items", "fact",
        "(~100% of yen cap in ~2 months).",
        f"(~100% of yen cap in ~2 months: {UNVERIFIED}).",
    ),
    (
        "theme_evidence_items", "fact",
        "shareholder return ¥421.6bn = 97% of FCF, after",
        f"shareholder return ¥421.6bn (97% of FCF: {UNVERIFIED}), after",
    ),
    (
        "theme_evidence_items", "fact",
        "~100% of yen cap reached by 2026-08.",
        f"~100% of yen cap reached by 2026-08 ({UNVERIFIED}).",
    ),
    (
        "theme_evidence_items", "fact",
        "~54% of shares / ~100% of yen cap reached in the first 6 trading days.",
        f"~54% of shares / ~100% of yen cap reached in the first 6 trading days ({UNVERIFIED}).",
    ),
    (
        "theme_evidence_items", "fact",
        "~59% planned increase over FY2026.",
        f"~59% planned increase over FY2026 ({UNVERIFIED}).",
    ),
    (
        "theme_evidence_items", "fact",
        "only ~40% of yen cap reached by 2026-08 — the slowest",
        f"only ~40% of yen cap reached by 2026-08 ({UNVERIFIED}) — the slowest",
    ),
    (
        "theme_evidence_items", "relevance",
        "smallest buyback-to-capex ratio of the four.",
        f"smallest buyback-to-capex ratio of the four ({UNVERIFIED_COMPARISON}).",
    ),
    (
        # Removed, not marked: contradicted by the thesis's own figures.
        "theme_company_map_entries", "note",
        "Semiconductor materials (silicon wafers, photoresist); largest buyback relative to its own segment's "
        "forward capex plan of the four.",
        "Semiconductor materials (silicon wafers, photoresist).",
    ),
    (
        "theme_company_map_entries", "note",
        "largest planned capex increase (+59%) of the four.",
        f"largest planned capex increase (+59%: {UNVERIFIED}) of the four.",
    ),
    (
        "research_themes", "what_to_watch_next",
        "(guided +59% YoY)",
        f"(+59% on the FY2026 actual: {UNVERIFIED})",
    ),
    (
        "research_themes", "what_to_watch_next",
        "already ~100% yen-committed after 6 trading days.",
        f"already ~100% yen-committed after 6 trading days ({UNVERIFIED}).",
    ),
)

_ID_COLUMN = {"research_themes": "id", "theme_evidence_items": "id", "theme_company_map_entries": "id"}

#: Theses whose companies are all Japanese: every figure is in yen.
JAPAN_THEME_TITLES = frozenset({
    "Japan semiconductor supply chain: buybacks alongside AI-driven capacity investment",
})
WON, YEN = "₩", "¥"


@dataclass(frozen=True)
class Change:
    table: str
    column: str
    row_id: str
    old_text: str
    new_text: str


def rewrite(table: str, column: str, text: str) -> str:
    """Apply every rewrite for (table, column) whose old text is in
    `text`. Pure. An old text that occurs more than once is ambiguous:
    raise rather than guess."""
    for rw_table, rw_column, old, new in REWRITES:
        if (rw_table, rw_column) != (table, column) or old not in text:
            continue
        if text.count(old) != 1:
            raise ValueError(f"{table}.{column}: rewrite text occurs {text.count(old)} times")
        text = text.replace(old, new)
    return text


def plan(
    rows_by_field: dict[tuple[str, str], list[dict]],
    yen_theme_ids: frozenset[str] = frozenset(),
) -> list[Change]:
    """One Change per row whose text a rewrite changes, or that holds a
    "₩" in a thesis whose figures are all yen. Pure."""
    changes: list[Change] = []
    for (table, column), rows in rows_by_field.items():
        for row in rows:
            old = row[column]
            if not old:
                continue
            new = rewrite(table, column, old)
            if row.get("theme_id") in yen_theme_ids:
                new = new.replace(WON, YEN)
            if new != old:
                changes.append(Change(table, column, row["id"], old, new))
    return changes


def unmatched_rewrites(changes: list[Change]) -> list[str]:
    """Old texts that matched no row: printed, so a partial match is
    seen before --apply rather than after."""
    return [
        old for table, column, old, _ in REWRITES
        if not any(c.table == table and c.column == column and old in c.old_text for c in changes)
    ]


#: Every text column of research_themes a reader sees. Only REWRITES'
#: columns are rewritten; all of them are checked for "₩".
_THEME_TEXT_COLUMNS = (
    "title", "key_question", "hypothesis", "working_thesis", "why_it_matters",
    "what_could_change_the_view", "what_to_watch_next", "what_eeva_tested",
)


def _select(conn) -> dict[tuple[str, str], list[dict]]:
    published = "SELECT id FROM research_themes WHERE visibility = 'published'"
    selected = {
        ("research_themes", column): conn.execute(
            f"SELECT id, id AS theme_id, {column} FROM research_themes WHERE id IN ({published}) ORDER BY id"
        ).fetchall()
        for column in _THEME_TEXT_COLUMNS
    }
    for table, column in (
        ("theme_evidence_items", "fact"), ("theme_evidence_items", "relevance"),
        ("theme_company_map_entries", "note"),
    ):
        selected[(table, column)] = conn.execute(
            f"SELECT id, theme_id, {column} FROM {table} WHERE theme_id IN ({published}) ORDER BY id"
        ).fetchall()
    return selected


def _yen_theme_ids(conn) -> frozenset[str]:
    return frozenset(row["id"] for row in conn.execute(
        "SELECT id FROM research_themes WHERE title = ANY(%s)", (sorted(JAPAN_THEME_TITLES),),
    ).fetchall())


def won_in(rows_by_field: dict[tuple[str, str], list[dict]], theme_ids: frozenset[str]) -> int:
    """How many rows of these theses hold a "₩". Pure."""
    return sum(
        WON in (row[column] or "")
        for (_table, column), rows in rows_by_field.items() for row in rows
        if row.get("theme_id") in theme_ids
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="write the changes")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    with connect(dsn) as conn:
        selected = _select(conn)
        yen_themes = _yen_theme_ids(conn)
        print(f"currency check: Japan theses {len(yen_themes)}, rows holding '{WON}': {won_in(selected, yen_themes)}"
              f" (each is corrected to '{YEN}' below)")
        changes = plan(selected, yen_themes)
        print(f"rows to change: {len(changes)}")
        for change in changes:
            print(f"FIX   {change.table}.{change.column}  {change.row_id}")
            print(f"      {change.old_text!r}")
            print(f"   -> {change.new_text!r}")
        if not changes:
            print("Nothing to change: no published row holds any of the old texts (already applied?).")
            return 0
        missing = unmatched_rewrites(changes)
        for old in missing:
            print(f"NOT FOUND  {old!r}")
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if missing:
            print("Some rewrites matched no published row. Refusing to apply part of the change.", file=sys.stderr)
            return 1

        for change in changes:
            id_column = _ID_COLUMN[change.table]
            updated = conn.execute(
                f"UPDATE {change.table} SET {change.column} = %s WHERE {id_column} = %s AND {change.column} = %s",
                (change.new_text, change.row_id, change.old_text),
            ).rowcount
            if updated != 1:
                conn.rollback()
                print(f"{change.table} {change.row_id} changed since it was read. Nothing written.", file=sys.stderr)
                return 1
        # Explicit, never implicit.
        conn.commit()
        print(f"committed: {len(changes)} rows")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        mismatched = 0
        for change in changes:
            row = verify.execute(
                f"SELECT {change.column} AS text FROM {change.table} WHERE id = %s", (change.row_id,)
            ).fetchone()
            ok = row is not None and row["text"] == change.new_text
            mismatched += not ok
            print(f"  {'ok ' if ok else 'BAD'} {change.table}.{change.column}  {change.row_id}")
            print(f"      {row['text'] if row else None!r}")
        print(f"\n  rows read back: {len(changes)}   not as written: {mismatched}")
    return 0 if not mismatched else 1


if __name__ == "__main__":
    raise SystemExit(main())
