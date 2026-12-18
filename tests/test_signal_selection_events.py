"""Signals selection fix (design/DECISIONS.md 2026-12-18): which stories
Today and the Feed show, and one event = one card.

Rule 1  High and Early: 7 days on both lanes, never capped. Background
        keeps the 72-hour window and the per-source / total caps, which
        may only ever drop Background.
Rule 2a One issuer's releases published within 30 minutes of each other
        (one batch) = one card; further apart on the same day = separate.
Rule 2b Editorial cross-outlet cluster: same tracked companies AND within
        48 hours AND a shared, normalised money figure. Two companies
        never merge.
Leads   The highest-tier member first, then a filing, then the earliest
        (issuer batches: then the most specific release).
Rule 3  Today's list, its subtitle, the Feed's High rows and the sidebar
        badge are the same grouped list, so their numbers match.
Rule 4  Newest first inside High. A date-only item is ordered by the time
        Eeva first retrieved it, capped at the end of its date; its shown
        date is unchanged and no time is shown for it.
Rule 5  A failed lane is named; the other lane is never shown alone as if
        complete.

Pure-function tests plus AppTest renders over locally seeded stores. No
network, no production access.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from src.config.settings import Settings
from src.data_access.daily_news import daily_news_store, editorial_pipeline, editorial_story_store
from src.logic.signal_events import (
    CLUSTER_WINDOW_HOURS,
    EDITORIAL_KIND,
    GROUP_CROSS_LANE,
    GROUP_EDITORIAL_MONEY,
    GROUP_ISSUER_BATCH,
    GROUP_SINGLE,
    ISSUER_BATCH_MINUTES,
    ISSUER_KIND,
    group_signal_events,
    money_figures,
    ordering_instant,
    release_specificity,
)
from src.models.daily_news_models import (
    EditorialStory,
    NewsMaterialityTier,
    NewsSourceReference,
    NewsStateTransition,
    NewsStory,
    NewsStoryStatus,
    SourceClass,
)
from src.ui.components.feed_rows import entries_for_events, headline_list_html, related_label
from src.ui.pages import daily_news as dn

HIGH = NewsMaterialityTier.HIGH_SIGNAL
EARLY = NewsMaterialityTier.WATCHLIST
BACKGROUND = NewsMaterialityTier.BACKGROUND

_PAGES = Path(__file__).parent / "apptest_pages"
_NOW = datetime(2026, 12, 18, 18, 0, tzinfo=timezone.utc)


def _iso(hours_ago: float, now: datetime = _NOW) -> str:
    return (now - timedelta(hours=hours_ago)).isoformat()


def _ed(
    story_id: str, hours_ago: float = 1, *, tier: NewsMaterialityTier = HIGH,
    headline: str | None = None, companies: tuple[str, ...] = ("Samsung Electronics",),
    feed: str = "news-rss", publisher: str = "Wire", now: datetime = _NOW,
    duplicate_of: str | None = None, themes: tuple[str, ...] = ("memory",),
    published_at: str | None = None, retrieved_at: str | None = None,
) -> EditorialStory:
    at = published_at or _iso(hours_ago, now)
    return EditorialStory(
        id=story_id, headline=headline or f"Headline {story_id}", publisher=publisher,
        source_url=f"https://example.test/{story_id}", published_at=at, retrieved_at=retrieved_at or at,
        excerpt=None, matched_companies=companies, matched_themes=themes, source_feed_id=feed,
        materiality_tier=tier, duplicate_of_story_id=duplicate_of,
    )


def _rel(
    story_id: str, published_at: str, *, company: str = "Nidec Corporation", tier: NewsMaterialityTier = HIGH,
    reasons: tuple[str, ...] = (), headline: str | None = None, retrieved_at: str | None = None,
) -> NewsStory:
    title = headline or f"Release {story_id}"
    retrieved = retrieved_at or published_at
    return NewsStory(
        id=story_id, company_name=company, ticker="X", theme_slug="robotics", headline=title,
        eeva_summary="Summary.", is_fallback_summary=False, translation_unavailable=False, original_title=None,
        sources=(NewsSourceReference(
            publisher=company, source_class=SourceClass.OFFICIAL_COMPANY, url=f"https://example.test/{story_id}",
            title=title, published_at=published_at, retrieved_at=retrieved, original_language="English",
            excerpt_original="x",
        ),),
        status=NewsStoryStatus.PUBLISHED,
        state_history=[NewsStateTransition(status=NewsStoryStatus.PUBLISHED, at=published_at)],
        materiality_tier=tier, materiality_reasons=reasons,
    )


def _events(*items, region=dn._region_for_company):
    tiered = [
        (ISSUER_KIND if isinstance(item, NewsStory) else EDITORIAL_KIND, item, item.materiality_tier)
        for item in items
    ]
    return group_signal_events(tiered, region)


def _ids(event) -> list[str]:
    return [item.id for _, item in event.members]


# ============================================================
# Rule 1 — selection windows and caps
# ============================================================


def _select(stories, now=_NOW):
    return editorial_pipeline.select_visible_editorial_stories({s.id: s for s in stories}, now=now)


def test_a_high_story_from_day_5_still_shows_after_a_morning_of_background_news():
    """The production failure: the 20 newest items of ANY tier used to
    win, so today's Background news pushed older High stories out."""
    day5 = _ed("high-day5", 5 * 24, tier=HIGH, feed="filing-dart")
    morning = [_ed(f"bg-{n}-{i}", i, tier=BACKGROUND, feed=f"src-{n}") for n in range(6) for i in range(5)]
    shown = {s.id for s in _select([day5, *morning])}

    assert "high-day5" in shown


