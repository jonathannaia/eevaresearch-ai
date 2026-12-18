"""Five High-tier fixes, all seen in production's 7-day High list on
2026-12-18:

1. "Micron", "AMD" and "Hyosung Heavy" are brand aliases (as "Marvell"
   and "Samsung" became in PR 175), with an add-only repair.
2. An editorial story with no tracked-company tag is never High
   (cap_without_tracked_company), stored rows repaired after item 1.
3. Consumer and gadget headlines (leaks, benchmarks, reviews, retail
   deals, theft) are Background, matched on the headline only.
4. The EDGAR sentence splitter skips initials and abbreviations
   ("appointed Kirsten M. Spears"), with a headline repair.
5. EDGAR 8-K Item 5.02 is High only for a CEO or CFO change, read from
   the filing's dated event sentence, with a tier repair."""
from __future__ import annotations

import json

import pytest

from scripts import repair_edgar_governance_and_headlines as edgar_repair
from scripts import repair_editorial_high_tier as editorial_repair
from src.data_access.daily_news import filing_event_headline
from src.data_access.daily_news.editorial_matching import matched_companies_and_themes
from src.data_access.daily_news.editorial_reclassification import _reclassify_one
from src.data_access.daily_news.filing_signal_bridge import build_filing_signal_story
from src.data_access.daily_news.filing_signal_tiers import (
    GOVERNANCE_CEO_CFO_CHANGE,
    GOVERNANCE_EVENT_NOT_STATED,
    GOVERNANCE_OTHER_CHANGE,
    GOVERNANCE_PRESIDENT_CHANGE,
    tier_for_edgar_governance,
)
from src.data_access.daily_news.materiality_classification import (
    classify_editorial_story,
    consumer_gadget_hit,
    states_ceo_or_cfo_change,
    states_company_president_change,
)
from src.data_access.daily_news.source_registry import SourceCategory
from src.logic.filing_display import extractive_summary, is_abbreviation_word
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import FilingEvent

HIGH = NewsMaterialityTier.HIGH_SIGNAL
WATCH = NewsMaterialityTier.WATCHLIST
BACKGROUND = NewsMaterialityTier.BACKGROUND


# --- 1. bare-name aliases ---------------------------------------------

@pytest.mark.parametrize("headline, company", [
    ("Micron-Apple Alliance Tests Korea's Memory Crown", "Micron Technology"),
    ("Micron announces $25 billion HBM packaging facility in New York state", "Micron Technology"),
    ("AMD Shares Slide 8% on China Export-Control and Financing Concerns", "Advanced Micro Devices"),
    ("Hyosung Heavy deepens US push with local circuit breaker production", "Hyosung Heavy Industries Corporation"),
])
def test_the_bare_names_match_their_tracked_company(headline, company):
    matched, _ = matched_companies_and_themes(headline, None)
    assert company in matched


@pytest.mark.parametrize("headline", [
    "Hana Micron expands its Vietnam packaging plant",
    "HANA MICRON results beat expectations",
])
def test_hana_micron_is_not_micron_technology(headline):
    matched, _ = matched_companies_and_themes(headline, None)
    assert "Micron Technology" not in matched
    assert "Hana Micron Inc." in matched


@pytest.mark.parametrize("headline", [
    "Micron Solutions reports third-quarter results",
    "New micron-scale sensor detects leaks",
    "A 10 micron process for thin-film coatings",
])
def test_micron_solutions_and_the_unit_are_not_micron_technology(headline):
    matched, _ = matched_companies_and_themes(headline, None)
    assert "Micron Technology" not in matched


# --- 2. no tracked company, no High ------------------------------------

def test_an_untagged_story_is_capped_at_watchlist_on_reclassification():
    """The ingestion path (editorial_pipeline) and the reclassification
    pass run the same calls; the cap is the last of them."""
    class Story:
        headline = "High-NA EUV: Up In Stitches"
        excerpt = "Stitching two exposure fields together raises yield and overlay questions for 2nm logic."
    tier, reasons, attributed = _reclassify_one(Story())
    assert attributed == ()
    assert tier is not HIGH


