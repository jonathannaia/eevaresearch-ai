"""Repair dry run follow-up (2026-12-17), issuer lane.

1. Gate G: High only for a change of CEO or CFO, or of a CEO-equivalent
   (Representative Director, "President and CEO", "Change of President",
   대표이사, 代表取締役). Board seats, other officers (a division or
   subsidiary President included) and reaffirmations are Background.
2. quantified_units: a program identifier ("Tranche 3") is a name, not a
   quantity.
3. Yaskawa: one registry entry, so the repair re-tiers its stories
   instead of skipping them.

Headlines marked "live" are the ones the production dry run on
2026-12-17 moved Background -> High through Gate G or quantified_units.
"""
from __future__ import annotations

import pytest

from scripts import repair_issuer_story_tiers as repair
from src.data_access.daily_news.materiality_classification import (
    _headline_unit_quantity_hit,
    classify_editorial_story,
    classify_issuer_story,
    issuer_name_forms,
)
from src.data_access.daily_news.source_registry import SourceCategory
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

_HIGH = NewsMaterialityTier.HIGH_SIGNAL
_BG = NewsMaterialityTier.BACKGROUND
_BOARD_OR_OFFICER = ("timely_disclosure_routine:board_or_officer_change",)
# Figures of the kind an excerpt carries: they must never lift a board seat.
_FIGURE_EXCERPT = "The company reported revenue of $12.5 billion, up 40% year over year, and capacity of 2 GW."


def _tier(headline, excerpt=None, company="Example Corp", ticker="EX", *, issuer_bound=False):
    return classify_issuer_story(
        headline, excerpt, SourceClass.OFFICIAL_COMPANY, issuer_names=issuer_name_forms(company, ticker),
        source_is_issuer_bound=issuer_bound,
    )


# --- 1. Gate G on the issuer lane ----------------------------------------------

@pytest.mark.parametrize("company, ticker, headline", [
    # live: board seats
    ("Advanced Micro Devices", "AMD", "AMD Appoints Tim Ryan to Board of Directors"),
    ("Applied Materials, Inc.", "AMAT", "Applied Materials Appoints Akash Palkhiwala to Board of Directors"),
    ("Cisco Systems, Inc.", "CSCO", "Cisco Appoints Pete Shimer to its Board of Directors"),
    ("Cisco Systems, Inc.", "CSCO", "Cisco Appoints Girish Rishi to its Board of Directors"),
    ("Synopsys, Inc.", "SNPS", "Synopsys Appoints Jesse Cohn to Board of Directors"),
    ("L3Harris Technologies, Inc.", "LHX",
     "L3Harris Appoints ATI Chair, President and Chief Executive Officer Kimberly Fields to Board of Directors"),
    ("Lam Research Corp", "LRCX",
     "Lam Research Announces Retirement of Michael R. Cannon and Sohail U. Ahmed from Board of Directors"),
    ("Corning Inc.", "GLW", "Corning Appoints Daniel Eggers to Its Board of Directors"),
    ("Quanta Services, Inc.", "PWR", "Ellen Rubin Joins Quanta Services Board of Directors"),
    # live: other officers
    ("Equinix, Inc.", "EQIX", "Equinix Names DD Dasgupta as Chief Marketing Officer"),
    ("nVent Electric plc", "NVT", "nVent Names Chief Strategy and Chief Revenue Officers to Drive Next Phase of Growth"),
    ("Example Corp", "EX", "Example Corp Appoints Chief Operating Officer"),
    ("Example Corp", "EX", "Example Corp Names New Chairman of the Board"),
    # live: not a change
    ("Arm Holdings plc", "ARM", "Arm CEO Rene Haas affirms long-term commitment to lead company’s next phase of growth"),
])
def test_board_seats_other_officers_and_reaffirmations_are_background(company, ticker, headline):
    for excerpt in (None, _FIGURE_EXCERPT):
        tier, reasons = _tier(headline, excerpt, company, ticker)
        assert tier is _BG, (headline, excerpt, reasons)
        assert reasons == _BOARD_OR_OFFICER, (headline, reasons)