def test_high_and_early_show_for_7_days_and_not_longer():
    stories = [
        _ed("high-6d", 6.9 * 24, tier=HIGH), _ed("early-6d", 6.9 * 24, tier=EARLY),
        _ed("high-8d", 8 * 24, tier=HIGH), _ed("early-8d", 8 * 24, tier=EARLY),
    ]
    assert {s.id for s in _select(stories)} == {"high-6d", "early-6d"}


def test_high_and_early_are_never_capped():
    high_one_source = [_ed(f"h{i}", i + 1, tier=HIGH, feed="one-feed") for i in range(12)]
    early_many = [_ed(f"e{n}-{i}", i + 1, tier=EARLY, feed=f"src-{n}") for n in range(6) for i in range(6)]
    shown = {s.id for s in _select([*high_one_source, *early_many])}

    assert {s.id for s in high_one_source} <= shown  # more than 5 from one source
    assert {s.id for s in early_many} <= shown       # more than 20 in all


def test_background_keeps_its_72_hour_window():
    shown = {s.id for s in _select([_ed("bg-71h", 71, tier=BACKGROUND), _ed("bg-73h", 73, tier=BACKGROUND)])}
    assert shown == {"bg-71h"}


def test_background_keeps_its_per_source_and_total_caps():
    one_source = [_ed(f"s{i}", i + 1, tier=BACKGROUND, feed="one-feed") for i in range(8)]
    assert [s.id for s in _select(one_source)] == ["s0", "s1", "s2", "s3", "s4"]

    many = [_ed(f"b{n}-{i}", n * 5 + i + 1, tier=BACKGROUND, feed=f"src-{n}") for n in range(6) for i in range(5)]
    assert len(_select(many)) == 20


def test_the_caps_never_drop_high_or_early_and_high_never_uses_up_background_slots():
    high = [_ed(f"h{i}", 0.5, tier=HIGH, feed="src-0") for i in range(25)]
    background = [_ed(f"b{n}-{i}", n * 5 + i + 1, tier=BACKGROUND, feed=f"src-{n}") for n in range(6) for i in range(5)]
    shown = _select([*high, *background])

    assert sum(1 for s in shown if s.materiality_tier == HIGH) == 25
    assert sum(1 for s in shown if s.materiality_tier == BACKGROUND) == 20


def test_the_selection_is_newest_first():
    shown = _select([_ed("old", 100, tier=HIGH), _ed("bg", 2, tier=BACKGROUND), _ed("new", 1, tier=EARLY)])
    assert [s.id for s in shown] == ["new", "bg", "old"]


