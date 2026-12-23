"""Japan coverage step 1 (2026-12-16): the generic issuer news-page
source, its 16 disabled registry entries, the polite-polling fetcher,
the pipeline wiring and the read-only backtest.

Fixtures in tests/fixtures/japan_news_pages/ are gzipped verbatim copies
of each real list page (and the two feeds) fetched on 2026-12-16, so the
selectors are pinned against what the sites actually serve."""
from __future__ import annotations

import gzip
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from scripts import backtest_japan_news_pages as backtest
from src.data_access.daily_news import (
    canonical_url,
    daily_news_pipeline,
    daily_news_store,
    feed_registry,
    issuer_news_page,
)
from src.data_access.daily_news.html_tree import SelectorError, compile_selector, parse_html
from src.data_access.daily_news.issuer_news_page import (
    LAYOUT_CHANGED,
    NOT_DUE,
    NOT_MODIFIED,
    ROBOTS_DISALLOWED,
    ROBOTS_UNAVAILABLE,
    USER_AGENT,
    FetchHooks,
    NewsPageConfig,
    PollState,
    fetch_news_page,
    news_page_config_violations,
    parse_news_page,
)
from src.data_access.daily_news.materiality_classification import issuer_name_forms
from src.data_access.daily_news.source_policies import SourceContentPolicy
from src.data_access.daily_news.source_registry import (
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    RUNTIME_SOURCE_REGISTRY,
    SourceCategory,
    SourceFormat,
    SourceHealthState,
    to_daily_news_feed_source,
    validate_source_entry,
)

FIXTURES = Path(__file__).parent / "fixtures" / "japan_news_pages"
_PAGE_IDS = tuple(e.source_id for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.news_page is not None)


def _entry(source_id: str):
    return next(e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.source_id == source_id)


def _response(url: str, body: bytes | str, status: int = 200, headers: dict | None = None) -> requests.Response:
    response = requests.Response()
    response._content = body.encode("utf-8") if isinstance(body, str) else body
    response.status_code = status
    response.url = url
    response.headers.update({"content-type": "text/html; charset=utf-8", **(headers or {})})
    return response


def _fixture_html(source_id: str) -> str:
    raw = gzip.decompress((FIXTURES / f"{source_id}.html.gz").read_bytes())
    return issuer_news_page._decode(_response("https://x/", raw, headers={"content-type": "text/html"}))


def _parse_fixture(source_id: str):
    entry = _entry(source_id)
    domains = to_daily_news_feed_source(entry).canonical_domains
    return parse_news_page(_fixture_html(source_id), entry.canonical_url, entry.news_page, domains, entry.item_filter)


# --- html_tree ---------------------------------------------------------------

def test_selector_subset_matches_tag_class_id_attributes_and_combinators():
    root = parse_html(
        '<div id="main"><ul class="news list"><li class="item"><a href="/a" data-k="x-1">One</a></li>'
        '<li class="item"><span><a href="https://e.com/b">Two</a></span></li></ul></div>'
    )
    assert [n.text() for n in root.select("ul.news > li > a")] == ["One"]
    assert [n.text() for n in root.select("#main li a")] == ["One", "Two"]
    assert [n.text() for n in root.select("a[href^=https]")] == ["Two"]
    assert [n.text() for n in root.select("a[data-k*='-1']")] == ["One"]
    assert [n.text() for n in root.select("a[data-k=x-1], span a")] == ["One", "Two"]
    assert root.select_one("li.missing") is None


@pytest.mark.parametrize("selector", ["li:first-child", "a::before", "ul ~ li", "li + li", ""])
def test_unsupported_selector_syntax_raises(selector):
    with pytest.raises(SelectorError):
        compile_selector(selector)


def test_implied_end_tags_and_block_spacing():
    root = parse_html("<ul><li>A<li>B</ul><p>One<br>Two<div>Three</div><script>x()</script>")
    assert [n.text() for n in root.select("ul > li")] == ["A", "B"]
    assert root.text() == "A B One Two Three"


# --- every fixture parses ------------------------------------------------------

@pytest.mark.parametrize("source_id", _PAGE_IDS)
def test_every_saved_page_parses_with_layout_ok(source_id):
    result = _parse_fixture(source_id)
    assert result.layout_problem is None
    assert result.items
    for item in result.items:
        assert item.title and item.title == item.title.strip()
        assert item.link.startswith("https://")
        assert date(2010, 1, 1) <= item.published_on <= date(2026, 12, 16)
        assert not issuer_news_page.is_japanese_only_title(item.title)


