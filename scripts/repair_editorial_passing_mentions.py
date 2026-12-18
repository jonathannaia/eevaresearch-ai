"""Remove company tags that stored editorial stories got from a passing
mention (2026-12-18).

WHY. "Micron-Apple Alliance Tests Korea's Memory Crown" (Business
Korea) was tagged Wolfspeed, from "Micron plans to lease a portion of
Wolfspeed's existing cleanroom facilities" far down a long description.
"Tightened power grid rules stall foreign, local AI data center builds"
(Korea Herald) was tagged Microsoft, from "... could move to Japan,
where Microsoft unveiled a $10 billion AI investment plan in April" in
its second sentence. Both were High. The action-language route of
editorial_admission._admission_attributed_companies() works on the
distance between a company and a verb, anywhere in the text, so an
example, a comparison or background counted as the story's subject.

THE RULE (editorial_admission.py, the lede rule). A company the
headline does not name is attributed only when the lede names it too:
the description's opening sentences, at least 150 characters. This is
the same approach as PR 174's headline-actor veto: the headline and the
lede are where a newsroom says whose story it is.

WHICH TAGS. editorial_admission.companies_named_in_passing on the
stored headline and excerpt. The stored excerpt is the opening of the
description, cut at a sentence end, so it holds the lede unless the
first sentences run past it. Then the rule cannot be checked from what
is stored:
  * a company the visible part names is kept;
  * otherwise the tag is listed "[KEPT: lede not fully stored]" and kept,
    unless the story is in LEDE_CHECKED_BY_HAND below, whose full lede
    was read from the publisher's live feed.

It only removes tags. It never adds one, and never changes a tier,
theme, headline or anything else. A story can be left with no company.

HISTORY IS NEVER EDITED. Each change writes an editorial_story_revisions
row (reason "repair_editorial_passing_mentions") with the old and new
companies, in the same transaction as the update.

SKIPPED and listed "[SKIPPED: no stored tier]", never written: a story
with no stored tier (editorial_story_revisions.new_tier is NOT NULL).

    python -m scripts.repair_editorial_passing_mentions
    python -m scripts.repair_editorial_passing_mentions --apply

Dry run unless --apply: prints every story that loses a tag. --apply
commits explicitly, guards each update on the stored company list (a row
changed since it was read aborts the run, nothing written), then re-reads
the rows on a fresh connection.

Prints story ids, publishers, headlines and company names only: never a
connection string, credential or exception text.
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
from src.data_access.daily_news.editorial_admission import (
    LEDE_MIN_CHARS,
    _sentences,
    companies_named_in_passing,
    lede,
)
from src.data_access.daily_news.editorial_matching import company_mention_spans
from src.data_access.postgres_state_db.connection import connect

REPAIR_REASON = "repair_editorial_passing_mentions"
REPAIR_SOURCE = "passing_mention_repair"
FILING_STORY_PREFIX = "filing:"
NO_STORED_TIER = "[SKIPPED: no stored tier]"
LEDE_NOT_STORED = "[KEPT: lede not fully stored]"

#: Stories whose stored excerpt stops before the end of the lede, read in
#: full from the publisher's feed on 2026-12-18. Story id -> where.
#: editorial-8014229af91af255: the stored excerpt is "Micron to build a
#: $25 billion U.S." (cut at the abbreviation); the feed's description
#: continues "HBM production facility, making Memory supply-chain
#: cooperation worth of $8.5 billion with Apple Following its official
#: announcement ... Micron Technology ... worth $8.5 billion." Wolfspeed
#: first appears thirteen paragraphs later.
LEDE_CHECKED_BY_HAND: dict[str, str] = {
    "editorial-8014229af91af255": "https://www.businesskorea.co.kr/rss/gns_S1N17.xml",
}
_TERMINAL = ('.', '!', '?', '"', '”', '’', ')')


def lede_fully_stored(excerpt: str | None) -> bool:
    """True when the stored excerpt holds the whole lede: the opening
    sentences reach LEDE_MIN_CHARS and end at a sentence end inside the
    excerpt. Pure."""
    sentences = _sentences(excerpt or "")
    opening = ""
    for index, sentence in enumerate(sentences):
        opening = f"{opening} {sentence}".strip()
        if len(opening) >= LEDE_MIN_CHARS:
            return index < len(sentences) - 1 or (excerpt or "").rstrip().endswith(_TERMINAL)
    return False


@dataclass(frozen=True)
class TagRemoval:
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

    @property
    def writable(self) -> bool:
        return bool(self.tier)


@dataclass(frozen=True)
class KeptUnchecked:
    story_id: str
    headline: str
    companies: tuple[str, ...]


def plan(rows: list[dict]) -> tuple[list[TagRemoval], list[KeptUnchecked]]:
    """The tags the lede rule removes, and those it cannot check from
    the stored text and keeps. Pure."""
    removals: list[TagRemoval] = []
    unchecked: list[KeptUnchecked] = []
    for row in rows:
        if row["id"].startswith(FILING_STORY_PREFIX):
            continue
        companies = tuple(json.loads(row["matched_companies_json"] or "[]"))
        if not companies:
            continue
        passing = companies_named_in_passing(row["headline"], row["excerpt"], companies)
        if not passing:
            continue
        if not lede_fully_stored(row["excerpt"]) and row["id"] not in LEDE_CHECKED_BY_HAND:
            # The visible part of the lede does not name these; the rest
            # of it is not stored, so they are kept.
            opening = lede(row["excerpt"])
            kept = tuple(c for c in passing if not company_mention_spans(opening, c))
            unchecked.append(KeptUnchecked(row["id"], row["headline"], kept))
            continue
        removals.append(TagRemoval(
            story_id=row["id"], publisher=row["publisher"], headline=row["headline"],
            tier=row.get("materiality_tier"), old_companies=companies, removed=passing,
            old_companies_json=row["matched_companies_json"], old_reasons_json=row.get("materiality_reasons"),
        ))
    return removals, unchecked


_SELECT = """
    SELECT id, publisher, headline, excerpt, matched_companies_json,
           materiality_tier, materiality_reasons
    FROM editorial_stories
    WHERE id NOT LIKE %s AND matched_companies_json IS NOT NULL AND matched_companies_json <> '[]'
    ORDER BY published_at, id
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the removals. Without this the run is read-only.")
    args = parser.parse_args(argv)

    dsn = get_settings().state_db_url
    if not dsn or not str(dsn).strip():
        print("EDGE_STATE_DB_URL is not configured. Refusing to run.", file=sys.stderr)
        return 2

    now = datetime.now(timezone.utc).isoformat()
    with connect(dsn) as conn:
        rows = [dict(r) for r in conn.execute(_SELECT, [FILING_STORY_PREFIX + "%"]).fetchall()]
        removals, unchecked = plan(rows)
        writable = [r for r in removals if r.writable]
        skipped = [r for r in removals if not r.writable]
        tags = sum(len(r.removed) for r in writable)
        print(
            f"stories with company tags: {len(rows)}   stories that lose a tag: {len(writable)} "
            f"({tags} tags)   skipped: {len(skipped)}   kept, lede not fully stored: {len(unchecked)}"
        )
        for r in removals:
            note = "" if r.writable else f"   {NO_STORED_TIER}"
            print(f"  {r.story_id}  [{r.tier or 'no tier'}]  {r.publisher}{note}")
            print(f"      {r.headline}")
            print(f"      companies: {list(r.old_companies)} -> {list(r.new_companies)}")
        for u in unchecked:
            print(f"  {u.story_id}  {LEDE_NOT_STORED}  {list(u.companies)}")
            print(f"      {u.headline}")
        if not args.apply:
            print("DRY RUN - nothing written. Re-run with --apply.")
            return 0
        if not writable:
            print("nothing to apply.")
            return 0

        for r in writable:
            conn.execute(
                """
                INSERT INTO editorial_story_revisions (
                    story_id, revised_at, old_tier, new_tier,
                    old_companies_json, new_companies_json, reason, revision_source,
                    old_reasons_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    r.story_id, now, r.tier, r.tier, r.old_companies_json, json.dumps(list(r.new_companies)),
                    REPAIR_REASON, REPAIR_SOURCE, r.old_reasons_json,
                ),
            )
            updated = conn.execute(
                "UPDATE editorial_stories SET matched_companies_json = %s WHERE id = %s AND matched_companies_json = %s",
                (json.dumps(list(r.new_companies)), r.story_id, r.old_companies_json),
            )
            if updated.rowcount != 1:
                conn.rollback()
                print(f"story {r.story_id} changed since it was read; nothing written.", file=sys.stderr)
                return 1
        conn.commit()
        print(f"committed: {len(writable)} stories, {tags} tags removed")

    print("\n--- read-back (fresh connection) ---")
    expected = {r.story_id: list(r.new_companies) for r in writable}
    with psycopg.connect(dsn, row_factory=dict_row) as verify:
        read = verify.execute(
            "SELECT id, matched_companies_json FROM editorial_stories WHERE id = ANY(%s) ORDER BY id",
            (list(expected),),
        ).fetchall()
        mismatched = [r["id"] for r in read if json.loads(r["matched_companies_json"]) != expected[r["id"]]]
        revisions = verify.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (REPAIR_REASON,)
        ).fetchone()["n"]
        print(
            f"  rows read back: {len(read)}   as planned: {len(read) - len(mismatched)}   "
            f"not as planned: {len(mismatched)}   revision rows with reason '{REPAIR_REASON}': {revisions}"
        )
        for story_id in mismatched:
            print(f"  NOT AS PLANNED  {story_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
