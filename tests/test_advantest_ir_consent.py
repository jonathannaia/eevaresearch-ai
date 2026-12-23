"""Advantest's IR news list, enabled on the company's written consent
(received 2026-12-19, design/DECISIONS.md 2026-12-23).

The consent covers the original title, publication date and other
relevant information of each IR news release, provided each item links
directly to the corresponding page on Advantest's official website. The
Advantest logo is not covered and is never shown.

So, for this source:
- every published link is a release's own page or PDF on
  www.advantest.com: never another host, a mirror, the news list itself
  or a section page such as the IR calendar;
- a story stores and shows the title, the listed date and the link, and
  nothing from the release body: no excerpt, no summary, no translation,
  no image.

The list page is served from tests/fixtures/japan_news_pages/ (saved
2026-12-16), or from markup built here; nothing touches the network."""
from __future__ import annotations

import gzip
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests

from src.data_access.daily_news import daily_news_pipeline, daily_news_store, issuer_news_page
from src.data_access.daily_news.feed_registry import PILOT_FEEDS
from src.data_access.daily_news.issuer_news_page import NOT_RELEASE_PAGE_REASON, release_link_rejection
from src.data_access.daily_news.source_policies import SourceContentPolicy
from src.data_access.daily_news.source_registry import (
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    SourceHealthState,
    validate_source_entry,
)
from src.models.daily_news_models import NewsMaterialityTier
from src.ui.components.feed_rows import build_entry, feed_table_html, headline_list_html, timeline_html

FIXTURES = Path(__file__).parent / "fixtures" / "japan_news_pages"
SOURCE_ID = "advantest-investors-news-page"
HOST = "www.advantest.com"
LIST_URL = "https://www.advantest.com/en/news/"

_ENTRY = next(e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.source_id == SOURCE_ID)
_FEED = next(f for f in PILOT_FEEDS if f.source_id == SOURCE_ID)

# Items on the saved list page whose link is a section page, not the
# release: results-date notices (IR calendar), a fireside-chat script
# and the integrated report (IR library).
_SECTION_PAGE_TITLES = {
    "FY2026 3rd Quarter Financial Results is planned to be announced on Jan.27th (15:30 JST)",
    "FY2026 2nd Quarter Financial Results is planned to be announced on Oct.28th (15:30 JST)",
    "FY2026 1st Quarter Financial Results is planned to be announced on July 29 (15:30 JST)",
    "FY2025 Financial Results is planned to be announced on April 27 (15:30 JST)",
    "IR Fireside Chat Material (Script)",
    "Integrated Annual Report 2026 now Available",
}
# Convertible-bond releases linked under /document/en/investors/: the
# site serves those PDFs only with a Referer from its own pages, so a
# reader's click gets 403 (checked 2026-12-23).
_REFERER_ONLY_TITLES = {
    "Notice on Determination of Terms of Issue of Zero Coupon Convertible Bonds Due 2031",
    "Notice Regarding Issuance of Zero Coupon Convertible Bonds Due 2031",
    "Supplemental Materials regarding Issuance of Zero Coupon Convertible Bonds Due 2031",
}


class _FrozenDatetime(datetime):
    now_value = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.now_value if tz is not None else cls.now_value.replace(tzinfo=None)


def _response(url: str, body: bytes, status: int = 200) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.url = url
    response.headers["content-type"] = "text/html; charset=utf-8"
    return response


def _serve(monkeypatch, body: bytes) -> None:
    def get(url, **_kwargs):
        if url.endswith("/robots.txt"):
            return _response(url, b"", 404)
        assert url == LIST_URL
        return _response(url, body)

    hooks = issuer_news_page.FetchHooks(get=get, sleep=lambda _s: None)
    monkeypatch.setattr(issuer_news_page, "FetchHooks", lambda: hooks)
    monkeypatch.setattr(daily_news_pipeline, "datetime", _FrozenDatetime)


def _fixture_body() -> bytes:
    return gzip.decompress((FIXTURES / f"{SOURCE_ID}.html.gz").read_bytes())


def _item(href: str, title: str, day: str = "2026-12-10", category: str = "Investors") -> str:
    return (
        '<li class="m-list-news__item"><a class="m-list-news__wrapper" href="' + href + '">'
        f'<time class="m-list-news__date" datetime="{day}">{day}</time>'
        f'<b class="m-list-news__category">{category}</b><p class="m-text__item">{title}</p></a></li>'
    )


def _page(*items: str) -> bytes:
    return ("<html><body><ul>" + "".join(items) + "</ul></body></html>").encode()


def _published(tmp_path):
    return sorted(daily_news_store.load_stories(tmp_path).values(), key=lambda s: s.headline)


def _assert_release_link(link: str) -> None:
    parts = urlsplit(link)
    assert parts.scheme == "https" and parts.netloc == HOST, link
    assert link.rstrip("/") != LIST_URL.rstrip("/") and parts.path.rstrip("/") != "/en/news", link
    assert not parts.query, link
    assert release_link_rejection(link, _ENTRY.news_page) is None, link


# --- the registry entry -------------------------------------------------------