def test_kioxia_first_item_links_its_own_eir_parts_document_and_skips_text_only_notices():
    result = _parse_fixture("kioxia-ir-news-page")
    first = result.items[0]
    assert first.title == "Notice Regarding Establishment of a Facility for the Repurchase of Common Shares"
    assert first.link == "https://ssl4.eir-parts.net/doc/285A/tdnet/2926372/00.pdf"
    assert first.published_on == date(2026, 12, 4)
    assert any(why == "No link on the list page (text-only notice)" for _, why in result.dropped)


def test_fanuc_date_comes_from_the_preceding_heading_and_year_from_the_section():
    first = _parse_fixture("fanuc-ir-other-disclosures-page").items[0]
    assert first.title == "Notice of the Status of Share Buyback"  # "(PDF file NNKB)" deleted
    assert first.published_on == date(2026, 12, 3)
    assert first.link.endswith("/pdf/2026/notice20261203_e.pdf")


def test_hamamatsu_size_label_is_deleted_from_the_title():
    html = _fixture_html("hamamatsu-ir-news-page")
    assert "KB/PDF]" in html
    result = _parse_fixture("hamamatsu-ir-news-page")
    assert result.items[1].title == "Notice Regarding Dividends of Surplus"
    assert not any("/PDF]" in item.title for item in result.items)


@pytest.mark.parametrize("source_id, category", [
    ("advantest-investors-news-page", "Investors"),
    ("furukawa-electric-ir-news-page", "IR"),
    ("nidec-ir-news-page", "Investor Relations"),
])
def test_ir_only_filter_uses_the_sites_own_category(source_id, category):
    result = _parse_fixture(source_id)
    assert {item.category for item in result.items} == {category}
    assert any(why.startswith("Not an IR item: category") for _, why in result.dropped)


def test_furukawa_drops_company_news_whatever_it_is():
    reasons = dict(_parse_fixture("furukawa-electric-ir-news-page").dropped)
    assert reasons["Notice Concerning a Fire at a Group Company Facility"] == "Not an IR item: category 'Company'"


def test_kokusai_drops_supporting_material():
    titles = [title for title, _ in _parse_fixture("kokusai-electric-ir-news-page").dropped]
    assert any(t.startswith("[Listen to webcast]") for t in titles)
    assert any(t.startswith("[Presentation Text]") for t in titles)


def test_thk_results_items_share_the_library_page_and_pass_the_url_gate():
    entry = _entry("thk-ir-news-page")
    result = _parse_fixture("thk-ir-news-page")
    shared = [i for i in result.items if i.link == "https://www.thk.com/jp/en/ir/library/results/"]
    assert len(shared) > 10
    # Distinct identities although they share one link.
    assert len({issuer_news_page.item_identity(i) for i in shared}) == len(shared)
    domains = to_daily_news_feed_source(entry).canonical_domains
    link = shared[0].link
    assert not canonical_url.validate_canonical_url(link, domains, entry.canonical_url)
    assert canonical_url.validate_canonical_url(link, domains, entry.canonical_url, entry.news_page.shared_link_paths)
    # A query string on the shared path is not given the exemption.
    assert not canonical_url.validate_canonical_url(
        link + "?s=x", domains, entry.canonical_url, entry.news_page.shared_link_paths,
    )


# --- fail closed ---------------------------------------------------------------

_TOK = _entry("tokyo-ohka-ir-news-page")


def _tok_page(*items: str) -> str:
    return f'<html><body><ul class="news-month-list">{"".join(items)}</ul></body></html>'


def _tok_item(title: str, href: str, when: str | None = "2026-12-10") -> str:
    time_tag = f'<time datetime="{when}">{when}</time>' if when is not None else ""
    link = f'<a href="{href}">{title}</a>' if href else title
    return f'<li>{time_tag}<div class="text">{link}</div></li>'


def _parse_tok(markup: str, config: NewsPageConfig | None = None):
    return parse_news_page(markup, _TOK.canonical_url, config or _TOK.news_page, _TOK.domains, _TOK.item_filter)


def test_zero_items_is_a_layout_change():
    result = _parse_tok("<html><body><p>Redesigned</p></body></html>")
    assert result.items == () and result.layout_problem == "no items matched the item selector"


