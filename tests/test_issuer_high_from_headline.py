"""EVIDENCE_RULES G-H4 for the issuer lane (2026-12-16).

1. High must come from the headline for EVERY issuer-release source: an
   excerpt-only High is capped at Early (it was opt-in per source before).
2. Awards and honours are Background unless they carry money, a contract
   or order, public funding or a quantified business event.
3. Event appearances (keynote, plenary, panel, fireside chat, "presents
   vision", a named conference) are Background unless the headline also
   carries a quantified business event.
4. A unit quantity in the headline (GPUs, chips, wafers, units,
   satellites, shipments, MW/GW/TWh) is a quantified event (2026-12-17).
5. Scheduling notices ("Schedules ... Earnings Release", "to Webcast ...
   Conference Call", "to Report ... Results on <date>") are Background
   results-date notices (2026-12-17).

The three live items that prompted this are pinned with their real
headlines and the kind of excerpt text that lifted them.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.data_access.daily_news import daily_news_pipeline, daily_news_store, rss_atom_client
from src.data_access.daily_news.feed_registry import PILOT_FEEDS
from src.data_access.daily_news.materiality_classification import classify_issuer_story, issuer_name_forms
from src.data_access.daily_news.rss_atom_client import FeedFetchResult, RawFeedEntry
from src.data_access.daily_news.source_policies import SourceContentPolicy
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

_HIGH = NewsMaterialityTier.HIGH_SIGNAL
_EARLY = NewsMaterialityTier.WATCHLIST
_BG = NewsMaterialityTier.BACKGROUND

_SAMSUNG = issuer_name_forms("Samsung Electronics", "005930")
_SK_HYNIX = issuer_name_forms("SK Hynix", "000660")
_L3HARRIS = issuer_name_forms("L3Harris Technologies, Inc.", "LHX")

# Excerpt text of the kind that lifted the live items: a capacity figure
# deep in product copy, and a partner's boilerplate that "reports third
# quarter" results.
_CAPACITY_COPY = (
    "Samsung's UFS 5.0 delivers up to 1TB of capacity and a 40% capacity gain for on-device AI. "
    "SK hynix said HBM capacity will expand 50% as AI memory demand grows."
)
_PARTNER_BOILERPLATE = (
    "Samsung appliances will be offered in new Meritage homes. Meritage Homes Corporation reports third "
    "quarter 2026 results on its own investor site."
)


def _tier(headline, excerpt, names=None):
    return classify_issuer_story(headline, excerpt, SourceClass.OFFICIAL_COMPANY, issuer_names=names)


# --- The three live items ----------------------------------------------------

def test_meritage_partnership_is_capped_at_early_not_high_from_partner_boilerplate():
    tier, reasons = _tier(
        "Samsung and Meritage Homes Partner To Bring Samsung Appliances to New Homes in Select US Markets",
        _PARTNER_BOILERPLATE, _SAMSUNG,
    )
    assert tier is _EARLY
    assert reasons[0] == "excerpt_only_capped:formal_earnings_materials:reports third quarter"


def test_ces_innovation_awards_honoree_is_background():
    tier, reasons = _tier(
        "[CES Innovation Awards® 2027 Honoree] UFS 5.0: The Industry’s First Next-Generation Storage "
        "Solution Optimized for On-Device AI",
        _CAPACITY_COPY, _SAMSUNG,
    )
    assert (tier, reasons) == (_BG, ("timely_disclosure_routine:certification_or_award",))


def test_iedm_plenary_keynote_is_background():
    tier, reasons = _tier(
        "‘Memory performance is AI performance’: SK hynix presents vision for integrated AI memory "
        "platform in IEDM 2026 plenary keynote",
        _CAPACITY_COPY, _SK_HYNIX,
    )
    assert (tier, reasons) == (_BG, ("timely_disclosure_routine:event_appearance",))


# --- 1. The headline rule applies to every issuer source ---------------------

def test_an_excerpt_only_high_is_capped_without_any_source_opt_in():
    headline = "SK hynix Expands Collaboration With Partners"
    assert _tier(headline, None, _SK_HYNIX)[0] is not _HIGH
    tier, reasons = _tier(headline, "SK hynix signed a $2 billion capacity expansion contract.", _SK_HYNIX)
    assert tier is _EARLY
    assert reasons[0] == "excerpt_only_capped:" + reasons[1]


def test_a_headline_high_keeps_its_tier_and_reasons_with_an_excerpt():
    headline = "SK hynix Signs $2 Billion Capacity Expansion Contract"
    alone = _tier(headline, None, _SK_HYNIX)
    assert alone[0] is _HIGH
    tier, reasons = _tier(headline, "Details of the contract follow.", _SK_HYNIX)
    assert tier is _HIGH
    assert not reasons[0].startswith("excerpt_only_capped")


def _excerpt_feeds():
    return [
        source for source in PILOT_FEEDS
        if source.news_page is None and source.item_filter is None
        and source.content_policy == SourceContentPolicy.EXCERPT_ALLOWED
    ]


@pytest.mark.parametrize("source", _excerpt_feeds(), ids=lambda s: s.source_id or s.company_name)
def test_every_excerpt_feed_caps_an_excerpt_only_high_at_early(source, tmp_path, monkeypatch):
    """Through run_discovery itself, for every enabled excerpt feed: the
    registry has no switch that could turn the cap off."""
    entry = RawFeedEntry(
        title=f"{source.company_name} Opens a New Regional Office",
        link=f"https://{source.canonical_domains[0]}/news/new-regional-office",
        published_at=datetime.now(timezone.utc).isoformat(),
        summary=f"{source.company_name} also signed a $2 billion capacity expansion contract this quarter.",
        image_url=None, image_alt=None,
    )

    def _fake_fetch(feed_url, *args, **kwargs):
        if feed_url == source.feed_url:
            return FeedFetchResult(entries=(entry,), failure_code=None)
        return FeedFetchResult(entries=(), failure_code=None)

    monkeypatch.setattr(rss_atom_client, "fetch_entries", _fake_fetch)
    monkeypatch.setattr(daily_news_pipeline.rss_atom_client, "fetch_entries", _fake_fetch)
    daily_news_pipeline.run_discovery(tmp_path, feed_sources=(source,))
    stories = list(daily_news_store.load_stories(tmp_path).values())
    if not stories:
        pytest.skip("this source's own admission rules do not publish the synthetic item")
    (story,) = stories
    assert story.materiality_tier is _EARLY, source.source_id
    assert story.materiality_reasons[0].startswith("excerpt_only_capped:"), story.materiality_reasons


def test_most_excerpt_feeds_publish_the_synthetic_item(tmp_path, monkeypatch):
    """Guards the parametrized test above against skipping everything."""
    published = 0
    for index, source in enumerate(_excerpt_feeds()):
        entry = RawFeedEntry(
            title=f"{source.company_name} Opens a New Regional Office",
            link=f"https://{source.canonical_domains[0]}/news/new-regional-office-{index}",
            published_at=datetime.now(timezone.utc).isoformat(),
            summary=f"{source.company_name} also signed a $2 billion capacity expansion contract.",
            image_url=None, image_alt=None,
        )
        monkeypatch.setattr(
            daily_news_pipeline.rss_atom_client, "fetch_entries",
            lambda feed_url, *a, _e=entry, _u=source.feed_url, **k: FeedFetchResult(
                entries=(_e,) if feed_url == _u else (), failure_code=None,
            ),
        )
        store = tmp_path / f"s{index}"
        store.mkdir()
        daily_news_pipeline.run_discovery(store, feed_sources=(source,))
        published += len(daily_news_store.load_stories(store))
    assert published >= len(_excerpt_feeds()) // 2


# --- 2. Awards -----------------------------------------------------------------

@pytest.mark.parametrize("headline, names", [
    ("SK hynix Wins Major Honor at GSA Awards for Second Consecutive Year", _SK_HYNIX),
    ("[CES Innovation Awards® 2027 Honoree] Samsung Odyssey OLED G9", _SAMSUNG),
    ("Samsung Named CES Innovation Award Honoree for 12 Products", _SAMSUNG),
    ("Samsung Wins 2027 Red Dot Award for Bespoke AI Refrigerator", _SAMSUNG),
    ("L3Harris Awarded Gold Status for Commitment to the UK Armed Forces Community", _L3HARRIS),
    ("SK hynix Receives Supplier Excellence Award From Example Corp", _SK_HYNIX),
])
def test_awards_and_honorees_are_background_whatever_the_excerpt_says(headline, names):
    tier, reasons = _tier(headline, _CAPACITY_COPY + " SK hynix, Samsung and L3Harris.", names)
    assert (tier, reasons) == (_BG, ("timely_disclosure_routine:certification_or_award",)), headline


@pytest.mark.parametrize("headline, expected_first_reason", [
    ("Intel Receives $7.86 Billion CHIPS Act Award", "quantified_commitment:chips act:$7.86 Billion"),
    ("L3Harris Advances US Navy Next Generation Jammer Low Band Program with $876 Million Award",
     "quantified_commitment:award:$876 Million"),
    ("US Army Awards L3Harris $500M IDIQ Counter-UAS Contract", "quantified_change:contract"),
])
def test_money_awards_stay_high_from_the_headline(headline, expected_first_reason):
    tier, reasons = _tier(headline, None)
    assert tier is _HIGH, headline
    assert reasons[0] == expected_first_reason


def test_contract_awards_without_money_are_not_badges():
    """A contract award is never the award rule's Background; with no
    number in the headline it reaches Early at most once the excerpt
    rule caps it."""
    for headline in (
        "NASA Awards L3Harris Contract to Build All Glass Telescope for LISA Mission",
        "L3Harris Awarded Additional US Marine Corps SATCOM Terminal Order",
    ):
        tier, reasons = _tier(headline, "L3Harris will deliver 500 units under a $300 million contract.", _L3HARRIS)
        assert not reasons[0].startswith("timely_disclosure_routine"), (headline, reasons)
        assert tier is _EARLY, (headline, reasons)


def test_a_small_money_award_is_not_a_commitment():
    tier, reasons = _tier("NVIDIA Opens Applications for 2027–2028 Graduate Fellowships With Awards Up to $60,000", None)
    assert tier is not _HIGH
    assert not reasons[0].startswith("quantified_commitment")


# --- 3. Event appearances ------------------------------------------------------

@pytest.mark.parametrize("headline", [
    "SK hynix Delivers Keynote on AI Memory",
    "SK hynix CEO Gives Plenary Talk on HBM Roadmap",
    "SK hynix Presents Its Next-Generation AI Infrastructure Vision at OCP Global Summit 2026",
    "SK hynix Hosts ‘2026 Global Forum,’ Sharing Its Technology Vision and Future Strategy for the AI Era",
    "SK hynix CEO Joins Fireside Chat on the Memory Supercycle",
    "SK hynix Joins Industry Panel on AI Data Center Power",
    "SK hynix Unveils 16-High HBM4E at CES 2027",
    "SK hynix Showcases CXL Memory at ISSCC 2027",
    "SK hynix at COMPUTEX 2026: The Future of AI Memory",
    "GTC 2027: SK hynix Brings HBM4 to the Show Floor",
    "SK hynix Demonstrates SOCAMM2 at Supercomputing 2026",
])
def test_event_appearances_are_background_whatever_the_excerpt_says(headline):
    tier, reasons = _tier(headline, _CAPACITY_COPY, _SK_HYNIX)
    assert (tier, reasons) == (_BG, ("timely_disclosure_routine:event_appearance",)), headline


@pytest.mark.parametrize("headline, names", [
    ("Rockwell Automation to Present at Morgan Stanley Conference; Approves $1 Billion Stock Repurchase",
     issuer_name_forms("Rockwell Automation", "ROK")),
    ("SK hynix Signs $2 Billion HBM Supply Agreement at CES 2027", _SK_HYNIX),
    ("SK hynix Reports Third Quarter 2026 Financial Results; CEO Keynote at IEDM", _SK_HYNIX),
    ("SK hynix Adds 2.8 GW Capacity Expansion, Announced at OCP Global Summit 2026", _SK_HYNIX),
])
def test_an_event_headline_with_a_quantified_business_event_keeps_its_tier(headline, names):
    tier, reasons = _tier(headline, None, names)
    assert tier is _HIGH, (headline, reasons)
    assert not reasons[0].startswith("timely_disclosure_routine")


@pytest.mark.parametrize("headline", [
    "LG Display Begins Mass Production of OLED Panels for Notebooks",
    "L3Harris to Provide Night-Vision Systems to US Army",
    "Example Solar Expands Solar Panel Capacity",
])
def test_panel_and_vision_as_products_are_not_event_appearances(headline):
    tier, reasons = _tier(headline, None)
    assert reasons[0] != "timely_disclosure_routine:event_appearance", headline


def test_a_conference_year_is_never_a_quantified_event():
    tier, reasons = _tier("SK hynix Unveils HBM4E Capacity Roadmap at ISSCC 2027", None, _SK_HYNIX)
    assert (tier, reasons) == (_BG, ("timely_disclosure_routine:event_appearance",))


# --- Headline gates the cap would otherwise have hidden ------------------------
# Once High had to come from the headline, these real headlines (all stored
# in production on 2026-12-16) fell short on their headline alone.

@pytest.mark.parametrize("headline, expected_first_reason", [
    ("Applied Materials Announces Third Quarter 2026 Results", "formal_earnings_materials:quarter results in headline"),
    ("Arm delivers record first-quarter for total revenue", "formal_earnings_materials:quarter results in headline"),
    ("Equinix Reports Third-Quarter Results and Raises 2026 Guidance", "formal_earnings_materials:quarter results in headline"),
    ("Arm Holdings plc reports results for the first quarter of the fiscal year ending 2027",
     "formal_earnings_materials:quarter results in headline"),
    ("Samsung Electronics Announces Earnings Guidance for Third Quarter 2026",
     "formal_earnings_materials:quarter results in headline"),
    ("Samsung To Invest USD 1 Billion in AI Infrastructure Company Helix", "quantified_commitment:invest:USD 1 Billion"),
    ("Intel Announces Proposed $15 Billion Common Stock Offering", "quantified_change:stock offering"),
    ("Applied Materials Unveils $5 Billion EPIC Center in Silicon Valley to Accelerate Semiconductor Innovation for the AI Era",
     "quantified_commitment:center:$5 Billion"),
])
def test_a_headline_that_carries_the_event_reaches_high_on_its_own(headline, expected_first_reason):
    tier, reasons = _tier(headline, None)
    assert tier is _HIGH, (headline, reasons)
    assert reasons[0] == expected_first_reason


@pytest.mark.parametrize("headline", [
    "KLA Announces Third Quarter Fiscal Year 2026 Earnings Date",
    "KLA Announces First Quarter Fiscal Year 2027 Earnings Date and Webcast",
    "MEDIA ALERT: Equinix Sets Conference Call for Third-Quarter Results",
    "Applied Materials to Report Fiscal Third Quarter 2026 Results on Aug. 13, 2026",
    "Quanta Services Announces Pricing of Senior Notes Offering",
    "Arista Announces New Etherlink Offerings for Distributed Inferencing",
    "Example Opens $50 Million Customer Center",
])
def test_notices_about_results_and_unquantified_offerings_do_not_reach_high(headline):
    assert _tier(headline, None)[0] is not _HIGH, headline


# --- Unit quantities in the headline (2026-12-17) ------------------------------

@pytest.mark.parametrize("headline, names, expected_reason", [
    ("AWS and NVIDIA to Deliver 2 Million Additional GPUs and Next-Generation Infrastructure for Agentic and Physical AI",
     issuer_name_forms("NVIDIA", "NVDA"), "quantified_units:GPUs"),
    ("SK hynix Ships 500,000 HBM4 Chips to Customers", _SK_HYNIX, "quantified_units:Chips"),
    ("Samsung to Supply 1.2 Million Wafers to Partner", _SAMSUNG, "quantified_units:Wafers"),
    ("Firefly Aerospace to Launch 24 Satellites for Constellation Customer",
     issuer_name_forms("Firefly Aerospace Inc.", "FLY"), "quantified_units:Satellites"),
    ("Bloom Energy to Supply 1 GW of Fuel Cells to Data Center Developer",
     issuer_name_forms("Bloom Energy Corp", "BE"), "quantified_units:GW"),
    ("Example Corp Signs Agreement for 5 TWh of Clean Power", issuer_name_forms("Example Corp", "EX"),
     "quantified_units:TWh"),
    ("Example Corp Surpasses 10 Million Shipments of Edge Modules", issuer_name_forms("Example Corp", "EX"),
     "quantified_units:Shipments"),
])
def test_a_unit_quantity_in_the_headline_is_a_quantified_event(headline, names, expected_reason):
    tier, reasons = _tier(headline, None, names)
    assert tier is _HIGH, (headline, reasons)
    assert reasons[0].lower() == expected_reason.lower(), (headline, reasons)
    # With an excerpt the headline still justifies High, so no cap.
    tier, reasons = _tier(headline, _CAPACITY_COPY, names)
    assert tier is _HIGH, (headline, reasons)
    assert not reasons[0].startswith("excerpt_only_capped:"), reasons


@pytest.mark.parametrize("headline", [
    "Samsung Begins Mass Production of 2 nm Chips",
    "Samsung Unveils 300 mm Wafers Line Upgrade",
    "SK hynix Showcases 12 Layer HBM Chips",
    "AMD Instinct MI450 GPUs Now Shipping in Volume",
    "Samsung Presents CES 2026 Chips Lineup",
    "Example Corp Grants 50,000 Restricted Stock Units",
    "Example Corp Reorganizes Into 3 Business Units",
])
def test_sizes_nodes_model_numbers_years_and_equity_units_are_not_unit_quantities(headline):
    from src.data_access.daily_news.materiality_classification import _headline_unit_quantity_hit

    assert _headline_unit_quantity_hit(headline) is None, headline


def test_a_contract_award_with_no_amount_stays_early():
    names = issuer_name_forms("Firefly Aerospace Inc.", "FLY")
    tier, reasons = _tier("Firefly Aerospace Signs Contract with SSC Space for Two Alpha Launches", None, names)
    assert tier is not _HIGH, reasons


def test_an_event_appearance_with_a_unit_quantity_keeps_its_tier():
    headline = "NVIDIA at GTC 2026: Partners to Deploy 1 Million GPUs"
    tier, reasons = _tier(headline, None, issuer_name_forms("NVIDIA", "NVDA"))
    assert tier is _HIGH, reasons


# --- Scheduling notices are Background (2026-12-17) ----------------------------

# All stored in production as High or Early before this rule.
@pytest.mark.parametrize("company, ticker, headline", [
    ("Amazon.com, Inc.", "AMZN", "Amazon.com to Webcast Third Quarter 2026 Financial Results Conference Call"),
    ("Cadence Design Systems, Inc.", "CDNS", "Cadence Announces First Quarter 2026 Financial Results Webcast"),
    ("L3Harris Technologies, Inc.", "LHX", "L3Harris Sets Date for Third Quarter 2026 Earnings Release"),
    ("NVIDIA", "NVDA", "NVIDIA Sets Conference Call for Third-Quarter Financial Results"),
    ("Qualcomm Incorporated", "QCOM", "Qualcomm Schedules Second Quarter Fiscal 2026 Earnings Release and Conference Call"),
    ("Synopsys, Inc.", "SNPS", "Synopsys Announces Earnings Release Date for Third Quarter Fiscal Year 2026"),
    ("Advanced Micro Devices", "AMD", "AMD to Report Fiscal Second Quarter 2026 Financial Results"),
    ("Arista Networks, Inc.", "ANET", "Arista Networks to Announce Q2 2026 Financial Results on Tuesday, August 4, 2026"),
    ("Arm Holdings plc", "ARM", "Arm announces earnings release date for first quarter fiscal year ended 2027"),
    ("Cisco Systems, Inc.", "CSCO", "Cisco Schedules Conference Call for Q1 Fiscal Year 2027 Financial Results"),
    ("Intel Corp.", "INTC", "Intel to Report Third-Quarter 2026 Financial Results"),
    ("Marvell Technology, Inc.", "MRVL",
     "Marvell Technology, Inc. Announces Conference Call to Review Third Quarter of Fiscal Year 2027 Financial Results"),
    ("Quanta Services, Inc.", "PWR", "Quanta Services Announces Third Quarter 2026 Earnings Release & Webcast Schedule"),
    ("nVent Electric plc", "NVT", "nVent Electric plc to Report Second Quarter 2026 Financial Results on July 31"),
    ("Lam Research Corp", "LRCX", "Lam Research Corporation Announces September Quarter Financial Conference Call"),
    ("Oracle Corporation", "ORCL", "Oracle Sets the Date for its First Quarter Fiscal Year 2027 Earnings Announcement"),
    ("Example Corp", "EX", "Example Corp Conference Call Notice for Fourth Quarter Results"),
])
def test_scheduling_notices_are_background_results_date_notices(company, ticker, headline):
    excerpt = f"{company} will report financial results for the quarter after market close and host a conference call."
    tier, reasons = _tier(headline, excerpt, issuer_name_forms(company, ticker))
    assert tier is _BG, (headline, reasons)
    assert reasons == ("timely_disclosure_routine:results_date_notice",)


@pytest.mark.parametrize("company, ticker, headline", [
    ("Qualcomm Incorporated", "QCOM", "Qualcomm Earnings Release Available on Company's Investor Relations Website"),
    ("nVent Electric plc", "NVT", "nVent Electric plc Second Quarter 2026 Financial Results Available on Company's Website"),
    ("Example Corp", "EX", "Example Corp Reports Third Quarter 2026 Results and Schedules Conference Call"),
    ("Example Corp", "EX", "Example Corp Expects to Report Third Quarter Results Above Guidance"),
])
def test_results_releases_are_not_scheduling_notices(company, ticker, headline):
    from src.data_access.daily_news.materiality_classification import (
        _TIMELY_DISCLOSURE_ROUTINE_PATTERNS,
        _timely_disclosure_hit,
    )

    assert _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_ROUTINE_PATTERNS) is None, headline


# --- The repair script's plan (pure, no database) -------------------------------

from scripts import repair_issuer_story_tiers as repair  # noqa: E402


def _row(story_id, headline, excerpt, tier, *, company="SK Hynix", ticker="000660",
         url="https://news.skhynix.com/en/x", reasons='["quantified_change:capacity"]'):
    return {
        "id": story_id, "company_name": company, "ticker": ticker, "headline": headline,
        "status": "Published", "version": 3, "materiality_tier": tier, "materiality_reasons": reasons,
        "source_class": SourceClass.OFFICIAL_COMPANY.value, "url": url, "excerpt_original": excerpt,
    }


def test_the_plan_moves_the_three_live_items_and_nothing_that_already_agrees():
    rows = [
        _row("meritage", "Samsung and Meritage Homes Partner To Bring Samsung Appliances to New Homes in Select US Markets",
             _PARTNER_BOILERPLATE, "High Signal", company="Samsung Electronics", ticker="005930",
             url="https://news.samsung.com/global/x"),
        _row("ces", "[CES Innovation Awards® 2027 Honoree] UFS 5.0: The Industry’s First Next-Generation Storage "
             "Solution Optimized for On-Device AI", _CAPACITY_COPY, "High Signal", company="Samsung Electronics",
             ticker="005930", url="https://news.samsung.com/global/y"),
        _row("iedm", "‘Memory performance is AI performance’: SK hynix presents vision for integrated AI memory "
             "platform in IEDM 2026 plenary keynote", _CAPACITY_COPY, "High Signal"),
        _row("results", "SK hynix Announces 3Q26 Financial Results", None, "High Signal",
             reasons='["formal_earnings_materials:financial results"]'),
        _row("legacy", "SK hynix Announces 3Q26 Financial Results", None, None),
    ]
    planned = {p.story_id: p for p in repair.plan(rows)}
    assert set(planned) == {"meritage", "ces", "iedm", "legacy"}
    assert isinstance(planned["legacy"], repair.Skip)
    assert (planned["meritage"].old_tier, planned["meritage"].new_tier) == (_HIGH, _EARLY)
    assert planned["meritage"].new_reasons[0] == "excerpt_only_capped:formal_earnings_materials:reports third quarter"
    assert (planned["ces"].new_tier, planned["ces"].new_reasons) == (_BG, ("timely_disclosure_routine:certification_or_award",))
    assert (planned["iedm"].new_tier, planned["iedm"].new_reasons) == (_BG, ("timely_disclosure_routine:event_appearance",))
    assert all(p.direction == "down" for p in planned.values() if isinstance(p, repair.TierMove))


def test_the_plan_reproduces_issuer_bound_from_the_registry():
    """A Japan IR feed's headline never names its issuer; ingestion read it
    as issuer-bound, and so must the repair, or every such item would move
    to Background as "issuer not named"."""
    assert repair.issuer_bound_for("Shin-Etsu Chemical Co., Ltd.", "https://www.shinetsu.co.jp/en/news/x") is True
    assert repair.issuer_bound_for("NVIDIA", "https://nvidianews.nvidia.com/news/x") is False
    row = _row("shinetsu", "Notice Regarding Revisions to Earnings Forecast", None, "High Signal",
               company="Shin-Etsu Chemical Co., Ltd.", ticker="40630",
               url="https://www.shinetsu.co.jp/en/news/x", reasons='["timely_disclosure:forecast_revision"]')
    assert repair.plan([row]) == []


def test_the_plan_skips_a_story_whose_registry_entries_disagree():
    from dataclasses import replace

    from src.data_access.daily_news.source_registry import RUNTIME_SOURCE_REGISTRY

    entry = next(e for e in RUNTIME_SOURCE_REGISTRY if e.issuer_bound)
    twin = replace(entry, source_id=entry.source_id + "-twin", issuer_bound=False)
    row = _row("twin", "Notice Regarding Revisions to Earnings Forecast", None, "High Signal",
               company=entry.issuer_name, url=f"https://{entry.domains[0]}/x")
    (skip,) = repair.plan([row], registry=(entry, twin))
    assert isinstance(skip, repair.Skip) and "issuer_bound" in skip.reason
