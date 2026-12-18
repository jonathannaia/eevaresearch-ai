"""scripts/repair_title_entities.py: the plan it makes for stored
headlines that carry HTML entities, in editorial_stories and
daily_news_stories (2026-12-18)."""
from __future__ import annotations

import re

import feedparser

from scripts import repair_title_entities as repair
from src.data_access.daily_news import rss_atom_client


def _row(story_id: str, headline: str) -> dict:
    return {"id": story_id, "headline": headline}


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