@pytest.mark.parametrize("bad_item, problem", [
    (_tok_item("Notice of Dividends", "/eng/ir/a", when=None), "item 2 has no parseable date"),
    (_tok_item("Notice of Dividends", "/eng/ir/a", when="soon"), "item 2 has no parseable date"),
    (_tok_item("Notice of Dividends", ""), "item 2 has no link"),
    (_tok_item("", "/eng/ir/a"), "item 2 has no title"),
    (_tok_item("Notice of Dividends", "https://evil.example.com/x.pdf"),
     "item 2 links to an unapproved host (evil.example.com)"),
])
def test_one_bad_item_publishes_nothing_from_the_page(bad_item, problem):
    good = _tok_item("Notice Regarding Dividends of Surplus", "/eng/ir/library/report")
    result = _parse_tok(_tok_page(good, bad_item))
    assert result.items == ()
    assert result.layout_problem == problem


def test_japanese_title_is_skipped_never_translated():
    result = _parse_tok(_tok_page(
        _tok_item("Notice Regarding Dividends of Surplus", "/eng/ir/a"),
        _tok_item("剰余金の配当に関するお知らせ", "/eng/ir/b"),
    ))
    assert [i.title for i in result.items] == ["Notice Regarding Dividends of Surplus"]
    assert result.dropped == (("剰余金の配当に関するお知らせ", "Japanese-only item (never translated)"),)


def test_out_of_scope_item_is_dropped_whatever_its_link():
    # Japanese-only first, so its off-site link does not fail the page.
    result = _parse_tok(_tok_page(
        _tok_item("Notice Regarding Dividends of Surplus", "/eng/ir/a"),
        _tok_item("配当のお知らせ", "https://other.example.com/x"),
    ))
    assert result.layout_problem is None and len(result.items) == 1


def test_kokusai_japanese_only_marker_is_skipped():
    entry = _entry("kokusai-electric-ir-news-page")
    markup = (
        '<ul><li class="el-news__item"><a class="el-news__container" href="/en/ir/x">'
        '<time class="el-news__date" datetime="2026-12-01">Dec 1</time>'
        '<span class="field--name-title">Notice of Shareholders Meeting (Japanese only)</span></a></li>'
        '<li class="el-news__item"><a class="el-news__container" href="https://ssl4.eir-parts.net/doc/6525/a.pdf">'
        '<time class="el-news__date" datetime="2026-12-02">Dec 2</time>'
        '<span class="field--name-title">Notice Regarding Dividends</span></a></li></ul>'
    )
    domains = to_daily_news_feed_source(entry).canonical_domains
    result = parse_news_page(markup, entry.canonical_url, entry.news_page, domains, entry.item_filter)
    assert [i.title for i in result.items] == ["Notice Regarding Dividends"]
    assert result.dropped[0][1] == "Japanese-only item (never translated)"


def test_document_host_is_approved_only_under_the_issuers_own_code_path():
    entry = _entry("kokusai-electric-ir-news-page")
    domains = to_daily_news_feed_source(entry).canonical_domains
    assert "ssl4.eir-parts.net" in domains  # the URL gate needs the host …
    approved = issuer_news_page.link_is_approved
    assert approved("https://ssl4.eir-parts.net/doc/6525/tdnet/1/00.pdf", domains, entry.news_page)
    # … but the reader never treats it as a whole domain.
    assert not approved("https://ssl4.eir-parts.net/doc/9999/tdnet/1/00.pdf", domains, entry.news_page)
    assert not approved("https://ssl4.eir-parts.net/doc/285A/tdnet/1/00.pdf", domains, entry.news_page)
    assert not approved("http://www.kokusai-electric.com/en/ir/x", domains, entry.news_page)
    assert approved("https://www.kokusai-electric.com/en/ir/x", domains, entry.news_page)


# --- polite polling --------------------------------------------------------------

class _Recorder:
    def __init__(self, page: requests.Response | None = None, robots: requests.Response | None = None):
        self.page = page
        self.robots = robots if robots is not None else _response("https://www.tok.co.jp/robots.txt", "", 404)
        self.calls: list[tuple[str, dict]] = []
        self.sleeps: list[float] = []
        self.clock = 1_000_000.0

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/robots.txt"):
            return self.robots
        return self.page

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.clock += seconds

    def hooks(self) -> FetchHooks:
        return FetchHooks(get=self.get, sleep=self.sleep, now=lambda: self.clock)

    def page_calls(self):
        return [kwargs for url, kwargs in self.calls if not url.endswith("/robots.txt")]