def test_the_company_view_applies_the_same_windows_without_a_total_cap():
    stories = {
        s.id: s for s in [
            _ed("high-6d", 6 * 24, tier=HIGH),
            _ed("bg-73h", 73, tier=BACKGROUND),
            *[_ed(f"bg{i}", i + 1, tier=BACKGROUND, feed="one-feed") for i in range(7)],
            *[_ed(f"x{n}-{i}", i + 1, tier=BACKGROUND, feed=f"src-{n}") for n in range(6) for i in range(5)],
        ]
    }
    shown = editorial_pipeline.select_visible_editorial_stories_for_company(stories, "Samsung Electronics", now=_NOW)
    ids = {s.id for s in shown}

    assert "high-6d" in ids
    assert "bg-73h" not in ids
    assert sum(1 for i in ids if i.startswith("bg")) == 5   # per-source cap kept
    assert len([i for i in ids if i.startswith("x")]) == 30  # no total cap on a company view


def test_a_linked_duplicate_is_still_never_its_own_card():
    shown = {s.id for s in _select([_ed("lead", 2, tier=HIGH), _ed("dup", 1, tier=HIGH, duplicate_of="lead")])}
    assert shown == {"lead"}


# ============================================================
# Rule 2a — one issuer, one calendar day = one card
# ============================================================

_NIDEC_DAY = "2026-12-16"
_NIDEC_FETCH = "2026-12-16T07:04:05+00:00"


def _nidec_batch():
    """Date-only releases, as Nidec publishes them, all first retrieved
    in one fetch."""
    def nidec(story_id, *, tier=HIGH, reasons=(), retrieved=_NIDEC_FETCH):
        return _rel(story_id, _NIDEC_DAY, tier=tier, reasons=reasons, retrieved_at=retrieved)

    return [
        nidec("summary-6m", reasons=("formal_earnings_materials:financial statements summary",)),
        nidec("summary-3m", reasons=("formal_earnings_materials:financial statements summary",)),
        nidec("results", reasons=("formal_earnings_materials:financial results",)),
        nidec("impairment", reasons=("timely_disclosure:impairment_loss",)),
        nidec("securities-report", tier=BACKGROUND, reasons=("off_taxonomy_no_anchor",)),
    ]


def test_one_issuers_batch_is_one_card():
    events = _events(*_nidec_batch())

    assert len(events) == 1
    assert events[0].grouping == GROUP_ISSUER_BATCH
    assert events[0].tier == HIGH
    assert sorted(_ids(events[0])) == sorted(s.id for s in _nidec_batch())


def test_releases_within_30_minutes_are_one_batch():
    events = _events(
        _rel("a", "2026-12-15T15:00:00+00:00", company="L3Harris Technologies, Inc."),
        _rel("b", "2026-12-15T15:20:00+00:00", company="L3Harris Technologies, Inc.", tier=BACKGROUND),
        _rel("c", "2026-12-15T15:30:00+00:00", company="L3Harris Technologies, Inc.", tier=BACKGROUND),
    )
    assert ISSUER_BATCH_MINUTES == 30
    assert [len(event.members) for event in events] == [3]


def test_same_day_releases_further_apart_stay_separate_cards():
    """Production, 2026-12-15: L3Harris's $6B contract (15:08 UTC) and two
    flight-test releases (16:01, 19:10) are three events."""
    events = _events(
        _rel("contract", "2026-12-15T15:08:00+00:00", company="L3Harris Technologies, Inc.",
             headline="L3Harris Receives $6B Foreign Military Sales Contract Extension"),
        _rel("prsm", "2026-12-15T16:01:00+00:00", company="L3Harris Technologies, Inc.", tier=BACKGROUND),
        _rel("navy", "2026-12-15T19:10:00+00:00", company="L3Harris Technologies, Inc.", tier=BACKGROUND),
    )
    assert len(events) == 3
    contract = next(event for event in events if event.lead.id == "contract")
    assert _ids(contract) == ["contract"]


def test_a_batch_never_stretches_past_30_minutes_through_a_chain():
    events = _events(
        _rel("a", "2026-12-15T10:00:00+00:00"), _rel("b", "2026-12-15T10:20:00+00:00"),
        _rel("c", "2026-12-15T10:40:00+00:00"),
    )
    assert sorted(_ids(event) for event in events) == [["a", "b"], ["c"]]


