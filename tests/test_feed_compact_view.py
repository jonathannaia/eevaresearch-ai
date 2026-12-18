"""UI redesign item 2 — the Feed's Compact table and the shared row model
(src/ui/components/feed_rows.py) behind it, the Company timeline, the
Theme page and Today.

The card-level contracts stay pinned by tests/test_daily_news_page.py in
the Cards view; this file pins what is new: one table across tiers, a
filing labelled as a filing and quoted verbatim, an issuer summary never
presented as a quotation, the row filters, and links to the detail pages.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.config.settings import Settings
from src.data_access.daily_news import daily_news_store, editorial_story_store
from src.models.daily_news_models import (
    EditorialStory,
    NewsMaterialityTier,
    NewsSourceReference,
    NewsStateTransition,
    NewsStory,
    NewsStoryStatus,
    SourceClass,
)
from src.ui.components import feed_rows

_HARNESS = Path(__file__).parent / "apptest_pages" / "feed_compact_page.py"


def _at(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def _filing(**overrides) -> EditorialStory:
    defaults = dict(
        id="filing-sec-edgar-0001045810-26-000090",
        headline="The Board of Directors of NVIDIA Corporation reinstated Jen-Hsun Huang as President",
        publisher="SEC EDGAR", source_url="https://www.sec.gov/Archives/edgar/data/1045810/x.htm",
        published_at=_at(2), retrieved_at=_at(2),
        excerpt="On November 22, 2026, the Board of Directors of NVIDIA Corporation reinstated Jen-Hsun Huang.",
        matched_companies=("NVIDIA",), matched_themes=("ai-buildout",), source_feed_id="filing-sec-edgar",
        materiality_tier=NewsMaterialityTier.HIGH_SIGNAL,
        materiality_reasons=("filing_event:material_event_8k", "filing_headline:excerpt"),
        identified_companies=("NVIDIA",),
    )
    defaults.update(overrides)
    return EditorialStory(**defaults)


def _news(**overrides) -> EditorialStory:
    defaults = dict(
        id="editorial-yonhap-skh", headline="SK hynix U.S.-traded shares rise after reinstatement",
        publisher="Yonhap", source_url="https://en.yna.co.kr/x", published_at=_at(3), retrieved_at=_at(3),
        excerpt="Shares of SK hynix rose.", matched_companies=("SK Hynix",), matched_themes=("memory",),
        source_feed_id="yonhap-economy-rss", materiality_tier=NewsMaterialityTier.WATCHLIST,
    )
    defaults.update(overrides)
    return EditorialStory(**defaults)


def _release(**overrides) -> NewsStory:
    published = _at(5)
    defaults = dict(
        id="newsitem-samsung-1", company_name="Samsung Electronics", ticker="005930", theme_slug="memory",
        headline="Samsung names new heads of Memory and System LSI businesses",
        eeva_summary="Samsung appointed new business heads.", is_fallback_summary=False,
        translation_unavailable=False, original_title=None,
        sources=(NewsSourceReference(
            publisher="Samsung Newsroom", source_class=SourceClass.OFFICIAL_COMPANY,
            url="https://news.samsung.com/x", title="Samsung names new heads", published_at=published,
            retrieved_at=published, original_language="English", excerpt_original="x",
        ),),
        status=NewsStoryStatus.PUBLISHED,
        state_history=[NewsStateTransition(status=NewsStoryStatus.PUBLISHED, at=published)],
        materiality_tier=NewsMaterialityTier.HIGH_SIGNAL,
    )
    defaults.update(overrides)
    return NewsStory(**defaults)


def _seed(tmp_path, editorial=(), issuer=()):
    editorial_story_store.upsert_new_stories(tmp_path, list(editorial))
    daily_news_store.upsert_new_stories(tmp_path, list(issuer))


def _run(tmp_path, **query) -> AppTest:
    with patch("src.ui.pages.daily_news.get_settings", return_value=Settings(cache_dir=tmp_path)):
        at = AppTest.from_file(str(_HARNESS), default_timeout=10)
        for key, value in query.items():
            at.query_params[key] = value
        at.run()
    assert not at.exception
    return at


def _run_filtered(tmp_path, key: str, value: str) -> AppTest:
    with patch("src.ui.pages.daily_news.get_settings", return_value=Settings(cache_dir=tmp_path)):
        at = AppTest.from_file(str(_HARNESS), default_timeout=10)
        at.run()
        at.selectbox(key=key).set_value(value).run()
    assert not at.exception
    return at


def _table(at: AppTest) -> str:
    tables = [m.value for m in at.main.get("markdown") if 'class="er-ft"' in m.value]
    assert len(tables) == 1, "the compact view draws exactly one table"
    return tables[0]


# --- the page ---------------------------------------------------------------

def test_compact_is_the_default_view_and_lists_every_kind_in_one_table(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    table = _table(_run(tmp_path))

    assert "reinstated Jen-Hsun Huang" in table
    assert "SK hynix U.S.-traded shares rise" in table
    assert "Samsung names new heads" in table
    # newest first, across tiers
    assert table.index("reinstated Jen-Hsun Huang") < table.index("SK hynix") < table.index("Samsung names")


def test_a_filing_row_is_labelled_a_filing_and_quotes_the_filing_verbatim(tmp_path):
    _seed(tmp_path, editorial=[_filing()])
    table = _table(_run(tmp_path))

    assert "Fact · verbatim from SEC EDGAR filing" in table
    assert "On November 22, 2026, the Board of Directors of NVIDIA Corporation reinstated Jen-Hsun Huang." in table
    assert "Open original filing" in table
    assert "https://www.sec.gov/Archives/edgar/data/1045810/x.htm" in table
    assert "Market news" not in table


def test_an_issuer_summary_is_labelled_a_summary_never_a_quotation(tmp_path):
    _seed(tmp_path, issuer=[_release()])
    table = _table(_run(tmp_path))

    assert "Summary · Samsung Newsroom" in table
    assert "verbatim" not in table.lower()
    assert "Company release" in table


def test_rows_link_to_the_company_and_theme_pages(tmp_path):
    _seed(tmp_path, editorial=[_filing()])
    table = _table(_run(tmp_path))
    nvidia = feed_rows.issuer_for_name("NVIDIA")

    assert nvidia is not None
    assert f'href="{feed_rows.company_href(nvidia)}"' in table
    assert f'href="{feed_rows.theme_href("ai-buildout")}"' in table


def test_background_stays_out_of_the_table_and_is_counted_below_it(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news(id="bg", headline="Background chatter", materiality_tier=NewsMaterialityTier.BACKGROUND)])
    at = _run(tmp_path)

    assert "Background chatter" not in _table(at)
    assert "1 background card hidden" in " ".join(m.value for m in at.markdown)


def test_the_source_filter_narrows_to_filings(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    table = _table(_run_filtered(tmp_path, "feed-filter-source", "filing"))

    assert "reinstated Jen-Hsun Huang" in table
    assert "SK hynix" not in table
    assert "Samsung names" not in table


def test_the_region_filter_narrows_to_korea(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    table = _table(_run_filtered(tmp_path, "feed-filter-region", "KR"))

    assert "SK hynix" in table
    assert "Samsung names" in table
    assert "reinstated Jen-Hsun Huang" not in table


def test_the_theme_filter_narrows_to_one_theme(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    table = _table(_run_filtered(tmp_path, "feed-filter-theme", "ai-buildout"))

    assert "reinstated Jen-Hsun Huang" in table
    assert "SK hynix" not in table


def test_pill_counts_reflect_the_filtered_buckets(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    at = _run(tmp_path)

    assert at.pills[0].options == ["High · 2", "Early · 1", "Background"]


# --- the row model ----------------------------------------------------------

def test_kind_detection_tells_a_filing_from_news_by_its_feed_id():
    assert feed_rows.build_entry("editorial", _filing(), NewsMaterialityTier.HIGH_SIGNAL).kind == feed_rows.KIND_FILING
    assert feed_rows.build_entry("editorial", _news(), NewsMaterialityTier.WATCHLIST).kind == feed_rows.KIND_NEWS
    assert feed_rows.build_entry("issuer", _release(), NewsMaterialityTier.HIGH_SIGNAL).kind == feed_rows.KIND_RELEASE


def test_the_headline_is_rendered_exactly_as_stored():
    story = _filing(headline="The Board of Directors of NVIDIA Corporation reinstated Jen-Hsun Huang")
    entry = feed_rows.build_entry("editorial", story, NewsMaterialityTier.HIGH_SIGNAL)

    assert entry.headline == story.headline
    assert story.headline in feed_rows.feed_table_html([entry])


def test_a_filing_label_from_the_bridge_reasons_joins_the_source_column():
    story = _filing(publisher="OpenDART", source_feed_id="filing-opendart",
                    materiality_reasons=("filing_event:amended_x", "filing_label:Amendment"))
    entry = feed_rows.build_entry("editorial", story, NewsMaterialityTier.WATCHLIST)

    assert entry.source_label == "OpenDART · Amendment"


def test_an_unknown_company_is_shown_as_text_never_linked():
    entry = feed_rows.build_entry("editorial", _news(matched_companies=("Not A Tracked Co",)), NewsMaterialityTier.WATCHLIST)

    assert entry.issuer is None
    assert "company?issuer=" not in feed_rows.company_cell_html(entry)
    assert "Not A Tracked Co" in feed_rows.company_cell_html(entry)


def test_issuer_lookup_is_exact_never_fuzzy():
    assert feed_rows.issuer_for_name("NVIDIA") is not None
    assert feed_rows.issuer_for_name("nvidia") is None
    assert feed_rows.issuer_for_name("NVIDIA Corp") is None


def test_region_comes_from_the_issuer_listing():
    assert feed_rows.region_for(feed_rows.issuer_for_name("Samsung Electronics")) == feed_rows.REGION_KR
    assert feed_rows.region_for(feed_rows.issuer_for_name("NVIDIA")) == feed_rows.REGION_US
    assert feed_rows.region_for(None) is None


def test_korean_native_name_follows_the_english_name_on_filing_and_release_rows():
    entry = feed_rows.build_entry("issuer", _release(), NewsMaterialityTier.HIGH_SIGNAL)
    html = feed_rows.feed_table_html([entry])

    assert "삼성전자" in html
    assert html.index("Samsung names new heads") < html.index("삼성전자")


def test_html_in_stored_text_is_escaped():
    entry = feed_rows.build_entry(
        "editorial", _news(headline="<script>alert(1)</script>", excerpt="<b>x</b>"), NewsMaterialityTier.WATCHLIST,
    )
    html = feed_rows.feed_table_html([entry]) + feed_rows.timeline_html([entry]) + feed_rows.headline_list_html([entry])

    assert "<script>" not in html
    assert "<b>x</b>" not in html