# --- 3. consumer and gadget news ---------------------------------------

@pytest.mark.parametrize("headline, kind", [
    ("Intel's upcoming Nova Lake Core Ultra 7 4850K beats last-gen flagship 270K Plus by 10% in leaked multi-core test",
     "hardware_leak_or_benchmark"),
    ("Nvidia's next-gen RTX 60 GPUs might not be released until 2028, prominent leaker claims",
     "hardware_leak_or_benchmark"),
    ("Benchmarked: Nvidia's RTX Spark notebook delivers serious local AI compute, at a price",
     "hardware_leak_or_benchmark"),
    ("Biwin M560 2TB SSD Review: The DRAM-less drive to beat", "product_review"),
    ("Kioxia Exceria Pro G2 2TB SSD Review \u2014 Speed built to last", "product_review"),
    ("We tested the RTX Spark Superchip in Microsoft's Surface Laptop Ultra", "product_review"),
    ("Act fast to score Intel's Core i7-14700K for its lowest price ever at $249.99", "retail_deal"),
    ("Nintendo Switch 2 bundles drop to pre-hike pricing in Black Friday run-up sale", "retail_deal"),
    ("Unbelievable Asus gaming PC deal ships 9950X3D with 64GB of DDR5 for $2,799", "retail_deal"),
    ("Nvidia cargo theft bust by Cali cops, $200M-plus in stolen chips recovered", "theft_or_crime"),
    ("Foxconn fires subsidiary employees for stealing Nvidia B200 GPUs", "theft_or_crime"),
    ("Six pallets of Nvidia GPUs worth $11.4 million stolen in California cargo heist", "theft_or_crime"),
])
def test_consumer_and_gadget_headlines(headline, kind):
    assert consumer_gadget_hit(headline) == kind
    tier, reasons = classify_editorial_story(headline, None, SourceCategory.INDEPENDENT_NEWS)
    assert tier is BACKGROUND
    assert reasons == (f"consumer_gadget:{kind}",)


@pytest.mark.parametrize("headline", [
    # a market move, not a sale
    "Black Friday: KOSPI sinks 6%, extending slide on US AI regulation fears",
    # a security incident, not a hardware leak or a theft of goods
    "Nvidia blames ransomware gang's leak on third-party supplier",
    "Another Ransomware Group Claims Theft of Nvidia Confidential Data",
    "Samsung engineer charged with stealing chip technology for China",
    # export control, not theft
    "US arrests tech CEO accused of smuggling $300M in Nvidia chips into China",
    # a company's own launch benchmarks, not a leak or a review
    "AMD shares first official benchmarks for EPYC 'Venice' CPUs, targets Nvidia",
    # "review" that is not a product review
    "Solidigm halts review of potential IPO options",
    "SK hynix bucks AI sell-off after scrapping Solidigm IPO review",
    "Chip Industry Week in Review",
    # a supply or financing deal
    "Lenders back SpaceX's $43 billion Nvidia GPU deal but worry the collateral could end up in orbit",
    "Optical interconnect startup CScale emerges from stealth following investment from Nvidia and Intel",
])
def test_look_alikes_are_not_consumer_news(headline):
    assert consumer_gadget_hit(headline) is None


def test_the_consumer_rule_reads_the_headline_not_the_excerpt():
    tier, reasons = classify_editorial_story(
        "Micron announces $25 billion HBM packaging facility in New York state",
        "Separately, a reader review of the company's consumer SSD praised its lowest price ever.",
        SourceCategory.INDEPENDENT_NEWS,
    )
    assert not any(r.startswith("consumer_gadget:") for r in reasons)


# --- 4. abbreviation-aware splitter ------------------------------------

@pytest.mark.parametrize("word, expected", [
    ("M", True), ("L", True), ("Inc", True), ("Corp", True), ("Co", True), ("Ltd", True),
    ("Mr", True), ("Ms", True), ("Dr", True), ("No", True), ("U.S", True), ("L.P", True), ("(U.S", True),
    ("Board", False), ("2026", False), ("immediately", False), ("a", False),
])
def test_is_abbreviation_word(word, expected):
    assert is_abbreviation_word(word) is expected