def test_date_only_releases_batch_by_the_time_they_were_first_retrieved():
    """Production, Nidec 2026-12-16: five notices in one fetch at 07:04
    UTC, the review-disclaimer notice at 08:07, the semi-annual results
    at 09:10. Three batches."""
    events = _events(
        *_nidec_batch(),
        _rel("disclaimer", _NIDEC_DAY, retrieved_at="2026-12-16T08:07:26+00:00"),
        _rel("semi-annual", _NIDEC_DAY, retrieved_at="2026-12-16T09:10:35+00:00"),
    )
    assert sorted(len(event.members) for event in events) == [1, 1, 5]


def test_the_lead_is_the_most_specific_release_of_the_highest_tier():
    """Timely disclosure over results over the statements summary."""
    event = _events(*_nidec_batch())[0]
    assert _ids(event)[0] == "impairment"
    assert _ids(event)[1] == "results"


def test_tier_comes_before_specificity_when_choosing_the_lead():
    event = _events(
        _rel("notice", _NIDEC_DAY, tier=EARLY, reasons=("timely_disclosure:forecast_revision",), retrieved_at=_NIDEC_FETCH),
        _rel("summary", _NIDEC_DAY, tier=HIGH, reasons=("formal_earnings_materials:financial statements summary",),
             retrieved_at=_NIDEC_FETCH),
    )[0]
    assert _ids(event) == ["summary", "notice"]
    assert event.tier == HIGH


def test_among_equals_the_earliest_release_leads():
    event = _events(_rel("later", "2026-12-15T10:20:00+00:00"), _rel("earlier", "2026-12-15T10:05:00+00:00"))[0]
    assert _ids(event) == ["earlier", "later"]


def test_release_specificity_reads_the_stored_reasons():
    assert release_specificity(_rel("a", _NIDEC_DAY, reasons=("timely_disclosure:impairment_loss",))) == 2
    assert release_specificity(_rel("b", _NIDEC_DAY, reasons=("contract_award",))) == 2
    assert release_specificity(_rel("c", _NIDEC_DAY, reasons=("formal_earnings_materials:financial results",))) == 1
    assert release_specificity(
        _rel("d", _NIDEC_DAY, reasons=("formal_earnings_materials:financial statements summary",))
    ) == 0


def test_the_card_says_plus_n_related_releases_with_their_links():
    entry = entries_for_events(_events(*_nidec_batch()))[0]

    assert related_label(entry) == "+4 related releases"
    html = headline_list_html([entry])
    assert "+4 related releases" in html
    for story in _nidec_batch():
        if story.id != "impairment":
            assert f"https://example.test/{story.id}" in html


def test_two_issuers_at_the_same_moment_are_two_cards():
    at = "2026-12-15T10:00:00+00:00"
    events = _events(_rel("a", at, company="Nidec Corporation"), _rel("b", at, company="FANUC CORPORATION"))
    assert len(events) == 2


def test_a_release_with_an_unreadable_date_is_never_grouped():
    events = _events(_rel("a", "not-a-date"), _rel("b", "not-a-date"))
    assert [event.grouping for event in events] == [GROUP_SINGLE, GROUP_SINGLE]


# ============================================================
# Rule 2b — editorial cross-outlet clusters
# ============================================================


@pytest.mark.parametrize("text", [
    "Samsung to invest $133bn in Texas", "Samsung to invest $133 billion in Texas", "Samsung $133B plan",
    "investment increases to $133 bil.", "Samsung's US$133 billion Taylor bet", "a $133-billion plan",
])
def test_money_figures_normalise_to_one_value(text):
    assert money_figures(text) == frozenset({"USD:133000000000"})


def test_money_figures_read_won_and_yen_in_both_word_orders():
    assert money_figures("DAEDUCK signs ₩504.0bn supply deal") == money_figures("DAEDUCK signs 504 billion won deal")
    assert money_figures("a ¥3 trillion budget") == money_figures("3 trillion yen budget") == frozenset({"JPY:3000000000000"})


def test_an_amount_without_a_magnitude_is_not_an_event_figure():
    assert money_figures("GPU time at $5 per hour") == frozenset()
    assert money_figures("Nvidia halts China shipments") == frozenset()


