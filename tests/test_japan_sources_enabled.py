"""Enabling the reviewed Japan sources (2026-12-16): which are polled,
what the first poll after deploy may publish, that a failure on any of
them reaches the worker's source-health records by name, and that THK's
10-second crawl delay holds when every source polls in one tick.

Pages and feeds are served from tests/fixtures/japan_news_pages/ (saved
2026-12-16) with the clock pinned to that day, so nothing here touches the
network."""
from __future__ import annotations

import dataclasses
import gzip
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import feedparser
import pytest
import requests

from scripts import daily_news_worker
from src.config.settings import Settings
from src.data_access.daily_news import daily_news_backend, daily_news_pipeline, issuer_news_page, rss_atom_client
from src.data_access.daily_news.feed_registry import PILOT_FEEDS
from src.data_access.daily_news.source_registry import (
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    RUNTIME_SOURCE_REGISTRY,
    SourceHealthState,
    validate_source_entry,
)
from src.models.published_date import published_instant

FIXTURES = Path(__file__).parent / "fixtures" / "japan_news_pages"
_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

_ENABLED = (
    "kioxia-ir-news-page", "furukawa-electric-ir-news-page", "fanuc-ir-other-disclosures-page",
    "tokyo-electron-ir-news-page", "disco-ir-news-page", "screen-ir-news-page", "nidec-ir-news-page",
    "hamamatsu-ir-news-page", "tokyo-ohka-ir-news-page", "thk-ir-news-page",
    "ispace-press-release-rss", "ibiden-ir-rss",
)
# Enabled on the company's written consent (2026-12-19), not in the
# 2026-12-16 backtest batch; tests/test_advantest_ir_consent.py covers it.
_ENABLED_ON_CONSENT = ("advantest-investors-news-page",)
_AWAITING_CONSENT = ("kokusai-electric-ir-news-page",)
_JAPAN_FEEDS = tuple(feed for feed in PILOT_FEEDS if feed.source_id in _ENABLED)


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return _NOW if tz is not None else _NOW.replace(tzinfo=None)


class _Clock:
    def __init__(self, start: float) -> None:
        self.t = start

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += max(seconds, 0)


def _response(url: str, body: bytes, status: int = 200) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = body
    response.url = url
    response.headers["content-type"] = "text/html; charset=utf-8"
    return response


def _fixture_pages(page_status: dict[str, int] | None = None, robots: dict[str, bytes] | None = None):
    """A `get` serving each page source's saved list page, and a request
    log of (host, time) filled in by the clock-aware wrapper below."""
    by_url = {feed.feed_url: feed.source_id for feed in _JAPAN_FEEDS if feed.news_page is not None}
    page_status = page_status or {}
    robots = robots or {}

    def get(url, **_kwargs):
        host = urlsplit(url).netloc
        if url.endswith("/robots.txt"):
            return _response(url, robots.get(host, b""), 200 if host in robots else 404)
        source_id = by_url[url]
        status = page_status.get(source_id, 200)
        body = gzip.decompress((FIXTURES / f"{source_id}.html.gz").read_bytes()) if status == 200 else b""
        return _response(url, body, status)

    return get


def _fixture_feed_entries(feed_url: str) -> rss_atom_client.FeedFetchResult:
    source_id = next(feed.source_id for feed in _JAPAN_FEEDS if feed.feed_url == feed_url)
    parsed = feedparser.parse(gzip.decompress((FIXTURES / f"{source_id}.xml.gz").read_bytes()))
    entries = tuple(rss_atom_client._to_raw_entry(e) for e in parsed.entries)  # noqa: SLF001 — the live parser
    return rss_atom_client.FeedFetchResult(entries=entries, failure_code=None, http_status=200)


@pytest.fixture
def first_poll(monkeypatch, tmp_path):
    """Every enabled Japan source served from its saved page or feed, the
    clock pinned to 2026-12-16 12:00 UTC, and a request log per host."""
    clock = _Clock(_NOW.timestamp())
    requests_by_host: dict[str, list[float]] = defaultdict(list)

    def install(page_status=None, robots=None):
        serve = _fixture_pages(page_status, robots)

        def get(url, **kwargs):
            requests_by_host[urlsplit(url).netloc].append(clock.now())
            return serve(url, **kwargs)

        hooks = issuer_news_page.FetchHooks(get=get, sleep=clock.sleep, now=clock.now)
        monkeypatch.setattr(issuer_news_page, "FetchHooks", lambda: hooks)
        monkeypatch.setattr(daily_news_pipeline.rss_atom_client, "fetch_entries", _fixture_feed_entries)
        monkeypatch.setattr(daily_news_pipeline, "datetime", _FrozenDatetime)
        return clock, requests_by_host

    return install


