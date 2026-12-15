"""Japan IR feeds (2026-12-15): seven English IR feeds, two per-source
settings (content policy, IR item filter), and two retired feeds.

The title/link fixtures below are real items from the live feeds on
2026-12-15, so the filters are pinned against what the publishers
actually send."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from src.data_access.daily_news import daily_news_pipeline, daily_news_store, rss_atom_client
from src.data_access.daily_news.feed_registry import PILOT_FEEDS, DailyNewsFeedSource
from src.data_access.daily_news.source_policies import (
    SourceContentPolicy,
    SourceItemFilter,
    item_filter_violations,
)
from src.data_access.daily_news.source_registry import (
    JAPAN_IR_SOURCE_REGISTRY,
    RUNTIME_SOURCE_REGISTRY,
    SourceCategory,
    SourceHealthState,
    find_registry_violations,
    validate_source_entry,
)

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
        assert entry.source_id in polled


def test_replaced_murata_and_yaskawa_feeds_are_retired_not_deleted():
    for old_id, new_id in (("murata-newsroom-rss", "murata-ir-rss"), ("yaskawa-newsroom-rss", "yaskawa-ir-rss")):
        old = _entry(old_id)
        assert not old.enabled and old.health_state == SourceHealthState.RETIRED
        assert new_id in old.notes
        assert old_id not in {f.source_id for f in PILOT_FEEDS}
        assert _entry(new_id).issuer_name == old.issuer_name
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
    for entry in RUNTIME_SOURCE_REGISTRY:
        if entry.source_id in _NEW_IDS:
            continue
        assert entry.content_policy == SourceContentPolicy.EXCERPT_ALLOWED
        assert entry.item_filter is None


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
    excerpt = "SoftBank Group Corp. announces that its Board of Directors resolved to pay an interim dividend."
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
    # from stored text: the excerpt named SoftBank, the headline doesn't.
    assert story.materiality_reasons == ("issuer_not_named",)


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
    assert [s.headline for s in stories.values()] == ["Notice regarding Status of Acquisition of Treasury Shares (PDF: 66.5KB)"]
    reasons = {title: why for _, title, why in report.suppressed_items}
    assert reasons["Murata to Expand Production Capacity of Multilayer Ceramic Capacitors Going Forward"] == (
        "Not an IR item: link outside the IR section"
    )
    assert reasons["[Earnings Release Conference] Presentation Material for Second Quarter of FY2026 (PDF: 2.4MB)"].startswith(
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