_GOOD_TOK = _tok_page(_tok_item("Notice Regarding Dividends of Surplus", "/eng/ir/library/report"))


def _fetch_tok(recorder: _Recorder, cache_dir: Path | None, **kwargs):
    return fetch_news_page(
        _TOK.source_id, _TOK.canonical_url, _TOK.news_page, _TOK.domains, _TOK.item_filter,
        cache_dir=cache_dir, hooks=recorder.hooks(), **kwargs,
    )


def test_fetch_sends_the_user_agent_and_yields_headline_only_entries(tmp_path):
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK))
    result, parsed = _fetch_tok(recorder, tmp_path)
    assert result.failure_code is None and result.http_status == 200
    assert all(kwargs["headers"]["User-Agent"] == USER_AGENT for _, kwargs in recorder.calls)
    (entry,) = result.entries
    assert entry.title == "Notice Regarding Dividends of Surplus"
    assert entry.summary is None
    assert entry.published_at == "2026-12-10"  # the listed calendar date, no time or zone invented
    assert entry.identity == "https://www.tok.co.jp/eng/ir/library/report|2026-12-10|Notice Regarding Dividends of Surplus"
    assert (tmp_path / issuer_news_page.STATE_FILENAME).exists()


def test_robots_disallow_means_no_page_request(tmp_path):
    robots = _response("https://www.tok.co.jp/robots.txt", "User-agent: *\nDisallow: /eng/ir/\n")
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK), robots)
    result, _ = _fetch_tok(recorder, tmp_path)
    assert result.failure_code == ROBOTS_DISALLOWED and result.entries == ()
    assert recorder.page_calls() == []


@pytest.mark.parametrize("status", [500, 503])
def test_robots_server_error_means_do_not_fetch(tmp_path, status):
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK), _response("https://www.tok.co.jp/robots.txt", "", status))
    result, _ = _fetch_tok(recorder, tmp_path)
    assert result.failure_code == ROBOTS_UNAVAILABLE and recorder.page_calls() == []


def test_robots_not_found_means_no_rules(tmp_path):
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK))
    result, _ = _fetch_tok(recorder, tmp_path)
    assert result.failure_code is None and len(recorder.page_calls()) == 1


def test_robots_crawl_delay_is_honoured_between_requests(tmp_path):
    robots = _response("https://www.tok.co.jp/robots.txt", "User-agent: *\nCrawl-delay: 7\n")
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK), robots)
    _fetch_tok(recorder, tmp_path)
    assert recorder.sleeps == [pytest.approx(7)]


def test_thk_configured_crawl_delay_of_ten_seconds_is_honoured(tmp_path):
    thk = _entry("thk-ir-news-page")
    assert thk.news_page.crawl_delay_seconds == 10
    recorder = _Recorder(_response(thk.canonical_url, _fixture_html("thk-ir-news-page")),
                         _response("https://www.thk.com/robots.txt", "User-agent: *\nCrawl-delay: 10\n"))
    result, _ = fetch_news_page(
        thk.source_id, thk.canonical_url, thk.news_page, to_daily_news_feed_source(thk).canonical_domains,
        thk.item_filter, cache_dir=tmp_path, hooks=recorder.hooks(),
    )
    assert result.failure_code is None
    assert recorder.sleeps and all(s >= 10 - 1e-9 for s in recorder.sleeps)


def test_at_most_hourly_and_not_due_makes_no_request(tmp_path):
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK))
    _fetch_tok(recorder, tmp_path)
    calls = len(recorder.calls)
    recorder.clock += 3599
    result, _ = _fetch_tok(recorder, tmp_path)
    assert result.note == NOT_DUE and result.failure_code is None and result.entries == ()
    assert len(recorder.calls) == calls
    recorder.clock += 2
    result, _ = _fetch_tok(recorder, tmp_path)
    assert result.note is None and len(recorder.page_calls()) == 2