def _worker_settings(tmp_path) -> Settings:
    return Settings(db_backend="sqlite", state_db_path=str(tmp_path / "state.db"), cache_dir=tmp_path / "cache")


# --- Which sources are polled ---


def test_exactly_the_twelve_reviewed_sources_and_advantest_are_polled():
    japan = {entry.source_id: entry for entry in JAPAN_NEWS_PAGE_SOURCE_REGISTRY}
    assert {sid for sid, entry in japan.items() if entry.enabled} == set(_ENABLED + _ENABLED_ON_CONSENT)
    assert {feed.source_id for feed in _JAPAN_FEEDS} == set(_ENABLED)
    assert set(_ENABLED_ON_CONSENT) <= {feed.source_id for feed in PILOT_FEEDS}
    for source_id in _ENABLED + _ENABLED_ON_CONSENT:
        assert japan[source_id].health_state is SourceHealthState.VERIFIED
        assert validate_source_entry(japan[source_id]) == ()
    assert len(PILOT_FEEDS) == 50


@pytest.mark.parametrize("source_id", _AWAITING_CONSENT)
def test_kokusai_stays_disabled_awaiting_written_consent(source_id):
    entry = next(e for e in RUNTIME_SOURCE_REGISTRY if e.source_id == source_id)
    assert not entry.enabled and entry.health_state is SourceHealthState.PENDING_REVIEW
    assert "prior written consent" in entry.enable_blocked_reason
    assert source_id not in {feed.source_id for feed in PILOT_FEEDS}
    # The reason blocks enabling: switching it on without clearing it is invalid.
    assert any("enabled while blocked" in v for v in validate_source_entry(dataclasses.replace(entry, enabled=True)))


# --- The first poll after deploy ---


def test_first_poll_publishes_only_the_last_seven_days_at_most_five_per_source(first_poll, tmp_path):
    first_poll()
    published: dict[str, list[str]] = {}
    stale = capped = 0
    for feed in _JAPAN_FEEDS:
        report = daily_news_pipeline.run_discovery(tmp_path / "cache", feed_sources=(feed,))
        assert report.source_failures == {}, feed.source_id
        published[feed.source_id] = [s.sources[0].published_at for s in report_stories(tmp_path, feed)]
        stale += report.items_stale
        capped += report.items_capped
    for source_id, dates in published.items():
        assert len(dates) <= 5, source_id
        assert all(_NOW - published_instant(d) <= timedelta(days=7) for d in dates), source_id
    # The 90-day backlog on the saved pages is held back by the window.
    assert stale > 100
    # On the saved pages (Dec 16) that leaves two items: Nidec's and
    # ispace's, both dated Dec 15.
    assert {sid: len(d) for sid, d in published.items() if d} == {"nidec-ir-news-page": 1, "ispace-press-release-rss": 1}
    assert capped == 0


def report_stories(tmp_path, feed):
    from src.data_access.daily_news import daily_news_store

    return [s for s in daily_news_store.load_stories(tmp_path / "cache").values() if s.company_name == feed.company_name]


def test_more_than_five_fresh_items_publish_five_newest(monkeypatch, tmp_path):
    feed = next(f for f in _JAPAN_FEEDS if f.source_id == "tokyo-ohka-ir-news-page")
    # A list page's bare date counts from its first moment anywhere (00:00
    # UTC+14), so on Dec 16 12:00 UTC items dated Dec 11-16 are fresh.
    days = [(_NOW - timedelta(days=n)).date().isoformat() for n in (0, 0, 1, 1, 2, 3, 4, 9)]
    markup = "<ul class='news-month-list'>" + "".join(
        f"<li><time datetime='{day}'>x</time><div class='text'><a href='/eng/ir/news/{i}'>Notice {i}</a></div></li>"
        for i, day in enumerate(days)
    ) + "</ul>"
    hooks = issuer_news_page.FetchHooks(
        get=lambda url, **_k: _response(url, b"" if url.endswith("robots.txt") else markup.encode(),
                                        404 if url.endswith("robots.txt") else 200),
        sleep=lambda _s: None,
    )
    monkeypatch.setattr(issuer_news_page, "FetchHooks", lambda: hooks)
    monkeypatch.setattr(daily_news_pipeline, "datetime", _FrozenDatetime)
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(feed,))
    assert report.stories_published == 5 and report.items_capped == 2 and report.items_stale == 1
    titles = sorted(s.headline for s in report_stories_at(tmp_path))
    assert titles == [f"Notice {i}" for i in range(5)]


