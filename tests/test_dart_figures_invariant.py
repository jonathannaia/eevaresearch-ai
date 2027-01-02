"""Korea batch 1+2 --all-tracked follow-up (2026-12-16).

  1. THE invariant: a DART story is High only if its headline carries
     figures read from the filing — one guard, every category.
  2. Equity acquisitions: target, amount, % of equity, stake after; a
     subsidiary or affiliate target is Early.
  3. 장래사업ㆍ경영계획: the planned investment in the headline.
  4. Derivatives (KOSDAQ form, non-cash losses): see
     test_dart_headline_gaps.py, section 3.
  5. Forecasts: "<year> guidance: revenue, operating profit", Early.
  6. Same-day consolidated + standalone results: the consolidated only.
  7. Amendments: Background, Early only for a changed amount or a newly
     named counterparty.

Every excerpt is real (tests/dart_real_excerpts.py, read-only from
production) unless the test says what was constructed and from what.
"""
from __future__ import annotations

import pytest

from src.data_access.daily_news.filing_event_headline import contains_hangul
from src.data_access.daily_news import dart_event_fields as V
from src.data_access.daily_news import dart_structured_fields as D
from src.data_access.daily_news.filing_signal_bridge import (
    DOCUMENT_PENDING,
    HELD_AWAITING_DOCUMENT,
    RESULTS_SIBLING_AWAITING_CONSOLIDATED,
    RESULTS_SIBLING_STANDALONE,
    FilingDocumentContext,
    build_filing_signal_story,
    document_hold_decision,
    project_filing_signals_with_report,
    results_sibling_decisions,
    story_id_for,
)
from src.data_access.daily_news.filing_signal_tiers import FILING_CATEGORY_TIERS
from src.data_access.dart import dart_rules
from src.logic.filing_display import native_category_title
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import FilingEvent
from tests import dart_real_excerpts as X
from tests.filing_tier_helpers import event_tier

H = NewsMaterialityTier.HIGH_SIGNAL
E = NewsMaterialityTier.WATCHLIST
B = NewsMaterialityTier.BACKGROUND
NOW = "2026-12-16T00:00:00+00:00"
DART = "OpenDART / DART"

SAMSUNG, SK_HYNIX, LG_INNOTEK, KAI = "005930", "000660", "011070", "047810"
AP_SYSTEMS, LS_ELECTRIC, LS_CORP, DOOSAN_ROBOTICS = "265520", "010120", "006260", "454910"
UNITEST, HANWHA_SYSTEMS, DOOSAN_ENERBILITY, SATREC, HANWHA_AERO = "086390", "272210", "034020", "099320", "012450"
GAONCHIPS, FADU, ISC, SANIL = "399720", "440110", "095340", "062040"

ACQUISITION = "타법인주식및출자증권취득결정"
PLAN = "장래사업ㆍ경영계획(공정공시)"
FORECAST = "연결재무제표기준영업실적등에대한전망(공정공시)"
AMENDED_CONTRACT = "[기재정정]단일판매ㆍ공급계약체결"
RESULTS = "연결재무제표기준영업(잠정)실적(공정공시)"
STANDALONE_RESULTS = "영업(잠정)실적(공정공시)"


def _dart(stock_code: str, report_nm: str, rcept_no: str = "20261201000001", rcept_dt: str = "2026-12-01") -> FilingEvent:
    return FilingEvent(
        rcept_no=rcept_no, corp_code=f"C{stock_code}", corp_name=stock_code, stock_code=stock_code,
        report_nm=report_nm, pblntf_ty="", rcept_dt=rcept_dt, flr_nm=stock_code, source_name=DART,
        source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}", retrieved_at=NOW,
    )


def _rules(report_nm: str) -> tuple[str, ...]:
    return dart_rules.evaluate_report_name(report_nm).matched_rules


def _story(stock_code: str, report_nm: str, excerpt: str | None):
    return build_filing_signal_story(
        _dart(stock_code, report_nm), matched_rules=_rules(report_nm), retrieved_at=NOW, excerpt=excerpt,
    )


# ============================================================
# 1. The invariant
# ============================================================

def _one_title_per_category() -> list[tuple[str, str]]:
    titles = []
    for category, (_rule, keywords) in dart_rules.KOREAN_KEYWORD_LEXICON.items():
        titles.append((category, keywords[0]))
    return titles