def test_conditional_get_sends_saved_validators_and_304_publishes_nothing(tmp_path):
    validators = {"ETag": '"abc"', "Last-Modified": "Wed, 16 Dec 2026 01:00:00 GMT"}
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK, headers=validators))
    _fetch_tok(recorder, tmp_path)
    recorder.page = _response(_TOK.canonical_url, b"", 304)
    recorder.clock += 3600
    result, _ = _fetch_tok(recorder, tmp_path)
    sent = recorder.page_calls()[-1]["headers"]
    assert sent["If-None-Match"] == '"abc"'
    assert sent["If-Modified-Since"] == "Wed, 16 Dec 2026 01:00:00 GMT"
    assert result.note == NOT_MODIFIED and result.failure_code is None and result.entries == ()


def test_layout_change_is_a_named_failure_and_clears_validators(tmp_path, caplog):
    recorder = _Recorder(_response(_TOK.canonical_url, _GOOD_TOK, headers={"ETag": '"v1"'}))
    _fetch_tok(recorder, tmp_path)
    recorder.page = _response(_TOK.canonical_url, "<html><body>new design</body></html>", headers={"ETag": '"v2"'})
    recorder.clock += 3600
    with caplog.at_level("WARNING"):
        result, parsed = _fetch_tok(recorder, tmp_path)
    assert result.failure_code == LAYOUT_CHANGED and result.entries == ()
    assert result.note == "no items matched the item selector"
    assert "issuer_news_page.layout_changed source_id=tokyo-ohka-ir-news-page" in caplog.text
    assert _TOK.canonical_url not in PollState.load(tmp_path).validators


def test_http_error_and_network_error_never_raise(tmp_path):
    recorder = _Recorder(_response(_TOK.canonical_url, "", 503))
    result, _ = _fetch_tok(recorder, tmp_path)
    assert result.failure_code == "HTTPError:503"

    def boom(url, **_kwargs):
        if url.endswith("/robots.txt"):
            return _response(url, "", 404)
        raise requests.ConnectionError("secret detail")
    result, _ = fetch_news_page(
        _TOK.source_id, _TOK.canonical_url, _TOK.news_page, _TOK.domains, cache_dir=None,
        hooks=FetchHooks(get=boom, sleep=lambda _s: None),
    )
    assert result.failure_code == "ConnectionError"
    assert "secret" not in (result.note or "")


def test_yearless_date_takes_the_section_year_including_leap_day():
    fanuc = _entry("fanuc-ir-other-disclosures-page").news_page
    assert issuer_news_page._parse_date("February 29", fanuc, 2028) == date(2028, 2, 29)
    assert issuer_news_page._parse_date("February 29", fanuc, 2027) is None
    assert issuer_news_page._parse_date("December 3", fanuc, None) is None


def test_unreadable_state_file_is_a_fresh_start(tmp_path):
    (tmp_path / issuer_news_page.STATE_FILENAME).write_text("{not json", encoding="utf-8")
    assert PollState.load(tmp_path) == PollState()


# --- machine translation ---------------------------------------------------------

_MT_FIXTURE = FIXTURES / "refused-machine-translated-fujikura.html.gz"


def test_a_machine_translated_page_is_refused_whole():
    # Fujikura's English press-release page as served on 2026-12-16: WOVN
    # machine translation. Parsed with a config that reads its items fine,
    # it still yields nothing.
    markup = gzip.decompress(_MT_FIXTURE.read_bytes()).decode("utf-8")
    assert issuer_news_page.machine_translation_marker(markup) == "WOVN"
    config = NewsPageConfig(
        item_selector="li.news-achives_item", link_selector="a.news-achives_item-link",
        title_selector="p.news-achives_item-text", date_selector="time", date_attribute="datetime",
        date_formats=("%Y-%m-%d",), reason="test",
    )
    page_url = "https://www.fujikura.co.jp/en/news/pressrelease/"
    result = parse_news_page(markup, page_url, config, ("www.fujikura.co.jp",))
    assert result.items == () and result.machine_translation == "WOVN"


def test_fetch_of_a_machine_translated_page_is_a_named_failure(tmp_path, caplog):
    recorder = _Recorder(_response(_TOK.canonical_url, gzip.decompress(_MT_FIXTURE.read_bytes())))
    with caplog.at_level("WARNING"):
        result, _ = _fetch_tok(recorder, tmp_path)
    assert result.failure_code == issuer_news_page.MACHINE_TRANSLATED and result.entries == ()
    assert result.note == "served through WOVN"
    assert "issuer_news_page.machine_translated source_id=tokyo-ohka-ir-news-page layer=WOVN" in caplog.text