def _samsung_outlets():
    return [
        _ed("korea-times", 42.0, tier=EARLY, headline="Samsung to add 3 more fabs in Texas, investment increases to $133 bil."),
        _ed("it-times", 40.5, headline="Samsung Electronics Expands Texas Investment to $133 Billion"),
        _ed("herald", 36.0, headline="Samsung triples Texas chip investment to $133b in 2nm race"),
        _ed("toms", 29.0, headline="Samsung expands Taylor site to five fabs in up to $133 billion plan"),
        _ed("dcd", 28.0, headline="Samsung to increase Texas investment to $133bn"),
    ]


def test_five_outlets_on_one_money_figure_are_one_card_led_by_the_earliest_high_story():
    events = _events(*_samsung_outlets())

    assert len(events) == 1
    event = events[0]
    assert event.grouping == GROUP_EDITORIAL_MONEY
    assert event.figure == "USD:133000000000"
    assert event.tier == HIGH                   # the highest member's tier
    # The Korea Times was first, but is Early: a High card never leads
    # with a lower-tier headline. The earliest High story leads.
    assert _ids(event)[0] == "it-times"
    assert event.tiers[0] == HIGH
    assert related_label(entries_for_events(events)[0]) == "+4 more reports"


def test_two_companies_with_the_same_money_figure_never_cluster():
    events = _events(
        _ed("a", 2, headline="Micron commits $25bn to a new HBM plant", companies=("Micron Technology, Inc.",)),
        _ed("b", 1, headline="SK hynix commits $25bn to a new HBM plant", companies=("SK Hynix",)),
    )
    assert len(events) == 2


def test_a_different_set_of_companies_never_clusters():
    events = _events(
        _ed("a", 2, headline="Samsung $133bn Texas plan", companies=("Samsung Electronics",)),
        _ed("b", 1, headline="Samsung $133bn Texas plan rattles rival", companies=("Samsung Electronics", "SK Hynix")),
    )
    assert len(events) == 2


def test_stories_more_than_48_hours_apart_never_cluster():
    events = _events(
        _ed("a", CLUSTER_WINDOW_HOURS + 2, headline="IBM targets $5bn quantum backlog"),
        _ed("b", 1, headline="IBM expects $5bn in quantum orders"),
    )
    assert len(events) == 2


def test_a_cluster_never_spans_more_than_48_hours_through_a_chain():
    events = _events(
        _ed("a", 60, headline="IBM targets $5bn quantum backlog"),
        _ed("b", 30, headline="IBM expects $5bn in quantum orders"),
        _ed("c", 1, headline="IBM's $5bn quantum goal"),
    )
    sizes = sorted(len(event.members) for event in events)
    assert sizes == [1, 2]


def test_stories_without_a_shared_figure_never_cluster():
    events = _events(
        _ed("a", 2, headline="LG Innotek wins 3 trillion won camera module order"),
        _ed("b", 1, headline="LG Innotek signs ₩1.0tn supply deal"),
        _ed("c", 1, headline="Nvidia halts H20 shipments to China"),
        _ed("d", 0.5, headline="Nvidia stops China shipments of H20"),
    )
    assert len(events) == 4


def test_two_filings_never_cluster_with_each_other():
    events = _events(
        _ed("amendment-1", 3, feed="filing-dart", headline="Single-sales contract ₩19.4bn (amended)"),
        _ed("amendment-2", 2, feed="filing-dart", headline="Single-sales contract ₩19.4bn (amended again)"),
    )
    assert len(events) == 2


def test_a_filing_leads_its_cluster_among_the_top_tier():
    events = _events(
        _ed("news", 10, tier=BACKGROUND, headline="Hanwha Systems wins ₩129.2bn order"),
        _ed("dart", 2, tier=HIGH, feed="filing-dart", headline="Hanwha Systems — single-sales contract ₩129.2bn"),
    )
    assert len(events) == 1
    assert _ids(events[0]) == ["dart", "news"]
    assert events[0].tier == HIGH


def test_tier_comes_before_a_filing_when_choosing_the_lead():
    events = _events(
        _ed("dart", 10, tier=EARLY, feed="filing-dart", headline="Hanwha Systems — single-sales contract ₩129.2bn"),
        _ed("news", 2, tier=HIGH, headline="Hanwha Systems wins ₩129.2bn order"),
    )
    assert _ids(events[0]) == ["news", "dart"]