@pytest.mark.parametrize("category, report_nm", _one_title_per_category())
def test_no_dart_card_without_figures_is_ever_high(category, report_nm):
    """Every lexicon category, with no document: the card can only be the
    document type, so it is never High — whatever the category's own
    tier. This is the single guard, not a per-category patch."""
    for title in (report_nm, "[기재정정]" + report_nm):
        story = _story(SAMSUNG, title, None)
        if story is None:
            continue
        assert story.materiality_tier is not H, (category, title, story.headline)


@pytest.mark.parametrize("category, report_nm", _one_title_per_category())
def test_every_category_that_reaches_the_feed_has_an_english_label(category, report_nm):
    """A DART card's title is the company and the curated document-type
    label, never the Korean title. Production stored 29 bare titles,
    trailing spaces and all, from the bridge before PR 135 (2026-11-24
    and 11-27), and 24 "label — Korean title" headlines after it
    (2026-12-18); the bridge now refuses an unlabelled category, and
    never copies the title."""
    story = _story(SAMSUNG, report_nm, None)
    if story is None:
        return
    assert native_category_title(DART, category), category
    assert story.headline != report_nm
    assert story.headline == story.headline.strip()
    assert story.headline.startswith("Samsung Electronics — ")
    assert not contains_hangul(story.headline), story.headline


def test_a_raw_title_with_trailing_spaces_never_becomes_the_headline():
    # As list.json returned it for the stored 2026-11-27 story.
    raw = "[기재정정]단일판매ㆍ공급계약체결              "
    story = _story(HANWHA_AERO, raw, None)
    assert story.headline == "Hanwha Aerospace Co., Ltd. — Supply or Sales Contract (correction)"
    assert story.materiality_tier is B


def test_the_stored_hanwha_amendment_now_names_the_company_and_the_change():
    """filing:OpenDART / DART:00126566:20261204800005, stored 2026-12-04
    under "Supply or Sales Contract — [기재정정]단일판매ㆍ공급계약체결": no
    company and the raw Korean title. Rebuilt from the same document
    today it is the structured amendment headline."""
    story = _story(HANWHA_AERO, AMENDED_CONTRACT, X.HANWHA_AEROSPACE_GE_AMOUNT_CUT)
    assert story.headline == "Hanwha Aerospace Co., Ltd. — contract amended to ₩133.2bn (from ₩134.9bn)"
    assert story.materiality_tier is E
    assert "filing_headline:structured_fields" in story.materiality_reasons


def test_without_its_correction_table_the_hanwha_amendment_falls_back_with_no_korean():
    story = _story(HANWHA_AERO, AMENDED_CONTRACT, None)
    assert story.headline == "Hanwha Aerospace Co., Ltd. — Supply or Sales Contract (correction)"
    assert "filing_headline:fallback" in story.materiality_reasons
    assert story.materiality_tier is B


def test_a_periodic_reports_period_is_kept_and_its_korean_title_is_not():
    story = _story(SAMSUNG, "반기보고서 (2026.06)", None)
    if story is None:
        pytest.skip("semiannual reports are not a published category")
    assert story.headline.startswith("Samsung Electronics — ")
    assert story.headline.endswith("(2026.06)")
    assert not contains_hangul(story.headline)


def test_a_structured_headline_that_repeated_the_title_would_fall_back():
    from src.data_access.daily_news import filing_event_headline as F

    title = "[기재정정]단일판매ㆍ공급계약체결"
    assert F.headline_repeats_report_title("X — Supply or Sales Contract — " + title, title)
    assert F.headline_repeats_report_title("X — 단일판매ㆍ공급계약체결 amended", title)
    assert not F.headline_repeats_report_title("X — Supply or Sales Contract (correction)", title)
    # A Korean counterparty name copied "as filed" is not the report title.
    assert not F.headline_repeats_report_title(
        "HANWHA SYSTEMS Co., Ltd. — ₩1.0bn contract with 조달청 (as filed)", title,
    )


def test_an_unlabelled_dart_category_is_not_published(monkeypatch):
    from src.logic import filing_display

    monkeypatch.delitem(filing_display._DART_CATEGORY_TITLES, "risk_disclosure")
    assert _story(LG_INNOTEK, "중대재해발생", X.LG_INNOTEK_SERIOUS_ACCIDENT) is None