@pytest.mark.parametrize("snippet, layer", [
    ('<script src="//j.wovn.io/1" data-wovnio="key=abc"></script>', "WOVN"),
    ('<script src="https://translate.google.com/translate_a/element.js?cb=x"></script>', "Google Website Translator"),
    ('<div class="goog-te-gadget"></div>', "Google Website Translator"),
    ('<script src="https://cdn.weglot.com/weglot.min.js"></script>', "Weglot"),
    ('<script src="https://cdn.localizejs.com/localize.js"></script>', "Localize"),
    ('<div class="gtranslate_wrapper"></div>', "GTranslate"),
    ('<script src="https://cdn.transifex.com/live.js"></script>', "Transifex Live"),
    ('<script src="https://d.shutto-translation.com/trans.js"></script>', "shutto"),
])
def test_machine_translation_markers(snippet, layer):
    assert issuer_news_page.machine_translation_marker(f"<html><head>{snippet}</head></html>") == layer


@pytest.mark.parametrize("source_id", _PAGE_IDS)
def test_no_registered_page_is_machine_translated(source_id):
    assert issuer_news_page.machine_translation_marker(_fixture_html(source_id)) is None


def test_japanese_only_link_prefix_and_zero_width_characters():
    config = replace(_TOK.news_page, japanese_only_link_prefixes=("/jp/",))
    result = _parse_tok(_tok_page(
        _tok_item("Notice Regarding Dividends\u200b of Surplus\u200b", "/eng/ir/a"),
        _tok_item("Notice of Annual Meeting", "/jp/ir/b.pdf"),
    ), config)
    assert [i.title for i in result.items] == ["Notice Regarding Dividends of Surplus"]
    assert result.dropped == (("Notice of Annual Meeting", "Japanese-only item (never translated)"),)


# --- registry ---------------------------------------------------------------------

def test_fourteen_sources_thirteen_enabled_one_awaiting_consent():
    # Enabled 2026-12-16 after the reviewed live backtest; Advantest on its
    # written consent (2026-12-23); KOKUSAI waits for written consent
    # (tests/test_japan_sources_enabled.py).
    assert len(JAPAN_NEWS_PAGE_SOURCE_REGISTRY) == 14
    polled = {f.source_id for f in feed_registry.PILOT_FEEDS}
    for entry in JAPAN_NEWS_PAGE_SOURCE_REGISTRY:
        assert entry in RUNTIME_SOURCE_REGISTRY
        assert validate_source_entry(entry) == ()
        if entry.enable_blocked_reason:
            assert entry.enabled is False and entry.health_state is SourceHealthState.PENDING_REVIEW
            assert entry.source_id not in polled
        else:
            assert entry.enabled is True and entry.health_state is SourceHealthState.VERIFIED
            assert entry.source_id in polled
    assert sum(1 for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.enabled) == 13


def test_twelve_list_pages_and_two_feeds():
    pages = [e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.news_page is not None]
    feeds = [e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.news_page is None]
    assert len(pages) == 12 and all(e.format is SourceFormat.OFFICIAL_HTML_LISTING for e in pages)
    assert {e.source_id for e in feeds} == {"ispace-press-release-rss", "ibiden-ir-rss"}
    assert all(e.format is SourceFormat.RSS_ATOM for e in feeds)


def test_every_list_page_is_headline_only_with_a_terms_reason_and_issuer_bound_when_ir():
    for entry in JAPAN_NEWS_PAGE_SOURCE_REGISTRY:
        if entry.news_page is None:
            continue
        assert entry.content_policy == SourceContentPolicy.HEADLINE_LINK_DATE_ONLY
        assert entry.content_policy_reason.strip()
        assert entry.news_page.min_interval_seconds >= 3600
        assert entry.canonical_url.split("/")[2] in entry.domains
        assert entry.issuer_bound is (entry.category is SourceCategory.OFFICIAL_IR)


def test_vendor_document_prefixes_only_on_kioxia_and_kokusai_with_exact_host():
    prefixes = {
        e.source_id: e.news_page.document_link_prefixes
        for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.news_page is not None and e.news_page.document_link_prefixes
    }
    assert prefixes == {
        "kioxia-ir-news-page": ("https://ssl4.eir-parts.net/doc/285A/",),
        "kokusai-electric-ir-news-page": ("https://ssl4.eir-parts.net/doc/6525/",),
    }