def test_among_the_top_tier_a_filing_leads_even_when_later():
    events = _events(
        _ed("news", 10, tier=HIGH, headline="Hanwha Systems wins ₩129.2bn order"),
        _ed("dart", 2, tier=HIGH, feed="filing-dart", headline="Hanwha Systems — single-sales contract ₩129.2bn"),
    )
    assert _ids(events[0]) == ["dart", "news"]


def test_a_release_and_its_write_up_stay_one_card_led_by_the_release():
    headline = "Oracle announces Strong Q2 Results, beating revenue guidance by nearly $1 billion"
    release = _rel("oracle-release", _iso(3), company="Oracle Corporation", headline=headline)
    wire = _ed("oracle-wire", 3, companies=("Oracle Corporation",), headline=headline, publisher="PR Newswire")
    events = _events(release, wire)

    assert len(events) == 1
    assert events[0].grouping == GROUP_CROSS_LANE
    assert _ids(events[0]) == ["oracle-release", "oracle-wire"]


def test_every_item_is_in_exactly_one_event():
    items = [*_nidec_batch(), *_samsung_outlets(), _ed("solo", 3, companies=("NVIDIA",))]
    events = _events(*items)
    ids = [item_id for event in events for item_id in _ids(event)]
    assert sorted(ids) == sorted(item.id for item in items)


# ============================================================
# Rule 4 — newest first inside High
# ============================================================


def test_a_date_only_filing_is_ordered_by_when_eeva_first_retrieved_it():
    """DART publishes a date, no time. Retrieved at 11:00 UTC, it sorts
    above a 05:00 story of that day and below a 12:00 one, not below
    every timestamped story of its day."""
    filing = _ed("dart", feed="filing-opendart", companies=("Korea Aerospace Industries, Ltd.",),
                 published_at="20261218", retrieved_at="2026-12-18T11:00:00+00:00")
    events = _events(
        _ed("early-morning", published_at="2026-12-18T05:00:00+00:00", companies=("NVIDIA",)),
        _ed("noon", published_at="2026-12-18T12:00:00+00:00", companies=("Intel Corp.",)),
        filing,
    )
    assert [event.lead.id for event in events] == ["noon", "dart", "early-morning"]
    # The shown date is the filing's own; no time is put on it.
    entry = entries_for_events([e for e in events if e.lead.id == "dart"])[0]
    assert entry.published_at == "20261218"


def test_the_retrieval_time_is_capped_at_the_end_of_the_filing_date():
    from zoneinfo import ZoneInfo

    seoul = ZoneInfo("Asia/Seoul")
    # Backfilled two months later: placed at the end of its own date.
    assert ordering_instant("20260911", "2026-11-24T16:04:43+00:00", seoul).isoformat() == "2026-09-11T14:59:59.999999+00:00"
    # Same day: the retrieval time itself.
    assert ordering_instant("2026-12-18", "2026-12-18T11:11:24+00:00", ZoneInfo("America/New_York")).hour == 11
    # A timestamp is itself; nothing readable is None.
    assert ordering_instant("2026-12-18T01:00:00+00:00", "2026-12-18T09:00:00+00:00", seoul).hour == 1
    assert ordering_instant("not-a-date", None, None) is None


def test_events_are_newest_first_by_their_newest_member():
    events = _events(
        _ed("old", 100, companies=("NVIDIA",)),
        _ed("mid", 50, companies=("Intel Corp.",)),
        *_samsung_outlets(),  # newest member 28 h ago
        _ed("new", 1, companies=("Micron Technology, Inc.",)),
    )
    assert [event.lead.id for event in events] == ["new", "it-times", "mid", "old"]


# ============================================================
# Rule 3 — one grouped list behind every number; Rule 5 — fail closed
# ============================================================


