"""Feed filtering: tier, source, theme, region (UI redesign item 2).

The rules worth protecting are the ones about what filtering must NOT
do: never widen the feed past what each lane admitted, never hide an
item because our own derivation failed, and never reorder.
"""
from __future__ import annotations

from src.logic import feed_filters as F


class _News:
    def __init__(self, company="NVIDIA", theme="ai-buildout"):
        self.company_name, self.theme_slug = company, theme


class _Editorial:
    def __init__(self, feed_id="filing-opendart", companies=("Samsung Electronics",), themes=("memory",)):
        self.source_feed_id, self.matched_companies, self.matched_themes = feed_id, companies, themes


def _pairs():
    return [
        ("issuer", _News()),
        ("editorial", _Editorial()),
        ("editorial", _Editorial(feed_id="filing-sec-edgar", companies=("NVIDIA",), themes=("ai-buildout",))),
        ("editorial", _Editorial(feed_id="market-news", companies=("Unlisted Co",), themes=())),
    ]


def test_no_filter_set_returns_everything_unchanged():
    items = _pairs()
    assert F.apply_feed_filters(items, F.FeedFilters()) == items
    assert F.FeedFilters().is_narrowing is False


def test_filtering_preserves_the_order_the_merge_decided():
    items = _pairs() * 2
    out = F.apply_feed_filters(items, F.FeedFilters(region="United States"))
    assert out == [p for p in items if p in out]


def test_source_separates_the_filing_lanes_from_news():
    items = _pairs()
    assert F.source_label(*items[0]) == F.NEWS_SOURCE_LABEL
    assert F.source_label(*items[1]) == "OpenDART / DART"
    assert F.source_label(*items[2]) == "SEC EDGAR"
    # A non-filing feed id is news, named by lane rather than publisher.
    assert F.source_label(*items[3]) == F.NEWS_SOURCE_LABEL
    assert len(F.apply_feed_filters(items, F.FeedFilters(source="OpenDART / DART"))) == 1


def test_theme_matches_either_lane_s_own_field():
    items = _pairs()
    assert F.themes_of(*items[0]) == ("ai-buildout",)      # issuer: theme_slug
    assert F.themes_of(*items[1]) == ("memory",)           # editorial: matched_themes
    out = F.apply_feed_filters(items, F.FeedFilters(theme="ai-buildout"))
    assert len(out) == 2


def test_region_comes_from_the_registry_not_from_the_story():
    items = _pairs()
    assert F.regions_of(*items[0]) == ("United States",)
    assert F.regions_of(*items[1]) == ("South Korea",)
    assert F.apply_feed_filters(items, F.FeedFilters(region="South Korea")) == [items[1]]


def test_an_untracked_company_has_no_region_and_is_not_assigned_one():
    """News about a company we do not track is a real case. It must not
    be given a region by guesswork."""
    assert F.regions_of("editorial", _Editorial(companies=("Unlisted Co",))) == ()


def test_an_unclassifiable_item_still_shows_under_all():
    """A gap in our own derivation must not hide a real filing: only an
    explicit choice narrows. Otherwise "nothing matched" and "we could
    not classify it" look identical to the reader."""
    orphan = ("editorial", _Editorial(feed_id="market-news", companies=("Unlisted Co",), themes=()))
    assert F.matches(*orphan, F.FeedFilters()) is True
    assert F.matches(*orphan, F.FeedFilters(theme="memory")) is False
    assert F.matches(*orphan, F.FeedFilters(region="Japan")) is False


def test_the_dimensions_are_independent_and_combine():
    items = _pairs()
    both = F.FeedFilters(source="SEC EDGAR", region="United States")
    assert len(F.apply_feed_filters(items, both)) == 1
    contradictory = F.FeedFilters(source="SEC EDGAR", region="South Korea")
    assert F.apply_feed_filters(items, contradictory) == []


def test_options_offer_only_values_actually_present():
    """Offering a source with nothing behind it invites a reader to
    select it and conclude the feed is broken."""
    items = _pairs()
    sources = F.available_sources(items)
    assert sources[0] == F.ALL
    assert "EDINET" not in sources, "EDINET is absent from these items"
    assert set(sources[1:]) == {"News", "OpenDART / DART", "SEC EDGAR"}

    regions = F.available_regions(items)
    assert regions[0] == F.ALL and set(regions[1:]) == {"United States", "South Korea"}

    themes = F.available_themes(items)
    assert themes[0] == (F.ALL, F.ALL)
    assert {slug for slug, _ in themes[1:]} == {"ai-buildout", "memory"}


def test_theme_options_carry_display_names_not_raw_slugs():
    themes = dict(F.available_themes(_pairs()))
    assert themes["ai-buildout"] == "AI Buildout"


def test_there_is_no_watchlist_filter():
    """Deliberate: there is no personal watchlist to filter on until UI
    redesign item 6. A control that cannot filter anything would be
    worse than its absence, so FeedFilters must not grow a field that
    silently does nothing."""
    import dataclasses

    fields = {f.name for f in dataclasses.fields(F.FeedFilters)}
    assert fields == {"source", "theme", "region"}
    assert not any("watch" in f for f in fields)
