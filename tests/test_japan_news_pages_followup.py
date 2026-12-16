"""Japan step 1 follow-up (2026-12-16), before any source is enabled:
results-date notices and certifications are Background, a headline-only
(or headline-tiered) source's High must come from its headline, list-page
dates are stored and shown as the exact calendar date, and a
machine-translated page is refused (the guard itself is tested in
tests/test_japan_news_pages.py).

Titles are real items from the saved pages and feeds in
tests/fixtures/japan_news_pages/ (fetched 2026-12-16)."""
from __future__ import annotations

import gzip
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import feedparser
import feedparser.datetimes
import pytest
import requests

from scripts import backtest_japan_news_pages as backtest
from src.data_access.daily_news import daily_news_pipeline, daily_news_store, issuer_news_page, rss_atom_client
from src.data_access.daily_news.materiality_classification import classify_issuer_story, issuer_name_forms
from src.data_access.daily_news.source_policies import SourceContentPolicy
from src.data_access.daily_news.source_registry import (
    JAPAN_IR_SOURCE_REGISTRY,
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    to_daily_news_feed_source,
)
from src.logic.formatting import days_ago, fmt_datetime, fmt_datetime_local, fmt_time_local, local_date
from src.models.daily_news_models import NewsMaterialityTier, SourceClass
from src.models.published_date import calendar_date_of, is_calendar_date, published_instant
from src.ui.components.feed_rows import build_entry

FIXTURES = Path(__file__).parent / "fixtures" / "japan_news_pages"
_PAGE_IDS = tuple(e.source_id for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if e.news_page is not None)
_HIGH, _EARLY, _BG = NewsMaterialityTier.HIGH_SIGNAL, NewsMaterialityTier.WATCHLIST, NewsMaterialityTier.BACKGROUND
_AS_OF = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def _entry(source_id: str):
    return next(e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY + JAPAN_IR_SOURCE_REGISTRY if e.source_id == source_id)


def _tier(headline: str, excerpt: str | None = None, **kwargs):
    return classify_issuer_story(headline, excerpt, SourceClass.OFFICIAL_COMPANY, source_is_issuer_bound=True, **kwargs)


def _parse_fixture(source_id: str):
    entry = _entry(source_id)
    response = requests.Response()
    response._content = gzip.decompress((FIXTURES / f"{source_id}.html.gz").read_bytes())
    response.status_code = 200
    domains = to_daily_news_feed_source(entry).canonical_domains
    return issuer_news_page.parse_news_page(
        issuer_news_page._decode(response), entry.canonical_url, entry.news_page, domains, entry.item_filter,
    )


def _feed_entries(source_id: str):
    parsed = feedparser.parse(gzip.decompress((FIXTURES / f"{source_id}.xml.gz").read_bytes()))
    return [rss_atom_client._to_raw_entry(e) for e in parsed.entries]


# --- 1. results-date notices are Background (DART's results_date_notice) ------

@pytest.mark.parametrize("title", [
    "FY2026 3rd Quarter Financial Results is planned to be announced on Jan.27th (15:30 JST)",  # Advantest
    "FY2025 Financial Results is planned to be announced on April 27 (15:30 JST)",  # Advantest
    "Announcement of financial results for the fiscal year ended December 31, 2026 will be announced at 14:00 pm on February 8",  # TOK
    "Announcement of financial results for the Third quarter of the fiscal year ending December 31, 2026 is scheduled for November 10, at 2:00 p.m.",  # TOK
    "The announcement date of the Consolidated Financial Results for the Third Quarter of Fiscal Year 2027 is now available on the IR calendar.",  # KOKUSAI
    "Notice Regarding Determination of Disclosure Date for Financial Results for the First and Second Quarters of the Fiscal Year Ending March 31, 2027",  # Nidec
    "Scheduled Date for FY26 3Q Results Announcement",  # Yaskawa (PR 161)
    "Schedule of Financial Results Announcement",
])
def test_results_date_notice_is_background(title):
    assert _tier(title) == (_BG, ("timely_disclosure_routine:results_date_notice",))


@pytest.mark.parametrize("title", [
    "Notice Regarding the Disclosure of the Financial Results for the Second Quarter of the Fiscal Year Ending March 31, 2027, Exceeding 45 Days After the Quarter-End",
    "Notice Regarding the Disclosure of the Financial Results for the Fiscal Year Ended March 31, 2026, Exceeded 50 Days After the Fiscal-Year-End",
])
def test_late_results_disclosure_is_early_not_results(title):
    # Nidec: a missed deadline is news, but it is not results.
    assert _tier(title) == (_EARLY, ("timely_disclosure:results_disclosure_delay",))


