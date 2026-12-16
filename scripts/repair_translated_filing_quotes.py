"""Separate translated DART/EDINET card text from the field-table note,
in place, on the stories published before the two were stored apart.

WHY (design/EVIDENCE_RULES.md, G-C1). Until this change a DART or EDINET
filing card's excerpt was a DeepL translation, with Eeva's own sentence
"Contract value as filed: ₩…" put in front of it, and the feed labelled
the whole thing "Fact · verbatim from OpenDART filing". Neither part is
the filing's own words. The bridge now stores the translation as the
excerpt with excerpt_origin = "machine_translation", and the exact filed
figure as field_note, which the UI shows on its own line under "From
the filing's field table". Stories are insert-only (upsert_new_stories
skips an id that exists), so the rows already published keep the old
shape unless this script rewrites them.

The UI does not depend on this script to stop calling these rows
verbatim: a non-EDGAR filing with no stored origin is already labelled a
machine translation (evidence_labels.filing_excerpt_origin). What the
script fixes is the note still sitting inside the quote.

HOW. For each DART (filing-opendart) and EDINET (filing-edinet) story
with an excerpt and no stored origin or note, the excerpt is split by
filing_signal_bridge.split_legacy_field_note(): the note is recognised
only by the exact shape exact_figure_note() writes; anything else is
left whole as the quote. Then:

    excerpt         -> the translated text after the note, or NULL when
                       the excerpt was only the note
    field_note      -> the note, or NULL when there was none
    excerpt_origin  -> "machine_translation" when an excerpt remains

Nothing else on the row changes: not its headline, tier, reasons,
companies, themes, dates or link. No text is rewritten, only moved.

WHAT IS SKIPPED.
  * EDGAR stories: their excerpt is the filing's own text.
  * A story that already has an excerpt_origin or a field_note: it was
    written by the new bridge, or already repaired.
  * A story with no tier: a revision row needs one (never the case for
    a filing story, which is not published without a tier).

HISTORY IS NEVER EDITED. Each change writes its own append-only
editorial_story_revisions row (reason "repair_translated_filing_quotes")
with the old excerpt and old field note, in the same transaction as the
update. The columns are added by schema V34, and the script refuses to
run --apply below it.

    python -m scripts.repair_translated_filing_quotes
    python -m scripts.repair_translated_filing_quotes --apply

Dry run unless --apply (--dry-run says so explicitly): it prints every
row old -> new. --apply commits explicitly, then re-reads every changed
row on a fresh connection and prints it. That read-back is the evidence,
because a previous repair here reported success while its transaction
had not committed.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from src.config.settings import get_settings
from src.data_access.daily_news.filing_signal_bridge import split_legacy_field_note
from src.data_access.postgres_state_db.connection import connect
from src.models.daily_news_models import EXCERPT_ORIGIN_MACHINE_TRANSLATION

#: The translated-filing feeds (filing_signal_bridge._FEED_ID_BY_SOURCE).
TRANSLATED_FEEDS = ("filing-opendart", "filing-edinet")

REPAIR_REASON = "repair_translated_filing_quotes"
REPAIR_SOURCE = "repair_translated_filing_quotes"


@dataclass(frozen=True)
class Repair:
    story_id: str
    old_excerpt: str | None
    new_excerpt: str | None
    new_field_note: str | None
    new_origin: str | None


@dataclass(frozen=True)
class Skip:
    story_id: str
    reason: str


def plan(rows: list[dict]) -> list:
    """Repair or Skip per row. Pure: reads only the row dicts."""
    planned: list = []
    for row in rows:
        story_id = row["id"]
        if row["source_feed_id"] not in TRANSLATED_FEEDS:
            planned.append(Skip(story_id, "not a translated filing feed"))
            continue
        if row.get("excerpt_origin") is not None or row.get("field_note") is not None:
            planned.append(Skip(story_id, "already has an origin or a field note"))
            continue
        if not row.get("excerpt"):
            planned.append(Skip(story_id, "no excerpt"))
            continue
        if not row.get("materiality_tier"):
            planned.append(Skip(story_id, "no tier, so no revision row can be written"))
            continue
        note, quote = split_legacy_field_note(row["excerpt"])
        planned.append(Repair(
            story_id=story_id,
            old_excerpt=row["excerpt"],
            new_excerpt=quote,
            new_field_note=note,
            new_origin=EXCERPT_ORIGIN_MACHINE_TRANSLATION if quote else None,
        ))
    return planned


def _select_rows(conn) -> list[dict]:
    return conn.execute(
        """
        SELECT id, source_feed_id, headline, excerpt, field_note, excerpt_origin,
               materiality_tier, materiality_reasons, matched_companies_json
        FROM editorial_stories
        WHERE source_feed_id = ANY(%s) AND excerpt IS NOT NULL AND excerpt <> ''
        ORDER BY source_feed_id, id
        """,
        (list(TRANSLATED_FEEDS),),
    ).fetchall()


def _print_plan(planned: list, rows_by_id: dict[str, dict]) -> None:
    for item in planned:
        if isinstance(item, Skip):
            print(f"SKIP  {item.story_id}\n      {item.reason}")
            continue
        print(f"FIX   {item.story_id}")
        print(f"      headline    {rows_by_id[item.story_id]['headline']}  (unchanged)")
        print(f"      excerpt     {item.old_excerpt!r}")
        print(f"               -> {item.new_excerpt!r}")
        print(f"      field note  None -> {item.new_field_note!r}")
        print(f"      origin      None -> {item.new_origin!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan, write nothing (the default)")
    mode.add_argument("--apply", action="store_true", help="write the repairs")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        columns = {
            (r["table_name"], r["column_name"]) for r in conn.execute(
                """
                SELECT table_name, column_name FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name IN ('editorial_stories', 'editorial_story_revisions')
                """
            ).fetchall()
        }
        needed = {
            ("editorial_stories", "excerpt_origin"), ("editorial_stories", "field_note"),
            ("editorial_story_revisions", "old_field_note"), ("editorial_story_revisions", "old_excerpt"),
        }
        if not needed <= columns:
            print(
                "This database is below schema V34 (editorial_stories.excerpt_origin/field_note or "
                "editorial_story_revisions.old_field_note is missing). Deploy first, then re-run.",
                file=sys.stderr,
            )
            return 2

        rows = _select_rows(conn)
        rows_by_id = {row["id"]: row for row in rows}
        planned = plan(rows)
        repairs = [p for p in planned if isinstance(p, Repair)]
        print(f"selected: {len(rows)}   to repair: {len(repairs)}   skipped: {len(planned) - len(repairs)}")
        _print_plan(planned, rows_by_id)
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0

        for item in repairs:
            row = rows_by_id[item.story_id]
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json, old_headline, old_excerpt, old_field_note
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    item.story_id, now, row["materiality_tier"], row["materiality_tier"],
                    # Tier, companies, reasons and headline are not
                    # changed by this repair; written as-is so the row is
                    # complete.
                    row["matched_companies_json"], row["matched_companies_json"],
                    REPAIR_REASON, REPAIR_SOURCE,
                    row["materiality_reasons"], row["headline"], row["excerpt"], row["field_note"],
                ),
            )
            conn.execute(
                "UPDATE editorial_stories SET excerpt = %s, field_note = %s, excerpt_origin = %s WHERE id = %s",
                (item.new_excerpt, item.new_field_note, item.new_origin, item.story_id),
            )
        # Explicit, never implicit.
        conn.commit()
        print(f"committed: {len(repairs)} rows")

    print("\n--- read-back (fresh connection) ---")
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, excerpt, field_note, excerpt_origin FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            ([r.story_id for r in repairs],),
        ).fetchall()
        for r in read:
            print(f"  {r['id']}")
            print(f"      origin {r['excerpt_origin']!r}   field note {r['field_note']!r}")
            print(f"      excerpt {r['excerpt']!r}")
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(f"\n  rows read back: {len(read)}   revision rows with reason '{REPAIR_REASON}': {revisions}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