KLA_EXCERPT = (
    "Item 5.02 Departure of Directors or Certain Officers; Election of Directors. On December 17, 2026, the "
    "Board of Directors (the \u201cBoard\u201d) of KLA Corporation (the \u201cCompany\u201d) appointed Kirsten M. "
    "Spears to the Board, effective immediately. Ms. Spears served as Chief Financial Officer and Chief "
    "Accounting Officer at Broadcom Inc. (\u201cBroadcom\u201d), a global leader in semiconductors and "
    "infrastructure software, from 2020 to her retirement in June 2026."
)
CORNING_EXCERPT = (
    "Item 5.02. On December 1, 2026, the Board of Directors (the \u201cBoard\u201d) of Corning Incorporated (the "
    "\u201cCompany\u201d) elected Mr. Daniel L. Eggers as a director of the Company, effective immediately, and "
    "appointed him to the Audit Committee and the Finance Committee. Mr. Eggers will serve as a director."
)


def test_the_kla_headline_is_not_cut_at_the_initial():
    result = filing_event_headline.edgar_event_headline(
        company="KLA Corporation", category="governance_or_management_change", excerpt=KLA_EXCERPT,
        form_type="8-K", item_anchor="Item 5.02",
    )
    assert result.is_extracted
    assert result.headline == (
        "The Board of Directors of KLA Corporation appointed Kirsten M. Spears to the Board, effective immediately"
    )
    assert filing_event_headline.is_grounded_in(result.headline, KLA_EXCERPT)


def test_the_corning_headline_is_not_cut_at_the_initial():
    result = filing_event_headline.edgar_event_headline(
        company="Corning Incorporated", category="governance_or_management_change", excerpt=CORNING_EXCERPT,
        form_type="8-K", item_anchor="Item 5.02",
    )
    assert result.is_extracted
    assert result.headline.startswith(
        "The Board of Directors of Corning Incorporated elected Mr. Daniel L. Eggers as a director"
    )
    assert filing_event_headline.is_grounded_in(result.headline.rstrip("\u2026"), CORNING_EXCERPT)


def test_a_sentence_still_ends_at_a_real_period():
    sentence = filing_event_headline.edgar_event_sentence(
        "On March 3, 2026, Acme Corp. entered into a credit agreement with U.S. Bank N.A. as agent. The "
        "agreement provides for a revolving facility."
    )
    assert sentence == (
        "On March 3, 2026, Acme Corp. entered into a credit agreement with U.S. Bank N.A. as agent."
    )


def test_the_card_summary_is_not_cut_at_an_initial_either():
    summary = extractive_summary(
        "The Board appointed Kirsten M. Spears to the Board, effective immediately. She served as Chief "
        "Financial Officer at Broadcom from 2020 to her retirement in June 2026, and as Controller before that."
    )
    assert summary is None or "Kirsten M. Spears" in summary


# --- 5. EDGAR 8-K Item 5.02 ---------------------------------------------