@pytest.mark.parametrize("title", [
    "Announcement of FY2026 Q2 Financial Results",  # Furukawa
    "FY2026 Second Quarter (Semi-Annual) Consolidated Financial Results",  # Advantest
    "Consolidated Financial Results for the Six Months Ended September 30, 2026 (Under IFRS)",  # Kioxia
    "Renesas Reports Financial Results for the Third Quarter Ended September 30, 2026",
    "Consolidated Financial Results for the Third Quarter Ended September 30, 2026",  # THK
    "Q3 Financial Results Exceed Forecasts",
])
def test_real_results_stay_high(title):
    assert _tier(title)[0] is _HIGH


# --- 2. acquires/obtains/receives + a badge is not M&A ------------------------

@pytest.mark.parametrize("title", [
    "DISCO Acquires SBT Validation for GHG Emissions Reduction Targets",
    "Company Obtains ISO 26262 Certification",
    "Hamamatsu Receives Supplier Award from Intel",
    "TEL Receives Excellent Rating from CDP",
    "SCREEN Acquires Accreditation as a Certified Laboratory",
    "Nidec Receives Approval as a Health and Productivity Management Organization",
])
def test_certification_or_award_is_background(title):
    assert _tier(title) == (_BG, ("timely_disclosure_routine:certification_or_award",))


@pytest.mark.parametrize("title, reason", [
    ("Renesas to Acquire Altium", "definitive_transaction:to acquire"),
    ("DISCO Acquires Shares of XYZ Corp. and Receives Antitrust Approval", "definitive_transaction:acquires"),
    ("Kioxia Receives Antitrust Approval for Merger", "timely_disclosure:merger_or_split"),
    ("Intel Receives $7.86 Billion CHIPS Act Award", "quantified_commitment:chips act:$7.86 Billion"),
])
def test_real_deals_and_money_are_not_badges(title, reason):
    tier, reasons = _tier(title)
    assert tier is _HIGH and reason in reasons


def test_an_approval_to_do_something_is_not_a_badge():
    tier, reasons = _tier("NVIDIA Receives U.S. Approval to Sell H20 Chips to China")
    assert not any("certification_or_award" in r for r in reasons)


# --- 3. High must come from the headline where the card shows no excerpt ----

_NTT = "NTT and ispace Enter into Collaboration Agreement to Realize Cislunar and Lunar Infrastructure"


def _ispace_excerpt(title_start: str) -> str:
    raw = next(e for e in _feed_entries("ispace-press-release-rss") if e.title.startswith(title_start))
    return daily_news_pipeline._classification_text(raw.summary)


def test_excerpt_only_high_is_capped_at_early():
    names = issuer_name_forms("ispace, inc.")
    excerpt = _ispace_excerpt("NTT and ispace")
    full = classify_issuer_story(_NTT, excerpt, SourceClass.OFFICIAL_COMPANY, issuer_names=names)
    assert full[0] is _HIGH
    tier, reasons = classify_issuer_story(
        _NTT, excerpt, SourceClass.OFFICIAL_COMPANY, issuer_names=names, headline_must_justify=True,
    )
    assert tier is _EARLY
    assert reasons == (f"excerpt_only_capped:{full[1][0]}",) + full[1]


def test_headline_high_is_kept_with_the_excerpt():
    names = issuer_name_forms("ispace, inc.")
    title = "ispace Announces FY2027 Q2 Financial Results"
    excerpt = _ispace_excerpt("ispace Announces FY2027 Q2")
    capped = classify_issuer_story(title, excerpt, SourceClass.OFFICIAL_COMPANY, issuer_names=names,
                                   headline_must_justify=True)
    assert capped == classify_issuer_story(title, excerpt, SourceClass.OFFICIAL_COMPANY, issuer_names=names)
    assert capped[0] is _HIGH


def test_the_cap_never_raises_and_needs_an_excerpt():
    assert _tier("Notice of Annual Meeting", None, headline_must_justify=True) == _tier("Notice of Annual Meeting")
    assert _tier("Notice of Annual Meeting", "Revenue rose 40% to $2 billion.", headline_must_justify=True)[0] in (
        _EARLY, _BG,
    )


def test_headline_only_sources_always_tier_from_the_headline():
    for entry in JAPAN_NEWS_PAGE_SOURCE_REGISTRY + JAPAN_IR_SOURCE_REGISTRY:
        source = to_daily_news_feed_source(entry)
        if entry.content_policy == SourceContentPolicy.HEADLINE_LINK_DATE_ONLY:
            assert source.tier_from_headline is True, entry.source_id
    assert to_daily_news_feed_source(_entry("ispace-press-release-rss")).tier_from_headline is True
    # The PR 161 excerpt feeds are unchanged (nothing moved on their live
    # items on 2026-12-16 either way).
    for source_id in ("shin-etsu-ir-rss", "towa-ir-rss", "nabtesco-ir-rss", "yaskawa-ir-rss", "murata-ir-rss"):
        assert to_daily_news_feed_source(_entry(source_id)).tier_from_headline is False