def test_fujikura_machine_translated_page_is_not_a_source():
    assert not [e for e in RUNTIME_SOURCE_REGISTRY if "fujikura" in e.source_id or "fujikura" in e.canonical_url]
    assert all(e.category is SourceCategory.OFFICIAL_IR for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.news_page)


def test_ibiden_feed_keeps_ir_links_only_and_ispace_feed_is_a_newsroom():
    ibiden = _entry("ibiden-ir-rss")
    assert ibiden.issuer_bound is True
    assert ibiden.content_policy == SourceContentPolicy.HEADLINE_LINK_DATE_ONLY
    assert ibiden.item_filter.rejection("https://www.ibiden.com/ir/news/x.pdf", "Notice") is None
    assert ibiden.item_filter.rejection("https://www.ibiden.com/news/x.html", "Notice") is not None
    ispace = _entry("ispace-press-release-rss")
    assert ispace.category is SourceCategory.OFFICIAL_NEWSROOM and ispace.issuer_bound is False


def test_skipped_issuers_have_no_source():
    names = " ".join(f"{e.source_id} {e.issuer_name}" for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY).lower()
    for skipped in ("tdk", "sumco", "harmonic", "lasertec"):
        assert skipped not in names


@pytest.mark.parametrize("change, message", [
    ({"item_selector": "li:first-child"}, "news_page.item_selector"),
    ({"date_regex": r"(\d+)-(\d+)"}, "exactly one capture group"),
    ({"document_link_prefixes": ("https://ssl4.eir-parts.net/",)}, "with a path"),
    ({"document_link_prefixes": ("https://*.eir-parts.net/doc/x/",)}, "wildcard"),
    ({"document_link_prefixes": ("https://www.tok.co.jp/eng/",)}, "already a source domain"),
    ({"shared_link_paths": ("eng/ir",)}, "must start with '/'"),
    ({"min_interval_seconds": 600}, "at least 3600"),
    ({"include_categories": ("IR",)}, "needs a category_selector"),
])
def test_config_validation_rejects(change, message):
    config = replace(_TOK.news_page, **change)
    assert any(message in v for v in news_page_config_violations(config, _TOK.domains))
    assert any(message in v for v in validate_source_entry(replace(_TOK, news_page=config)))


def test_news_page_requires_html_listing_and_headline_only():
    assert any("only allowed on an official_html_listing" in v
               for v in validate_source_entry(replace(_TOK, format=SourceFormat.RSS_ATOM)))
    assert any("headline_link_date_only" in v
               for v in validate_source_entry(replace(_TOK, content_policy=SourceContentPolicy.EXCERPT_ALLOWED)))


def test_ispace_short_name_form_drops_the_trailing_comma():
    assert issuer_name_forms("ispace, inc.").names == ("ispace, inc.", "ispace")


# --- pipeline ------------------------------------------------------------------

def _recent_jst_day(days_ago: int) -> str:
    return (datetime.now(ZoneInfo("Asia/Tokyo")).date() - timedelta(days=days_ago)).isoformat()


def _run_tok(monkeypatch, tmp_path: Path, markup: str):
    recorder = _Recorder(_response(_TOK.canonical_url, markup))
    monkeypatch.setattr(issuer_news_page, "FetchHooks", lambda: recorder.hooks())
    source = to_daily_news_feed_source(_TOK)
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(source,))
    return report, daily_news_store.load_stories(tmp_path)


def test_pipeline_publishes_page_items_headline_only_with_link_date_title_identity(monkeypatch, tmp_path):
    d1, d2 = _recent_jst_day(1), _recent_jst_day(2)
    markup = _tok_page(
        _tok_item("Announcement of 3rd Quarter Business Results", "/eng/ir/library/report", d1),
        _tok_item("Notice Regarding Revision of Dividend Forecast", "/eng/ir/library/report", d2),
        _tok_item("剰余金の配当に関するお知らせ", "/eng/ir/library/report", d2),
    )
    report, stories = _run_tok(monkeypatch, tmp_path, markup)
    # Two items share one library link and both are published.
    assert sorted(s.headline for s in stories.values()) == [
        "Announcement of 3rd Quarter Business Results", "Notice Regarding Revision of Dividend Forecast",
    ]
    for story in stories.values():
        ref = story.sources[0]
        assert ref.url == "https://www.tok.co.jp/eng/ir/library/report"
        assert ref.excerpt_original is None and ref.image_url is None
        assert story.eeva_summary is None
    assert len(set(stories)) == 2
    assert any(why == "Japanese-only item (never translated)" for _, _, why in report.suppressed_items)