@pytest.mark.parametrize("sentence, tier, reason", [
    ("On December 14, 2026, Maya Bernal notified AST SpaceMobile, Inc. (the \u201cCompany\u201d) of her "
     "resignation as Chief Accounting Officer of the Company, effective January 20, 2027.",
     BACKGROUND, GOVERNANCE_OTHER_CHANGE),
    ("On December 17, 2026, the Board of Directors of KLA Corporation appointed Kirsten M. Spears to the "
     "Board, effective immediately.", BACKGROUND, GOVERNANCE_OTHER_CHANGE),
    ("On December 9, 2026, Sudhindra Kankanwadi informed Synopsys, Inc. that he will no longer serve as "
     "Synopsys\u2019 Chief Accounting Officer and Deputy Chief Financial Officer, effective as of January 4, 2027.",
     BACKGROUND, GOVERNANCE_OTHER_CHANGE),
    ("On December 8, 2026, Advanced Micro Devices, Inc. (\u201cAMD\u201d) announced that Mark Papermaster has been "
     "appointed as President of AMD effective as of the same day.", WATCH, GOVERNANCE_PRESIDENT_CHANGE),
    ("On December 10, 2026, the Compensation and Talent Committee approved the Fiscal Year 2027 Executive "
     "Incentive Plan.", BACKGROUND, GOVERNANCE_OTHER_CHANGE),
    ("On November 22, 2026, the Board of Directors of NVIDIA Corporation reinstated Jen-Hsun Huang as "
     "NVIDIA\u2019s President, Chief Executive Officer and member of the Board of Directors, effective immediately.",
     HIGH, GOVERNANCE_CEO_CFO_CHANGE),
    ("On June 2, 2026, Jane Doe resigned as Chief Financial Officer of the Company.", HIGH, GOVERNANCE_CEO_CFO_CHANGE),
    (None, WATCH, GOVERNANCE_EVENT_NOT_STATED),
    ("", WATCH, GOVERNANCE_EVENT_NOT_STATED),
])
def test_tier_for_edgar_governance(sentence, tier, reason):
    assert tier_for_edgar_governance(sentence) == (tier, reason)


# The registrant's own President (product owner's rule, 2026-12-18):
# material, but not a CEO change, so Early. "President and CEO" stays a
# CEO change (High); a division, segment, region or subsidiary President,
# or any Vice President, is another officer (Background).
_AMD_NAMES = ("ADVANCED MICRO DEVICES INC",)


@pytest.mark.parametrize("sentence", [
    "On December 8, 2026, Advanced Micro Devices, Inc. (\u201cAMD\u201d) announced that Mark Papermaster has been "
    "appointed as President of AMD effective as of the same day.",
    "On December 8, 2026, Mark Papermaster was appointed President of Advanced Micro Devices, Inc.",
    "On December 9, 2026, Constellation Energy Corporation (\u201cConstellation\u201d) announced that, effective "
    "January 1, 2027, Daniel Eggers, Constellation\u2019s Senior Executive Vice President, Finance and Data "
    "Economy, will be promoted to President and Chief Operating Officer.",
    "On March 3, 2026, John Roe resigned as President of the Company, effective March 31, 2026.",
    "On March 3, 2026, the Board appointed John Roe as the Company\u2019s President.",
    "On March 3, 2026, the Board appointed John Roe as President, effective April 1, 2026.",
])
def test_the_registrants_own_president_is_early(sentence):
    assert tier_for_edgar_governance(sentence, _AMD_NAMES) == (WATCH, GOVERNANCE_PRESIDENT_CHANGE)


@pytest.mark.parametrize("sentence", [
    "On March 3, 2026, the Company appointed Jane Roe as President of the Compute and Graphics Group.",
    "On March 3, 2026, the Company appointed Jane Roe as Group President, Data Center.",
    "On March 3, 2026, the Company appointed Jane Roe as President, Intel Foundry.",
    "On March 3, 2026, Jane Roe was appointed President of Xilinx, Inc., a wholly owned subsidiary of the Company.",
    "On March 3, 2026, Jane Roe was appointed President of the Company\u2019s Americas region.",
    "On March 3, 2026, the Company appointed Jane Roe as Segment President of Embedded.",
    "On March 3, 2026, the Company appointed Jane Roe as Executive Vice President and General Counsel.",
    "On March 3, 2026, Jane Roe resigned as Senior Vice-President, Sales of the Company.",
])
def test_a_division_president_or_a_vice_president_is_background(sentence):
    assert tier_for_edgar_governance(sentence, _AMD_NAMES) == (BACKGROUND, GOVERNANCE_OTHER_CHANGE)


@pytest.mark.parametrize("sentence", [
    "On March 3, 2026, the Board appointed John Roe as President and Chief Executive Officer of the Company.",
    "On March 3, 2026, John Roe resigned as President and CEO of the Company.",
    "On March 3, 2026, the Board appointed John Roe as the Company\u2019s President & CEO, effective immediately.",
])
def test_president_and_ceo_stays_a_ceo_change(sentence):
    assert tier_for_edgar_governance(sentence, _AMD_NAMES) == (HIGH, GOVERNANCE_CEO_CFO_CHANGE)