def _seed_week(tmp_path):
    """Real-clock timestamps: the pages read datetime.now()."""
    now = datetime.now(timezone.utc)
    same_instant = (now - timedelta(hours=6)).isoformat()
    editorial = [
        _ed("ss-1", 30, headline="Samsung to invest $133bn in Texas", now=now),
        _ed("ss-2", 29, headline="Samsung $133 billion Taylor expansion", now=now),
        _ed("ss-3", 28, headline="Samsung's $133B fab plan", now=now),
        _ed("kai", 20, feed="filing-dart", companies=("Hyosung Heavy Industries",), headline="Hyosung Heavy — contract ₩255.3bn", now=now),
        _ed("day5", 5 * 24, companies=("Micron Technology, Inc.",), headline="Micron to build HBM plant", now=now),
        _ed("early", 2, tier=EARLY, companies=("NVIDIA",), headline="Nvidia partner update", now=now),
        *[_ed(f"bg{i}", i + 1, tier=BACKGROUND, companies=("Intel Corp.",), feed="bg-feed", now=now) for i in range(3)],
    ]
    issuer = [
        _rel("nd-1", same_instant, reasons=("timely_disclosure:impairment_loss",)),
        _rel("nd-2", same_instant, reasons=("formal_earnings_materials:financial statements summary",)),
    ]
    editorial_story_store.upsert_new_stories(tmp_path, editorial)
    daily_news_store.upsert_new_stories(tmp_path, issuer)
    return 4  # High cards: Samsung cluster, Hyosung filing, Micron day 5, Nidec day


def _run(harness: str, module: str, tmp_path, **query) -> AppTest:
    with patch(f"src.ui.pages.{module}.get_settings", return_value=Settings(cache_dir=tmp_path)):
        at = AppTest.from_file(str(_PAGES / harness), default_timeout=20)
        for key, value in query.items():
            at.query_params[key] = value
        at.run()
    assert not at.exception, at.exception
    return at


def _text(at: AppTest) -> str:
    return " ".join(m.value for m in at.main.get("markdown") if not m.value.startswith("<style"))


def test_today_the_feed_and_the_badge_count_the_same_cards(tmp_path):
    expected = _seed_week(tmp_path)
    settings = Settings(cache_dir=tmp_path)

    feed = dn.build_signals_feed(settings, dn._ALL_COMPANIES_OPTION)
    assert len(feed.high_events) == expected
    assert dn.high_signal_count(settings) == expected

    today = _text(_run("dashboard_page.py", "dashboard", tmp_path))
    assert f"{expected} high-signal events across tracked coverage in the last 7 days" in today
    assert today.count('class="er-hl-row"') == expected  # under Today's row limit of 6
    assert "Micron to build HBM plant" in today            # day 5 still shows

    cards = _text(_run("daily_news_page.py", "daily_news", tmp_path, tier="high_signal", view="cards"))
    assert f"High Signals ({expected})" in cards
    compact = _text(_run("feed_compact_page.py", "daily_news", tmp_path, tier="high_signal"))
    assert f"{expected} shown" in compact
    assert compact.count('class="er-ft-row') >= expected


def test_today_keeps_its_row_limit_and_the_full_feed_link(tmp_path):
    now = datetime.now(timezone.utc)
    editorial_story_store.upsert_new_stories(tmp_path, [
        _ed(f"h{i}", i + 1, companies=(company,), headline=f"{company} event {i}", now=now)
        for i, company in enumerate(("NVIDIA", "Intel Corp.", "Micron Technology, Inc.", "SK Hynix",
                                     "Samsung Electronics", "Oracle Corporation", "Advanced Micro Devices"))
    ])
    at = _run("dashboard_page.py", "dashboard", tmp_path)
    text = _text(at)

    assert "7 high-signal events" in text
    assert text.count('class="er-hl-row"') == 6
    # The link needs app.py's page registry, which this harness does not
    # build; it is pinned at source level, as before this change.
    import inspect

    from src.ui.pages import dashboard

    assert dashboard._HIGH_SIGNAL_LIMIT == 6
    assert 'label="Open full feed →"' in inspect.getsource(dashboard._render_header_frame)


def _failing(*_args, **_kwargs):
    raise RuntimeError("read failed")


