"""editorial_pipeline.run_editorial_discovery / select_visible_editorial_stories
— mocked HTTP via monkeypatching rss_atom_client.fetch_entries, zero real
network calls, mirroring tests/test_daily_news_rss_atom_client.py's own
convention. Uses a real temp cache_dir (pytest's tmp_path), never the
production data/cache/ directory."""
from __future__ import annotations

from dataclasses import replace

import os

import pytest

from datetime import datetime, timedelta, timezone

from src.data_access.daily_news import editorial_pipeline
from src.data_access.daily_news.editorial_story_store import load_stories
from src.data_access.daily_news.rss_atom_client import FeedFetchResult, RawFeedEntry
from src.data_access.daily_news.source_registry import DailyNewsSourceEntry, SourceCategory, SourceFormat, SourceHealthState
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier

_LICENSING = "Independent journalism test fixture."


def _source(source_id: str = "test-cnbc-rss", attribution_label: str = "CNBC") -> DailyNewsSourceEntry:
    return DailyNewsSourceEntry(
        source_id=source_id, category=SourceCategory.INDEPENDENT_NEWS, format=SourceFormat.RSS_ATOM,
        canonical_url="https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=1",
        domains=("www.cnbc.com",), jurisdiction="United States", enabled=True,
        health_state=SourceHealthState.VERIFIED, attribution_label=attribution_label,
        licensing_classification=_LICENSING, priority=1, issuer_agnostic=True, allowlisted=True,
    )


def _entry(
    title: str = "Oracle Corporation reports strong AI cloud demand",
    link: str = "https://www.cnbc.com/2026/09/11/oracle-ai-cloud.html",
    published_at: str | None = None,
    summary: str | None = "Oracle Corporation said AI cloud demand drove revenue higher this quarter.",
) -> RawFeedEntry:
    if published_at is None:
        published_at = datetime.now(timezone.utc).isoformat()
    return RawFeedEntry(title=title, link=link, published_at=published_at, summary=summary)


def _patch_fetch(monkeypatch, results_by_url: dict[str, FeedFetchResult]) -> None:
    def fake_fetch_entries(feed_url: str) -> FeedFetchResult:
        return results_by_url.get(feed_url, FeedFetchResult(entries=(), failure_code=None))

    monkeypatch.setattr(editorial_pipeline.rss_atom_client, "fetch_entries", fake_fetch_entries)


# --- Basic publish path -------------------------------------------------


def test_qualifying_item_is_published(tmp_path, monkeypatch):
    source = _source()
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(_entry(),), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    assert report.source_failures == {}
    stories = load_stories(tmp_path)
    assert len(stories) == 1
    story = next(iter(stories.values()))
    assert story.headline == "Oracle Corporation reports strong AI cloud demand"
    assert story.matched_companies == ("Oracle Corporation",)
    assert story.identified_companies == ("Oracle Corporation",)
    assert story.matched_themes == ("ai-buildout",)
    assert story.publisher == "CNBC"
    assert story.source_url == "https://www.cnbc.com/2026/09/11/oracle-ai-cloud.html"


# --- Fail-closed / no-match ------------------------------------------


def test_no_match_item_is_not_published(tmp_path, monkeypatch):
    source = _source()
    off_topic = _entry(title="Record U.S. cyclosporiasis outbreak is over, CDC says", summary=None)
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(off_topic,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_match == 1
    assert load_stories(tmp_path) == {}


# --- URL gate -------------------------------------------------------


def test_off_domain_link_is_rejected(tmp_path, monkeypatch):
    source = _source()
    off_domain = _entry(link="https://www.businesswire.com/news/oracle-ai")
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(off_domain,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


# --- Freshness (72h) --------------------------------------------------


def test_stale_item_beyond_72_hours_is_excluded(tmp_path, monkeypatch):
    source = _source()
    stale = _entry(published_at=(datetime.now(timezone.utc) - timedelta(hours=73)).isoformat())
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(stale,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_stale == 1


def test_item_within_72_hours_is_included(tmp_path, monkeypatch):
    source = _source()
    fresh = _entry(published_at=(datetime.now(timezone.utc) - timedelta(hours=71)).isoformat())
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(fresh,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1


# --- Dedup: canonical URL and normalized title + publisher --------------


def test_duplicate_canonical_url_within_one_run_is_deduplicated(tmp_path, monkeypatch):
    source = _source()
    same_url_twice = (_entry(title="Oracle Corporation AI news A"), _entry(title="Oracle Corporation AI news A"))
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=same_url_twice, failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    # Second occurrence, same run: caught by the in-run normalized-URL
    # dedup set (the store itself isn't updated mid-run, so
    # items_already_seen — the cross-run story_id-in-store idempotency
    # check — is 0 here; that path is proven separately below).
    assert report.items_duplicate == 1
    assert report.items_already_seen == 0


def test_rediscovering_the_same_item_on_a_second_run_is_idempotent(tmp_path, monkeypatch):
    source = _source()
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(_entry(),), failure_code=None)})

    first = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))
    second = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert first.stories_published == 1
    assert second.stories_published == 0
    assert second.items_already_seen == 1
    assert len(load_stories(tmp_path)) == 1


def test_duplicate_title_and_publisher_different_url_is_deduplicated(tmp_path, monkeypatch):
    source = _source()
    first = _entry(link="https://www.cnbc.com/2026/09/11/oracle-a.html", title="Oracle Corporation posts AI cloud growth")
    duplicate = _entry(link="https://www.cnbc.com/2026/09/11/oracle-a-amp.html", title="Oracle Corporation posts AI cloud growth")
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(first, duplicate), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    assert report.items_duplicate == 1


def test_same_title_different_publisher_is_not_a_duplicate(tmp_path, monkeypatch):
    cnbc = _source(source_id="cnbc-x", attribution_label="CNBC")
    korea_herald = DailyNewsSourceEntry(
        source_id="kh-x", category=SourceCategory.INDEPENDENT_NEWS, format=SourceFormat.RSS_ATOM,
        canonical_url="https://www.koreaherald.com/rss/kh_Business", domains=("www.koreaherald.com",),
        jurisdiction="South Korea", enabled=True, health_state=SourceHealthState.VERIFIED,
        attribution_label="The Korea Herald", licensing_classification=_LICENSING, priority=1,
        issuer_agnostic=True, allowlisted=True,
    )
    shared_title = "Oracle Corporation posts AI cloud growth"
    _patch_fetch(monkeypatch, {
        cnbc.canonical_url: FeedFetchResult(
            entries=(_entry(link="https://www.cnbc.com/a.html", title=shared_title),), failure_code=None,
        ),
        korea_herald.canonical_url: FeedFetchResult(
            entries=(_entry(link="https://www.koreaherald.com/article/1", title=shared_title),), failure_code=None,
        ),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(cnbc, korea_herald))

    # EXPECTATION DELIBERATELY INVERTED, 2026-11-23 (cross-publisher
    # dedupe). This control was written when publisher was part of the
    # duplicate key, so one story carried by two outlets produced two
    # entries — read as independent corroboration. In the live feed
    # that produced visible duplicates at the top of High Signals, so
    # the first-seen story now wins and the second is suppressed.
    #
    # An IDENTICAL headline is the strongest possible same-story
    # signal, so if anything is deduped across publishers, this is.
    # The corroboration case the original test protected is preserved
    # in the companion test below: two DIFFERENT stories from two
    # outlets are still both kept.
    assert report.stories_published == 1
    assert report.items_duplicate == 1


def test_two_different_stories_from_two_publishers_are_both_kept(tmp_path, monkeypatch):
    """The other half of the inversion above. Cross-publisher dedupe
    must suppress the same story told twice, never two outlets
    reporting different things on the same day — that would hide real
    coverage, which is a far worse failure than a visible duplicate."""
    cnbc = _source(source_id="cnbc-y", attribution_label="CNBC")
    korea_herald = DailyNewsSourceEntry(
        source_id="kh-y", category=SourceCategory.INDEPENDENT_NEWS, format=SourceFormat.RSS_ATOM,
        canonical_url="https://www.koreaherald.com/rss/kh_Business", domains=("www.koreaherald.com",),
        jurisdiction="South Korea", enabled=True, health_state=SourceHealthState.VERIFIED,
        attribution_label="The Korea Herald", licensing_classification=_LICENSING, priority=1,
        issuer_agnostic=True, allowlisted=True,
    )
    _patch_fetch(monkeypatch, {
        cnbc.canonical_url: FeedFetchResult(
            entries=(_entry(link="https://www.cnbc.com/b.html",
                            title="Oracle Corporation posts AI cloud growth"),), failure_code=None,
        ),
        korea_herald.canonical_url: FeedFetchResult(
            entries=(_entry(link="https://www.koreaherald.com/article/2",
                            title="SK hynix begins HBM4 mass production at Icheon"),), failure_code=None,
        ),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(cnbc, korea_herald))

    assert report.stories_published == 2
    assert report.items_duplicate == 0


# --- Per-feed persistence cap (max 5 new stories per feed per run) ------


def test_no_more_than_five_stories_persist_from_one_feed_in_one_run(tmp_path, monkeypatch):
    source = _source()
    entries = tuple(
        _entry(
            title=f"Oracle Corporation update {i}",
            link=f"https://www.cnbc.com/2026/09/11/oracle-update-{i}.html",
            published_at=(datetime.now(timezone.utc) - timedelta(hours=i)).isoformat(),
        )
        for i in range(8)  # 8 qualifying entries, one feed, one run
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=entries, failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 5
    assert report.items_capped == 3
    stored = load_stories(tmp_path)
    assert len(stored) == 5


def test_per_feed_cap_keeps_the_five_newest_not_an_arbitrary_five(tmp_path, monkeypatch):
    source = _source()
    entries = tuple(
        _entry(
            title=f"Oracle Corporation update {i}",
            link=f"https://www.cnbc.com/2026/09/11/oracle-update-{i}.html",
            published_at=(datetime.now(timezone.utc) - timedelta(hours=i)).isoformat(),
        )
        for i in range(8)  # i=0 is newest (0 hours ago), i=7 is oldest (7 hours ago)
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=entries, failure_code=None)})

    editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    kept_titles = {s.headline for s in load_stories(tmp_path).values()}
    assert kept_titles == {f"Oracle Corporation update {i}" for i in range(5)}  # the 5 newest (i=0..4)


def test_per_feed_cap_is_independent_per_feed_not_shared_across_feeds(tmp_path, monkeypatch):
    cnbc = _source(source_id="cnbc-x", attribution_label="CNBC")
    korea_herald = DailyNewsSourceEntry(
        source_id="kh-x", category=SourceCategory.INDEPENDENT_NEWS, format=SourceFormat.RSS_ATOM,
        canonical_url="https://www.koreaherald.com/rss/kh_Business", domains=("www.koreaherald.com",),
        jurisdiction="South Korea", enabled=True, health_state=SourceHealthState.VERIFIED,
        attribution_label="The Korea Herald", licensing_classification=_LICENSING, priority=1,
        issuer_agnostic=True, allowlisted=True,
    )
    # Distinct subjects per entry, not an indexed suffix. The original
    # fixture used "Oracle Corporation CNBC update {i}", six headlines
    # differing only by a single digit — which near-duplicate detection
    # correctly collapses into one story. This test is about the
    # per-feed cap, so its fixture must not also be a pile of
    # duplicates.
    _CNBC_SUBJECTS = ("cloud backlog", "database licensing", "Austin campus",
                      "autonomous systems", "healthcare unit", "fiscal guidance")
    _KH_SUBJECTS = ("foundry yields", "Pyeongtaek fab", "display spin-off",
                    "network equipment", "retail arm", "logistics venture")
    cnbc_entries = tuple(
        _entry(title=f"Oracle Corporation reports on its {subject}", link=f"https://www.cnbc.com/cnbc-{i}.html")
        for i, subject in enumerate(_CNBC_SUBJECTS)
    )
    kh_entries = tuple(
        _entry(title=f"Samsung Electronics advances its {subject}", link=f"https://www.koreaherald.com/kh-{i}")
        for i, subject in enumerate(_KH_SUBJECTS)
    )
    _patch_fetch(monkeypatch, {
        cnbc.canonical_url: FeedFetchResult(entries=cnbc_entries, failure_code=None),
        korea_herald.canonical_url: FeedFetchResult(entries=kh_entries, failure_code=None),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(cnbc, korea_herald))

    assert report.stories_published == 10  # 5 + 5, each feed capped independently
    assert report.items_capped == 2  # 1 dropped from each feed's own 6th entry
    stored = load_stories(tmp_path)
    cnbc_count = sum(1 for s in stored.values() if s.source_feed_id == "cnbc-x")
    kh_count = sum(1 for s in stored.values() if s.source_feed_id == "kh-x")
    assert cnbc_count == 5
    assert kh_count == 5


def test_five_or_fewer_qualifying_entries_are_all_persisted_uncapped(tmp_path, monkeypatch):
    source = _source()
    entries = tuple(
        _entry(title=f"Oracle Corporation update {i}", link=f"https://www.cnbc.com/oracle-{i}.html")
        for i in range(4)
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=entries, failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 4
    assert report.items_capped == 0


# --- Failure isolation --------------------------------------------------


def test_one_source_failure_does_not_block_another_source(tmp_path, monkeypatch):
    good = _source(source_id="good-rss")
    bad = _source(source_id="bad-rss")
    bad_url = bad.canonical_url.replace("id=1", "id=2")
    bad_entry = DailyNewsSourceEntry(
        source_id="bad-rss", category=SourceCategory.INDEPENDENT_NEWS, format=SourceFormat.RSS_ATOM,
        canonical_url=bad_url, domains=("www.cnbc.com",), jurisdiction="United States", enabled=True,
        health_state=SourceHealthState.VERIFIED, attribution_label="CNBC", licensing_classification=_LICENSING,
        priority=1, issuer_agnostic=True, allowlisted=True,
    )
    _patch_fetch(monkeypatch, {
        good.canonical_url: FeedFetchResult(entries=(_entry(),), failure_code=None),
        bad_url: FeedFetchResult(entries=(), failure_code="ConnectionError"),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(good, bad_entry))

    assert report.stories_published == 1
    assert report.source_failures == {"bad-rss": "ConnectionError"}


# --- Excerpt / no fabricated fallback ------------------------------------


def test_missing_description_omits_excerpt_entirely_no_fallback(tmp_path, monkeypatch):
    source = _source()
    no_desc = _entry(summary=None)
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(no_desc,), failure_code=None)})

    editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    story = next(iter(load_stories(tmp_path).values()))
    assert story.excerpt is None


def test_unusable_html_only_description_omits_excerpt(tmp_path, monkeypatch):
    source = _source()
    html_only = _entry(summary="<div></div>")
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(html_only,), failure_code=None)})

    editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    story = next(iter(load_stories(tmp_path).values()))
    assert story.excerpt is None