def test_advantest_is_enabled_and_polled_on_its_written_consent():
    assert _ENTRY.enabled and _ENTRY.health_state is SourceHealthState.VERIFIED
    assert not _ENTRY.enable_blocked_reason
    assert validate_source_entry(_ENTRY) == ()
    assert _FEED in PILOT_FEEDS


def test_the_consent_and_its_conditions_are_recorded_on_the_entry():
    terms = _ENTRY.content_policy_reason
    # Recorded by role only, never the person's name.
    assert "Department Manager, IR Department, Advantest Corporation, by email, 2026-12-19" in terms
    assert "links directly to the corresponding page on Advantest's official website" in terms
    assert "logo" in terms and "never shown" in terms
    assert "2026-12-19" in _ENTRY.notes


def test_kokusai_is_still_blocked():
    kokusai = next(e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.source_id == "kokusai-electric-ir-news-page")
    assert not kokusai.enabled and "prior written consent" in kokusai.enable_blocked_reason


def test_links_are_approved_on_www_advantest_com_only():
    assert _FEED.canonical_domains == (HOST,)
    assert _ENTRY.news_page.document_link_prefixes == ()
    assert _ENTRY.news_page.shared_link_paths == ()
    assert _ENTRY.news_page.release_link_path_patterns
    # No image host, so no image of the site's can ever be stored.
    assert _FEED.image_host is None


def test_the_source_stores_headline_link_and_date_only():
    assert _ENTRY.content_policy is SourceContentPolicy.HEADLINE_LINK_DATE_ONLY
    assert _FEED.content_policy is SourceContentPolicy.HEADLINE_LINK_DATE_ONLY
    assert _ENTRY.language == "English"


# --- the release-link rule ----------------------------------------------------


@pytest.mark.parametrize("link", [
    "https://www.advantest.com/en/news/2026/20261208.html",
    "https://www.advantest.com/en/news/2026/njlhe8000000072r-att/E_Info_20261208.pdf",
    "https://www.advantest.com/en/news/2025/a81o6o0000000hgw-att/E_FR_FY2025_FN.pdf",
])
def test_a_releases_own_page_or_pdf_is_accepted(link):
    assert release_link_rejection(link, _ENTRY.news_page) is None


@pytest.mark.parametrize("link", [
    "https://www.advantest.com/en/news/",
    "https://www.advantest.com/en/news",
    "https://www.advantest.com/en/news/?page=2",
    "https://www.advantest.com/en/news/#investors",
    "https://www.advantest.com/en/news/index.html",
    "https://www.advantest.com/en/news/2026/",
    "https://www.advantest.com/en/news/2026/20261208.html?ref=list",
    "https://www.advantest.com/en/investors/ir-calendar/",
    "https://www.advantest.com/en/investors/ir-library/briefing/",
    "https://www.advantest.com/document/en/investors/aad/E_Info_20260401_02.pdf",
    "https://www.advantest.com/ja/news/2026/20261208.html",
])
def test_the_list_a_section_page_or_an_unreachable_document_is_refused(link):
    assert release_link_rejection(link, _ENTRY.news_page) == NOT_RELEASE_PAGE_REASON


def test_every_item_kept_from_the_saved_list_page_links_its_own_release():
    result = issuer_news_page.parse_news_page(
        _fixture_body().decode("utf-8"), _ENTRY.canonical_url, _ENTRY.news_page, _FEED.canonical_domains,
        _ENTRY.item_filter,
    )
    assert result.layout_problem is None and len(result.items) == 45
    for item in result.items:
        _assert_release_link(item.link)
    refused = {title for title, why in result.dropped if why == NOT_RELEASE_PAGE_REASON}
    assert refused == _SECTION_PAGE_TITLES | _REFERER_ONLY_TITLES


def test_the_first_poll_of_the_saved_page_publishes_only_release_links(monkeypatch, tmp_path):
    _serve(monkeypatch, _fixture_body())
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(_FEED,))
    assert report.source_failures == {}
    stories = _published(tmp_path)
    assert [s.headline for s in stories] == [
        "Disposal of Treasury Stocks based on the Post-issued Restricted Stock Unit Plan",
        "Notice regarding Appointments of Executive Officers",
    ]
    for story in stories:
        _assert_release_link(story.sources[0].url)


def test_the_pipeline_drops_every_item_that_does_not_link_its_own_release(monkeypatch, tmp_path):
    _serve(monkeypatch, _page(
        _item("/en/news/2026/20261210.html", "Notice regarding Appointments of Executive Officers"),
        _item("/en/news/2026/abc123-att/E_Info_20261210.pdf", "Status of Share Repurchase"),
        _item("/en/news/", "Notice A"),
        _item("/en/news/?page=2", "Notice B"),
        _item("/en/news/#top", "Notice C"),
        _item("/en/news/2026/", "Notice D"),
        _item("/en/investors/ir-calendar/", "FY2026 Results is planned to be announced on Jan. 27"),
        _item("/document/en/investors/aad/E_Info_20261210.pdf", "Notice E"),
    ))
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(_FEED,))
    stories = _published(tmp_path)
    assert [s.headline for s in stories] == [
        "Notice regarding Appointments of Executive Officers", "Status of Share Repurchase",
    ]
    for story in stories:
        _assert_release_link(story.sources[0].url)
    reasons = {title: why for _, title, why in report.suppressed_items}
    for title in ("Notice A", "Notice B", "Notice C", "Notice D", "Notice E",
                  "FY2026 Results is planned to be announced on Jan. 27"):
        assert reasons[title] == NOT_RELEASE_PAGE_REASON, title