@pytest.mark.parametrize("target, lane", [
    ("src.ui.pages.daily_news._published_stories", dn.ISSUER_LANE_LABEL),
    ("src.ui.pages.daily_news.get_visible_editorial_stories", dn.EDITORIAL_LANE_LABEL),
])
def test_a_failed_lane_is_named_and_nothing_is_counted(tmp_path, target, lane):
    _seed_week(tmp_path)
    settings = Settings(cache_dir=tmp_path / "partial")
    (tmp_path / "partial").mkdir()

    with patch(target, _failing):
        feed = dn.build_signals_feed(settings, dn._ALL_COMPANIES_OPTION, allow_partial=True)
        assert feed.unavailable_lanes == (lane,)
        assert not feed.is_complete
        assert dn.high_signal_count(settings) == 0  # the badge is hidden

        today = _text(_run("dashboard_page.py", "dashboard", tmp_path))
        assert f"High-signal count unavailable: {lane} could not be read." in today
        assert "high-signal events across tracked coverage" not in today
        assert f"{lane} is temporarily unavailable" in today
        assert "Theme counts are temporarily unavailable." in today

        feed_page = _run("daily_news_page.py", "daily_news", tmp_path, tier="high_signal", view="cards")
        text = _text(feed_page)
        assert f"{lane} is temporarily unavailable, so this list is incomplete" in " ".join(
            w.value for w in feed_page.warning
        )
        assert "High Signals (" not in text
        assert " shown · " not in text


def test_without_allow_partial_a_failed_lane_still_raises():
    """The Company and Theme pages keep their own existing failure
    handling."""
    with patch("src.ui.pages.daily_news._published_stories", _failing):
        with pytest.raises(RuntimeError):
            dn.build_signals_feed(Settings(), dn._ALL_COMPANIES_OPTION)


def test_a_filter_keeps_an_event_when_any_member_passes():
    headline = "Oracle announces Strong Q2 Results, beating revenue guidance by nearly $1 billion"
    events = _events(
        _rel("oracle-release", _iso(3), company="Oracle Corporation", headline=headline),
        _ed("oracle-wire", 3, companies=("Oracle Corporation",), headline=headline),
    )
    assert len(dn._filtered_events(events, "news", dn._ALL_FILTER, dn._ALL_FILTER)) == 1
    assert len(dn._filtered_events(events, "filing", dn._ALL_FILTER, dn._ALL_FILTER)) == 0


def test_a_lower_tier_same_day_release_is_a_related_release_under_the_high_card(tmp_path):
    instant = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    daily_news_store.upsert_new_stories(tmp_path, [
        _rel("nd-high", instant, headline="Nidec impairment notice", reasons=("timely_disclosure:impairment_loss",)),
        _rel("nd-bg", instant, tier=BACKGROUND, headline="Nidec securities report submitted"),
    ])

    high = _text(_run("daily_news_page.py", "daily_news", tmp_path, tier="high_signal", view="cards"))
    assert "High Signals (1)" in high
    assert "Related release · Nidec securities report submitted" in high

    background = _run("daily_news_page.py", "daily_news", tmp_path, tier="background", view="cards")
    assert "Nidec securities report submitted" not in _text(background)  # not its own Background row
    assert dn._NO_ITEMS_EMPTY_STATE in _text(background)


def test_a_card_placed_by_a_date_only_filing_shows_its_date_never_its_retrieval_time(tmp_path):
    from src.logic.formatting import fmt_day_label, fmt_time_local

    now = datetime.now(timezone.utc)
    retrieved = now - timedelta(hours=1)
    filing_day = retrieved.date().isoformat()
    editorial_story_store.upsert_new_stories(tmp_path, [
        _ed("news", 10, tier=HIGH, headline="Hanwha Systems wins ₩129.2bn order", now=now),
        _ed("dart", tier=BACKGROUND, feed="filing-sec-edgar", headline="Hanwha Systems — contract ₩129.2bn",
            published_at=filing_day, retrieved_at=retrieved.isoformat()),
    ])
    text = _text(_run("daily_news_page.py", "daily_news", tmp_path, tier="high_signal", view="cards"))

    assert "High Signals (1)" in text
    assert f"{dn._LATEST_COVERAGE_PREFIX} · {fmt_day_label(retrieved.date())}" in text
    clock, zone = fmt_time_local(retrieved.isoformat())
    assert f"{clock} {zone}" not in text