def test_present_description_produces_a_real_extractive_excerpt(tmp_path, monkeypatch):
    source = _source()
    with_desc = _entry(summary="<p>Oracle Corporation said AI cloud demand drove revenue higher.</p>")
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(with_desc,), failure_code=None)})

    editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    story = next(iter(load_stories(tmp_path).values()))
    assert story.excerpt == "Oracle Corporation said AI cloud demand drove revenue higher."
    assert "<p>" not in story.excerpt


# --- select_visible_editorial_stories: freshness/caps ---------------------


def _story(
    story_id: str, source_feed_id: str, hours_ago: float, headline: str = "Oracle Corporation AI news",
    matched_companies: tuple[str, ...] = ("Oracle Corporation",),
    tier: NewsMaterialityTier | None = NewsMaterialityTier.BACKGROUND,
) -> EditorialStory:
    # Background by default: the 72-hour window and the per-source and
    # total caps apply to Background only (Signals selection fix,
    # 2026-12-18), so these selection tests pin them on Background
    # stories. High and Early are covered in
    # tests/test_signal_selection_events.py.
    published_at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    return EditorialStory(
        id=story_id, headline=headline, publisher="CNBC", source_url=f"https://www.cnbc.com/{story_id}.html",
        published_at=published_at, retrieved_at=published_at, excerpt=None,
        matched_companies=matched_companies, matched_themes=(), source_feed_id=source_feed_id,
        materiality_tier=tier,
    )


def test_select_visible_excludes_stories_older_than_72_hours():
    stories = {
        "a": _story("a", "src-1", hours_ago=1),
        "b": _story("b", "src-1", hours_ago=73),
    }
    visible = editorial_pipeline.select_visible_editorial_stories(stories)
    assert [s.id for s in visible] == ["a"]


def test_select_visible_caps_at_five_per_source():
    stories = {f"s{i}": _story(f"s{i}", "src-1", hours_ago=i) for i in range(8)}
    visible = editorial_pipeline.select_visible_editorial_stories(stories)
    assert len(visible) == 5
    assert [s.id for s in visible] == ["s0", "s1", "s2", "s3", "s4"]  # newest (smallest hours_ago) first


def test_select_visible_caps_at_twenty_total_across_sources():
    stories = {}
    for source_n in range(6):  # 6 sources * 5 each = 30 candidates, capped to 20 total
        for i in range(5):
            key = f"src{source_n}-{i}"
            stories[key] = _story(key, f"src-{source_n}", hours_ago=source_n * 10 + i)
    visible = editorial_pipeline.select_visible_editorial_stories(stories)
    assert len(visible) == 20


def test_select_visible_sorts_newest_first():
    stories = {
        "old": _story("old", "src-1", hours_ago=10),
        "new": _story("new", "src-1", hours_ago=1),
    }
    visible = editorial_pipeline.select_visible_editorial_stories(stories)
    assert [s.id for s in visible] == ["new", "old"]


def test_select_visible_empty_store_returns_empty_tuple():
    assert editorial_pipeline.select_visible_editorial_stories({}) == ()


# ============================================================
# System-wide company-matched-news fix (design/DECISIONS.md) —
# select_visible_editorial_stories_for_company(): the per-company
# counterpart, queried against the FULL persisted store, never the
# cross-company-capped select_visible_editorial_stories() output above.
# Generic — no company-specific test setup beyond the company_name
# argument itself.
# ============================================================


def test_for_company_filters_by_matched_companies_membership():
    stories = {
        "a": _story("a", "src-1", hours_ago=1, matched_companies=("Oracle Corporation",)),
        "b": _story("b", "src-1", hours_ago=1, matched_companies=("Intel Corp.",)),
    }
    visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Oracle Corporation")
    assert [s.id for s in visible] == ["a"]


def test_for_company_excludes_stories_older_than_72_hours():
    stories = {
        "a": _story("a", "src-1", hours_ago=1),
        "b": _story("b", "src-1", hours_ago=73),
    }
    visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Oracle Corporation")
    assert [s.id for s in visible] == ["a"]


def test_for_company_still_caps_at_five_per_source():
    stories = {
        f"s{i}": _story(f"s{i}", "src-1", hours_ago=i, matched_companies=("Oracle Corporation",))
        for i in range(8)
    }
    visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Oracle Corporation")
    assert len(visible) == 5
    assert [s.id for s in visible] == ["s0", "s1", "s2", "s3", "s4"]  # newest (smallest hours_ago) first


def test_for_company_sorts_newest_first():
    stories = {
        "old": _story("old", "src-1", hours_ago=10),
        "new": _story("new", "src-1", hours_ago=1),
    }
    visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Oracle Corporation")
    assert [s.id for s in visible] == ["new", "old"]


def test_for_company_never_applies_the_cross_company_total_cap():
    # The core fix (requirement 1): a story matched to "Oracle
    # Corporation" ranked outside the shared top-20 (25 unrelated,
    # newer stories from 5 other companies/sources crowd it out of
    # select_visible_editorial_stories()) must still appear for its own
    # company via select_visible_editorial_stories_for_company().
    stories = {
        "oracle-story": _story(
            "oracle-story", "src-oracle", hours_ago=50, matched_companies=("Oracle Corporation",),
        ),
    }
    for source_n in range(5):
        for i in range(5):  # 5 sources * 5 each = 25 newer, unrelated stories
            key = f"crowd-{source_n}-{i}"
            stories[key] = _story(
                key, f"src-crowd-{source_n}", hours_ago=i, matched_companies=("Intel Corp.",),
            )

    # Confirm the crowding actually happens against the unmodified,
    # cross-company-capped selection — Oracle's story is excluded there.
    global_visible = editorial_pipeline.select_visible_editorial_stories(stories)
    assert len(global_visible) == 20
    assert "oracle-story" not in {s.id for s in global_visible}

    # But it still appears for its own company, un-crowded-out.
    company_visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Oracle Corporation")
    assert [s.id for s in company_visible] == ["oracle-story"]


def test_for_company_multi_company_story_appears_for_every_matched_company():
    stories = {
        "joint": _story(
            "joint", "src-1", hours_ago=1, headline="Amazon and Google both announced new AI infrastructure",
            matched_companies=("Amazon.com, Inc.", "Alphabet Inc."),
        ),
    }
    amazon_visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Amazon.com, Inc.")
    google_visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Alphabet Inc.")
    assert [s.id for s in amazon_visible] == ["joint"]
    assert [s.id for s in google_visible] == ["joint"]
    unrelated_visible = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Intel Corp.")
    assert unrelated_visible == ()


def test_for_company_empty_store_returns_empty_tuple():
    assert editorial_pipeline.select_visible_editorial_stories_for_company({}, "Oracle Corporation") == ()


def test_for_company_unmatched_company_returns_empty_tuple_not_an_error():
    stories = {"a": _story("a", "src-1", hours_ago=1, matched_companies=("Oracle Corporation",))}
    assert editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Intel Corp.") == ()


def test_global_select_visible_is_unaffected_by_the_new_per_company_function():
    # Regression: select_visible_editorial_stories() itself (the "All
    # companies" path) keeps, for Background, the same 72h freshness,
    # 5-per-source cap and 20-total cap — proven again
    # here alongside the new function's own tests for direct comparison.
    stories = {}
    for source_n in range(6):
        for i in range(5):
            key = f"src{source_n}-{i}"
            stories[key] = _story(key, f"src-{source_n}", hours_ago=source_n * 10 + i)
    visible = editorial_pipeline.select_visible_editorial_stories(stories)
    assert len(visible) == 20


# ============================================================
# Government / Public Sector Daily News lane (design/DECISIONS.md) —
# _NIST_SOURCE_ID is gated by _matches_nist_allow_list() instead of
# matched_companies_and_themes(), unchanged. Every other source_id
# (including a plain CNBC/Korea Herald one) keeps the exact existing
# gate — proven by test_no_match_item_is_not_published above, which is
# untouched by this batch, plus the mixed-run test below.
#
# Signals admission precision fix (P0.3, design/SIGNALS_ADMISSION_
# MATERIALITY_CALIBRATION_2026_09_15.md) — _SPACEFORCE_SOURCE_ID no
# longer bypasses the company/theme gate entirely. It keeps only a
# narrow exemption from the fail-closed matched_companies/matched_
# themes PRECONDITION; every Space Force item is now always routed
# through the same assess_admission() call every other non-NIST source
# already uses, so a routine personnel/leadership announcement with no
# disclosed contract, funded program, procurement, mission milestone,
# regulatory action, or measurable capacity change is rejected exactly
# like it would be for any other source (see the P0.3 regression tests
# below, after the original SpaceForce/NIST coverage in this block).
# ============================================================