def test_a_president_named_without_a_change_is_not_a_change():
    """Qualcomm's 5.02: an equity award TO "the Company's President and
    Chief Executive Officer" names the office; nothing changes in it."""
    sentence = (
        "On November 20, 2026 (the \u201cGrant Date\u201d), the Board of Directors (the \u201cBoard\u201d) of "
        "QUALCOMM Incorporated (the \u201cCompany\u201d) approved the grant of special long-term equity incentive "
        "awards (the \u201cValue Creation Awards\u201d or the \u201cAwards\u201d) to Cristiano Amon, the Company\u2019s "
        "President and Chief Executive Officer."
    )
    assert tier_for_edgar_governance(sentence) == (BACKGROUND, GOVERNANCE_OTHER_CHANGE)


def test_change_of_president_is_the_president_on_edgar_and_ceo_equivalent_on_the_issuer_lane():
    """A US registrant's President is its own office; at Japanese and
    Korean issuers "Change of President" is the top executive, as
    before (issuer lane unchanged)."""
    assert states_ceo_or_cfo_change("Notice of Change of President")
    assert not states_ceo_or_cfo_change("Notice of Change of President", bare_president_is_ceo=False)
    assert states_company_president_change("Notice of Change of President")
    assert tier_for_edgar_governance("On March 3, 2026, the Company announced a change of President.") == (
        WATCH, GOVERNANCE_PRESIDENT_CHANGE,
    )


def test_a_deputy_cfo_is_not_a_cfo_on_the_issuer_lane_either():
    assert not states_ceo_or_cfo_change("Acme Names Jane Doe Deputy Chief Financial Officer")
    assert states_ceo_or_cfo_change("Acme Names Jane Doe Chief Financial Officer")


def _edgar(**overrides) -> FilingEvent:
    base = dict(
        rcept_no="0001193125-26-501779", corp_code="0000319201", corp_name="KLA CORP",
        stock_code="KLAC", report_nm="8-K", pblntf_ty="8-K", rcept_dt="2026-12-18",
        flr_nm="KLA", source_name="SEC EDGAR",
        source_url="https://www.sec.gov/Archives/edgar/x", retrieved_at="2026-12-18T00:00:00+00:00",
    )
    base.update(overrides)
    return FilingEvent(**base)


def test_a_board_seat_8k_is_background_even_when_the_next_sentence_names_a_cfo():
    """KLA's new director "served as Chief Financial Officer ... at
    Broadcom": her job elsewhere, in the sentence after the event."""
    story = build_filing_signal_story(
        _edgar(), matched_rules=("governance_or_management_change:8-K item 5.02",),
        retrieved_at="2026-12-18T00:00:00+00:00", excerpt=KLA_EXCERPT,
    )
    assert story is not None
    assert story.materiality_tier is BACKGROUND
    assert f"filing_governance:{GOVERNANCE_OTHER_CHANGE}" in story.materiality_reasons
    assert story.headline.endswith("appointed Kirsten M. Spears to the Board, effective immediately")


def test_a_5_02_with_only_the_item_heading_is_early_not_high():
    story = build_filing_signal_story(
        _edgar(), matched_rules=("governance_or_management_change:8-K item 5.02",),
        retrieved_at="2026-12-18T00:00:00+00:00",
        excerpt="Item 5.02. Departure of Directors or Certain Officers; Election of Directors.",
    )
    assert story is not None
    assert story.materiality_tier is WATCH


# --- repairs -------------------------------------------------------------

def _row(**overrides) -> dict:
    base = dict(
        id="editorial-x", publisher="Tom's Hardware", headline="", excerpt=None,
        matched_companies_json="[]", identified_companies_json="[]",
        materiality_tier="High Signal", materiality_reasons=json.dumps(["quantified_change:capacity"]),
        duplicate_of_story_id=None, status="published",
    )
    base.update(overrides)
    return base