def test_pipeline_rerun_is_idempotent(monkeypatch, tmp_path):
    markup = _tok_page(_tok_item("Notice Regarding Dividends of Surplus", "/eng/ir/library/report", _recent_jst_day(1)))
    _run_tok(monkeypatch, tmp_path, markup)
    recorder = _Recorder(_response(_TOK.canonical_url, markup))
    recorder.clock = 10**12  # past the hourly limit
    monkeypatch.setattr(issuer_news_page, "FetchHooks", lambda: recorder.hooks())
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(to_daily_news_feed_source(_TOK),))
    assert report.stories_published == 0
    assert len(daily_news_store.load_stories(tmp_path)) == 1


def test_pipeline_layout_change_warns_and_publishes_nothing(monkeypatch, tmp_path):
    markup = _tok_page(
        _tok_item("Notice Regarding Dividends of Surplus", "/eng/ir/library/report", _recent_jst_day(1)),
        _tok_item("Notice of Something", "/eng/ir/x", when=None),
    )
    report, stories = _run_tok(monkeypatch, tmp_path, markup)
    assert stories == {}
    assert report.source_failures[_TOK.issuer_name] == LAYOUT_CHANGED
    assert any("news page layout changed (item 2 has no parseable date)" in w for w in report.warnings)


# --- backtest ------------------------------------------------------------------

_AS_OF = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def test_backtest_reads_every_saved_copy_and_fails_none():
    outcomes = [
        backtest.run_source(entry, days=90, now=_AS_OF, fixtures=FIXTURES)
        for entry in JAPAN_NEWS_PAGE_SOURCE_REGISTRY
    ]
    assert [o.source_id for o in outcomes if o.failed] == []
    for outcome in outcomes:
        assert outcome.items, outcome.source_id
        for item in outcome.items:
            assert item.published_at[:10] >= "2026-09-17"
            assert item.tier in {"High", "Early", "Background", None}
            assert item.reasons
    text = backtest.render(outcomes, days=90, show_dropped=True)
    assert "Not read: none" in text
    assert "Every source below is disabled" in text


def test_backtest_reports_a_layout_change_as_not_read(tmp_path):
    (tmp_path / "tokyo-ohka-ir-news-page.html").write_text("<html><body>new</body></html>", encoding="utf-8")
    outcome = backtest.run_source(_TOK, days=90, now=_AS_OF, fixtures=tmp_path)
    assert outcome.failed and outcome.items == []
    assert outcome.fetch_line.startswith("NOT READ: LayoutChanged")


def test_backtest_rejects_an_unknown_source(capsys):
    assert backtest.main(["--source", "no-such-source"]) == 2


# --- worker ----------------------------------------------------------------------

def test_worker_writes_no_status_row_when_a_news_page_is_not_due(tmp_path, monkeypatch, capsys):
    from scripts import daily_news_worker
    from src.config.settings import Settings
    from src.data_access.daily_news import daily_news_backend
    from src.data_access.daily_news.rss_atom_client import FeedFetchResult

    source = to_daily_news_feed_source(_TOK)
    monkeypatch.setattr(daily_news_worker, "PILOT_FEEDS", (source,))
    monkeypatch.setattr(daily_news_worker, "_run_editorial_tick", lambda _settings: None)  # no network
    monkeypatch.setattr(daily_news_worker, "_run_filing_signal_projection", lambda _settings: None)
    monkeypatch.setattr(
        daily_news_pipeline, "fetch_source",
        lambda _source, _cache_dir: FeedFetchResult(entries=(), failure_code=None, note=NOT_DUE),
    )
    settings = Settings(db_backend="sqlite", state_db_path=str(tmp_path / "state.db"), cache_dir=tmp_path / "cache")
    scan_status_repository = daily_news_backend.get_daily_news_scan_status_repository(settings)

    daily_news_worker.run_one_tick(settings, scan_status_repository)

    assert scan_status_repository.get_feed_status(_TOK.issuer_name) is None
    assert "tokyo-ohka-ir-news-page (" in capsys.readouterr().out.split("not due")[0]