@pytest.mark.parametrize("href", [
    "https://advantest.com/en/news/2026/20261210.html",  # bare domain: not the site's own host
    "https://www.advantest.co.jp/en/news/2026/20261210.html",
    "https://ssl4.eir-parts.net/doc/6857/tdnet/20261210.pdf",  # a PDF on an IR vendor's host
    "https://www.advantest.com.mirror.example/en/news/2026/20261210.html",
    "http://www.advantest.com/en/news/2026/20261210.html",
])
def test_an_item_linking_off_www_advantest_com_stops_the_whole_page(monkeypatch, tmp_path, href):
    _serve(monkeypatch, _page(
        _item("/en/news/2026/20261211.html", "Notice regarding Appointments of Executive Officers"),
        _item(href, "Status of Share Repurchase"),
    ))
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(_FEED,))
    assert report.source_failures == {_FEED.company_name: issuer_news_page.LAYOUT_CHANGED}
    assert _published(tmp_path) == []


def test_the_pipeline_rechecks_the_link_whatever_the_fetcher_returns(monkeypatch, tmp_path):
    from src.data_access.daily_news import rss_atom_client

    entries = tuple(
        rss_atom_client.RawFeedEntry(title=title, link=link, published_at="2026-12-10", summary=None,
                                     identity=f"{link}|2026-12-10|{title}")
        for title, link in (
            ("Status of Share Repurchase", "https://www.advantest.com/en/news/2026/abc-att/E_Info_20261210.pdf"),
            ("Notice A", "https://www.advantest.com/en/news/?page=2"),
            ("Notice B", "https://www.advantest.com/en/investors/ir-calendar/"),
            ("Notice C", "https://www.advantest.co.jp/en/news/2026/20261210.html"),
        )
    )
    monkeypatch.setattr(
        daily_news_pipeline, "fetch_source",
        lambda _source, _cache: rss_atom_client.FeedFetchResult(entries=entries, failure_code=None, http_status=200),
    )
    monkeypatch.setattr(daily_news_pipeline, "datetime", _FrozenDatetime)
    daily_news_pipeline.run_discovery(tmp_path, feed_sources=(_FEED,))
    assert [s.headline for s in _published(tmp_path)] == ["Status of Share Repurchase"]


# --- what a story holds and what the pages show -------------------------------


def _story_from_page(monkeypatch, tmp_path):
    _serve(monkeypatch, _page(_item(
        "/en/news/2026/20261210.html", "Notice regarding Appointments of Executive Officers",
    )))
    daily_news_pipeline.run_discovery(tmp_path, feed_sources=(_FEED,))
    (story,) = _published(tmp_path)
    return story


def test_a_story_holds_the_title_the_date_and_the_link_and_nothing_from_the_body(monkeypatch, tmp_path):
    story = _story_from_page(monkeypatch, tmp_path)
    ref = story.sources[0]
    assert story.headline == "Notice regarding Appointments of Executive Officers"
    assert ref.title == story.headline
    assert ref.published_at == "2026-12-10"
    assert ref.url == "https://www.advantest.com/en/news/2026/20261210.html"
    assert ref.publisher == "Advantest Corporation"
    # Nothing from the release body, no translation, no image.
    assert ref.excerpt_original is None
    assert story.eeva_summary is None and not story.is_fallback_summary
    assert not story.translation_unavailable and story.original_title is None
    assert ref.original_language == "English"
    assert ref.image_url is None and ref.image_alt is None


def test_today_feed_and_company_rows_show_only_title_date_and_link(monkeypatch, tmp_path):
    story = _story_from_page(monkeypatch, tmp_path)
    entry = build_entry("issuer", story, NewsMaterialityTier.WATCHLIST)
    assert entry.quote_text is None and entry.quote_label is None
    assert entry.url == "https://www.advantest.com/en/news/2026/20261210.html"
    rendered = {
        "Today": headline_list_html([entry]),
        "Feed": feed_table_html([entry]),
        "Company": timeline_html([entry]),
    }
    for page, markup in rendered.items():
        assert "Notice regarding Appointments of Executive Officers" in markup, page
        assert 'href="https://www.advantest.com/en/news/2026/20261210.html"' in markup, page
        assert re.search(r"Dec\s*10|DEC\s*10", markup), page
        # The only advantest.com address on the page is the release link.
        assert set(re.findall(r"https?://[^\"'\s<>]*advantest[^\"'\s<>]*", markup)) == {entry.url}, page
        assert "<img" not in markup and "url(" not in markup, page
        for absent in ("er-row-quote", "<blockquote", "Excerpt", "Summary", "translation", "Translation"):
            assert absent not in markup, (page, absent)