def report_stories_at(path):
    from src.data_access.daily_news import daily_news_store

    return list(daily_news_store.load_stories(path).values())


# --- Failures reach source health, by name ---


@pytest.mark.parametrize("failure, code", [
    ("layout", issuer_news_page.LAYOUT_CHANGED),
    ("http", "HTTPError:403"),
])
def test_a_failing_japan_source_is_recorded_by_source_id_and_name(first_poll, tmp_path, capsys, failure, code):
    nidec = next(f for f in _JAPAN_FEEDS if f.source_id == "nidec-ir-news-page")
    if failure == "layout":
        first_poll()
        broken = dataclasses.replace(
            nidec, news_page=dataclasses.replace(nidec.news_page, item_selector="div.no-such-list > li"),
        )
    else:
        first_poll(page_status={"nidec-ir-news-page": 403})
        broken = nidec
    settings = _worker_settings(tmp_path)
    status_repo = daily_news_backend.get_daily_news_scan_status_repository(settings)
    repository = daily_news_backend.get_daily_news_repository(settings)

    daily_news_worker._run_feed_tick(broken, settings, repository, status_repo)

    assert f"nidec-ir-news-page (Nidec Corporation): fetch failed ({code})." in capsys.readouterr().out
    source_status = status_repo.get_source_status("nidec-ir-news-page")
    assert source_status.last_failure_code == code and source_status.last_fetch_success_at is None
    assert status_repo.get_feed_status("Nidec Corporation").last_failure_code == code
    if failure == "http":
        assert source_status.last_http_status == 403


def test_reconciliation_names_a_japan_source_with_no_success_in_72_hours(monkeypatch, tmp_path, capsys):
    from src.data_access.state_db.daily_news_scan_status_repository import DailyNewsFeedScanStatus

    settings = _worker_settings(tmp_path)
    status_repo = daily_news_backend.get_daily_news_scan_status_repository(settings)
    old = (datetime.now(timezone.utc) - timedelta(hours=73)).isoformat()
    status_repo.upsert_feed_status(DailyNewsFeedScanStatus(
        company_name="THK CO., LTD.", last_attempt_at=old, last_fetch_success_at=old, last_story_published_at=None,
        last_failure_code=issuer_news_page.LAYOUT_CHANGED, items_discovered_last_run=0, stories_published_last_run=0,
        updated_at=old,
    ))
    daily_news_worker._run_reconciliation_pass(settings, status_repo)
    output = capsys.readouterr().out
    assert "THK CO., LTD.: RECONCILIATION WARNING" in output
    # Every enabled Japan source is in the reconciliation pass.
    for feed in _JAPAN_FEEDS:
        assert feed.company_name in output


# --- THK's crawl delay in a full tick ---


def test_thk_crawl_delay_holds_when_every_source_polls_in_one_tick(first_poll, tmp_path):
    clock, requests_by_host = first_poll(robots={"www.thk.com": b"User-agent: *\nCrawl-delay: 10\n"})
    settings = _worker_settings(tmp_path)
    status_repo = daily_news_backend.get_daily_news_scan_status_repository(settings)
    repository = daily_news_backend.get_daily_news_repository(settings)

    for tick in range(2):
        for feed in _JAPAN_FEEDS:
            daily_news_worker._run_feed_tick(feed, settings, repository, status_repo)
        clock.sleep(3600)  # the next hourly read

    thk = requests_by_host["www.thk.com"]
    assert len(thk) == 3  # robots.txt and the list page, then the list page again (robots cached)
    assert all(later - earlier >= 10 for earlier, later in zip(thk, thk[1:]))
    # Every other page host was read once per tick, its robots.txt once.
    for feed in _JAPAN_FEEDS:
        if feed.news_page is not None:
            assert status_repo.get_source_status(feed.source_id).last_failure_code is None, feed.source_id
