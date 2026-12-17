"""Japan IR feeds (2026-12-15): seven English IR feeds, three per-source
settings (content policy, IR item filter, issuer-bound), two retired
feeds, the timely-disclosure tiering vocabulary, the "(PDF: 66.5KB)"
title strip, and windowed title dedup for issuer-bound feeds.

The title/link fixtures below are real items from the live feeds on
2026-12-15, so the filters are pinned against what the publishers
actually send."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from src.data_access.daily_news import daily_news_pipeline, daily_news_store, rss_atom_client
from src.data_access.daily_news.materiality_classification import classify_issuer_story, issuer_name_forms
from src.data_access.daily_news.feed_registry import PILOT_FEEDS, DailyNewsFeedSource
from src.data_access.daily_news.source_policies import (
    SourceContentPolicy,
    SourceItemFilter,
    item_filter_violations,
)
from src.data_access.daily_news.source_registry import (
    JAPAN_IR_SOURCE_REGISTRY,
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    RUNTIME_SOURCE_REGISTRY,
    SourceCategory,
    SourceHealthState,
    find_registry_violations,
    validate_source_entry,
)
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

_NEW_IDS = (
    "softbank-group-ir-rss", "shin-etsu-ir-rss", "mitsubishi-electric-ir-rss", "towa-ir-rss",
    "nabtesco-ir-rss", "yaskawa-ir-rss", "murata-ir-rss",
)
_HEADLINE_ONLY_IDS = {"softbank-group-ir-rss", "mitsubishi-electric-ir-rss"}


def _entry(source_id: str):
    return next(e for e in RUNTIME_SOURCE_REGISTRY if e.source_id == source_id)


def _feed(source_id: str) -> DailyNewsFeedSource:
    return next(f for f in PILOT_FEEDS if f.source_id == source_id)


def _kept(source_id: str, link: str, title: str) -> bool:
    return _entry(source_id).item_filter.rejection(link, title) is None


# --- registry ----------------------------------------------------------

def test_seven_japan_ir_sources_are_registered_valid_and_polled():
    assert tuple(e.source_id for e in JAPAN_IR_SOURCE_REGISTRY) == _NEW_IDS
    assert find_registry_violations(RUNTIME_SOURCE_REGISTRY) == ()
    polled = {f.source_id for f in PILOT_FEEDS}
    for entry in JAPAN_IR_SOURCE_REGISTRY:
        assert validate_source_entry(entry) == ()
        assert entry.enabled and entry.health_state == SourceHealthState.VERIFIED
        assert entry.category == SourceCategory.OFFICIAL_IR
        assert entry.jurisdiction == "Japan" and entry.language == "English"
        assert entry.canonical_url.startswith("https://")
        assert entry.item_filter is not None and entry.item_filter.reason.strip()
        assert entry.issuer_bound is True and _feed(entry.source_id).issuer_bound is True
        assert entry.source_id in polled


def test_replaced_murata_feed_is_retired_and_the_old_yaskawa_feed_is_gone():
    old = _entry("murata-newsroom-rss")
    assert not old.enabled and old.health_state == SourceHealthState.RETIRED
    assert "murata-ir-rss" in old.notes
    assert "murata-newsroom-rss" not in {f.source_id for f in PILOT_FEEDS}
    assert _entry("murata-ir-rss").issuer_name == old.issuer_name
    # Removed 2026-12-17: it shared www.yaskawa-global.com with
    # yaskawa-ir-rss under a different issuer_bound flag.
    assert "yaskawa-newsroom-rss" not in {e.source_id for e in RUNTIME_SOURCE_REGISTRY}
    assert "yaskawa-newsroom-rss" in _entry("yaskawa-ir-rss").notes
    assert _entry("murata-ir-rss").canonical_url == "https://corporate.murata.com/en-global/newsroom/news/rssfeed"
    assert _entry("yaskawa-ir-rss").canonical_url == "https://www.yaskawa-global.com/feed?post_type=ir-news"


def test_headline_only_policy_is_per_source_and_carries_its_reason():
    for entry in JAPAN_IR_SOURCE_REGISTRY:
        if entry.source_id in _HEADLINE_ONLY_IDS:
            assert entry.content_policy == SourceContentPolicy.HEADLINE_LINK_DATE_ONLY
            assert "written permission" in entry.content_policy_reason
        else:
            assert entry.content_policy == SourceContentPolicy.EXCERPT_ALLOWED
        assert _feed(entry.source_id).content_policy == entry.content_policy
        assert _feed(entry.source_id).item_filter == entry.item_filter


def test_existing_sources_keep_todays_defaults():
    # The Japan news-page batch (2026-12-16) carries its own settings
    # and is pinned in tests/test_japan_news_pages.py.
    later_batch = {e.source_id for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY}
    for entry in RUNTIME_SOURCE_REGISTRY:
        if entry.source_id in _NEW_IDS or entry.source_id in later_batch:
            continue
        assert entry.content_policy == SourceContentPolicy.EXCERPT_ALLOWED
        assert entry.item_filter is None
        # Newsrooms carry partners' releases too, so they keep the
        # "issuer not named" check.
        assert entry.issuer_bound is False


def test_mitsubishi_feed_url_keeps_the_only_query_form_the_site_serves():
    # Live-checked: only tag=financial&cnt=5&lang=en returns 200; no cnt,
    # cnt=10/20 or a reordered query all return 403.
    assert _entry("mitsubishi-electric-ir-rss").canonical_url.endswith("?tag=financial&cnt=5&lang=en")


def test_validation_requires_a_reason_for_headline_only_and_for_a_filter():
    base = _entry("shin-etsu-ir-rss")
    no_reason = replace(base, content_policy=SourceContentPolicy.HEADLINE_LINK_DATE_ONLY, content_policy_reason=" ")
    assert any("content_policy_reason" in v for v in validate_source_entry(no_reason))
    assert item_filter_violations(SourceItemFilter(reason="", title_exclude_patterns=("x",)))
    assert item_filter_violations(SourceItemFilter(reason="r"))
    assert item_filter_violations(SourceItemFilter(reason="r", title_exclude_patterns=("(unclosed",)))
    assert item_filter_violations(SourceItemFilter(reason="r", link_path_prefixes=("ir/",)))


def test_only_an_official_ir_source_may_be_issuer_bound():
    newsroom = _entry("samsung-newsroom-rss")
    assert newsroom.category != SourceCategory.OFFICIAL_IR
    assert any("issuer_bound" in v for v in validate_source_entry(replace(newsroom, issuer_bound=True)))


# --- IR item filters, pinned to live items ------------------------------

def test_softbank_keeps_announcements_and_drops_videos_slides_and_data_sheets():
    sid = "softbank-group-ir-rss"
    base = "https://group.softbank"
    kept = (
        ("/en/news/info/20261110", "Earnings Results Briefing for Q2 FY2026（Consolidated Financial Report）"),
        ("/en/news/press/20261023_0", "Dividend Payout (Interim Dividend)"),
        ("/en/news/press/20261106", "Update on Acquisition of ABB Ltd’s Robotics Business"),
    )
    dropped = (
        ("/en/news/info/20261110_1", "[Archived video] Earnings Results Briefing for Q2 FY2026"),
        ("/en/news/info/20261110_0", "SoftBank Group Q2 FY2026 Earnings Highlights / CFO Yoshimitsu Goto"),
        ("/en/news/info/20261002", "Live Webcasts − Earnings Results Briefing for Q2 FY2026"),
        ("/en/news/ir/20261110_2", "[Presentation materials] Earnings Investor Briefing for Q2 FY2026"),
        ("/en/news/ir/20261110_0", "[Data sheets] Earnings Results for Q2 FY2026"),
        ("/en/news/ir/20261110", "[Materials] Earnings Results Briefing for Q2 FY2026"),
        ("/en/news/ir/20261112", "Updated Slide: Page 18 of the Presentation material"),
    )
    assert all(_kept(sid, base + path, title) for path, title in kept)
    assert not any(_kept(sid, base + path, title) for path, title in dropped)


def test_nabtesco_title_rule_agrees_with_nabtescos_own_ir_list():
    # Nabtesco's own English IR list (/en/news/?category[]=cat_ir_all) on
    # 2026-12-15 tagged every one of these feed items as IR except the CDP
    # award. The two briefing items are IR but supporting material, which
    # this lane drops for every source.
    link = "https://www.nabtesco.com/en/news/20261215-19087/"
    announcements = (
        "Notice Regarding the Completion of the Cancellation of Treasury Shares",
        "Notice regarding the Resignation of an Audit & Supervisory Board Member",
        "Notice of Reorganization of Headquarters",
        "Announcement of Changes in Representative Directors and Board of Directors and Audit & Supervisory Board Members",
        "New Management Structure and Changes in Officers",
        "Summary of Consolidated Financial Statements for the Third Quarter of Fiscal Year Ending December 31, 2026",
        "Notice Regarding the Status and Completion of Acquisition of Own Shares",
    )
    not_kept = (
        "Awarded the Highest Rating from CDP in the Fields of Climate Change and Water",
        "FY2026/12 Q3 Result Briefing Q&A",
        "FY2026/12 Q3 Results Briefing Web-conference Material",
    )
    assert all(_kept("nabtesco-ir-rss", link, t) for t in announcements)
    assert not any(_kept("nabtesco-ir-rss", link, t) for t in not_kept)
    assert "title matches no IR disclosure pattern" == _entry("nabtesco-ir-rss").item_filter.rejection(link, not_kept[0])


def test_murata_keeps_only_the_irnews_section():
    sid = "murata-ir-rss"
    ir = "https://corporate.murata.com/en-global/newsroom/news/irnews/irnews/2026/"
    assert _kept(sid, ir + "1207", "Notice regarding Status of Acquisition of Treasury Shares (PDF: 66.5KB)")
    assert _kept(sid, ir + "1030", "[Financial Results] Second Quarter of FY2026 (PDF: 256KB)")
    assert _kept(sid, ir + "0611", "Supplementary Information on Proposal No.3 for Approval at the 90th Ordinary General Meeting")
    assert not _kept(sid, ir + "1030b", "[Earnings Release Conference] Presentation Material for Second Quarter of FY2026 (PDF: 2.4MB)")
    assert not _kept(sid, "https://corporate.murata.com/en-global/newsroom/news/company/general/2026/1030c",
                     "Murata to Expand Production Capacity of Multilayer Ceramic Capacitors Going Forward")
    assert not _kept(sid, "https://www.murata.com/en-global/news/thermistor/ntc/2026/1020",
                     "Murata Develops World’s Smallest 008004-inch Size NTC Thermistor")


def test_yaskawa_towa_and_shin_etsu_drop_supporting_material_only():
    y = "https://www.yaskawa-global.com"
    assert _kept("yaskawa-ir-rss", y + "/ir/news/consolidated-results-for-the-first-half", "Consolidated Results for the First Half of the Fiscal Year Ending February 28, 2027")
    assert not _kept("yaskawa-ir-rss", y + "/ir/materials/annual", "YASKAWA Report 2026")
    assert not _kept("yaskawa-ir-rss", y + "/ir/news/results-briefing-for-1h", "Results Briefing for 1H of Fiscal Year Ending February 28, 2027")
    t = "https://www.towajapan.co.jp/en/news/ir_20261106/"
    assert _kept("towa-ir-rss", t, "Financial Results for the Second Quarter of FY2026")
    assert not _kept("towa-ir-rss", t, "Financial Results Supplementary Information for the Second Quarter of FY2026")
    s = "https://www.shinetsu.co.jp/en/news/ir/x/"
    assert _kept("shin-etsu-ir-rss", s, "Financial Data for the First Half Ended September 30, 2026")
    assert not _kept("shin-etsu-ir-rss", s, "Summary of Telephone Conference on Financial Results for the First Half Ended September 30, 2026")


# --- pipeline -----------------------------------------------------------

def _raw(title: str, link: str, summary: str | None, published_at: str, image_url: str | None = None):
    return rss_atom_client.RawFeedEntry(
        title=title, link=link, published_at=published_at, summary=summary,
        image_url=image_url, image_alt=None,
    )


def _run(monkeypatch, tmp_path: Path, source: DailyNewsFeedSource, entries):
    monkeypatch.setattr(
        rss_atom_client, "fetch_entries",
        lambda url: rss_atom_client.FeedFetchResult(entries=tuple(entries), failure_code=None),
    )
    report = daily_news_pipeline.run_discovery(tmp_path, feed_sources=(source,))
    return report, daily_news_store.load_stories(tmp_path)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def test_headline_only_source_stores_no_excerpt_summary_or_image(monkeypatch, tmp_path):
    source = _feed("softbank-group-ir-rss")
    excerpt = "SoftBank Group Corp. announces its financial results and an interim dividend."
    report, stories = _run(monkeypatch, tmp_path, source, [
        _raw("Dividend Payout (Interim Dividend)", "https://group.softbank/en/news/press/20261023_0", excerpt, _now_iso(),
             image_url="https://group.softbank/img/x.png"),
    ])
    assert len(stories) == 1
    story = next(iter(stories.values()))
    ref = story.sources[0]
    assert story.headline == "Dividend Payout (Interim Dividend)"
    assert ref.url == "https://group.softbank/en/news/press/20261023_0" and ref.published_at
    assert ref.excerpt_original is None and ref.image_url is None
    assert story.eeva_summary is None and not story.is_fallback_summary
    # Tiered on the headline alone, so the stored tier can be reproduced
    # from stored text: the excerpt would have made it High Signal.
    assert (story.materiality_tier, story.materiality_reasons) == (
        NewsMaterialityTier.WATCHLIST, ("timely_disclosure:dividend_payout",),
    )


def test_excerpt_allowed_source_behaves_as_before(monkeypatch, tmp_path):
    source = _feed("shin-etsu-ir-rss")
    excerpt = "Shin-Etsu Chemical Co., Ltd. hereby announces the results of the repurchase of its own shares."
    _, stories = _run(monkeypatch, tmp_path, source, [
        _raw("Notice Concerning Results of Acquisition of Own Shares", "https://www.shinetsu.co.jp/en/news/ir/a/", excerpt, _now_iso()),
    ])
    story = next(iter(stories.values()))
    assert story.sources[0].excerpt_original == excerpt
    assert story.eeva_summary


def test_non_ir_items_are_dropped_before_tiering(monkeypatch, tmp_path):
    source = _feed("murata-ir-rss")
    now = _now_iso()
    report, stories = _run(monkeypatch, tmp_path, source, [
        _raw("Notice regarding Status of Acquisition of Treasury Shares (PDF: 66.5KB)",
             "https://corporate.murata.com/en-global/newsroom/news/irnews/irnews/2026/1207", None, now),
        _raw("Murata to Expand Production Capacity of Multilayer Ceramic Capacitors Going Forward",
             "https://corporate.murata.com/en-global/newsroom/news/company/general/2026/1030c", None, now),
        _raw("[Earnings Release Conference] Presentation Material for Second Quarter of FY2026 (PDF: 2.4MB)",
             "https://corporate.murata.com/en-global/newsroom/news/irnews/irnews/2026/1030b", None, now),
    ])
    assert [s.headline for s in stories.values()] == ["Notice regarding Status of Acquisition of Treasury Shares"]
    reasons = {title: why for _, title, why in report.suppressed_items}
    assert reasons["Murata to Expand Production Capacity of Multilayer Ceramic Capacitors Going Forward"] == (
        "Not an IR item: link outside the IR section"
    )
    # The size label is stripped before the filter, so the report shows
    # the stored form of the title.
    assert reasons["[Earnings Release Conference] Presentation Material for Second Quarter of FY2026"].startswith(
        "Not an IR item: supporting material"
    )


def test_source_without_filter_or_policy_is_unchanged(monkeypatch, tmp_path):
    source = DailyNewsFeedSource(
        company_name="NVIDIA", feed_url="https://nvidianews.nvidia.com/releases.xml", feed_format="rss",
        canonical_domains=("nvidianews.nvidia.com",),
    )
    _, stories = _run(monkeypatch, tmp_path, source, [
        _raw("NVIDIA Announces Financial Results for Third Quarter", "https://nvidianews.nvidia.com/news/q3",
             "NVIDIA today reported revenue.", _now_iso()),
    ])
    story = next(iter(stories.values()))
    assert story.sources[0].excerpt_original == "NVIDIA today reported revenue."


@pytest.mark.parametrize("source_id", _NEW_IDS)
def test_every_new_feed_url_is_on_one_of_its_own_domains(source_id):
    entry = _entry(source_id)
    host = entry.canonical_url.split("/")[2]
    assert host in entry.domains


# --- Tiering: issuer-bound feeds and timely-disclosure phrasing --------
#
# The first five items each feed would have published on 2026-12-15
# (35 in all), after the "(PDF: ...)" strip, with the tier and first
# reason each now gets. Before the first tiering change 28 of the 35
# were Background, 24 of them only because the headline did not name
# the issuer. The follow-up (2026-12-16) moved six: an internal merger
# down to Background; a headquarters reorganization down to Early; a
# major-shareholder change, expected extraordinary gains and two
# acquisition updates up to Early. Tiered
# on the headline alone here; for these items the excerpt, where the
# feed has one, changes nothing (checked against the live run).

HIGH, EARLY, BACKGROUND = (
    NewsMaterialityTier.HIGH_SIGNAL, NewsMaterialityTier.WATCHLIST, NewsMaterialityTier.BACKGROUND,
)
_LIVE_35 = (
    ('softbank-group-ir-rss', 'Earnings Results Briefing for Q2 FY2026（Consolidated Financial Report）', HIGH, 'formal_earnings_materials:earnings results'),
    ('softbank-group-ir-rss', 'Update on Acquisition of ABB Ltd’s Robotics Business', EARLY, 'timely_disclosure:acquisition_update'),
    ('softbank-group-ir-rss', '(Update of Disclosed Matters) Change to Completion Timing for the Acquisition of Shares of Consolidated Subsidiary LINE MAN CORPORATION PTE. LTD.', EARLY, 'timely_disclosure:acquisition_update'),
    ('softbank-group-ir-rss', 'Dividend Payout (Interim Dividend)', EARLY, 'timely_disclosure:dividend_payout'),
    ('softbank-group-ir-rss', 'Completion of Early Redemption of EUR-denominated Senior Notes Issued in 2021', EARLY, 'timely_disclosure:early_redemption'),
    ('shin-etsu-ir-rss', 'Notice Concerning Results of Acquisition of Own Shares Through Off-Auction Own Share Repurchase Trading System (ToSTNeT-3)', BACKGROUND, 'timely_disclosure_routine:own_share_status_report'),
    ('shin-etsu-ir-rss', 'Notice Concerning Repurchase of Shares Based on Off-Auction Own Share Repurchase Trading System (ToSTNeT-3)', EARLY, 'timely_disclosure:own_share_repurchase'),
    ('shin-etsu-ir-rss', 'Notice Concerning Decisions Relating to Repurchase of Shares', EARLY, 'timely_disclosure:own_share_repurchase'),
    ('shin-etsu-ir-rss', 'Notice of the Completion of Ex Post Facto Adjustment for the Fully Committed Share Repurchase (FCSR)', BACKGROUND, 'timely_disclosure_routine:own_share_status_report'),
    ('shin-etsu-ir-rss', 'Financial Data for the First Half Ended September 30, 2026', BACKGROUND, 'off_taxonomy_no_anchor'),
    ('mitsubishi-electric-ir-rss', 'Mitsubishi Electric Announces Consolidated Financial Results for  the Second Quarter (First Half) of Fiscal 2027', HIGH, 'formal_earnings_materials:financial results'),
    ('mitsubishi-electric-ir-rss', 'Mitsubishi Electric to Repurchase Company Shares and Cancel Treasury Shares', EARLY, 'timely_disclosure:own_share_repurchase'),
    ('mitsubishi-electric-ir-rss', 'Mitsubishi Electric Announces Consolidated Financial Results for  the First Quarter of Fiscal 2027', HIGH, 'formal_earnings_materials:financial results'),
    ('mitsubishi-electric-ir-rss', 'Mitsubishi Electric to Dispose of Treasury Stock in Connection with Extension of BIP Trust and Introduction of ESOP Trust', BACKGROUND, 'off_taxonomy_no_anchor'),
    ('mitsubishi-electric-ir-rss', 'Mitsubishi Electric Expects Extraordinary Gains from Partial Return  of Retirement Benefit Trust Assets', EARLY, 'timely_disclosure:extraordinary_gain_or_loss'),
    ('towa-ir-rss', 'Notice Regarding Change in Major Shareholder and Largest Shareholder', EARLY, 'timely_disclosure:major_shareholder_change'),
    ('towa-ir-rss', 'Financial Results for the Second Quarter of FY2026', HIGH, 'formal_earnings_materials:financial results'),
    ('towa-ir-rss', 'Notice Regarding Revisions to Earnings Forecast and Dividend Forecast for the Fiscal Year Ending March 31, 2027', HIGH, 'timely_disclosure:forecast_revision'),
    ('towa-ir-rss', 'Business Results for the Second Quarter of FY2026', HIGH, 'formal_earnings_materials:business results'),
    ('towa-ir-rss', 'Notice Regarding Completion of Payment for Issuance of New Shares as Restricted Stock Compensation', BACKGROUND, 'off_taxonomy_no_anchor'),
    ('nabtesco-ir-rss', 'Notice Regarding the Completion of the Cancellation of Treasury Shares', BACKGROUND, 'timely_disclosure_routine:own_share_status_report'),
    ('nabtesco-ir-rss', 'Notice regarding the Resignation of an Audit & Supervisory Board Member', BACKGROUND, 'off_taxonomy_no_anchor'),
    ('nabtesco-ir-rss', 'Notice of Reorganization of Headquarters', EARLY, 'timely_disclosure:organizational_change'),
    ('nabtesco-ir-rss', 'Announcement of Changes in Representative Directors and Board of Directors and Audit & Supervisory Board Members', HIGH, 'timely_disclosure:representative_director_change'),
    ('nabtesco-ir-rss', 'New Management Structure and Changes in Officers', HIGH, 'timely_disclosure:representative_director_change'),
    ('yaskawa-ir-rss', 'Scheduled Date for FY26 3Q Results Announcement', BACKGROUND, 'timely_disclosure_routine:results_date_notice'),
    ('yaskawa-ir-rss', 'Consolidated Results for the First Half of the Fiscal Year Ending February 28, 2027', HIGH, 'timely_disclosure:results'),
    ('yaskawa-ir-rss', 'Scheduled Date for FY26 2Q Results Announcement', BACKGROUND, 'timely_disclosure_routine:results_date_notice'),
    ('yaskawa-ir-rss', 'Consolidated Results for the First Quarter of Fiscal Year Ending February 28, 2027 [IFRS]', HIGH, 'timely_disclosure:results'),
    ('yaskawa-ir-rss', 'Scheduled Date for FY2026 1Q Results Announcement', BACKGROUND, 'timely_disclosure_routine:results_date_notice'),
    ('murata-ir-rss', 'Notice regarding Status of Acquisition of Treasury Shares', BACKGROUND, 'timely_disclosure_routine:own_share_status_report'),
    ('murata-ir-rss', 'Murata Manufacturing Co., Ltd Announces Makes Adjustment to the Projected Finance Results for the Full Year Ending March 31, 2027', HIGH, 'timely_disclosure:forecast_revision'),
    ('murata-ir-rss', '[Financial Results] Second Quarter of FY2026', HIGH, 'formal_earnings_materials:financial results'),
    ('murata-ir-rss', 'Announcement Concerning Absorption-type Merger with a Wholly Owned Subsidiary and Closure of its Business Site', BACKGROUND, 'timely_disclosure_routine:internal_merger'),
    ('murata-ir-rss', 'Notice regarding Status of Acquisition of Treasury Shares', BACKGROUND, 'timely_disclosure_routine:own_share_status_report'),
)


def _tier(source_id: str, headline: str, *, issuer_bound: bool | None = None):
    feed = _feed(source_id)
    bound = feed.issuer_bound if issuer_bound is None else issuer_bound
    return classify_issuer_story(
        headline, None, SourceClass.OFFICIAL_COMPANY,
        issuer_names=issuer_name_forms(feed.company_name), source_is_issuer_bound=bound,
    )


def test_the_35_live_items_get_their_reviewed_tiers():
    assert len(_LIVE_35) == 35
    for source_id, headline, tier, reason in _LIVE_35:
        assert _tier(source_id, headline)[0] == tier, headline
        assert _tier(source_id, headline)[1][0] == reason, headline


def test_live_35_tier_counts():
    counts = {t: sum(1 for *_, tier, _ in _LIVE_35 if tier == t) for t in (HIGH, EARLY, BACKGROUND)}
    assert counts == {HIGH: 12, EARLY: 10, BACKGROUND: 13}
    assert not any(reason == "issuer_not_named" for *_, reason in _LIVE_35)


def test_issuer_not_named_is_skipped_only_for_an_issuer_bound_source():
    headline = "Notice Regarding Revisions to Earnings Forecast and Dividend Forecast"
    assert _tier("towa-ir-rss", headline) == (HIGH, ("timely_disclosure:forecast_revision",))
    # The same headline through a source that is not issuer-bound (a
    # newsroom) keeps the check.
    assert _tier("towa-ir-rss", headline, issuer_bound=False) == (BACKGROUND, ("issuer_not_named",))


@pytest.mark.parametrize("headline, expected", [
    # Own-share decisions are Early; status, results, completion and
    # cancellation reports are Background, before any gate.
    ("Notice Concerning Decisions Relating to Repurchase of Shares", (EARLY, "timely_disclosure:own_share_repurchase")),
    ("Notice Regarding Acquisition of Own Shares", (EARLY, "timely_disclosure:own_share_repurchase")),
    ("Notice Regarding Cancellation of Treasury Shares", (BACKGROUND, "timely_disclosure_routine:treasury_share_cancellation")),
    ("Notice regarding Status of Acquisition of Treasury Shares", (BACKGROUND, "timely_disclosure_routine:own_share_status_report")),
    # Buying another company's shares is not an own-share buyback.
    ("Change to Completion Timing for the Acquisition of Shares of Consolidated Subsidiary LINE MAN CORPORATION PTE. LTD.",
     (BACKGROUND, "off_taxonomy_no_anchor")),
    # Early redemption of notes is not a share completion report.
    ("Completion of Early Redemption of EUR-denominated Senior Notes Issued in 2021", (EARLY, "timely_disclosure:early_redemption")),
    # A statutory auditor's resignation is not a change at the top.
    ("Notice regarding the Resignation of an Audit & Supervisory Board Member", (BACKGROUND, "off_taxonomy_no_anchor")),
])
def test_timely_disclosure_edges(headline, expected):
    tier, reasons = _tier("nabtesco-ir-rss", headline)
    assert (tier, reasons[0]) == expected


@pytest.mark.parametrize("headline, expected", [
    # A merger inside the group is Background; with an outside company,
    # High.
    ("Announcement Concerning Absorption-type Merger with a Wholly Owned Subsidiary and Closure of its Business Site",
     (BACKGROUND, "timely_disclosure_routine:internal_merger")),
    ("Notice Concerning Merger of Wholly-Owned Subsidiaries", (BACKGROUND, "timely_disclosure_routine:internal_merger")),
    ("Notice Regarding Absorption-type Merger with Example Industries Co., Ltd.", (HIGH, "timely_disclosure:merger_or_split")),
    ("Notice Regarding Conclusion of Share Exchange Agreement", (HIGH, "timely_disclosure:merger_or_split")),
    # Reorganizations and organizational changes are Early, not High.
    ("Notice of Reorganization of Headquarters", (EARLY, "timely_disclosure:organizational_change")),
    ("Notice of Organizational Changes", (EARLY, "timely_disclosure:organizational_change")),
    ("Notice Regarding Change in Major Shareholder and Largest Shareholder", (EARLY, "timely_disclosure:major_shareholder_change")),
    # A recorded loss is High (live Japan backtest, 2026-12-16); gains
    # alone stay Early.
    ("Notice Regarding Recording of Extraordinary Losses", (HIGH, "timely_disclosure:extraordinary_loss")),
    ("Notice Regarding Recording of Extraordinary Gains", (EARLY, "timely_disclosure:extraordinary_gain_or_loss")),
    ("Update on Acquisition of ABB Ltd’s Robotics Business", (EARLY, "timely_disclosure:acquisition_update")),
    # A combined title that also announces a High event stays High.
    ("Notice Regarding Recording of Extraordinary Gains and Revisions to Earnings Forecast",
     (HIGH, "timely_disclosure:forecast_revision")),
    ("Notice Regarding Change in Major Shareholder Following Completion of Tender Offer and Absorption-type Merger",
     (HIGH, "timely_disclosure:merger_or_split")),
    ("Example Corp Announces Financial Results and Extraordinary Gains", (HIGH, "formal_earnings_materials:financial results")),
])
def test_follow_up_tiering(headline, expected):
    tier, reasons = _tier("nabtesco-ir-rss", headline)
    assert (tier, reasons[0]) == expected


def test_early_caps_hold_even_with_a_number_in_the_excerpt():
    # A cap is evaluated before the gates, so a quantified excerpt cannot
    # lift an acquisition update to High.
    tier, reasons = classify_issuer_story(
        "Update on Acquisition of ABB Ltd’s Robotics Business",
        "SoftBank Group Corp. expects to complete its $5.4 billion investment in ABB Robotics, 15% later than planned.",
        SourceClass.OFFICIAL_COMPANY, issuer_names=issuer_name_forms("SoftBank Group Corp."), source_is_issuer_bound=True,
    )
    assert (tier, reasons) == (EARLY, ("timely_disclosure:acquisition_update",))


def test_routine_reports_stay_background_even_with_a_number_in_the_excerpt():
    tier, reasons = classify_issuer_story(
        "Notice regarding Status of Acquisition of Treasury Shares",
        "Murata Manufacturing Co., Ltd. acquired 4,000,000 shares, 0.2% of shares outstanding, under its share repurchase.",
        SourceClass.OFFICIAL_COMPANY, issuer_names=issuer_name_forms("Murata Manufacturing Co., Ltd."),
        source_is_issuer_bound=True,
    )
    assert (tier, reasons) == (BACKGROUND, ("timely_disclosure_routine:own_share_status_report",))


def test_audit_board_exclusion_leaves_real_board_changes_alone():
    # Still a board change, not an audit-board one. Since 2026-12-17 the
    # issuer lane keeps High for a CEO/CFO change only, so a board seat
    # (the chairman of the board included) is Background, not High.
    tier, reasons = _tier("nabtesco-ir-rss", "Nabtesco Announces Resignation of Chairman of the Board of Directors")
    assert tier == BACKGROUND and reasons == ("timely_disclosure_routine:board_or_officer_change",)
    tier, reasons = _tier("nabtesco-ir-rss", "Nabtesco Announces Resignation of President and CEO")
    assert tier == HIGH and reasons[0].startswith("governance_change:")


# --- "(PDF: 66.5KB)" title strip ----------------------------------------

@pytest.mark.parametrize("title, expected", [
    ("Notice regarding Status of Acquisition of Treasury Shares (PDF: 66.5KB)",
     "Notice regarding Status of Acquisition of Treasury Shares"),
    ("Murata Manufacturing Co., Ltd Announces Makes Adjustment to the Projected Finance Results for the Full Year Ending "
     "March 31, 2027(PDF: 95.5KB)",
     "Murata Manufacturing Co., Ltd Announces Makes Adjustment to the Projected Finance Results for the Full Year Ending "
     "March 31, 2027"),
    ("Annual Securities Report 2025 (PDF: 4.76MB)", "Annual Securities Report 2025"),
    ("Notice（PDF：120KB）", "Notice"),
    # Not a trailing size label: untouched.
    ("How to Read Our PDF (Guide)", "How to Read Our PDF (Guide)"),
    ("Results (PDF: 66.5KB) and Briefing", "Results (PDF: 66.5KB) and Briefing"),
    ("(PDF: 66.5KB)", "(PDF: 66.5KB)"),
])
def test_attachment_size_suffix_is_deleted_and_nothing_else(title, expected):
    stripped = daily_news_pipeline.strip_attachment_size_suffix(title)
    assert stripped == expected
    assert title.startswith(stripped)  # deletion only


# --- Title dedup for issuer-bound feeds ----------------------------------

def _iso_days_ago(days: float) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


def test_a_recurring_ir_title_publishes_again_once_outside_the_window(monkeypatch, tmp_path):
    # Murata's monthly status report has the same title every month once
    # the size label is gone; each is a new disclosure at its own link.
    source = _feed("murata-ir-rss")
    title = "Notice regarding Status of Acquisition of Treasury Shares (PDF: 66.5KB)"
    base = "https://corporate.murata.com/en-global/newsroom/news/irnews/irnews/2026/"
    monkeypatch.setattr(daily_news_pipeline, "_is_fresh", lambda published_dt, now: True)
    _, stories = _run(monkeypatch, tmp_path, source, [
        _raw(title, base + "1207", None, _iso_days_ago(1)),
        _raw(title, base + "1109", None, _iso_days_ago(30)),
    ])
    assert len(stories) == 2
    # A later run sees both links as already published, not as new.
    report, stories = _run(monkeypatch, tmp_path, source, [_raw(title, base + "1207", None, _iso_days_ago(1))])
    assert report.items_already_seen == 1 and len(stories) == 2


def test_the_same_ir_title_within_the_window_is_still_a_duplicate(monkeypatch, tmp_path):
    source = _feed("murata-ir-rss")
    title = "Notice regarding Status of Acquisition of Treasury Shares"
    base = "https://corporate.murata.com/en-global/newsroom/news/irnews/irnews/2026/"
    report, stories = _run(monkeypatch, tmp_path, source, [
        _raw(title, base + "1207", None, _iso_days_ago(1)),
        _raw(title, base + "1207b", None, _iso_days_ago(2)),
    ])
    assert len(stories) == 1 and report.items_deduplicated == 1


def test_a_source_that_is_not_issuer_bound_keeps_unbounded_title_dedup(monkeypatch, tmp_path):
    source = replace(_feed("murata-ir-rss"), issuer_bound=False)
    title = "Notice regarding Status of Acquisition of Treasury Shares"
    base = "https://corporate.murata.com/en-global/newsroom/news/irnews/irnews/2026/"
    monkeypatch.setattr(daily_news_pipeline, "_is_fresh", lambda published_dt, now: True)
    report, stories = _run(monkeypatch, tmp_path, source, [
        _raw(title, base + "1207", None, _iso_days_ago(1)),
        _raw(title, base + "1109", None, _iso_days_ago(30)),
    ])
    assert len(stories) == 1 and report.items_deduplicated == 1