def test_editorial_repair_adds_the_alias_tag_and_keeps_high():
    repair = editorial_repair.repair_for(_row(
        headline="Micron announces $25 billion HBM packaging facility in New York state",
    ))
    assert repair is not None
    assert repair.added == ("Micron Technology",)
    assert repair.new_tier == "High Signal"
    assert not repair.capped_untagged


def test_editorial_repair_caps_an_untagged_high_story():
    repair = editorial_repair.repair_for(_row(headline="Tightened power grid rules stall foreign, local AI data center builds"))
    assert repair is not None
    assert repair.new_tier == "Watchlist"
    assert repair.new_reasons[0] == "no_tracked_company:quantified_change:capacity"
    assert repair.added == ()


def test_editorial_repair_moves_consumer_news_to_background():
    repair = editorial_repair.repair_for(_row(
        headline="Foxconn fires subsidiary employees for stealing Nvidia B200 GPUs",
        matched_companies_json=json.dumps(["NVIDIA"]),
    ))
    assert repair is not None
    assert repair.new_tier == "Background"
    assert repair.consumer_kind == "theft_or_crime"
    assert repair.new_reasons[0] == "consumer_gadget:theft_or_crime"


@pytest.mark.parametrize("overrides", [
    dict(id="filing:SEC EDGAR:1:2"),
    dict(status="suppressed"),
    dict(headline="Micron-Apple Alliance Tests Korea's Memory Crown", duplicate_of_story_id="editorial-y",
         materiality_tier="Background"),
    dict(headline="Some tagged story", matched_companies_json=json.dumps(["NVIDIA"])),
])
def test_editorial_repair_leaves_alone(overrides):
    assert editorial_repair.repair_for(_row(**overrides)) is None


def test_editorial_repair_lists_an_untiered_row_and_never_writes_it():
    repair = editorial_repair.repair_for(_row(
        headline="AMD Shares Slide 8% on China Export-Control and Financing Concerns", materiality_tier=None,
    ))
    assert repair is not None and repair.old_tier is None and repair.new_tier is None


def test_editorial_repair_is_a_no_op_on_its_own_output():
    first = editorial_repair.repair_for(_row(headline="Tightened power grid rules stall foreign, local AI data center builds"))
    second = editorial_repair.repair_for(_row(
        headline="Tightened power grid rules stall foreign, local AI data center builds",
        materiality_tier=first.new_tier, materiality_reasons=json.dumps(list(first.new_reasons)),
    ))
    assert second is None


@pytest.mark.parametrize("stored, rebuilt, extracted, expected", [
    ("The Board of Directors of KLA Corporation appointed Kirsten M",
     "The Board of Directors of KLA Corporation appointed Kirsten M. Spears to the Board, effective immediately",
     True, "The Board of Directors of KLA Corporation appointed Kirsten M. Spears to the Board, effective immediately"),
    # a cut span whose whole sentence makes no headline: the fallback
    ("The Board of Directors of KLA Corporation appointed Kirsten M",
     "KLA Corporation \u2014 Change of directors or officers (Form 8-K Item 5.02)", False,
     "KLA Corporation \u2014 Change of directors or officers (Form 8-K Item 5.02)"),
    # not a cut span: left alone
    ("Maya Bernal notified AST SpaceMobile, Inc. of her resignation", "Something else entirely", True, None),
])
def test_edgar_repaired_headline(stored, rebuilt, extracted, expected):
    assert edgar_repair.repaired_headline(
        stored, rebuilt, stored_extracted=True, rebuilt_extracted=extracted, filing_excerpt=KLA_EXCERPT,
    ) == expected


def test_edgar_repaired_headline_refuses_an_ungrounded_rebuild():
    assert edgar_repair.repaired_headline(
        "The Board of Directors of KLA Corporation appointed Kirsten M",
        "The Board of Directors of KLA Corporation appointed Kirsten M. Jones as Chief Executive Officer",
        stored_extracted=True, rebuilt_extracted=True, filing_excerpt=KLA_EXCERPT,
    ) is None