_GOVERNMENT_LICENSING = "U.S. federal government work test fixture."


def _spaceforce_source(source_id: str = "spaceforce-news-rss") -> DailyNewsSourceEntry:
    return DailyNewsSourceEntry(
        source_id=source_id, category=SourceCategory.GOVERNMENT_POLICY, format=SourceFormat.RSS_ATOM,
        canonical_url="https://www.spaceforce.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=1060&max=10",
        domains=("www.spaceforce.mil",), jurisdiction="United States", enabled=True,
        health_state=SourceHealthState.VERIFIED, attribution_label="U.S. Space Force",
        licensing_classification=_GOVERNMENT_LICENSING, priority=1, issuer_agnostic=True,
    )


def _nist_source(source_id: str = "nist-news-rss") -> DailyNewsSourceEntry:
    return DailyNewsSourceEntry(
        source_id=source_id, category=SourceCategory.GOVERNMENT_POLICY, format=SourceFormat.RSS_ATOM,
        canonical_url="https://www.nist.gov/news-events/news/rss.xml",
        domains=("www.nist.gov",), jurisdiction="United States", enabled=True,
        health_state=SourceHealthState.VERIFIED,
        attribution_label="National Institute of Standards and Technology (NIST)",
        licensing_classification=_GOVERNMENT_LICENSING, priority=1, issuer_agnostic=True,
    )