@pytest.mark.parametrize("stock_code, report_nm, excerpt, headline, tier", [
    (SK_HYNIX, RESULTS, X.SK_HYNIX_RESULTS_2026Q2,
     "SK Hynix — ₩79.3tn provisional revenue (+256.8% year on year), ₩60.5tn operating profit (+557.2%)", H),
    (SAMSUNG, RESULTS, X.SAMSUNG_RESULTS_2026Q2,
     "Samsung Electronics — ₩171.5tn provisional revenue (+130.00% year on year), ₩89.5tn operating profit (+1813.83%)", H),
    (SK_HYNIX, "신규시설투자등", X.SK_HYNIX_M17_FACILITY,
     "SK Hynix — ₩19.1tn new facility investment (15.83% of equity)", H),
    (SAMSUNG, "현금ㆍ현물배당결정", X.SAMSUNG_DIVIDEND_2026Q2,
     "Samsung Electronics — ₩2.5tn dividend, ₩374 per common share (0.1% dividend yield)", E),
    (LG_INNOTEK, "중대재해발생", X.LG_INNOTEK_SERIOUS_ACCIDENT,
     "LG Innotek Co., Ltd. — Risk or Incident Disclosure", E),
])
def test_stored_high_stories_rebuild_from_their_own_documents(stock_code, report_nm, excerpt, headline, tier):
    """Five of the stories production holds at High under a bare Korean
    title. Rebuilt from the documents already in the store, the ones with
    figures keep High under a real headline; the ones without fall to
    Early."""
    story = _story(stock_code, report_nm, excerpt)
    assert story.headline == headline
    assert event_tier(story) is tier


# ============================================================
# 2. Equity acquisitions
# ============================================================

@pytest.mark.parametrize("excerpt, amount, ratio, stake, target, relationship", [
    (X.AP_SYSTEMS_NEXTIN_ACQUISITION, 17_337_300_400, "4.72", "16.29", "주식회사 넥스틴", "affiliate"),
    (X.SAMSUNG_SEA_ACQUISITION, 19_019_882_141_651, "4.4", "100", "Samsung Electronics America, Inc.", "subsidiary"),
    (X.LS_ELECTRIC_POWER_SOLUTION_ACQUISITION, 59_178_960_000, "2.76", "62.77", "엘에스파워솔루션㈜(구.KOC전기㈜)", "subsidiary"),
    (X.DOOSAN_ROBOTICS_FUND_ACQUISITION, 40_000_000_000, "11.47", "19.8", "두산신기술투자조합2호", None),
])
def test_an_equity_acquisition_is_read(excerpt, amount, ratio, stake, target, relationship):
    facts = V.parse_equity_acquisition(excerpt)
    assert facts.template == D.EQUITY_ACQUISITION
    assert facts.amount_won == amount
    assert str(facts.ratio_percent) == ratio
    assert str(facts.stake_after_percent) == stake
    assert facts.counterparty == target
    assert facts.relationship == relationship


@pytest.mark.parametrize("stock_code, excerpt, headline", [
    (AP_SYSTEMS, X.AP_SYSTEMS_NEXTIN_ACQUISITION,
     "Advanced Process Systems Corporation — ₩17.3bn acquisition of shares in its affiliate NEXTIN Inc. "
     "(4.72% of equity; stake after 16.29%)"),
    (LS_ELECTRIC, X.LS_ELECTRIC_POWER_SOLUTION_ACQUISITION,
     "LS ELECTRIC CO., LTD — ₩59.2bn acquisition of shares in its subsidiary 엘에스파워솔루션㈜(구.KOC전기㈜) "
     "(as filed) (2.76% of equity; stake after 62.77%)"),
    (SAMSUNG, X.SAMSUNG_SEA_ACQUISITION,
     "Samsung Electronics — ₩19.0tn acquisition of shares in its subsidiary Samsung Electronics America, Inc. "
     "(4.4% of equity; stake after 100%)"),
])
def test_an_in_group_target_is_early_under_a_real_headline(stock_code, excerpt, headline):
    story = _story(stock_code, ACQUISITION, excerpt)
    assert story.headline == headline
    assert story.materiality_tier is E


def test_an_outside_target_keeps_the_document_types_tier():
    story = _story(DOOSAN_ROBOTICS, ACQUISITION, X.DOOSAN_ROBOTICS_FUND_ACQUISITION)
    assert story.headline == (
        "Doosan Robotics Inc. — ₩40.0bn acquisition of shares in 두산신기술투자조합2호 (as filed) "
        "(11.47% of equity; stake after 19.8%)"
    )
    assert event_tier(story) is H


