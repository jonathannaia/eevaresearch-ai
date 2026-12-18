"""scripts/repair_title_entities.py: the plan it makes for stored
headlines that carry HTML entities, in editorial_stories and
daily_news_stories (2026-12-18)."""
from __future__ import annotations

import re

import feedparser

from scripts import repair_title_entities as repair
from src.data_access.daily_news import rss_atom_client


def _row(story_id: str, headline: str, tier: str | None = "Background") -> dict:
    return {"id": story_id, "headline": headline, "materiality_tier": tier}


def test_editorial_headlines_decode_once():
    rows = [
        _row("editorial-e585a85a1f9f1b6b", "Samsung&apos;s 2027 memory output already 80% booked: KB Securities"),
        _row("editorial-14b889ca71e455e5", "AT&amp;T expands fiber purchasing deal with Corning"),
        _row("editorial-0c97b5cc0c65c32b", "&#8216;Xbox is not for sale&#8217; says Microsoft&#8217;s gaming chief"),
        _row("editorial-5b28a4007b3c2f16", "LG Electronics&apos; AI cooling orders hit W3tr as Q3 profit rises"),
    ]
    assert [c.new_headline for c in repair.plan(rows, table=repair.EDITORIAL)] == [
        "Samsung's 2027 memory output already 80% booked: KB Securities",
        "AT&T expands fiber purchasing deal with Corning",
        "\u2018Xbox is not for sale\u2019 says Microsoft\u2019s gaming chief",
        "LG Electronics' AI cooling orders hit W3tr as Q3 profit rises",
    ]


#: The five daily_news_stories rows production holds (2026-12-18).
_L3HARRIS = {
    "newsitem-l3harris-technologies,-inc-729389690d696e31": (
        "Powering America&#039;s Most Advanced Submarines",
        "Powering America's Most Advanced Submarines",
    ),
    "newsitem-l3harris-technologies,-inc-7341b507e21a7a76": (
        "Staying Below the Threat: Why Undersea Autonomy is Australia&#039;s Next Strategic Edge",
        "Staying Below the Threat: Why Undersea Autonomy is Australia's Next Strategic Edge",
    ),
    "newsitem-l3harris-technologies,-inc-7c083cb3f6ecac9d": (
        "Strengthening Australia&#039;s Maritime Capability: L3Harris at the Forefront",
        "Strengthening Australia's Maritime Capability: L3Harris at the Forefront",
    ),
    "newsitem-l3harris-technologies,-inc-7f4630fba4790cc0": (
        "L3Harris Appoints Dave Zack President of Space &amp; Mission Systems",
        "L3Harris Appoints Dave Zack President of Space & Mission Systems",
    ),
    "newsitem-l3harris-technologies,-inc-f39096688863ecae": (
        "Mission-Ready ISR for Australia&#039;s Unique Operating Environment",
        "Mission-Ready ISR for Australia's Unique Operating Environment",
    ),
}


def test_the_five_l3harris_daily_news_headlines_decode():
    rows = [_row(story_id, old) for story_id, (old, _new) in _L3HARRIS.items()]
    changes = repair.plan(rows, table=repair.DAILY_NEWS)
    assert {c.story_id: c.new_headline for c in changes} == {k: new for k, (_old, new) in _L3HARRIS.items()}
    assert {c.table for c in changes} == {repair.DAILY_NEWS}


def test_the_daily_news_audit_detail_keeps_the_old_headline():
    assert repair.audit_detail("A&#039;s") == "repair_title_entities:old_headline:A&#039;s"


def test_the_issuer_lane_decodes_at_ingestion():
    # L3Harris' newsroom RSS escapes its apostrophes twice; the issuer
    # lane's headline is the RawFeedEntry title (daily_news_pipeline),
    # read by the same _to_raw_entry as the editorial lane.
    feed = """<?xml version="1.0"?><rss version="2.0"><channel><title>L3Harris Technologies</title>
<item><title>Powering America&amp;#039;s Most Advanced Submarines</title><link>https://www.l3harris.com/a</link></item>
</channel></rss>"""
    (entry,) = [rss_atom_client._to_raw_entry(e) for e in feedparser.parse(feed).entries]
    assert entry.title == "Powering America's Most Advanced Submarines"


def test_a_doubly_escaped_title_is_decoded_only_once():
    (change,) = repair.plan([_row("editorial-x", "R&amp;amp;D spending")], table=repair.EDITORIAL)
    assert change.new_headline == "R&amp;D spending"


def test_filing_stories_and_plain_ampersands_are_left_alone():
    rows = [
        _row("filing:EDINET:E01955:S100ZP3N", "A &amp; B"),
        _row("editorial-y", "AT&T and R&D"),
        _row("editorial-z", "Already decoded: Samsung's"),
    ]
    assert repair.plan(rows, table=repair.EDITORIAL) == []
    assert repair.plan([_row("newsitem-x", "AT&T and R&D")], table=repair.DAILY_NEWS) == []


