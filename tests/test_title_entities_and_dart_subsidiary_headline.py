"""Two small fixes (2026-12-18): HTML entities left in a feed title, and
the "(subsidiary)" qualifier on a DART parent's report of a subsidiary's
event."""
from __future__ import annotations

import feedparser
import pytest

from src.data_access.daily_news import rss_atom_client
from src.data_access.daily_news.filing_event_headline import dart_fallback_headline


# --- (a) entities -------------------------------------------------------------

_DOUBLE_ESCAPED_FEED = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Samsung&amp;apos;s Exynos 2700 enters mass production</title><link>https://example.com/a</link></item>
<item><title>Samsung&amp;apos;s 2027 memory output &amp;amp; capex</title><link>https://example.com/b</link></item>
<item><title>AT&amp;T and SK Hynix</title><link>https://example.com/c</link></item>
</channel></rss>"""


def test_feedparser_leaves_the_second_escape_in_the_title():
    titles = [entry.title for entry in feedparser.parse(_DOUBLE_ESCAPED_FEED).entries]
    assert titles[0] == "Samsung&apos;s Exynos 2700 enters mass production"


def test_raw_entries_carry_the_publishers_own_words():
    entries = [rss_atom_client._to_raw_entry(e) for e in feedparser.parse(_DOUBLE_ESCAPED_FEED).entries]
    assert [e.title for e in entries] == [
        "Samsung's Exynos 2700 enters mass production",
        "Samsung's 2027 memory output & capex",
        "AT&T and SK Hynix",
    ]


@pytest.mark.parametrize("raw, expected", [
    ("Samsung&apos;s Exynos", "Samsung's Exynos"),
    ("R&amp;D spending", "R&D spending"),
    ("&quot;HBM4&quot; ramps", '"HBM4" ramps'),
    ("Plain title", "Plain title"),
    ("  spaced \n title ", "spaced title"),
    (None, ""),
])
def test_decode_title_entities(raw, expected):
    assert rss_atom_client.decode_title_entities(raw) == expected


def test_decoded_once_only():
    # "&amp;amp;" is the text "&amp;" escaped once; it is not decoded twice.
    assert rss_atom_client.decode_title_entities("A &amp;amp; B") == "A &amp; B"


# --- (b) DART subsidiary ------------------------------------------------------

@pytest.mark.parametrize("title, expected", [
    # Production: filing:OpenDART / DART:00126380:20261209800011.
    ("유상증자결정(종속회사의주요경영사항)              ",
     "Samsung Electronics — Capital Raise or Dividend Decision (subsidiary)"),
    ("유상증자결정(자회사의 주요경영사항)",
     "Samsung Electronics — Capital Raise or Dividend Decision (subsidiary)"),
    ("[기재정정]유상증자결정(종속회사의주요경영사항)",
     "Samsung Electronics — Capital Raise or Dividend Decision (correction, subsidiary)"),
    ("유상증자결정", "Samsung Electronics — Capital Raise or Dividend Decision"),
])
def test_a_subsidiarys_event_is_labelled(title, expected):
    result = dart_fallback_headline(
        company="Samsung Electronics", source_name="OpenDART / DART", category="financing", report_title=title,
    )
    assert result.headline == expected