def test_ispace_backtest_moves_five_excerpt_only_highs_to_early():
    outcome = backtest.run_source(_entry("ispace-press-release-rss"), days=90, now=_AS_OF, fixtures=FIXTURES)
    high = [i.title for i in outcome.items if i.tier == "High"]
    capped = [i for i in outcome.items if i.reasons[0].startswith("excerpt_only_capped:")]
    assert high == ["ispace Announces FY2027 Q2 Financial Results"]
    assert len(capped) == 5 and all(i.tier == "Early" for i in capped)


def test_pipeline_caps_an_excerpt_only_high_and_still_stores_the_excerpt(monkeypatch, tmp_path):
    source = to_daily_news_feed_source(_entry("ispace-press-release-rss"))
    excerpt = next(e for e in _feed_entries("ispace-press-release-rss") if e.title.startswith("NTT and ispace")).summary
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    item = rss_atom_client.RawFeedEntry(title=_NTT, link="https://www.ispace-inc.com/news-en/?p=1", published_at=now,
                                        summary=excerpt)
    monkeypatch.setattr(rss_atom_client, "fetch_entries",
                        lambda url: rss_atom_client.FeedFetchResult(entries=(item,), failure_code=None))
    daily_news_pipeline.run_discovery(tmp_path, feed_sources=(source,))
    (story,) = daily_news_store.load_stories(tmp_path).values()
    assert story.materiality_tier is _EARLY
    assert story.materiality_reasons[0].startswith("excerpt_only_capped:")
    assert story.sources[0].excerpt_original == excerpt


# --- 4. a list page's date is the stored and displayed date, per source ----

def _show(value: str) -> str:
    day = calendar_date_of(value)
    return f"{day:%b} {day.day}, {day.year}"


@pytest.mark.parametrize("source_id", _PAGE_IDS)
def test_list_page_date_is_stored_and_shown_exactly(source_id):
    entry = _entry(source_id)
    result = _parse_fixture(source_id)
    raw_entries = issuer_news_page.to_raw_entries(result, entry.news_page)
    assert raw_entries
    for item, raw in zip(result.items, raw_entries):
        assert raw.published_at == item.published_on.isoformat()
        assert is_calendar_date(raw.published_at)
        assert local_date(raw.published_at) == item.published_on
        assert fmt_datetime_local(raw.published_at) == fmt_datetime(raw.published_at) == _show(raw.published_at)
        assert fmt_time_local(raw.published_at) == ("", "")
        # Every zone sees the same day: the instant used for ordering is
        # the first moment of that date anywhere, still that date in UTC+14.
        instant = published_instant(raw.published_at)
        assert instant.astimezone(timezone(timedelta(hours=14))).date() == item.published_on


def test_dec_16_shows_dec_16_on_the_card_and_never_moves():
    value = "2026-12-16"
    assert local_date(value) == date(2026, 12, 16)
    assert fmt_datetime_local(value) == "Dec 16, 2026"
    assert fmt_time_local(value) == ("", "")
    assert days_ago(value) is not None
    # The instant is never in the future once Dec 16 has begun anywhere.
    assert published_instant(value) == datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


def test_pipeline_stores_the_bare_date_and_the_feed_row_shows_it(monkeypatch, tmp_path):
    tok = _entry("tokyo-ohka-ir-news-page")
    listed = (datetime.now(timezone.utc) - timedelta(days=1)).date()
    markup = (
        '<ul class="news-month-list"><li><time datetime="' + listed.isoformat() + '">x</time>'
        '<div class="text"><a href="/eng/ir/library/report">Notice Regarding Dividends of Surplus</a></div></li></ul>'
    )

    def get(url, **_kwargs):
        response = requests.Response()
        response.status_code = 404 if url.endswith("/robots.txt") else 200
        response._content = b"" if url.endswith("/robots.txt") else markup.encode()
        response.url = url
        response.headers["content-type"] = "text/html; charset=utf-8"
        return response

    hooks = issuer_news_page.FetchHooks(get=get, sleep=lambda _s: None)
    monkeypatch.setattr(issuer_news_page, "FetchHooks", lambda: hooks)
    daily_news_pipeline.run_discovery(tmp_path, feed_sources=(to_daily_news_feed_source(tok),))
    (story,) = daily_news_store.load_stories(tmp_path).values()
    assert story.sources[0].published_at == listed.isoformat()
    row = build_entry("issuer", story, story.materiality_tier)
    assert row.day == listed