def test_spaceforce_item_with_no_company_or_theme_match_is_now_rejected(tmp_path, monkeypatch):
    # P0.3: this item is still exempt from the fail-closed company/theme
    # PRECONDITION (items_no_match stays 0, unlike an ordinary source),
    # but it is no longer unconditionally admitted — with no matched
    # company, no matched theme, and no personnel/consumer-format/law-
    # firm phrase, assess_admission() has no basis to admit it and falls
    # through to its final no_qualifying_subject_evidence rejection, the
    # same as it would for any other source's evidence-free item.
    source = _spaceforce_source()
    no_match_item = _entry(
        title="US Space Force selects Texas as preferred location for third DARC site",
        link="https://www.spaceforce.mil/News/Article-Display/Article/4592096/darc-texas/",
        summary="The USSF has approved a preferred alternative for its third Deep Space Advanced Radar Capability site.",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(no_match_item,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_match == 0  # exempted from the precondition
    assert report.items_not_subject_relevant == 1  # but rejected by assess_admission() itself
    assert load_stories(tmp_path) == {}


def test_spaceforce_stale_item_is_still_excluded(tmp_path, monkeypatch):
    source = _spaceforce_source()
    stale = _entry(
        title="US Space Force selects Texas as preferred location for third DARC site",
        link="https://www.spaceforce.mil/News/Article-Display/Article/4592096/darc-texas/",
        published_at=(datetime.now(timezone.utc) - timedelta(hours=73)).isoformat(),
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(stale,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_stale == 1


def test_spaceforce_off_domain_link_is_still_rejected(tmp_path, monkeypatch):
    source = _spaceforce_source()
    off_domain = _entry(
        title="US Space Force selects Texas as preferred location for third DARC site",
        link="https://example.com/not-spaceforce",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(off_domain,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


def test_spaceforce_duplicate_within_one_run_is_still_deduplicated(tmp_path, monkeypatch):
    source = _spaceforce_source()
    item = _entry(
        title="US Space Force selects Texas as preferred location for third DARC site",
        link="https://www.spaceforce.mil/News/Article-Display/Article/4592096/darc-texas/",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(item, item), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    assert report.items_duplicate == 1


def test_spaceforce_failed_fetch_is_recorded_and_never_published(tmp_path, monkeypatch):
    source = _spaceforce_source()
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(), failure_code="HTTPError:503")})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.source_failures == {"spaceforce-news-rss": "HTTPError:503"}


def test_nist_item_matching_allow_list_publishes(tmp_path, monkeypatch):
    source = _nist_source()
    matching = _entry(
        title="NIST Awards Funding to Advance Domestic Semiconductor Manufacturing",
        link="https://www.nist.gov/news-events/news/2026/09/chips-funding",
        summary="The award, made under the CHIPS Act, supports new semiconductor fabrication capacity.",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(matching,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    assert report.items_no_match == 0
    story = next(iter(load_stories(tmp_path).values()))
    assert story.source_feed_id == "nist-news-rss"


def test_nist_off_topic_item_does_not_publish(tmp_path, monkeypatch):
    source = _nist_source()
    off_topic = _entry(
        title="NIST-Developed Quantum Sensors Improve Nuclear Monitoring",
        link="https://www.nist.gov/news-events/news/2026/09/quantum-sensors",
        summary="New X-ray measurements will allow scientists to more accurately monitor nuclear material.",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(off_topic,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_match == 1
    assert load_stories(tmp_path) == {}


def test_nist_stale_matching_item_is_still_excluded(tmp_path, monkeypatch):
    source = _nist_source()
    stale = _entry(
        title="NIST Awards Funding to Advance Domestic Semiconductor Manufacturing",
        link="https://www.nist.gov/news-events/news/2026/09/chips-funding",
        published_at=(datetime.now(timezone.utc) - timedelta(hours=73)).isoformat(),
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(stale,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_stale == 1


def test_nist_off_domain_matching_item_is_still_rejected(tmp_path, monkeypatch):
    source = _nist_source()
    off_domain = _entry(
        title="NIST Awards Funding to Advance Domestic Semiconductor Manufacturing",
        link="https://example.com/not-nist",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(off_domain,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


def test_nist_duplicate_within_one_run_is_still_deduplicated(tmp_path, monkeypatch):
    source = _nist_source()
    item = _entry(
        title="NIST Awards Funding to Advance Domestic Semiconductor Manufacturing",
        link="https://www.nist.gov/news-events/news/2026/09/chips-funding",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(item, item), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    assert report.items_duplicate == 1


def test_mixed_run_cnbc_gate_is_unaffected_by_government_sources(tmp_path, monkeypatch):
    # Proves the CNBC (INDEPENDENT_NEWS) source_id still goes through
    # the exact, unmodified company-or-theme gate in the same run that
    # also processes Space Force (precondition-exempt, but subject to
    # assess_admission() since P0.3) and NIST (allow-list gated)
    # sources — the three eligibility paths never interfere. The Space
    # Force item here names a funded program (a launch contract tied to
    # a satellite constellation mission) so it is genuinely admitted via
    # assess_admission()'s own theme match, proving this run's one
    # publish is a real admission decision, not a leftover bypass.
    cnbc = _source()
    spaceforce = _spaceforce_source()
    nist = _nist_source()

    cnbc_off_topic = _entry(title="Record U.S. cyclosporiasis outbreak is over, CDC says", summary=None)
    spaceforce_item = _entry(
        title="U.S. Space Force Awards $400 Million Launch Contract for National Security Satellite "
              "Constellation Mission",
        link="https://www.spaceforce.mil/News/Article-Display/Article/4592096/launch-contract/",
        summary=(
            "The U.S. Space Force awarded a $400 million launch contract to support a national security "
            "satellite constellation mission, funding a dedicated launch vehicle."
        ),
    )
    nist_off_topic = _entry(
        title="NIST-Developed Quantum Sensors Improve Nuclear Monitoring",
        link="https://www.nist.gov/news-events/news/2026/09/quantum-sensors",
    )
    _patch_fetch(monkeypatch, {
        cnbc.canonical_url: FeedFetchResult(entries=(cnbc_off_topic,), failure_code=None),
        spaceforce.canonical_url: FeedFetchResult(entries=(spaceforce_item,), failure_code=None),
        nist.canonical_url: FeedFetchResult(entries=(nist_off_topic,), failure_code=None),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(cnbc, spaceforce, nist))

    assert report.stories_published == 1  # only the Space Force item
    assert report.items_no_match == 2  # the CNBC and NIST off-topic items
    stories = load_stories(tmp_path)
    assert len(stories) == 1
    assert next(iter(stories.values())).source_feed_id == "spaceforce-news-rss"


# ============================================================
# P0.3 production wiring (Signals admission precision fix, design/
# SIGNALS_ADMISSION_MATERIALITY_CALIBRATION_2026_09_15.md / design/
# CURRENT_SIGNALS_POLICY_AND_GAP_INVENTORY_2026_09_15.md) — the DAF/
# Fixture-C regression already covered under "Signals admission/
# materiality precision fix — full regression matrix" further below
# (test_regression_daf_portfolio_executive_announcement_is_rejected,
# test_regression_space_executive_tied_to_funded_program_is_eligible)
# exercises the real run_editorial_discovery() pipeline, but through a
# generic, non-Space-Force source_id — so the rejecting fixture never
# actually reaches Space Force's own narrowed precondition exemption;
# it is blocked earlier, by the ordinary company/theme precondition,
# exactly like it would be for any other source, exemption or not. The
# three tests below use the real spaceforce-news-rss source_id (via
# _spaceforce_source()) to prove the exemption itself is wired
# correctly: a no-evidence item reaches assess_admission() and is
# rejected there (not merely blocked earlier), a substantive item
# remains eligible, and an ordinary source's own behavior is untouched.
# ============================================================


def test_p03_spaceforce_daf_portfolio_executive_is_rejected_via_real_pipeline(tmp_path, monkeypatch):
    source = _spaceforce_source()
    daf_item = _entry(
        title="DAF establishes space technology portfolio executive",
        link="https://www.spaceforce.mil/News/Article-Display/Article/9900001/daf-portfolio-executive/",
        summary=(
            "The Department of the Air Force announced the establishment of a new space technology "
            "portfolio executive position within the Space Force. The new portfolio executive will "
            "oversee acquisition strategy across multiple space technology programs."
        ),
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(daf_item,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_match == 0  # exempted from the precondition, reached assess_admission()
    assert report.items_not_subject_relevant == 1  # rejected there instead — personnel_announcement, no anchor
    assert load_stories(tmp_path) == {}


def test_p03_spaceforce_item_with_named_funded_program_remains_eligible(tmp_path, monkeypatch):
    source = _spaceforce_source()
    item = _entry(
        title="U.S. Space Force Awards $400 Million Launch Contract for National Security Satellite "
              "Constellation Mission",
        link="https://www.spaceforce.mil/News/Article-Display/Article/9900002/launch-contract/",
        summary=(
            "The U.S. Space Force awarded a $400 million launch contract to support a national security "
            "satellite constellation mission, funding a dedicated launch vehicle and ground segment "
            "integration work."
        ),
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(item,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.matched_themes == ("space",)
    assert story.source_feed_id == "spaceforce-news-rss"


def test_p03_non_spaceforce_source_admission_behavior_is_unchanged(tmp_path, monkeypatch):
    # Regression guard: the same DAF/portfolio-executive fixture, when
    # it arrives from an ordinary non-Space-Force, non-NIST source, is
    # still rejected by the same pre-existing company/theme precondition
    # it always was (items_no_match, not items_not_subject_relevant) —
    # proving Space Force's new, narrower precondition exemption
    # (source.source_id != _SPACEFORCE_SOURCE_ID) has not broadened
    # eligibility for any other Lane B source; this is not a broad Lane
    # B regression.
    source = _source()  # ordinary CNBC-pattern source — not Space Force, not NIST
    daf_item = _entry(
        title="DAF establishes space technology portfolio executive",
        link="https://www.cnbc.com/2026/09/15/daf-portfolio-executive.html",
        summary=(
            "The Department of the Air Force announced the establishment of a new space technology "
            "portfolio executive position within the Space Force. The new portfolio executive will "
            "oversee acquisition strategy across multiple space technology programs."
        ),
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(daf_item,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_match == 1  # blocked by the ordinary precondition, never reached assess_admission()
    assert report.items_not_subject_relevant == 0
    assert load_stories(tmp_path) == {}


# ============================================================
# Daily News source-expansion batch 2, editorial lane (2026-09-13) — 23
# more issuer_agnostic=True editorial sources (US independent/trade
# press, The Register's shared-attribution pair, PR Newswire's
# shared-attribution pair, US federal regulators, Japan, South Korea).
# These grouped smoke tests use the REAL, registry-derived
# EDITORIAL_SOURCE_REGISTRY_BATCH_2 entries (not synthetic fixtures) so
# a mistake in the registry's own fields (wrong domain, wrong category,
# wrong attribution_label) is caught here too — the pipeline gate logic
# itself is unchanged and already exhaustively proven above; one
# representative smoke test per new lane/publisher pattern is enough to
# prove each pattern wires through it correctly, matching this file's
# own existing CNBC/Korea Herald/Space Force/NIST precedent.
# ============================================================

from src.data_access.daily_news.source_registry import EDITORIAL_SOURCE_REGISTRY_BATCH_2

_MATCHING_TITLE = "Oracle Corporation reports strong AI cloud demand"
_MATCHING_SUMMARY = "Oracle Corporation said AI cloud demand drove revenue higher this quarter."


def _batch_2_source(source_id: str) -> DailyNewsSourceEntry:
    return next(e for e in EDITORIAL_SOURCE_REGISTRY_BATCH_2 if e.source_id == source_id)


def test_techcrunch_matching_item_publishes_with_correct_attribution_and_domain(tmp_path, monkeypatch):
    # Representative of the US independent/trade-press pattern shared by
    # techcrunch-rss, ars-technica-rss, the-verge-rss,
    # semiconductor-engineering-rss, ieee-spectrum-rss,
    # data-center-frontier-rss, toms-hardware-rss, supply-chain-dive-rss,
    # utility-dive-rss — every one an INDEPENDENT_NEWS, issuer_agnostic,
    # allowlisted source subject to the same fail-closed matching gate.
    source = _batch_2_source("techcrunch-rss")
    entry = _entry(
        title=_MATCHING_TITLE, link="https://techcrunch.com/2026/09/13/oracle-ai-cloud/", summary=_MATCHING_SUMMARY,
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "TechCrunch"
    assert story.source_feed_id == "techcrunch-rss"


def test_techcrunch_off_topic_item_does_not_publish(tmp_path, monkeypatch):
    source = _batch_2_source("techcrunch-rss")
    entry = _entry(title="A roundup of the week's best deals", link="https://techcrunch.com/deals", summary=None)
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_match == 1


def test_the_register_pair_shares_attribution_and_cross_feed_deduplicates(tmp_path, monkeypatch):
    # The Register's two feeds (headlines + On Prem) share one
    # attribution_label ("The Register") specifically so a story synced
    # to both sections dedups as one publisher, not two — same proof
    # test_same_title_different_publisher_is_not_a_duplicate above gives
    # for two genuinely DIFFERENT publishers, mirrored here for the
    # SAME publisher across two feeds.
    # Both of The Register's feeds are marked FAILING in the registry
    # (the publisher's edge blocks the deployed worker, 2026-11-23), so
    # the real entries would be skipped before any fetch. This test is
    # about shared-attribution deduplication, not eligibility, so it
    # restores VERIFIED on the fixtures and leaves the registry alone.
    headlines = replace(_batch_2_source("the-register-headlines-rss"), health_state=SourceHealthState.VERIFIED)
    on_prem = replace(_batch_2_source("the-register-on-prem-rss"), health_state=SourceHealthState.VERIFIED)
    assert headlines.attribution_label == on_prem.attribution_label == "The Register"

    shared_title = "Oracle Corporation expands AI cloud datacenter footprint"
    _patch_fetch(monkeypatch, {
        headlines.canonical_url: FeedFetchResult(
            entries=(_entry(title=shared_title, link="https://www.theregister.com/2026/09/13/oracle_a/", summary=_MATCHING_SUMMARY),),
            failure_code=None,
        ),
        on_prem.canonical_url: FeedFetchResult(
            entries=(_entry(title=shared_title, link="https://www.theregister.com/on_prem/2026/09/13/oracle_b/", summary=_MATCHING_SUMMARY),),
            failure_code=None,
        ),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(headlines, on_prem))

    assert report.stories_published == 1
    assert report.items_duplicate == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "The Register"


def test_pr_newswire_pair_shares_attribution_and_cross_feed_deduplicates(tmp_path, monkeypatch):
    # PR Newswire's two feeds (general + financial-services) share one
    # attribution_label ("PR Newswire") for the same reason as The
    # Register pair above.
    general = _batch_2_source("pr-newswire-general-rss")
    financial = _batch_2_source("pr-newswire-financial-services-rss")
    assert general.attribution_label == financial.attribution_label == "PR Newswire"

    shared_title = "Oracle Corporation Announces Strategic AI Cloud Partnership"
    _patch_fetch(monkeypatch, {
        general.canonical_url: FeedFetchResult(
            entries=(_entry(title=shared_title, link="https://www.prnewswire.com/news-releases/oracle-a-302000001.html", summary=_MATCHING_SUMMARY),),
            failure_code=None,
        ),
        financial.canonical_url: FeedFetchResult(
            entries=(_entry(title=shared_title, link="https://www.prnewswire.com/news-releases/oracle-b-302000002.html", summary=_MATCHING_SUMMARY),),
            failure_code=None,
        ),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(general, financial))

    assert report.stories_published == 1
    assert report.items_duplicate == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "PR Newswire"


def test_sec_regulator_matching_item_publishes_with_correct_attribution(tmp_path, monkeypatch):
    # Representative of the US-federal-regulator pattern shared by
    # sec-press-releases-rss, federal-reserve-press-rss,
    # ftc-press-releases-rss — SourceCategory.REGULATOR, issuer_agnostic,
    # no allowlisted flag, same fail-closed matching gate.
    source = _batch_2_source("sec-press-releases-rss")
    assert source.allowlisted is False
    entry = _entry(
        title=_MATCHING_TITLE, link="https://www.sec.gov/newsroom/press-releases/2026-100-oracle", summary=_MATCHING_SUMMARY,
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "U.S. Securities and Exchange Commission (SEC)"
    assert story.source_feed_id == "sec-press-releases-rss"


def test_japan_times_matching_item_publishes_with_correct_attribution(tmp_path, monkeypatch):
    # Representative of the Japan lane, shared with jpx-market-news-rss
    # (SourceCategory.EXCHANGE) and fsa-japan-news-rss
    # (SourceCategory.REGULATOR) — same fail-closed matching gate.
    source = _batch_2_source("japan-times-rss")
    entry = _entry(
        title=_MATCHING_TITLE, link="https://www.japantimes.co.jp/business/2026/09/13/oracle-ai-cloud/",
        summary=_MATCHING_SUMMARY,
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "The Japan Times"
    assert story.source_feed_id == "japan-times-rss"


def test_jpx_exchange_matching_item_publishes_with_correct_attribution(tmp_path, monkeypatch):
    source = _batch_2_source("jpx-market-news-rss")
    assert source.category == SourceCategory.EXCHANGE
    assert source.allowlisted is False
    entry = _entry(
        title=_MATCHING_TITLE, link="https://www.jpx.co.jp/english/news/oracle", summary=_MATCHING_SUMMARY,
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "Japan Exchange Group (JPX)"


def test_yonhap_matching_item_publishes_with_correct_attribution(tmp_path, monkeypatch):
    # Representative of the South Korea lane, shared with
    # korea-times-rss, korea-it-times-rss, thelec-rss.
    source = _batch_2_source("yonhap-news-rss")
    entry = _entry(
        title=_MATCHING_TITLE, link="https://en.yna.co.kr/view/AEN20260913001500999", summary=_MATCHING_SUMMARY,
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "Yonhap News Agency"
    assert story.source_feed_id == "yonhap-news-rss"


def test_thelec_off_domain_item_is_still_rejected(tmp_path, monkeypatch):
    # Proves the existing canonical_url gate applies unchanged to a new
    # source too, even one whose own feed <language> tag misreports
    # "ko" for genuinely English content (see this source's own registry
    # notes) — ingestion never filters on that tag either way.
    source = _batch_2_source("thelec-rss")
    entry = _entry(title=_MATCHING_TITLE, link="https://example.com/not-thelec", summary=_MATCHING_SUMMARY)
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


def test_batch_2_sources_are_never_leaked_into_runtime_source_registry():
    from src.data_access.daily_news.source_registry import RUNTIME_SOURCE_REGISTRY

    batch_2_ids = {e.source_id for e in EDITORIAL_SOURCE_REGISTRY_BATCH_2}
    runtime_ids = {e.source_id for e in RUNTIME_SOURCE_REGISTRY}
    assert not (batch_2_ids & runtime_ids)


# --- Signals materiality classification (design/DECISIONS.md) ---


def test_published_editorial_story_is_classified_at_construction_time(tmp_path, monkeypatch):
    """The default _entry() fixture ("Oracle Corporation reports strong
    AI cloud demand" / "...AI cloud demand drove revenue higher this
    quarter") is on-taxonomy (AI cloud) with a materiality anchor
    ("revenue") — High Signal via the taxonomy-anchored-consequence
    gate. Proves classify_editorial_story() is actually wired into
    run_editorial_discovery(), not just present and untested."""
    source = _source()
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(_entry(),), failure_code=None)})

    editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    story = next(iter(load_stories(tmp_path).values()))
    assert story.materiality_tier == NewsMaterialityTier.HIGH_SIGNAL
    assert any(r.startswith("taxonomy_anchored_consequence:") for r in story.materiality_reasons)


def test_incidental_ambiguous_alias_backer_mention_is_not_admitted(tmp_path, monkeypatch):
    """Superseded by the precision-first admission gate (design/DECISIONS.md,
    the Nintendo/Amazon false-positive audit): this test previously asserted
    that a company-matched, off-taxonomy, zero-anchor item always publishes
    regardless of classification — i.e. that admission and tiering are fully
    independent. That was exactly the design flaw behind the Nintendo/Amazon
    bug. "Oracle" here is an ambiguous mechanical alias (see
    editorial_admission.py's _AMBIGUOUS_ALIAS_COMPANIES) matched only as an
    incidental backer mention, with no company-action language and no hard
    material evidence — the item must now fail admission entirely rather
    than publish to Background."""
    source = _source()
    entry = _entry(
        title="Oracle-linked startup begins limited electric truck pilot in California",
        summary="A small logistics startup backed partly by Oracle is testing a handful of electric delivery trucks.",
    )
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))

    assert report.stories_published == 0
    assert report.items_not_subject_relevant == 1
    assert load_stories(tmp_path) == {}


# ============================================================
# Daily News source-expansion batch 3, Phase 1 activation (2026-09-15) —
# Data Center Dynamics, added from the read-only US/Japan/Korea source
# audit. Uses the REAL, registry-derived EDITORIAL_SOURCE_REGISTRY_
# BATCH_3 entry (not a synthetic fixture) so a mistake in the registry's
# own fields is caught here too — same discipline as the batch 2 section
# above. METI's Japan Atom feed (the audit's other candidate) was
# re-verified and excluded this same batch for staleness (see
# source_registry.py's own EDITORIAL_SOURCE_REGISTRY_BATCH_3 comment) —
# not added, so no test exists for it.
# ============================================================

from src.data_access.daily_news.source_registry import EDITORIAL_SOURCE_REGISTRY_BATCH_3

_dcd = next(e for e in EDITORIAL_SOURCE_REGISTRY_BATCH_3 if e.source_id == "data-center-dynamics-rss")


def test_dcd_registry_entry_has_the_expected_fields():
    """Parsing/fetch prerequisites and source/terms standards, verified
    against the actual registry entry the pipeline reads — not a
    duplicate literal that could silently drift from it."""
    assert _dcd.canonical_url == "https://www.datacenterdynamics.com/en/rss/"
    assert _dcd.domains == ("www.datacenterdynamics.com",)
    assert _dcd.format == SourceFormat.RSS_ATOM
    assert _dcd.category == SourceCategory.INDEPENDENT_NEWS
    assert _dcd.jurisdiction == "United Kingdom"
    assert _dcd.issuer_agnostic is True
    assert _dcd.allowlisted is True  # required for INDEPENDENT_NEWS — see validate_source_entry
    assert _dcd.attribution_label == "Data Center Dynamics"
    assert _dcd.licensing_classification  # non-empty; independent-journalism, no-full-reproduction policy


def test_dcd_matching_item_publishes_with_correct_attribution_and_canonical_link(tmp_path, monkeypatch):
    """Parsing + source attribution + canonical original link, using a
    realistic DCD-shaped item — a hyperscaler capex story naming a
    tracked company, matching DCD's real editorial beat."""
    entry = _entry(
        title="Amazon announces new AWS data center campus expansion",
        link="https://www.datacenterdynamics.com/en/news/amazon-announces-new-aws-data-center-campus-expansion/",
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus, adding capacity for AI workloads.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "Data Center Dynamics"
    assert story.source_feed_id == "data-center-dynamics-rss"
    assert story.source_url == entry.link  # canonical original link preserved verbatim, never rewritten


def test_dcd_off_domain_link_is_rejected(tmp_path, monkeypatch):
    """Canonical-link validation: an item whose link resolves off DCD's
    own declared domain must never publish, regardless of content."""
    entry = _entry(
        title="Amazon announces new AWS data center campus expansion",
        link="https://not-datacenterdynamics.example.com/amazon-aws",
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


def test_dcd_stale_item_beyond_72_hours_is_excluded(tmp_path, monkeypatch):
    """Update-timestamp handling: an item published outside the 72-hour
    freshness window must never publish, even if otherwise qualifying —
    this is the exact gate that disqualified METI's own feed this same
    batch (see source_registry.py's own rejection note)."""
    stale_at = (datetime.now(timezone.utc) - timedelta(hours=200)).isoformat()
    entry = _entry(
        title="Amazon announces new AWS data center campus expansion",
        link="https://www.datacenterdynamics.com/en/news/amazon-announces-new-aws-data-center-campus-expansion/",
        published_at=stale_at,
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 0
    assert report.items_stale == 1


def test_dcd_item_within_72_hours_is_included(tmp_path, monkeypatch):
    fresh_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    entry = _entry(
        title="Amazon announces new AWS data center campus expansion",
        link="https://www.datacenterdynamics.com/en/news/amazon-announces-new-aws-data-center-campus-expansion/",
        published_at=fresh_at,
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 1


def test_dcd_duplicate_within_one_run_is_deduplicated(tmp_path, monkeypatch):
    entry = _entry(
        title="Amazon announces new AWS data center campus expansion",
        link="https://www.datacenterdynamics.com/en/news/amazon-announces-new-aws-data-center-campus-expansion/",
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry, entry), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 1
    assert report.items_duplicate == 1


def test_dcd_rediscovering_the_same_item_on_a_second_run_is_idempotent(tmp_path, monkeypatch):
    entry = _entry(
        title="Amazon announces new AWS data center campus expansion",
        link="https://www.datacenterdynamics.com/en/news/amazon-announces-new-aws-data-center-campus-expansion/",
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})
    first = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))
    second = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert first.stories_published == 1
    assert second.stories_published == 0
    assert second.items_already_seen == 1


def test_dcd_off_topic_item_does_not_publish(tmp_path, monkeypatch):
    """No company/theme match at all — the pre-existing fail-closed gate,
    distinct from the admission gate below."""
    entry = _entry(
        title="Five conference talks worth catching this year",
        link="https://www.datacenterdynamics.com/en/opinions/five-conference-talks-worth-catching/",
        summary="Our picks for the most interesting sessions at this year's industry conferences.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 0
    assert report.items_no_match == 1


def test_dcd_consumer_format_item_naming_a_company_fails_the_admission_gate(tmp_path, monkeypatch):
    """Rejection under the precision-first admission gate specifically
    (editorial_admission.py), distinct from items_no_match: this item
    DOES match a tracked company (NVIDIA) but is a consumer buying-guide
    format, not a genuine corporate development — must fail admission,
    not merely be demoted."""
    entry = _entry(
        title="Best NVIDIA GPUs Under $500 for Your Home Lab",
        link="https://www.datacenterdynamics.com/en/opinions/best-nvidia-gpus-under-500-for-your-home-lab/",
        summary="We rounded up the best NVIDIA graphics cards you can buy for under $500 right now.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 0
    assert report.items_not_subject_relevant == 1
    assert load_stories(tmp_path) == {}


def test_dcd_failed_fetch_is_recorded_and_never_published(tmp_path, monkeypatch):
    """Fail-closed behavior on an unavailable feed: a fetch failure is
    recorded in source_failures, zero stories publish, and the run
    completes without raising."""
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(), failure_code="HTTPError:503")})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 0
    assert report.source_failures == {"data-center-dynamics-rss": "HTTPError:503"}


def test_dcd_malformed_entry_missing_title_is_rejected_not_published(tmp_path, monkeypatch):
    """Fail-closed behavior on a malformed entry within an otherwise-
    available feed: an entry with no title must never publish."""
    entry = _entry(
        title="",
        link="https://www.datacenterdynamics.com/en/news/untitled/",
        summary="Amazon confirmed a new multi-billion-dollar AWS data center campus.",
    )
    _patch_fetch(monkeypatch, {_dcd.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_dcd,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


# ============================================================
# Gated market-news source expansion (design/DECISIONS.md) — Light
# Reading. Uses the REAL, registry-derived GATED_MARKET_NEWS_SOURCE_
# REGISTRY entry (not a synthetic fixture), same discipline as the
# batch 2/3 sections above. Never present in EDITORIAL_SOURCE_REGISTRY
# — passed explicitly as source_entries in every test below, exactly
# as scripts/daily_news_worker.py's own gated call site does only when
# the source is allow-listed.
# ============================================================

from src.data_access.daily_news.source_registry import GATED_MARKET_NEWS_SOURCE_REGISTRY

_light_reading = next(e for e in GATED_MARKET_NEWS_SOURCE_REGISTRY if e.source_id == "light-reading-rss")


def test_light_reading_matching_item_publishes_with_correct_attribution_and_canonical_link(tmp_path, monkeypatch):
    """Parsing + source attribution + canonical original link, using a
    realistic Light Reading-shaped item — a real event/partnership
    pattern naming a tracked company (NVIDIA), matching this source's
    actual editorial beat (confirmed via this session's own read-only
    dry run against the live feed)."""
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum to help shape the network's future architecture.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "Light Reading"
    assert story.source_feed_id == "light-reading-rss"
    assert story.source_url == entry.link


def test_light_reading_off_domain_link_is_rejected(tmp_path, monkeypatch):
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://not-lightreading.example.com/aws-nvidia-verizon",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


def test_light_reading_stale_item_beyond_72_hours_is_excluded(tmp_path, monkeypatch):
    stale_at = (datetime.now(timezone.utc) - timedelta(hours=200)).isoformat()
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        published_at=stale_at,
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 0
    assert report.items_stale == 1


def test_light_reading_off_topic_item_does_not_publish(tmp_path, monkeypatch):
    """No company/theme match at all — a real Light Reading pattern
    (a routine personnel/staffing announcement naming no tracked
    company) confirmed via this session's own live dry run."""
    entry = _entry(
        title="Technetix taps SVP of global operations",
        link="https://www.lightreading.com/cable-technology/technetix-taps-svp-of-global-operations",
        summary="Cable technology vendor Technetix has appointed a new senior vice president of global operations.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 0
    assert report.items_no_match == 1


def test_light_reading_generic_best_x_roundup_naming_a_company_fails_the_admission_gate(tmp_path, monkeypatch):
    """Rejection under the precision-first admission gate specifically
    (editorial_admission.py), distinct from items_no_match: matches a
    tracked company (NVIDIA) but is a consumer buying-guide format, not
    a genuine corporate development."""
    entry = _entry(
        title="Best NVIDIA GPUs Under $500 for Home Networking Rigs",
        link="https://www.lightreading.com/reviews/best-nvidia-gpus-under-500-for-home-networking-rigs",
        summary="We rounded up the best NVIDIA graphics cards you can buy for under $500 right now.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 0
    assert report.items_not_subject_relevant == 1
    assert load_stories(tmp_path) == {}


def test_light_reading_failed_fetch_is_recorded_and_never_published(tmp_path, monkeypatch):
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(), failure_code="HTTPError:503")})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 0
    assert report.source_failures == {"light-reading-rss": "HTTPError:503"}


def test_light_reading_duplicate_within_one_run_is_deduplicated(tmp_path, monkeypatch):
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry, entry), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 1
    assert report.items_duplicate == 1


# ============================================================
# Controlled dry-run harness (design/DECISIONS.md) —
# run_editorial_discovery(dry_run=True). Reuses the exact same gate
# sequence proven above; these tests cover only the dry-run-specific
# behavior (no persistence, sample population, default unaffected).
# ============================================================


def test_dry_run_never_persists_an_admitted_story(tmp_path, monkeypatch):
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,), dry_run=True)

    assert report.stories_published == 1  # would-have-been-admitted count
    assert load_stories(tmp_path) == {}  # but nothing was actually written


def test_dry_run_second_run_does_not_see_the_first_runs_non_persisted_story(tmp_path, monkeypatch):
    """Proves dry-run truly never writes: a second dry run against the
    same feed/cache_dir sees the same item as new again, not as
    already-seen — real persistence would have made it a duplicate."""
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    first = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,), dry_run=True)
    second = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,), dry_run=True)

    assert first.stories_published == 1
    assert second.stories_published == 1
    assert second.items_already_seen == 0


def test_dry_run_populates_admitted_examples(tmp_path, monkeypatch):
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,), dry_run=True)

    assert report.admitted_examples == ("AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",)


def test_dry_run_populates_rejected_examples_with_reasons(tmp_path, monkeypatch):
    no_match_entry = _entry(
        title="Technetix taps SVP of global operations",
        link="https://www.lightreading.com/cable-technology/technetix-taps-svp-of-global-operations",
        summary="Cable technology vendor Technetix has appointed a new senior vice president.",
    )
    admission_fail_entry = _entry(
        title="Best NVIDIA GPUs Under $500 for Home Networking Rigs",
        link="https://www.lightreading.com/reviews/best-nvidia-gpus-under-500-for-home-networking-rigs",
        summary="We rounded up the best NVIDIA graphics cards you can buy for under $500 right now.",
    )
    _patch_fetch(monkeypatch, {
        _light_reading.canonical_url: FeedFetchResult(entries=(no_match_entry, admission_fail_entry), failure_code=None),
    })

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,), dry_run=True)

    reasons_by_title = dict(report.rejected_examples)
    assert reasons_by_title["Technetix taps SVP of global operations"] == "no_qualifying_company_or_theme_match"
    assert reasons_by_title["Best NVIDIA GPUs Under $500 for Home Networking Rigs"].startswith("consumer_editorial_format:")


def test_dry_run_examples_are_bounded_to_the_sample_size(tmp_path, monkeypatch):
    entries = tuple(
        _entry(
            title=f"Technetix taps new exec number {i}",
            link=f"https://www.lightreading.com/cable-technology/technetix-taps-new-exec-{i}",
            summary="A routine staffing announcement naming no tracked company.",
        )
        for i in range(editorial_pipeline._DRY_RUN_SAMPLE_SIZE + 3)
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=entries, failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,), dry_run=True)

    assert report.items_no_match == editorial_pipeline._DRY_RUN_SAMPLE_SIZE + 3
    assert len(report.rejected_examples) == editorial_pipeline._DRY_RUN_SAMPLE_SIZE


def test_default_dry_run_false_persists_exactly_as_before_and_examples_stay_empty(tmp_path, monkeypatch):
    """Every existing caller (the real worker included) omits dry_run —
    proves that default path is completely unaffected: real persistence
    still happens, and the new example fields stay empty tuples."""
    entry = _entry(
        title="AWS, Nvidia among new recruits for Verizon's 6G Innovation Forum",
        link="https://www.lightreading.com/6g/aws-nvidia-among-new-recruits-for-verizon-s-6g-innovation-forum",
        summary="Nvidia and AWS have joined Verizon's 6G Innovation Forum.",
    )
    _patch_fetch(monkeypatch, {_light_reading.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_light_reading,))

    assert report.stories_published == 1
    assert len(load_stories(tmp_path)) == 1
    assert report.admitted_examples == ()
    assert report.rejected_examples == ()


# ============================================================
# Gated Japan/Korea source expansion (design/DECISIONS.md) — Business
# Korea (Industries + Science & Technology sections) and Japan Times
# Business. Uses the REAL, registry-derived GATED_JP_KR_SOURCE_REGISTRY
# entries (not synthetic fixtures), same discipline as the market-news
# section above. Never present in EDITORIAL_SOURCE_REGISTRY — passed
# explicitly as source_entries in every test below.
# ============================================================

from src.data_access.daily_news.source_registry import GATED_JP_KR_SOURCE_REGISTRY

_bk_industries = next(e for e in GATED_JP_KR_SOURCE_REGISTRY if e.source_id == "businesskorea-industries-rss")
_bk_sci_tech = next(e for e in GATED_JP_KR_SOURCE_REGISTRY if e.source_id == "businesskorea-science-tech-rss")
_jp_times_business = next(e for e in GATED_JP_KR_SOURCE_REGISTRY if e.source_id == "japan-times-business-rss")


def test_bk_science_tech_matching_item_publishes_with_correct_attribution(tmp_path, monkeypatch):
    """The exact real headline observed in this session's own live dry
    run of businesskorea-science-tech-rss — Samsung is tracked, memory
    theme."""
    entry = _entry(
        title="Samsung Unveils Processing DRAM as HBM Alternative",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=275535",
        summary="Samsung Electronics has unveiled a new processing-in-memory DRAM technology positioned as an alternative to HBM.",
    )
    _patch_fetch(monkeypatch, {_bk_sci_tech.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_sci_tech,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "Business Korea"
    assert story.source_feed_id == "businesskorea-science-tech-rss"
    assert story.source_url == entry.link


def test_bk_industries_matching_item_publishes(tmp_path, monkeypatch):
    entry = _entry(
        title="Samsung Electronics Expands Chip Packaging Capacity in Pyeongtaek",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=999001",
        summary="Samsung Electronics announced an expansion of advanced chip packaging capacity at its Pyeongtaek campus.",
    )
    _patch_fetch(monkeypatch, {_bk_industries.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_industries,))

    assert report.stories_published == 1
    story = next(iter(load_stories(tmp_path).values()))
    assert story.publisher == "Business Korea"
    assert story.source_feed_id == "businesskorea-industries-rss"


def test_bk_off_domain_link_is_rejected(tmp_path, monkeypatch):
    entry = _entry(
        title="Samsung Unveils Processing DRAM as HBM Alternative",
        link="https://not-businesskorea.example.com/samsung-dram",
        summary="Samsung Electronics has unveiled a new processing-in-memory DRAM technology.",
    )
    _patch_fetch(monkeypatch, {_bk_sci_tech.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_sci_tech,))

    assert report.stories_published == 0
    assert report.items_no_valid_url == 1


def test_bk_stale_item_beyond_72_hours_is_excluded(tmp_path, monkeypatch):
    stale_at = (datetime.now(timezone.utc) - timedelta(hours=200)).isoformat()
    entry = _entry(
        title="Samsung Unveils Processing DRAM as HBM Alternative",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=275535",
        published_at=stale_at,
        summary="Samsung Electronics has unveiled a new processing-in-memory DRAM technology.",
    )
    _patch_fetch(monkeypatch, {_bk_sci_tech.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_sci_tech,))

    assert report.stories_published == 0
    assert report.items_stale == 1


def test_bk_off_topic_item_does_not_publish(tmp_path, monkeypatch):
    """No company/theme match at all — a routine macro-policy headline
    naming no tracked company."""
    entry = _entry(
        title="Bank of Korea Holds Rates Steady Amid Inflation Concerns",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=999002",
        summary="The Bank of Korea's monetary policy board kept its benchmark rate unchanged amid ongoing inflation concerns.",
    )
    _patch_fetch(monkeypatch, {_bk_industries.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_industries,))

    assert report.stories_published == 0
    assert report.items_no_match == 1


def test_bk_consumer_deals_item_naming_a_company_fails_the_admission_gate(tmp_path, monkeypatch):
    """Rejection under the precision-first admission gate specifically:
    matches a tracked company (Samsung) but is a consumer deals format,
    not a genuine corporate development."""
    entry = _entry(
        title="Best Samsung Electronics Galaxy Deals This Chuseok Holiday",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=999003",
        summary="We rounded up the best Samsung Electronics Galaxy phone deals available this Chuseok holiday season.",
    )
    _patch_fetch(monkeypatch, {_bk_industries.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_industries,))

    assert report.stories_published == 0
    assert report.items_not_subject_relevant == 1
    assert load_stories(tmp_path) == {}


def test_bk_disco_word_collision_fails_admission(tmp_path, monkeypatch):
    """Disco Corporation (TSE-tracked) has an ambiguous mechanical alias
    ("Disco") — a K-pop-party-shaped headline naming it incidentally
    must fail admission, exactly the same gate already proven for this
    exact alias on other sources."""
    entry = _entry(
        title="Best Disco Playlists for Your K-Pop Dance Party",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=999004",
        summary="From retro classics to modern remixes, here is our ultimate disco playlist for your next K-pop dance party.",
    )
    _patch_fetch(monkeypatch, {_bk_industries.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_industries,))

    assert report.stories_published == 0
    assert load_stories(tmp_path) == {}


def test_bk_export_control_policy_item_is_admitted(tmp_path, monkeypatch):
    """A genuine regulatory/export-control development naming a tracked
    company — the exact shape the design brief calls out."""
    entry = _entry(
        title="SK Hynix Faces New US Export Control Review on HBM Chips",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=999005",
        summary="SK Hynix said it is reviewing new US export control measures affecting HBM chip sales to certain markets.",
    )
    _patch_fetch(monkeypatch, {_bk_sci_tech.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_sci_tech,))

    assert report.stories_published == 1


def test_bk_failed_fetch_is_recorded_and_never_published(tmp_path, monkeypatch):
    _patch_fetch(monkeypatch, {_bk_industries.canonical_url: FeedFetchResult(entries=(), failure_code="HTTPError:503")})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_industries,))

    assert report.stories_published == 0
    assert report.source_failures == {"businesskorea-industries-rss": "HTTPError:503"}


def test_bk_duplicate_within_one_run_is_deduplicated(tmp_path, monkeypatch):
    entry = _entry(
        title="Samsung Unveils Processing DRAM as HBM Alternative",
        link="https://www.businesskorea.co.kr/news/articleView.html?idxno=275535",
        summary="Samsung Electronics has unveiled a new processing-in-memory DRAM technology.",
    )
    _patch_fetch(monkeypatch, {_bk_sci_tech.canonical_url: FeedFetchResult(entries=(entry, entry), failure_code=None)})

    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(_bk_sci_tech,))

    assert report.stories_published == 1
    assert report.items_duplicate == 1


@pytest.mark.skipif(
    not os.environ.get("EEVARESEARCH_RUN_LIVE_NETWORK_TESTS"),
    reason=(
        "makes a real network call and asserts a third party's response to THIS "
        "caller; set EEVARESEARCH_RUN_LIVE_NETWORK_TESTS=1 to run it"
    ),
)
def test_japan_times_business_real_worker_fetch_signature_returns_403(tmp_path):
    """Records a real, reproduced finding: under the exact
    rss_atom_client the worker uses, this specific feed returned
    HTTPError:403 while the already-live general japan-times-rss did
    not, under an identical header.

    OPT-IN, because what it asserts is not a property of this
    repository. The 403 is Japan Times' response to the network the
    request comes from: reproducible from the author's connection, and
    NOT from GitHub's runners, which receive 200. Left on by default it
    fails CI for a reason no change here can fix, and it would also
    make the suite's result depend on who is running it and from where.

    The previous guard only caught RequestException — "no network at
    all". It could not catch the case that actually bites: a working
    network that gets a DIFFERENT answer. Hence an explicit opt-in
    rather than a broader try/except, which would have quietly turned a
    real finding into a test that passes however the server replies.

    The finding itself is preserved in the source registry notes, which
    is where a per-feed quirk belongs; this test reproduces it on
    demand."""
    import requests

    try:
        response = requests.get(
            _jp_times_business.canonical_url, timeout=15, headers={"User-Agent": "EevaResearch-DailyNews/1.0"},
        )
    except requests.RequestException:
        pytest.skip("no network access available in this environment")
    assert response.status_code == 403


# ============================================================
# Signals admission/materiality precision fix — full regression matrix
# (design/SIGNALS_ADMISSION_MATERIALITY_CALIBRATION_2026_09_15.md,
# design/CURRENT_SIGNALS_POLICY_AND_GAP_INVENTORY_2026_09_15.md). Every
# fixture runs end-to-end through the real run_editorial_discovery() —
# the same call the real worker makes — proving the P0/P1/P2 fixes
# (implemented in editorial_admission.py, editorial_matching.py,
# materiality_classification.py) are correctly wired through editorial_
# pipeline.py's own qualifying loop, not merely correct in isolation.
# Every fixture below uses a generic, non-Space-Force source_id, so it
# exercises the ordinary company/theme precondition + assess_admission()
# path shared by every source; editorial_pipeline.py's own P0.3 change
# (removing Space Force's unconditional bypass) has its own dedicated,
# real-source_id coverage in the "P0.3 production wiring" block above.
# ============================================================


def _regression_source(source_id: str, attribution_label: str) -> DailyNewsSourceEntry:
    return _source(source_id=source_id, attribution_label=attribution_label)


def _run_single_item(tmp_path, monkeypatch, title: str, summary: str | None, source_id: str = "test-regression-rss"):
    source = _regression_source(source_id, "Test Wire")
    entry = _entry(title=title, summary=summary, link=f"https://www.cnbc.com/2026/09/15/{source_id}.html")
    _patch_fetch(monkeypatch, {source.canonical_url: FeedFetchResult(entries=(entry,), failure_code=None)})
    report = editorial_pipeline.run_editorial_discovery(tmp_path, source_entries=(source,))
    return report, load_stories(tmp_path)


# --- A: Intel unconfirmed/tipster rumor -> reject High Signal -------


def test_regression_intel_rumor_does_not_reach_high_signal(tmp_path, monkeypatch):
    """This exact reconstruction is rejected at BOTH layers today: Intel
    is an ambiguous-alias company (see editorial_admission._AMBIGUOUS_
    ALIAS_COMPANIES) that needs both title placement AND grammatical-
    actor action language to establish identity, and no sentence here
    pairs "Intel" with a recognized action keyword — so admission
    itself rejects it (company_mention_not_subject_worthy), never
    reaching materiality at all. The stronger assertion (never
    published) subsumes the weaker one (never High Signal even if it
    somehow were published) — both are true here."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Intel reportedly cans 12Xe option for Nova Lake-S desktop — gaming APU design said to resurface "
        "with Razor Lake",
        "According to tipster Jaykihn, Intel has cancelled the 12 Xe3P graphics core option for its Nova "
        "Lake-S desktop lineup. The leaker says the design has been cancelled and Intel intends to pick it "
        "back up with Razor Lake. The chipmaker has not officially confirmed the change.",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_official_intel_confirmation_is_eligible_for_high_signal(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Intel officially confirmed a new $2 billion investment in Arizona fab capacity",
        "Intel today officially confirmed it will invest $2 billion to expand fab capacity at its Arizona "
        "facility, adding new wafer fabrication equipment.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.materiality_tier == NewsMaterialityTier.HIGH_SIGNAL


# --- B: Math Data generic AWS partner-tier -> reject, no Amazon -----


def test_regression_generic_aws_partner_tier_announcement_is_rejected(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "New Math Data Achieves Premier Tier Status in the Amazon Web Services Partner Network",
        "New Math Data today announced it has achieved Premier Tier Partner status in the Amazon Web "
        "Services (AWS) Partner Network. As an AWS Premier Tier Partner, New Math Data has met rigorous "
        "requirements around technical certifications and customer satisfaction.",
    )
    assert report.stories_published == 0
    assert report.items_not_subject_relevant == 1
    assert stories == {}


def test_regression_named_material_aws_contract_is_eligible_with_correct_attribution(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "AWS Signs $500 Million Multi-Year Cloud Contract With Acme Logistics",
        "Amazon Web Services today announced it signed a $500 million multi-year contract to provide "
        "cloud infrastructure and capacity for Acme Logistics operations worldwide.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.matched_companies == ("Amazon.com, Inc.",)
    assert story.materiality_tier == NewsMaterialityTier.HIGH_SIGNAL


# --- C: DAF portfolio executive -> reject; funded-program-linked change eligible ---


def test_regression_daf_portfolio_executive_announcement_is_rejected(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "DAF establishes space technology portfolio executive",
        "The Department of the Air Force announced the establishment of a new space technology portfolio "
        "executive position within the Space Force. The new portfolio executive will oversee acquisition "
        "strategy across multiple space technology programs.",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_space_executive_tied_to_funded_program_is_eligible(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "DAF Names New Space Technology Portfolio Executive to Lead $800 Million Satellite Constellation "
        "Contract",
        "The Department of the Air Force named a new space technology portfolio executive to lead an "
        "$800 million satellite constellation contract, overseeing capacity expansion across the "
        "program.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.matched_themes == ("space",)
    # EXPECTATION CHANGED, 2026-11-24 (tracked-company requirement).
    # The filer is the Department of the Air Force — a government
    # agency, not a tracked issuer — so this matches on THEME alone.
    # An $800m contract award is material to whoever won it, and this
    # headline does not say who. Watchlist is where a reader looks for
    # exactly that: relevant, and not yet a claim about a company we
    # follow.
    #
    # The control still proves what it was written for: a personnel
    # announcement coupled to a funded program is not rejected as
    # routine. It is published, theme-matched, and keeps its gate.
    assert story.materiality_tier == NewsMaterialityTier.WATCHLIST
    assert story.materiality_reasons[0].startswith("no_tracked_company:"), story.materiality_reasons
    assert story.matched_companies == ()


# --- D: Kirkwood-style podcast -> non-High-Signal; quantified interview eligible ---


def test_regression_kirkwood_style_podcast_without_new_disclosure_is_not_high_signal(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Scott Bergs, CEO of Kirkwood IG: Fiber and the AI Data Center Buildout",
        "In this interview, Scott Bergs discusses how Kirkwood IG is expanding its fiber network to "
        "support the AI data center buildout across the Southeast, describing the capacity investment "
        "needed to keep pace with hyperscale demand.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.materiality_tier != NewsMaterialityTier.HIGH_SIGNAL


def test_regression_interview_with_attributable_quantified_commitment_is_eligible(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Scott Bergs, CEO of Kirkwood IG: Fiber and the AI Data Center Buildout",
        "In this interview, Scott Bergs disclosed a $300 million expansion of the company fiber route, "
        "adding 40,000 route-miles by 2027 to support AI data center capacity in the Southeast.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    # EXPECTATION CHANGED, 2026-11-24 (tracked-company requirement).
    # Kirkwood IG is not a tracked company: this item matches on THEME
    # alone. A $300m fibre expansion by a company this product does
    # not follow is real news and not a High Signal in a feed whose
    # High Signals are claims about tracked issuers.
    #
    # The control still proves what it was written for — the interview
    # format does not suppress a quantified commitment. The item is
    # published, matched, and keeps its gate in the reasons.
    assert story.materiality_tier == NewsMaterialityTier.WATCHLIST
    assert story.materiality_reasons[0].startswith("no_tracked_company:"), story.materiality_reasons
    assert story.matched_companies == (), "theme-only match, which is the point"
    assert any("quantified" in r or "taxonomy_anchored" in r for r in story.materiality_reasons), (
        "the original gate must survive the cap"
    )


# --- E/F: first-party launch calibration; Nvidia positive control ---


def test_regression_meta_one_type_launch_defaults_to_background_or_below(tmp_path, monkeypatch):
    """Runs this fixture through Lane B (theme_subject admission, via
    the "AI infrastructure" theme phrase — no company ever attaches,
    since bare "Meta"/"Meta One" is not a recognized alias) — a
    shared-mechanism proof that the same Gate C sentence-locality fix
    (materiality_classification.py, used by both lanes) demotes this
    content shape correctly, not a literal simulation of Meta's own
    real Lane A issuer-feed path (see the module-level note below this
    test for where that exact lane's own positive control lives)."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Introducing Meta One: A Subscription Service With More Features and AI to Create, Connect, and "
        "Stand Out",
        "Meta today introduced Meta One, a subscription service bringing together premium features "
        "across Instagram, Facebook, and WhatsApp, with plans supporting continued investment in the "
        "platform. It offers plans starting at $3.99 per month, with higher AI creation tools available "
        "in top tiers for creators. As we continue to invest in AI infrastructure to power new "
        "experiences for people worldwide, we are excited about what is ahead for our community.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.materiality_tier != NewsMaterialityTier.HIGH_SIGNAL


# A first-party launch WITH material scale/adoption/revenue evidence
# ("Meta One Premium has already reached 50 million paid subscribers,
# adding an estimated $2 billion in annualized subscription revenue")
# is Meta's own official-issuer content — Lane A (daily_news_
# pipeline.py, classify_issuer_story()), never Lane B/editorial_
# pipeline.py, which this file tests. A bare "Meta"/"Meta One" mention
# with no ai-buildout theme phrase correctly never reaches Lane B's own
# fail-closed company/theme pre-check at all (confirmed directly this
# session: matched_companies=(), matched_themes=() for this exact
# text), so it cannot be meaningfully exercised through run_editorial_
# discovery() here. The positive-control coverage for this exact case
# lives in tests/test_daily_news_materiality_classification.py::
# test_first_party_launch_with_material_scale_evidence_reaches_high_
# signal, which calls classify_issuer_story() directly — the real
# function daily_news_pipeline.py itself invokes for this lane.


def test_regression_nvidia_quantified_ai_factory_evidence_is_retained_at_watchlist(tmp_path, monkeypatch):
    """EXPECTATION DELIBERATELY CHANGED, 2026-11-23 (headline ceiling).

    This control was written to prove the earlier P0/P1/P2 precision
    tightening did not SUPPRESS genuine quantified material, and it
    still proves that: the item is published, matched and retained,
    with its original gate preserved in the reasons.

    What changed is the tier. "From Megawatts to Tokens: How NVIDIA
    Maximizes AI Factory Production" is a vendor-marketing headline
    carried through an independent-news source; it names no event, no
    number and no corporate action. Every bit of its materiality lives
    in the body. That is exactly the shape the headline ceiling exists
    to stop reaching the top of the feed, and the same shape that put
    "Homelabber's second-gen Optane build" and a Tom's Hardware
    newsletter roundup into live High Signals.

    Watchlist is the honest answer here, not a suppression: the item is
    fully visible and the excerpt evidence is recorded. Nothing is
    lost, and a reader scanning High Signals is no longer shown a
    headline that tells them nothing."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "From Megawatts to Tokens: How NVIDIA Maximizes AI Factory Production",
        "NVIDIA now delivers 50 megawatts of AI factory capacity per rack-scale deployment, a major new "
        "investment in cooling and power delivery infrastructure across the data center.",
    )
    assert report.stories_published == 1, "the item must still be published, not suppressed"
    story = next(iter(stories.values()))
    assert story.materiality_tier == NewsMaterialityTier.WATCHLIST
    assert story.materiality_reasons[0].startswith("headline_ceiling_applied:"), story.materiality_reasons
    assert any("taxonomy_anchored_consequence" in r or "quantified_change" in r
               for r in story.materiality_reasons), "the original gate must be preserved, not discarded"


# --- G: Rosen/ASTS solicitation -> reject; substantive legal event eligible ---


def test_regression_rosen_asts_law_firm_solicitation_is_rejected(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "ROSEN, A LEADING LAW FIRM, Encourages AST SpaceMobile, Inc. Investors to Secure Counsel Before "
        "Important Deadline in Securities Class Action - ASTS",
        "Rosen Law Firm reminds purchasers of securities of AST SpaceMobile, Inc. (NASDAQ: ASTS) of the "
        "important June 17, 2024 lead plaintiff deadline in the securities class action. If you wish to "
        "serve as lead plaintiff, you must move the Court no later than June 17, 2024.",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_substantive_court_or_issuer_legal_event_is_eligible(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "AST SpaceMobile Discloses $150 Million Settlement in Securities Litigation, Court Filing Shows",
        "According to a regulatory filing, AST SpaceMobile disclosed it has agreed to a $150 million "
        "settlement resolving the pending securities class action, according to court documents filed "
        "this week.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.matched_companies == ("AST SpaceMobile, Inc.",)


# --- H: KSAT/Intuitive Machines mission-services selection -> eligible via Space taxonomy ---


def test_regression_ksat_intuitive_machines_mission_selection_is_eligible(tmp_path, monkeypatch):
    """No source registry/config change is made by this fix — this
    fixture proves the taxonomy/admission RULES correctly admit this
    content shape once it reaches the pipeline via an already-
    configured source, per this change's own explicit non-goal (no new
    sources/registry entries added)."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "KSAT Selected by Intuitive Machines to Support NASA JPL EAGLE-VSWIR Mission",
        "Intuitive Machines selected KSAT to provide ground segment support for the EAGLE-VSWIR mission, "
        "delivering the spacecraft platform and mission operations under a new contract. The mission is "
        "targeted for launch in 2028 as part of a broader NASA Earth Science Division program.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.matched_companies == ("Intuitive Machines, Inc.",)
    assert story.matched_themes == ("space",)
    assert story.materiality_tier == NewsMaterialityTier.HIGH_SIGNAL
    # Never asserts launch completion, revenue recognition, or mission
    # completion — only the selection/contract event actually disclosed.
    for reason in story.materiality_reasons:
        assert "launched" not in reason.lower()
        assert "completed" not in reason.lower()


# ============================================================
# Signals precision follow-up (design/SIGNALS_PRECISION_FOLLOWUP_RETAIL_
# BOILERPLATE_GUIDANCE_2026_09_16.md) — retail/deal/scarcity,
# boilerplate/content-boundary, and guidance-disambiguation fixes, run
# end-to-end through the real, unmodified run_editorial_discovery(),
# proving each fix is correctly wired through editorial_pipeline.py's
# own qualifying loop (via _classification_text()), not merely correct
# in isolation.
# ============================================================


def test_regression_retail_deal_bundle_with_capacity_spec_is_rejected(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Grab a $560 saving on this 1440p-ready gaming PC with a 9800X3D and RTX 5060 Ti 16GB, now $1,859",
        "A pre-built gaming PC with one of AMD's top X3D chips inside is always going to be a formidable "
        "option. That all-white CyberPowerPC machine, down to $1,859.99 thanks to a $560 discount, has a "
        "2TB Gen 4 SSD that gives you good storage capacity for several big game installations.",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_scalper_third_party_sellers_scarcity_is_rejected(tmp_path, monkeypatch):
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Nvidia's RTX 5090 vanishes from online retail in the US — third-party sellers now demand as "
        "much as $9,500 for Nvidia's fastest GPU",
        "Nvidia's fastest gaming graphics card, the RTX 5090, has been on a tear of price increases. Now, "
        "you can only find the RTX 5090 from third-party sellers at online retailers, commanding anywhere "
        "from $6,500 to $9,500. The most recent reviews are a string of one-star reviews about orders "
        "never being fulfilled.",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_genuine_issuer_price_cut_with_deal_adjacent_phrasing_is_eligible(tmp_path, monkeypatch):
    """Positive control, wired end-to-end: a real, attributable, material
    issuer pricing action remains eligible even though its own phrasing
    trips the same "save ... $" consumer-format pattern the rejected
    fixtures above use."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "AWS Cuts S3 Storage Pricing, Customers Can Now Save $40 Million a Year",
        "AWS today cut its S3 storage pricing as part of a broader capex-funded infrastructure investment, "
        "and customers can now save $40 million annually across their storage footprint.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.matched_companies == ("Amazon.com, Inc.",)


def test_regression_related_articles_boilerplate_link_text_is_ignored(tmp_path, monkeypatch):
    """Content-boundary fix, wired end-to-end: the exact confirmed live
    HTML shape — a genuine lead paragraph followed by a "Go deeper
    with..." related-articles block whose own linked-post title happens
    to contain a theme phrase ("DRAM crisis") this article never
    actually discusses. Without the content-boundary fix, this HTML
    (raw, un-stripped entry.summary) would tag the item with the
    "memory" theme purely from the unrelated linked headline; with the
    fix, that trailing block is trimmed before matching ever runs, so
    this item — a plain corporate hiring note with no real evidence —
    correctly fails the ordinary company/theme precondition."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Company Announces New Executive Hire",
        "<article><p>A company today announced a new hire to its leadership team, effective next quarter."
        "</p><p>Go deeper with TH Premium: Chip scarcity assaults auto industry amid the worsening "
        "Nexperia and DRAM crisis</p></article>",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_genuine_dram_disclosure_in_real_body_text_remains_eligible(tmp_path, monkeypatch):
    """Positive control for the content-boundary fix: a genuine, real
    DRAM/memory disclosure — appearing in the article's own actual lead
    paragraph, never inside a trailing related-content block — remains
    fully eligible; the fix trims a trailing boilerplate block only, it
    never trims or otherwise touches an article's own real reporting."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Samsung Electronics to Expand DDR5 Module Output Only Through Outsourcing",
        "Samsung Electronics today announced it will expand DDR5 memory chip module output capacity, "
        "shifting a portion of production to outsourced foundry partners to meet surging demand.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.materiality_tier == NewsMaterialityTier.HIGH_SIGNAL


def test_regression_terminal_guidance_national_security_item_is_rejected(tmp_path, monkeypatch):
    """Guidance-disambiguation fix, wired end-to-end, isolated from the
    boilerplate fix (no related-content marker present here at all) —
    "terminal guidance" alone, with no other qualifying company/theme
    evidence, correctly fails the ordinary precondition."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Autonomous drone swarm developed with AI assistance, threat report finds",
        "Researchers built swarm coordination, computer vision, and terminal guidance software for a "
        "drone program, according to a new threat intelligence report examining dual-use AI risks.",
    )
    assert report.stories_published == 0
    assert stories == {}


# ============================================================
# Hobbyist/developer/modding-content exclusion (live-card audit, design/
# POST_MERGE_SIGNALS_LIVE_CARD_AUDIT_2026_09_16.md), wired end-to-end
# through the real, unmodified run_editorial_discovery().
# ============================================================


def test_regression_rtx_laptop_power_limit_unofficial_tool_is_rejected(tmp_path, monkeypatch):
    """The exact confirmed live false positive, run end-to-end — must
    never reach persistence, i.e. never reach Watchlist/High Signal."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Developer vibe codes a tool to let Nvidia RTX 50-series laptop owners crank up their power "
        "limits — can juice RTX 5090 mobile GPU to 225W",
        "Folks with Nvidia-based gaming laptops can now use a new tool called NvpwrControl to unlock "
        "additional performance from their assuredly power-limited mobile GPU. The tool, spotted by "
        "VideoCardz, is available for download on GitHub, and it is labeled as 'experimental'. The "
        "developer is called 'LevinAI', and there are the hallmarks of generative AI all over the GitHub "
        "repository.",
    )
    assert report.stories_published == 0
    assert stories == {}


def test_regression_official_driver_security_patch_remains_eligible(tmp_path, monkeypatch):
    """Positive control, wired end-to-end: an official driver/security
    disclosure remains fully eligible."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "NVIDIA Releases Emergency Driver Update to Patch Critical GPU Security Vulnerability",
        "NVIDIA today released an official emergency driver update addressing a critical security "
        "vulnerability affecting its RTX GPU lineup, urging all enterprise and consumer customers to "
        "update immediately.",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.matched_companies == ("NVIDIA",)


# ============================================================
# identified_companies vs. matched_companies (design/DAILY_NEWS_
# IDENTIFIED_VS_MATCHED_COMPANIES_DISCOVERY_2026_09_16.md, design/
# DAILY_NEWS_COMPANY_ATTRIBUTION_IMPLEMENTATION_READINESS_2026_09_16.md)
# — end-to-end regression matrix, all six fixtures. Fixtures 1 (Oracle
# baseline, extended above in test_qualifying_item_is_published) and 5
# (RTX hobbyist/modding, test_regression_rtx_laptop_power_limit_
# unofficial_tool_is_rejected above) already cover their own rows;
# fixtures 2-4 below are new. Alias text is deliberately exact — bare
# "Amazon"/"Meta"/"Generac" are NOT valid aliases in the real matcher
# (company_aliases.py deliberately excludes ambiguous single-word brand
# names); "Amazon Web Services", "Meta Platforms", and "Generac
# Holdings" are the real, tested aliases used instead.
# ============================================================


def test_end_to_end_named_two_issuer_supply_agreement_both_companies_survive_attribution(tmp_path, monkeypatch):
    """Fixture 2 (Generac/AWS-style named supply agreement) — synthetic,
    authored text using real, tested company aliases. Both companies are
    title-placed and genuinely named actors in a commercial relationship
    — neither should be dropped; identified_companies and
    matched_companies should be equal, both companies, in order."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Generac Holdings signs multi-year supply agreement with Amazon Web Services to provide backup "
        "power systems for data centers",
        "Generac Holdings announced a new multi-year supply agreement under which Generac Holdings will "
        "provide backup power generation systems for Amazon Web Services data center facilities. Amazon "
        "Web Services confirmed the agreement as part of its data center power resiliency buildout.",
        source_id="test-generac-aws-supply",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.identified_companies == ("Amazon.com, Inc.", "Generac Holdings Inc.")
    assert story.matched_companies == ("Amazon.com, Inc.", "Generac Holdings Inc.")


def test_end_to_end_named_multi_company_infrastructure_deployment_both_companies_survive_attribution(
    tmp_path, monkeypatch,
):
    """Fixture 3 (CoreWeave/NVIDIA-style named infrastructure
    deployment) — synthetic, authored text using real, tested company
    aliases. Both companies are title-placed and genuine actors in an
    official technical deployment — neither should be dropped."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "CoreWeave deploys new NVIDIA GB200 cluster to expand AI cloud capacity",
        "CoreWeave announced it has deployed a new cluster of NVIDIA GB200 GPUs, expanding its AI cloud "
        "infrastructure capacity. CoreWeave said the NVIDIA-powered cluster will support enterprise AI "
        "training workloads.",
        source_id="test-coreweave-nvidia-deployment",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.identified_companies == ("CoreWeave, Inc.", "NVIDIA")
    assert story.matched_companies == ("CoreWeave, Inc.", "NVIDIA")


def test_end_to_end_private_startup_incidental_tracked_company_mention_excluded_from_matched_companies(
    tmp_path, monkeypatch,
):
    """Fixture 4 (private third-party/startup story merely mentioning a
    tracked company) — synthetic, authored text, engineered so the story
    admits via a genuine theme match ("humanoids") rather than any
    company subject, isolating the incidental-mention case: Meta
    Platforms is raw-matched (a passive "including headsets from ..."
    listing, no title placement, no action language) but never the
    story's subject. identified_companies must still record the raw
    mention (diagnostic-only); matched_companies must exclude it — the
    one fixture in this matrix demonstrating a real behavior difference
    from the pre-fix pipeline."""
    report, stories = _run_single_item(
        tmp_path, monkeypatch,
        "Startup smartARM unveils new humanoid robot arm for home assistance tasks",
        "smartARM, a private robotics startup, unveiled a new humanoid robot arm this week aimed at home "
        "assistance tasks. The arm can be paired over Bluetooth with a variety of third-party VR headsets "
        "for remote teleoperation, including headsets from Meta Platforms and other manufacturers.",
        source_id="test-smartarm-meta-incidental",
    )
    assert report.stories_published == 1
    story = next(iter(stories.values()))
    assert story.identified_companies == ("Meta Platforms, Inc.",)
    assert story.matched_companies == ()

    # A raw-only mention must not flow into anything a visible consumer
    # reads: the existing, unmodified company filter (the same function
    # daily_news.py's own company selectbox calls) filters on
    # matched_companies membership, never identified_companies — proving
    # this story is correctly invisible under a "Meta Platforms, Inc."
    # filter even though the company was genuinely recognized in text.
    visible_under_meta_filter = editorial_pipeline.select_visible_editorial_stories_for_company(
        stories, "Meta Platforms, Inc.",
    )
    assert visible_under_meta_filter == ()