AMD_EXCERPT = (
    "Item 5.02 Departure of Directors or Certain Officers; Election of Directors; Appointment of Certain Officers; "
    "Compensatory Arrangements of Certain Officers. On December 8, 2026, Advanced Micro Devices, Inc. "
    "(\u201cAMD\u201d) announced that Mark Papermaster has been appointed as President of AMD effective as of the "
    "same day. Mr. Papermaster will continue to serve as Chief Technology Officer."
)


def _amd(**overrides) -> FilingEvent:
    return _edgar(
        rcept_no="0000002488-26-000223", corp_code="0000002488", corp_name="ADVANCED MICRO DEVICES INC",
        stock_code="AMD", flr_nm="Advanced Micro Devices", **overrides,
    )


def test_the_amd_president_8k_is_early_through_the_bridge():
    story = build_filing_signal_story(
        _amd(), matched_rules=("governance_or_management_change:8-K item 5.02",),
        retrieved_at="2026-12-18T00:00:00+00:00", excerpt=AMD_EXCERPT,
    )
    assert story is not None
    assert story.materiality_tier is WATCH
    assert f"filing_governance:{GOVERNANCE_PRESIDENT_CHANGE}" in story.materiality_reasons


def test_edgar_repair_plan_moves_the_amd_story_to_watchlist():
    from src.models.models import CandidateSignal, CandidateStatus

    candidate = CandidateSignal(
        id="c-amd", filing=_amd(), matched_rules=["governance_or_management_change:8-K item 5.02"],
        confidence="High", status=list(CandidateStatus)[0], excerpt_original=AMD_EXCERPT,
    )
    headline = (
        "Advanced Micro Devices, Inc. announced that Mark Papermaster has been appointed as President of AMD "
        "effective as of the same day"
    )
    row = dict(
        id="filing:SEC EDGAR:0000002488:0000002488-26-000223", headline=headline,
        excerpt="Mr. Papermaster will continue to serve as Chief Technology Officer.",
        materiality_tier="High Signal",
        materiality_reasons=json.dumps([
            "filing_event:governance_or_management_change",
            "filing_rules:governance_or_management_change:8-K item 5.02", "filing_headline:excerpt",
        ]),
        matched_companies_json=json.dumps(["Advanced Micro Devices"]),
    )
    planned = edgar_repair.plan([row], {("0000002488", "0000002488-26-000223"): candidate}, now="2026-12-18T00:00:00+00:00")
    assert len(planned) == 1
    change = planned[0]
    assert change.new_tier == "Watchlist"
    assert not change.headline_changed
    assert json.loads(change.new_reasons_json)[-1] == f"filing_governance:{GOVERNANCE_PRESIDENT_CHANGE}"


def test_edgar_repair_plan_fixes_the_kla_story():
    from src.models.models import CandidateSignal, CandidateStatus

    candidate = CandidateSignal(
        id="c1", filing=_edgar(), matched_rules=["governance_or_management_change:8-K item 5.02"],
        confidence="High", status=list(CandidateStatus)[0], excerpt_original=KLA_EXCERPT,
    )
    row = dict(
        id="filing:SEC EDGAR:0000319201:0001193125-26-501779",
        headline="The Board of Directors of KLA Corporation appointed Kirsten M",
        excerpt="Spears to the Board, effective immediately. Ms. Spears served as Chief Financial Officer.",
        materiality_tier="High Signal",
        materiality_reasons=json.dumps([
            "filing_event:governance_or_management_change",
            "filing_rules:governance_or_management_change:8-K item 5.02", "filing_headline:excerpt",
        ]),
        matched_companies_json=json.dumps(["KLA Corporation"]),
    )
    planned = edgar_repair.plan([row], {("0000319201", "0001193125-26-501779"): candidate}, now="2026-12-18T00:00:00+00:00")
    assert len(planned) == 1
    change = planned[0]
    assert change.new_headline.endswith("appointed Kirsten M. Spears to the Board, effective immediately")
    assert change.new_excerpt.startswith("Ms. Spears served as Chief Financial Officer")
    assert change.new_tier == "Background"
    assert json.loads(change.new_reasons_json)[-1] == f"filing_governance:{GOVERNANCE_OTHER_CHANGE}"