@pytest.mark.parametrize("company, ticker, headline, role, change", [
    ("NVIDIA", "NVDA", "NVIDIA Board Reinstates Jensen Huang as President, CEO and Board Director", "ceo", "reinstates"),
    ("Marvell Technology, Inc.", "MRVL", "Marvell Announces CFO Transition", "cfo", "transition"),
    ("Example Corp", "EX", "Example Corp Appoints Jane Doe Chief Executive Officer", "chief executive officer", "appoints"),
    ("Example Corp", "EX", "Example Corp Names Jane Doe Interim Chief Financial Officer", "chief financial officer", "names"),
    ("Example Corp", "EX", "Example Corp CEO Resigns", "ceo", "resigns"),
    ("Example Corp", "EX", "Example Corp CFO Departs", "cfo", "departs"),
    ("Example Corp", "EX", "Example Corp CEO Steps Down", "ceo", "steps down"),
    ("Example Corp", "EX", "Example Corp Board Removes CEO", "ceo", "removes"),
])
def test_a_ceo_or_cfo_change_is_high_from_the_headline(company, ticker, headline, role, change):
    tier, reasons = _tier(headline, None, company, ticker)
    assert tier is _HIGH, (headline, reasons)
    assert reasons[0] == f"governance_change:{role}:{change}"


# CEO-equivalent roles at Japanese and Korean issuers (2026-12-17): the
# President / Representative Director is the top executive.
@pytest.mark.parametrize("headline, role, change", [
    ("Notice Regarding Change of President", "president", "change"),
    ("Notice Concerning Change in President and Representative Director", "president and representative director", "change"),
    ("Announcement of Changes in Representative Directors and Board of Directors", "representative directors", "change"),
    ("Notice of Appointment of Representative Director and President", "representative director and president", "appointment"),
    ("Notice Regarding Resignation of Representative Director", "representative director", "resignation"),
    ("Example Corp Appoints Jane Doe President and CEO", "president and ceo", "appoints"),
    ("Example Corp 대표이사 변경", "대표이사", "변경"),
    ("Example Corp 대표이사변경(대표이사 사임)", "대표이사", "변경"),
    ("Example Corp 代表取締役の異動に関するお知らせ", "代表取締役", "異動"),
])
def test_a_change_of_a_ceo_equivalent_is_high(headline, role, change):
    # Japanese IR notices rarely repeat the company name; those feeds are
    # issuer-bound in the registry.
    tier, reasons = _tier(headline, issuer_bound=True)
    assert tier is _HIGH, (headline, reasons)
    assert reasons[0] in (f"governance_change:{role}:{change}", "timely_disclosure:representative_director_change"), (
        headline, reasons,
    )


@pytest.mark.parametrize("headline", [
    "L3Harris Appoints Dave Zack President of Space & Mission Systems",  # live
    "Example Corp Names Jane Doe President of Americas",
    "Example Corp Appoints President of Semiconductor Division",
    "Example Corp Names John Roe President, Example Subsidiary Inc.",
    "Example Corp Promotes Jane Doe to President of Global Sales",
])
def test_a_division_or_subsidiary_president_is_not_a_ceo_change(headline):
    for excerpt in (None, _FIGURE_EXCERPT):
        tier, reasons = _tier(headline, excerpt)
        assert tier is not _HIGH, (headline, reasons)
        assert not any(r.startswith("governance_change:") for r in reasons), (headline, reasons)


def test_change_is_a_change_word_only_before_a_top_role():
    tier, reasons = _tier("Example Corp CEO Says AI Will Change Every Industry")
    assert not any(r.startswith("governance_change:") for r in reasons), reasons
    tier, reasons = _tier("Notice of Memorial Gathering for Masahiro Ogawa, Former President", None,
                          "YASKAWA Electric Corporation", "65060")
    assert tier is not _HIGH, reasons


def test_a_reaffirmation_is_never_high():
    tier, reasons = _tier("Example Corp Board Reaffirms Confidence in CEO", _FIGURE_EXCERPT)
    assert tier is not _HIGH, reasons