def test_a_parents_copy_names_the_subsidiary_that_is_buying():
    story = _story(SAMSUNG, "타법인주식및출자증권취득결정(종속회사의주요경영사항)", X.SAMSUNG_MODEXUS_SUBSIDIARY_COPY)
    assert story.headline == (
        "Samsung Electronics — subsidiary Samsung Electronics America, Inc.: ₩19.0tn acquisition of shares "
        "in Modexus Solutions, Inc. (stake after 100%)"
    )
    assert story.materiality_tier is E


def test_a_parents_copy_without_a_readable_subsidiary_has_no_structured_headline():
    text = X.SAMSUNG_MODEXUS_SUBSIDIARY_COPY.replace("종속회사인 Samsung Electronics America, Inc. 의 주요경영사항 신고 ", "")
    story = _story(SAMSUNG, "타법인주식및출자증권취득결정(종속회사의주요경영사항)", text)
    # "(subsidiary)" since 2026-12-18: the parent relays a subsidiary's event.
    assert story.headline == "Samsung Electronics — Equity Stake or Investment Decision (subsidiary)"
    assert story.materiality_tier is E


def test_an_amended_acquisition_is_not_read_as_one():
    assert V.parse_equity_acquisition("정정신고(보고) " + X.AP_SYSTEMS_NEXTIN_ACQUISITION) is None


# ============================================================
# 3. 장래사업ㆍ경영계획
# ============================================================

def test_samsungs_capex_plan_is_read():
    facts = V.parse_business_plan(X.SAMSUNG_2026_CAPEX_PLAN)
    assert facts.amount_won == 84_400_000_000_000
    assert facts.approximate
    assert facts.period == "2026"
    assert facts.segments == (("DS", 76_800_000_000_000), ("SDC", 3_900_000_000_000))


def test_samsungs_capex_plan_headline_and_tier():
    story = _story(SAMSUNG, PLAN, X.SAMSUNG_2026_CAPEX_PLAN)
    assert story.headline == (
        "Samsung Electronics — 2026 facility investment plan of about ₩84.4tn (DS ₩76.8tn, SDC ₩3.9tn)"
    )
    # Tiered like a facility investment: the document type's tier with
    # the amount read. The plan prints no share of equity; none is computed.
    assert event_tier(story) is H


def test_a_plan_without_an_amount_is_early():
    text = X.SAMSUNG_2026_CAPEX_PLAN.replace("약 84.4조원 - DS: 76.8조원 - SDC: 3.9조원", "-")
    assert V.parse_business_plan(text) is None
    story = _story(SAMSUNG, PLAN, text)
    assert story.headline == "Samsung Electronics — Forward-Looking Business Plan"
    assert story.materiality_tier is E


def test_a_plan_waits_for_its_document():
    pending = FilingDocumentContext(document_status=DOCUMENT_PENDING, awaiting_since="2026-12-15T23:00:00+00:00")
    assert document_hold_decision(_dart(SAMSUNG, PLAN), _rules(PLAN), pending, now=NOW) == (True, HELD_AWAITING_DOCUMENT)


# ============================================================
# 5. Forecasts
# ============================================================

# CONSTRUCTED: no forecast excerpt is stored in production. Built to the
# shape the batch 2 backtest described for ISC and FADU (단위: 억원, a year
# column, 매출액 and 영업이익 rows), with FADU's figures as the user quoted
# them. The parser's column contract is checked on every filing, so a
# real form that differs yields no figures, not wrong ones.
def _forecast(rows: str, header: str = "2026년") -> str:
    return (
        "파두/연결재무제표기준영업실적등에대한전망(공정공시)/연결재무제표기준영업실적등에대한전망(공정공시) "
        "※ 동 정보는 확정치가 아닌 전망치로서 실제 결과와 다를 수 있음 1. 전망내용 (단위 : 억원) "
        f"구분 {header} {rows} 2. 전망치 산출근거 수주 현황 반영"
    )


def test_fadus_guidance_headline():
    text = _forecast("매출액 4,200 영업이익 850 당기순이익 700")
    facts = V.parse_results_forecast(text)
    assert (facts.amount_won, facts.operating_profit_won, facts.period) == (420_000_000_000, 85_000_000_000, "2026")
    story = _story(FADU, FORECAST, text)
    assert story.headline == "FADU INC. — 2026 guidance: ₩420.0bn revenue, ₩85.0bn operating profit"
    assert story.materiality_tier is E


def test_a_forecast_with_several_years_reads_the_first_only_when_columns_line_up():
    two_years = _forecast("매출액 4,200 5,100 영업이익 850 1,020", header="2026년 2027년")
    assert V.parse_results_forecast(two_years).amount_won == 420_000_000_000
    # Three revenue cells and one operating cell under two year columns:
    # neither row fits the contract, so nothing is read.
    misaligned = _forecast("매출액 4,200 5,100 6,000 영업이익 850", header="2026년 2027년")
    assert V.parse_results_forecast(misaligned) is None