@pytest.mark.parametrize("source_id", ["ispace-press-release-rss", "ibiden-ir-rss"])
def test_feed_sources_keep_their_real_timestamps(source_id):
    for raw in _feed_entries(source_id):
        assert not is_calendar_date(raw.published_at)
        assert published_instant(raw.published_at) is not None


def test_ibiden_jst_pubdate_is_read_as_utc_plus_nine():
    # feedparser reads "JST" as UTC; "Mon, 30 Nov 2026 15:40:00 JST" (the
    # first item) is 06:40 UTC.
    first = _feed_entries("ibiden-ir-rss")[0]
    assert first.published_at == "2026-11-30T06:40:00+00:00"


def test_numeric_offsets_are_unchanged():
    entry = {"published": "Mon, 07 Dec 2026 09:34:32 +0900",
             "published_parsed": feedparser.datetimes._parse_date("Mon, 07 Dec 2026 09:34:32 +0900")}
    assert rss_atom_client._parse_published_at(entry) == "2026-12-07T00:34:32+00:00"


# --- Mergers between an issuer's own subsidiaries are Background; a merger
# with an outside company is not. ---


@pytest.mark.parametrize("title", [
    "Notice Regarding Merger of Consolidated Subsidiaries",  # Kioxia, 2026-10-30
    "Merger between Subsidiaries",
    "Notice Regarding Merger between Its Consolidated Subsidiaries",
    "Notice of Merger among Two Wholly-Owned Subsidiaries",
    "Absorption-type Merger with a Wholly Owned Subsidiary",
])
def test_merger_inside_the_group_is_background(title):
    assert _tier(title) == (_BG, ("timely_disclosure_routine:internal_merger",))


@pytest.mark.parametrize("title", [
    "Notice Regarding Merger with Shibaura Mechatronics",
    "Notice Regarding Absorption-type Merger of Hitachi Kokusai Corporation",
    "Kioxia to Merge with Western Digital's Memory Business",
])
def test_merger_with_an_outside_company_stays_high(title):
    assert _tier(title)[0] == _HIGH


def test_kioxia_page_tiers_its_internal_merger_background():
    outcome = backtest.run_source(_entry("kioxia-ir-news-page"), days=3650, now=_AS_OF, fixtures=FIXTURES)
    merger = next(i for i in outcome.items if i.title == "Notice Regarding Merger of Consolidated Subsidiaries")
    assert merger.tier == "Background"


# --- Japanese results wording is earnings vocabulary; a results DATE notice
# in the same wording is still Background. ---


@pytest.mark.parametrize("title, keyword", [
    ("Announcement of 3rd Quarter Business Results for Fiscal Year Ending December 31, 2026", "business results"),  # TOK
    ("Announcement of Business Results for the Fiscal Year Ended December 31, 2025.", "business results"),  # TOK
    ("Business Results for the Second Quarter of FY2026", "business results"),  # TOWA feed
    ("Preliminary Report on Consolidated Sales Figures and Non-Consolidated Earnings Results "
     "(Third Quarter of Fiscal Year 2017)", "earnings results"),  # Disco
    ("Financial Statements Summary for the Year Ended March 31, 2026 [IFRS] (Consolidated)",
     "financial statements summary"),  # Nidec
])
def test_japanese_results_wording_is_high(title, keyword):
    assert _tier(title) == (_HIGH, (f"formal_earnings_materials:{keyword}",))


@pytest.mark.parametrize("title", [
    "Business Results for the Second Quarter will be announced on August 6",
    "Schedule of Business Results Announcement for FY2026",
    "Notice Regarding Schedule of Earnings Results Announcement",
    "Earnings Results Release Schedule",
    "Announcement of financial results for the Third quarter of the fiscal year ending December 31, 2026 "
    "is scheduled for November 10, at 2:00 p.m.",  # TOK
])
def test_results_date_notice_in_the_new_wording_is_still_background(title):
    assert _tier(title) == (_BG, ("timely_disclosure_routine:results_date_notice",))


@pytest.mark.parametrize("title", [
    "Differences between Financial Forecasts and Actual Operating Results",
    "Notice of Voting Results at the Annual General Meeting",
    "Summary of Results of Board of Directors Effectiveness Evaluation",
])
def test_other_results_are_not_earnings(title):
    assert _tier(title)[0] == _BG


def test_tok_page_real_results_high_and_date_notices_background():
    outcome = backtest.run_source(_entry("tokyo-ohka-ir-news-page"), days=3650, now=_AS_OF, fixtures=FIXTURES)
    results = [i for i in outcome.items if "Business Results" in i.title]
    assert results and all(i.tier == "High" for i in results)
    dates = [i for i in outcome.items if "results_date_notice" in " ".join(i.reasons)]
    assert dates and all(i.tier == "Background" for i in dates)