def test_a_ceo_mentioned_without_a_change_is_not_a_governance_event():
    tier, reasons = _tier("GTC Berlin 2026: Live Updates From NVIDIA CEO Jensen Huang’s Keynote", None, "NVIDIA", "NVDA")
    assert tier is _BG and not any(r.startswith("governance_change:") for r in reasons), reasons


def test_a_board_seat_with_a_quantified_business_event_keeps_its_tier():
    tier, reasons = _tier("Example Corp Appoints Jane Doe to Board of Directors and Approves $2 Billion Share Repurchase")
    assert tier is _HIGH and reasons[0].startswith("quantified_capital_return:"), reasons


def test_the_editorial_lane_keeps_the_broader_governance_gate():
    tier, reasons = classify_editorial_story(
        "Samsung Electronics names new chairman of the board", None, SourceCategory.INDEPENDENT_NEWS,
    )
    assert any(r.startswith("governance_change:") for r in reasons), (tier, reasons)


# --- 2. Program identifiers are not unit quantities ------------------------------

@pytest.mark.parametrize("headline", [
    "L3Harris Completes Preliminary Design Review for SDA Tranche 3 Missile Tracking Satellites",  # live
    "Example Corp Wins Phase 2 Satellites Contract",
    "Example Corp Ships Block 5 Satellites",
    "Example Corp Unveils Gen 4 Chips",
    "Example Corp Launches Generation 3 GPUs",
    "Example Corp Readies Mission 7 Satellites",
    "Example Corp Completes Batch 3 Satellites",
    "Example Corp Delivers Lot 12 Units",
    "Example Corp Introduces Series 9 Chips",
])
def test_a_program_identifier_is_never_a_unit_quantity(headline):
    assert _headline_unit_quantity_hit(headline) is None, headline
    tier, reasons = _tier(headline)
    assert not any(r.startswith("quantified_units:") for r in reasons), reasons


def test_a_real_count_next_to_a_program_name_still_counts():
    assert _headline_unit_quantity_hit("Example Corp Launches 24 Satellites for Tranche 3") == "Satellites"
    assert _headline_unit_quantity_hit(
        "AWS and NVIDIA to Deliver 2 Million Additional GPUs and Next-Generation Infrastructure for Agentic and Physical AI",
    ) == "GPUs"


# --- 3. Yaskawa is re-tiered, not skipped -----------------------------------------

def _yaskawa_row(story_id, headline, url, tier="Background"):
    return {
        "id": story_id, "company_name": "YASKAWA Electric Corporation", "ticker": "65060", "headline": headline,
        "status": "Published", "version": 1, "materiality_tier": tier, "materiality_reasons": "[]",
        "source_class": SourceClass.OFFICIAL_COMPANY.value, "url": url, "excerpt_original": None,
    }


def test_yaskawa_stories_from_either_feed_are_issuer_bound():
    for path in ("/ir/news/180317", "/newsrelease/267224", "/newsrelease/product/180236"):
        assert repair.issuer_bound_for("YASKAWA Electric Corporation", f"https://www.yaskawa-global.com{path}") is True


def test_the_plan_re_tiers_yaskawa_instead_of_skipping_it():
    rows = [
        _yaskawa_row("y-results", "Consolidated Results for the First Half of the Fiscal Year Ending February 28, 2027",
                     "https://www.yaskawa-global.com/ir/news/180317"),
        _yaskawa_row("y-date", "Scheduled Date for FY26 3Q Results Announcement",
                     "https://www.yaskawa-global.com/ir/news/scheduled-date-for-fy26-3q-results-announcement"),
        _yaskawa_row("y-product", "Launch of the New 7-axis Large Painting Robot MOTOMAN-PA3050HB",
                     "https://www.yaskawa-global.com/newsrelease/product/267247"),
    ]
    planned = repair.plan(rows)
    assert not any(isinstance(p, repair.Skip) for p in planned), planned
    moves = {p.story_id: p for p in planned if isinstance(p, repair.TierMove)}
    assert set(moves) == {"y-results"}
    assert moves["y-results"].new_tier is _HIGH