def test_a_forecast_without_a_unit_or_year_is_not_read():
    assert V.parse_results_forecast(_forecast("매출액 4,200").replace("(단위 : 억원)", "")) is None
    assert V.parse_results_forecast(_forecast("매출액 4,200", header="당기")) is None


def test_an_operating_loss_forecast_says_loss():
    story = _story(ISC, FORECAST, _forecast("매출액 1,500 영업이익 -120"))
    assert story.headline == "ISC Co., LTD. — 2026 guidance: ₩150.0bn revenue, ₩12.0bn operating loss"
    assert story.materiality_tier is E


# ============================================================
# 6. Same-day consolidated and standalone results
# ============================================================

STANDALONE_TEXT = X.LG_INNOTEK_RESULTS.replace("연결실적내용", "실적내용")


def _siblings(consolidated_excerpt, standalone_excerpt, *, consolidated_pending=False):
    consolidated = _dart(SANIL, RESULTS, "20261104000001", "2026-11-04")
    standalone = _dart(SANIL, STANDALONE_RESULTS, "20261104000002", "2026-11-04")
    documents = {
        story_id_for(consolidated): FilingDocumentContext(
            excerpt=consolidated_excerpt,
            document_status=DOCUMENT_PENDING if consolidated_pending else None,
            awaiting_since="2026-12-15T23:00:00+00:00",
        ),
        story_id_for(standalone): FilingDocumentContext(excerpt=standalone_excerpt),
    }
    projection = project_filing_signals_with_report(
        ((consolidated, _rules(RESULTS)), (standalone, _rules(STANDALONE_RESULTS))),
        retrieved_at=NOW, documents_by_story_id=documents,
    )
    return consolidated, standalone, projection


def test_both_with_figures_publishes_the_consolidated_only():
    consolidated, standalone, projection = _siblings(X.LG_INNOTEK_RESULTS, STANDALONE_TEXT)
    assert [s.id for s in projection.stories] == [story_id_for(consolidated)]
    assert event_tier(projection.stories[0]) is H
    assert projection.withheld == {story_id_for(standalone): RESULTS_SIBLING_STANDALONE}


def test_the_standalone_waits_while_the_consolidated_document_is_unread():
    """Stories are insert-only: a standalone card published first would
    stay beside the consolidated one for good."""
    consolidated, standalone, projection = _siblings(None, STANDALONE_TEXT, consolidated_pending=True)
    assert projection.stories == ()
    assert projection.withheld == {
        story_id_for(consolidated): HELD_AWAITING_DOCUMENT,
        story_id_for(standalone): RESULTS_SIBLING_AWAITING_CONSOLIDATED,
    }


def test_a_standalone_alone_on_its_day_publishes():
    standalone = _dart(SANIL, STANDALONE_RESULTS, "20261104000002", "2026-11-04")
    assert results_sibling_decisions([standalone], {story_id_for(standalone): STANDALONE_TEXT}) == {}


# ============================================================
# 7. Amendments
# ============================================================

@pytest.mark.parametrize("stock_code, excerpt, headline", [
    (UNITEST, X.UNITEST_AMOUNT_CUT, "UniTest Inc. — contract amended to ₩9.0bn (from ₩26.9bn)"),
    (LS_ELECTRIC, X.LS_ELECTRIC_AMOUNT_RAISED, "LS ELECTRIC CO., LTD — contract amended to ₩189.2bn (from ₩170.3bn)"),
    (HANWHA_SYSTEMS, X.HANWHA_SYSTEMS_PAIRED_CELLS,
     "HANWHA SYSTEMS Co., Ltd. — contract amended to ₩670.0bn (from ₩650.5bn)"),
    (DOOSAN_ENERBILITY, X.DOOSAN_AMOUNT_DISCLOSED, "DOOSAN ENERBILITY CO., LTD. — contract value disclosed: ₩1.2tn"),
    # KOSDAQ grouped cells (labels first, then the before cells, then the
    # after cells): read since 2027-01-01; Background before.
    (SATREC, X.SATREC_GROUPED_CELLS, "Satrec Initiative Co., Ltd. — contract amended to ₩11.9bn (from ₩11.5bn)"),
])
def test_an_amended_amount_is_early_with_what_changed(stock_code, excerpt, headline):
    story = _story(stock_code, AMENDED_CONTRACT, excerpt)
    assert story.headline == headline
    assert story.materiality_tier is E