def test_the_python_pattern_is_a_valid_postgres_regex_shape():
    # The same string is sent to Postgres "~": no Python-only syntax.
    assert "(?" not in repair.ENTITY_PATTERN and "\\d" not in repair.ENTITY_PATTERN
    assert re.search(repair.ENTITY_PATTERN, "x &#x27; y")


def test_an_untiered_editorial_story_is_planned_but_never_written():
    # editorial-08164e1942cb2cae has no stored tier in production; the
    # first --apply failed on it (new_tier is NOT NULL) and rolled back.
    rows = [
        _row("editorial-08164e1942cb2cae",
             "S. Korea&apos;s 2 major chipmakers reject KEPCO&apos;s proposal to prepay 5 yrs of electricity bills",
             tier=None),
        _row("editorial-e585a85a1f9f1b6b", "Samsung&apos;s 2027 memory output already 80% booked: KB Securities"),
    ]
    planned = repair.plan(rows, table=repair.EDITORIAL)
    assert [c.story_id for c in planned] == ["editorial-08164e1942cb2cae", "editorial-e585a85a1f9f1b6b"]
    untiered, tiered = planned
    assert untiered.new_headline.startswith("S. Korea's 2 major chipmakers reject KEPCO's")
    assert not untiered.writable
    assert tiered.writable and tiered.tier == "Background"


def test_an_empty_tier_is_untiered_too():
    (change,) = repair.plan([_row("editorial-x", "A&apos;s", tier="")], table=repair.EDITORIAL)
    assert not change.writable


def test_daily_news_rows_are_never_skipped_for_a_tier():
    # Their audit row (daily_news_state_transitions) has no tier column.
    (change,) = repair.plan([{"id": "newsitem-x", "headline": "A&#039;s"}], table=repair.DAILY_NEWS)
    assert change.writable and change.tier is None


class _Result:
    def __init__(self, rows=None, rowcount=1):
        self._rows, self.rowcount = rows or [], rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class _FakeConnection:
    """Answers the script's SELECTs from fixed rows and records every
    write, so --apply can be checked without a database."""

    def __init__(self, editorial, daily):
        self.editorial, self.daily, self.writes, self.committed = editorial, daily, [], False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        text = " ".join(sql.split())
        if text.startswith(("INSERT", "UPDATE")):
            self.writes.append((text, params))
            return _Result()
        if "information_schema.columns" in text:
            return _Result([{"n": 1}])
        if "FROM editorial_stories WHERE id NOT LIKE" in text and "count(*)" not in text:
            return _Result(self.editorial)
        if "FROM daily_news_stories WHERE headline" in text and "count(*)" not in text:
            return _Result(self.daily)
        if "count(*)" in text:
            return _Result([{"n": 0}])
        return _Result([])

    def commit(self):
        self.committed = True

    def rollback(self):
        raise AssertionError("rolled back")


def test_apply_writes_no_revision_row_for_an_untiered_story(monkeypatch, capsys):
    editorial = [
        {"id": "editorial-08164e1942cb2cae", "headline": "Korea&apos;s chipmakers", "materiality_tier": None,
         "materiality_reasons": "[]", "matched_companies_json": "[]"},
        {"id": "editorial-e585a85a1f9f1b6b", "headline": "Samsung&apos;s output", "materiality_tier": "Watchlist",
         "materiality_reasons": "[]", "matched_companies_json": "[]"},
    ]
    daily = [{"id": "newsitem-l3", "headline": "America&#039;s Submarines", "status": "Published", "version": 1}]
    conn = _FakeConnection(editorial, daily)
    monkeypatch.setattr(repair, "get_settings", lambda: type("S", (), {"state_db_url": "postgresql://test"})())
    monkeypatch.setattr(repair, "connect", lambda dsn: conn)
    monkeypatch.setattr(repair.psycopg, "connect", lambda dsn, row_factory=None: conn)

    assert repair.main(["--apply"]) == 0
    assert conn.committed
    revisions = [p for sql, p in conn.writes if sql.startswith("INSERT INTO editorial_story_revisions")]
    assert [p[0] for p in revisions] == ["editorial-e585a85a1f9f1b6b"]
    assert all(p[3] for p in revisions)  # new_tier is never NULL
    updated = [p for sql, p in conn.writes if sql.startswith("UPDATE")]
    assert {p[0] for p in updated} == {"Samsung's output", "America's Submarines"}
    out = capsys.readouterr().out
    assert "editorial-08164e1942cb2cae   [SKIPPED: no stored tier]" in out
    assert "skipped: 1" in out