@pytest.mark.parametrize("stock_code, excerpt", [
    (HANWHA_AERO, X.HANWHA_AEROSPACE_DEADLINE_EXTENDED),   # disclosure deadline only
    (KAI, X.KAI_END_DATE_ONLY),                            # end date only
    (LS_CORP, X.LS_CONTRACT_NAME_REVEALED),                # contract name, not a counterparty
])
def test_any_other_amendment_is_background(stock_code, excerpt):
    assert V.parse_contract_amendment(excerpt) is None
    story = _story(stock_code, AMENDED_CONTRACT, excerpt)
    assert story.headline.endswith(" — Supply or Sales Contract (correction)")
    assert not contains_hangul(story.headline)
    assert story.materiality_tier is B


def test_the_restated_form_below_the_correction_is_never_read_as_a_change():
    # KAI's notice restates 계약금액(원) 345,421,500,000 below the table.
    assert "345,421,500,000" in X.KAI_END_DATE_ONLY
    assert V.parse_contract_amendment(X.KAI_END_DATE_ONLY) is None


# CONSTRUCTED: Gaonchips' notice is not in production. KAI's real
# correction notice with its changed item replaced by a counterparty
# going from "-" to a name — the case the backtest showed.
GAONCHIPS_COUNTERPARTY = X.KAI_END_DATE_ONLY.replace(
    "정정사항 정정항목 정정전 정정후 5. 계약기간 - 종료일 2026-11-23 -",
    "정정사항 정정항목 정정전 정정후 3. 계약상대 - FuriosaAI",
)


def test_a_newly_named_counterparty_is_early():
    story = _story(GAONCHIPS, AMENDED_CONTRACT, GAONCHIPS_COUNTERPARTY)
    assert story.headline == "GAONCHIPS CO., LTD. — counterparty disclosed: FuriosaAI"
    assert story.materiality_tier is E


def test_a_counterparty_still_withheld_is_not_disclosed():
    text = GAONCHIPS_COUNTERPARTY.replace("- FuriosaAI", "- 비밀유지 요청에 따라 공시유보")
    assert V.parse_contract_amendment(text) is None


def test_an_amendment_of_anything_but_a_contract_is_background():
    for title in ("[기재정정]" + RESULTS, "[기재정정]" + ACQUISITION, "[기재정정]신규시설투자등"):
        story = _story(SAMSUNG, title, X.UNITEST_AMOUNT_CUT)
        assert story.materiality_tier is B, title


def test_categories_cover_every_new_template():
    for category in ("equity_or_jv_investment", "guidance", "results_forecast", "supply_or_sales_contract"):
        assert category in FILING_CATEGORY_TIERS


# ============================================================
# Real forms from the Korea batch 2 --all-tracked backtest (2026-12-15)
# ============================================================

def test_iscs_real_forecast_form_is_read():
    # Year columns print as "2026 사업연도", with "-" for 2027 and 2028.
    story = _story(ISC, FORECAST, X.ISC_FORECAST)
    assert story.headline.endswith("— 2026 guidance: ₩305.0bn revenue, ₩100.0bn operating profit")
    assert story.materiality_tier is E


def test_fadus_real_forecast_form_is_read():
    story = _story(FADU, FORECAST, X.FADU_FORECAST)
    assert story.headline == "FADU INC. — 2026 guidance: ₩420.0bn revenue, ₩85.0bn operating profit"
    assert story.materiality_tier is E


def test_a_grouped_cell_correction_never_publishes_a_field_label_as_counterparty():
    # Gaonchips' real notice groups its cells by column, so the text after
    # "계약상대방 -" is the next label ("최근 매출액(원)"), not a name. Since
    # 2027-01-01 the grouped reader takes the name from the after-cells
    # instead; a label is still never published.
    facts = V.parse_contract_amendment(X.GAONCHIPS_COUNTERPARTY_GROUPED)
    assert facts.counterparty == "주식회사 퓨리오사에이아이"
    story = _story(GAONCHIPS, AMENDED_CONTRACT, X.GAONCHIPS_COUNTERPARTY_GROUPED)
    assert "매출액" not in story.headline and "주요사업" not in story.headline
    assert story.headline == "GAONCHIPS CO., LTD. — counterparty disclosed: 주식회사 퓨리오사에이아이 (as filed)"
    assert story.materiality_tier is E
