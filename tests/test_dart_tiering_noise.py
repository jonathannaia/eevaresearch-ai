"""DART tiering after the 90-day backtest of the 44 Korea-expansion
issuers (scripts/backtest_dart_tiers.py), which put 121 filings at High.

One test group per rule, and every report name below is one the
backtest returned from OpenDART, spelled and spaced as DART spells it.
The supply-contract texts are the KOSDAQ filings the parser missed,
cut to the part the 600-character excerpt holds."""
from __future__ import annotations

import pytest

from src.data_access.daily_news import dart_structured_fields as D
from src.data_access.daily_news.dart_filing_candidate_adapter import map_dart_filing_to_candidate
from src.data_access.daily_news.filing_signal_bridge import (
    SUBSIDIARY_COPY_DUPLICATE,
    SUBSIDIARY_COPY_HELD,
    FilingDocumentContext,
    build_filing_signal_story,
    named_subsidiary,
    project_filing_signals,
    story_id_for,
    subsidiary_copy_decisions,
)
from src.data_access.daily_news.filing_signal_tiers import (
    FILING_CATEGORY_TIERS,
    SUBSIDIARY_CARD_LABEL,
    is_dart_subsidiary_filing,
    tier_for_amendment,
)
from src.data_access.dart import dart_rules
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import FilingEvent
from tests.filing_tier_helpers import event_tier

H = NewsMaterialityTier.HIGH_SIGNAL
E = NewsMaterialityTier.WATCHLIST
B = NewsMaterialityTier.BACKGROUND
NOW = "2026-12-15T00:00:00+00:00"

# KRX code -> (DART corp name), the tracked issuers the fixtures use.
LS_CORP, LS_ELECTRIC, SKC, ISC, TAIHAN = "006260", "010120", "011790", "095340", "001440"
NEXTIN, TECHWING, TES, EXICON, UNITEST = "348210", "089030", "095610", "092870", "086390"
KOREA_CIRCUIT, SAMSUNG = "007810", "005930"


def _dart(stock_code: str, report_nm: str, rcept_no: str, rcept_dt: str, corp_name: str = "") -> FilingEvent:
    return FilingEvent(
        rcept_no=rcept_no, corp_code=f"C{stock_code}", corp_name=corp_name or stock_code,
        stock_code=stock_code, report_nm=report_nm, pblntf_ty="B", rcept_dt=rcept_dt,
        flr_nm=corp_name or stock_code, source_name="OpenDART / DART",
        source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}", retrieved_at=NOW,
    )


def _categories(report_nm: str) -> set[str]:
    evaluation = dart_rules.evaluate_report_name(report_nm)
    return {rule.split(":", 1)[0] for rule in evaluation.matched_rules if ":" in rule}


def _story(filing: FilingEvent, excerpt: str | None = None):
    rules = dart_rules.evaluate_report_name(filing.report_nm).matched_rules
    return build_filing_signal_story(filing, matched_rules=rules, retrieved_at=NOW, excerpt=excerpt)


def _tier(report_nm: str, excerpt: str | None = None):
    story = _story(_dart(TAIHAN, report_nm, "20261001000001", "2026-10-01"), excerpt)
    return event_tier(story) if story is not None else None


# --- 1. quarterly / semi-annual reports: Early; annual stays High -------

@pytest.mark.parametrize("report_nm", ["분기보고서 (2026.09)", "반기보고서 (2026.06)"])
def test_quarterly_and_semi_annual_reports_are_early(report_nm):
    assert _categories(report_nm) == {"interim_report"}
    assert _tier(report_nm) is E


def test_the_annual_report_keeps_a_high_category_but_its_card_is_early():
    # Its category stays High. Its card is the document type alone, and
    # since 2026-12-16 no DART card is High without filed figures in its
    # headline (filing_signal_tiers.tier_with_figures_invariant).
    assert _categories("사업보고서 (2025.12)") == {"earnings"}
    assert FILING_CATEGORY_TIERS["earnings"] is H
    assert _tier("사업보고서 (2025.12)") is E


def test_an_amended_semi_annual_report_is_background():
    # DART amendments are Background unless a contract change is read.
    assert _tier("[기재정정]반기보고서 (2026.06)") is B


# --- 2. results-date notices: Background ------------------------------

@pytest.mark.parametrize("report_nm", ["결산실적공시예고(안내공시)", "결산실적공시예고"])
def test_a_results_date_notice_is_background(report_nm):
    assert _categories(report_nm) == {"results_date_notice"}
    assert _tier(report_nm) is B


def test_the_results_themselves_stay_high_with_their_figures():
    # Korea batch 2 (2026-12-16): High needs the filing's own figures. The
    # real LG Innotek excerpt yields them; without a document the same
    # filing is Early (tests/test_dart_headline_gaps.py).
    from tests.dart_real_excerpts import LG_INNOTEK_RESULTS

    report_nm = "연결재무제표기준영업(잠정)실적(공정공시)"
    assert _categories(report_nm) == {"earnings"}
    assert _tier(report_nm, LG_INNOTEK_RESULTS) is H
    assert _tier(report_nm) is E


def test_a_forecast_is_its_own_category_and_early_without_figures():
    report_nm = "연결재무제표기준영업실적등에대한전망(공정공시)"
    assert _categories(report_nm) == {"results_forecast"}
    assert _tier(report_nm) is E


def test_an_amendment_never_lifts_a_background_document_to_early():
    assert tier_for_amendment("results_date_notice", "[기재정정]결산실적공시예고") is B


# --- 3. securities-issuance results report: not earnings, Background ---

def test_the_issuance_results_report_is_not_earnings():
    """It matched `earnings` on 실적 (results), which here means the
    results of a securities issuance."""
    assert _categories("증권발행실적보고서") == {"securities_issuance_report"}
    assert _tier("증권발행실적보고서") is B


# --- 5. debt-securities registrations and bonus issues: Early -----------

@pytest.mark.parametrize("report_nm, tier", [
    ("[발행조건확정]증권신고서(채무증권)", E),
    ("증권신고서(채무증권)", E),
    ("[기재정정]증권신고서(채무증권)", B),
])
def test_a_debt_securities_registration_is_early(report_nm, tier):
    assert _categories(report_nm) == {"debt_securities_registration"}
    assert _tier(report_nm) is tier


def test_an_equity_registration_stays_financing_and_is_early_without_figures():
    assert _categories("증권신고서(지분증권)") == {"financing"}
    assert FILING_CATEGORY_TIERS["financing"] is H
    assert _tier("증권신고서(지분증권)") is E


@pytest.mark.parametrize("report_nm, tier", [
    ("주요사항보고서(무상증자결정)", E), ("[기재정정]주요사항보고서(무상증자결정)", B),
])
def test_a_bonus_issue_is_early(report_nm, tier):
    assert _categories(report_nm) == {"bonus_issue"}
    assert _tier(report_nm) is tier


def test_a_rights_and_bonus_issue_stays_financing():
    assert _categories("주요사항보고서(유무상증자결정)") == {"financing"}
    assert _tier("주요사항보고서(유무상증자결정)") is E


@pytest.mark.parametrize("category", [
    "interim_report", "results_date_notice", "securities_issuance_report",
    "debt_securities_registration", "bonus_issue", "results_forecast",
])
def test_every_new_category_reaches_the_bridge(category):
    assert category in FILING_CATEGORY_TIERS
    assert category in dart_rules.KOREAN_KEYWORD_LEXICON


def test_rules_carry_a_new_lexicon_version():
    assert dart_rules.LEXICON_VERSION != "v1"


# --- 4. a parent's filing about a subsidiary ----------------------------

SUBSIDIARY_TITLES = [
    "유무상증자결정(종속회사의주요경영사항)",
    "단일판매ㆍ공급계약체결(자회사의 주요경영사항)",
    "[기재정정]단일판매ㆍ공급계약체결(자회사의 주요경영사항)",
    "타법인주식및출자증권취득결정(자회사의 주요경영사항)",
    "타법인주식및출자증권취득결정(자율공시)(종속회사의주요경영사항)",
    "유상증자또는주식관련사채등의발행결과(자율공시)(자회사의 주요경영사항)",
]


@pytest.mark.parametrize("report_nm", SUBSIDIARY_TITLES)
def test_a_subsidiary_filing_is_early_and_labelled(report_nm):
    assert is_dart_subsidiary_filing(report_nm)
    story = _story(_dart(LS_CORP, report_nm, "20261001000001", "2026-10-01"))
    assert story is not None
    # An amended copy is an amendment first: Background.
    assert story.materiality_tier is (B if "[기재정정]" in report_nm else E)
    assert f"filing_label:{SUBSIDIARY_CARD_LABEL}" in story.materiality_reasons


def test_the_parents_own_filing_is_not_a_subsidiary_filing():
    assert not is_dart_subsidiary_filing("단일판매ㆍ공급계약체결")
    assert not is_dart_subsidiary_filing("타법인주식및출자증권취득결정")


@pytest.mark.parametrize("excerpt, name", [
    ("자회사인 엘에스일렉트릭 주식회사 의 주요경영사항신고 1. 판매ㆍ공급계약 구분", "엘에스일렉트릭 주식회사"),
    ("종속회사인 엘에스메탈(주) 의 주요경영사항 신고 1.", "엘에스메탈(주)"),
    ("자회사인 LS전선㈜ 의 주요경영사항신고", "LS전선㈜"),
    ("종속회사인 Samsung Electronics America, Inc. 의 주요경영사항 신고", "Samsung Electronics America, Inc."),
])
def test_the_named_subsidiary_is_read_from_the_filing(excerpt, name):
    assert named_subsidiary(excerpt) == name


LS_CORP_COPY = (
    "단일판매ㆍ공급계약체결(자회사의 주요경영사항) 자회사인 엘에스일렉트릭 주식회사 의 주요경영사항신고 "
    "1. 판매ㆍ공급계약 구분 공사수주 - 체결계약명 초고압 변압기 공급계약 2. 계약내역 계약금액(원) "
    "181,229,274,677 최근매출액(원) 4,520,000,000,000 매출액대비(%) 4.0"
)
LS_ELECTRIC_OWN = (
    "단일판매ㆍ공급계약체결 1. 판매ㆍ공급계약 구분 공사수주 - 체결계약명 초고압 변압기 공급계약 "
    "2. 계약내역 계약금액(원) 181,229,274,677 최근매출액(원) 4,520,000,000,000 매출액대비(%) 4.0"
)
SUPPLY_COPY = "단일판매ㆍ공급계약체결(자회사의 주요경영사항)"


def _decide(filings, excerpts, now=NOW):
    return subsidiary_copy_decisions(filings, {story_id_for(f): t for f, t in zip(filings, excerpts)}, now=now)


def test_ls_corps_copy_of_ls_electrics_contract_is_not_published_twice():
    copy = _dart(LS_CORP, SUPPLY_COPY, "20261001000010", "2026-10-01", "LS")
    own = _dart(LS_ELECTRIC, "단일판매ㆍ공급계약체결", "20261001000011", "2026-10-01", "엘에스일렉트릭")
    assert _decide([copy, own], [LS_CORP_COPY, LS_ELECTRIC_OWN]) == {story_id_for(copy): SUBSIDIARY_COPY_DUPLICATE}

    stories = project_filing_signals(
        tuple((f, dart_rules.evaluate_report_name(f.report_nm).matched_rules) for f in (copy, own)),
        retrieved_at=NOW,
        documents_by_story_id={
            story_id_for(copy): FilingDocumentContext(excerpt=LS_CORP_COPY),
            story_id_for(own): FilingDocumentContext(excerpt=LS_ELECTRIC_OWN),
        },
    )
    assert [s.id for s in stories] == [story_id_for(own)]
    assert event_tier(stories[0]) is H


def test_skcs_copy_of_iscs_acquisition_is_matched_on_the_figure():
    """SKC names ISC as "(주)아이에스시"; DART's own name for ISC is
    "ISC". The same 취득금액 on both documents decides it."""
    title = "타법인주식및출자증권취득결정"
    copy = _dart(SKC, title + "(자회사의 주요경영사항)", "20260928000020", "2026-09-28", "SKC")
    own = _dart(ISC, title, "20260928000021", "2026-09-28", "아이에스시")
    copy_text = "자회사인 (주)아이에스시 의 주요경영사항신고 1. 발행회사 ... 2. 취득내역 취득금액(원) 29,744,000,000"
    own_text = "타법인주식및출자증권취득결정 1. 발행회사 ... 2. 취득내역 취득금액(원) 29,744,000,000"
    assert _decide([copy, own], [copy_text, own_text]) == {story_id_for(copy): SUBSIDIARY_COPY_DUPLICATE}


def test_a_copy_about_an_untracked_subsidiary_is_published_at_early():
    """Korea Circuit's copy for 인터플렉스, which is not tracked."""
    copy = _dart(
        KOREA_CIRCUIT, "타법인주식및출자증권취득결정(자율공시)(종속회사의주요경영사항)",
        "20261015000030", "2026-10-15", "코리아써키트",
    )
    text = "종속회사인 주식회사 인터플렉스 의 주요경영사항 신고 취득금액(원) 12,000,000,000"
    assert _decide([copy], [text]) == {}
    assert _story(copy, text).materiality_tier is E


def test_a_copy_naming_a_tracked_subsidiary_waits_for_the_subsidiarys_own_filing():
    """The two issuers are scanned separately. Published one tick early,
    the copy would stay published."""
    copy = _dart(LS_CORP, SUPPLY_COPY, "20261213000040", "2026-12-13", "LS")
    assert _decide([copy], [LS_CORP_COPY]) == {story_id_for(copy): SUBSIDIARY_COPY_HELD}


def test_after_the_wait_the_copy_is_published_at_early():
    copy = _dart(LS_CORP, SUPPLY_COPY, "20261201000041", "2026-12-01", "LS")
    assert _decide([copy], [LS_CORP_COPY]) == {}


def test_a_copy_whose_document_is_unread_is_held_while_a_same_titled_filing_exists():
    copy = _dart(LS_CORP, SUPPLY_COPY, "20261001000050", "2026-10-01", "LS")
    own = _dart(LS_ELECTRIC, "단일판매ㆍ공급계약체결", "20261001000051", "2026-10-01")
    assert _decide([copy, own], [None, LS_ELECTRIC_OWN]) == {story_id_for(copy): SUBSIDIARY_COPY_HELD}


def test_a_different_event_by_the_subsidiary_is_not_a_match():
    """Same issuers, same day, different figures and no named match."""
    copy = _dart(SKC, "타법인주식및출자증권취득결정(자회사의 주요경영사항)", "20260928000060", "2026-09-28")
    own = _dart(ISC, "타법인주식및출자증권취득결정", "20260928000061", "2026-09-28")
    assert _decide(
        [copy, own],
        ["자회사인 에스케이넥실리스 의 주요경영사항신고 취득금액(원) 50,000,000,000",
         "타법인주식및출자증권취득결정 취득금액(원) 29,744,000,000"],
    ) == {}


def test_filings_far_apart_are_not_the_same_event():
    copy = _dart(LS_CORP, SUPPLY_COPY, "20261001000070", "2026-10-01")
    own = _dart(LS_ELECTRIC, "단일판매ㆍ공급계약체결", "20261020000071", "2026-10-20")
    assert _decide([copy, own], [LS_CORP_COPY.replace("엘에스일렉트릭 주식회사", "엘에스메탈(주)"), LS_ELECTRIC_OWN]) == {}


# --- 6. the KOSDAQ supply-contract form ---------------------------------

TECHWING_TEXT = (
    "단일판매ㆍ공급계약 체결(자율공시) 1. 판매ㆍ공급계약 내용 HBM 검사장비 공급계약 체결 2. 계약내역 "
    "조건부 계약여부 미해당 확정 계약금액 8,580,000,000 조건부 계약금액 - 계약금액 총액(원) 8,580,000,000 "
    "최근 매출액(원) 159,128,398,402 매출액 대비(%) 5.39 3. 계약상대방 삼성전자 주식회사 - 최근 매출액(원) "
    "333,605,938,000,000 - 주요사업 메모리 반도체 생산, 판매 업체 - 회사와의 관계 - - 회사와 최근 3년간 "
    "동종계약 이행여부 해당 4. 판매ㆍ공급지역 한국 5. 계약기간 시작일 2026-12-03 종료일 2027-10-30 6. 주요"
)


def _kosdaq(detail: str, amount: str, revenue: str, ratio: str, counterparty: str, region: str) -> str:
    return (
        f"단일판매ㆍ공급계약 체결 1. 판매ㆍ공급계약 내용 {detail} 2. 계약내역 조건부 계약여부 미해당 "
        f"확정 계약금액 {amount} 조건부 계약금액 - 계약금액 총액(원) {amount} 최근 매출액(원) {revenue} "
        f"매출액 대비(%) {ratio} 3. 계약상대방 {counterparty} - 최근 매출액(원) - - 주요사업 반도체 "
        f"- 회사와의 관계 - 4. 판매ㆍ공급지역 {region} 5. 계약기간 시작일 2026-11-11 종료일 2027-10-04"
    )


KOSDAQ_CONTRACTS = [
    # (issuer, report name, text, amount, %, counterparty as shown)
    (TECHWING, "단일판매ㆍ공급계약체결(자율공시)", TECHWING_TEXT, 8_580_000_000, "5.39", "Samsung Electronics"),
    (TES, "단일판매ㆍ공급계약체결",
     _kosdaq("반도체 장비 공급계약", "48,080,000,000", "351,200,000,000", "13.69", "SK하이닉스", "대한민국"),
     48_080_000_000, "13.69", "SK Hynix"),
    (NEXTIN, "단일판매ㆍ공급계약체결",
     _kosdaq("Wafer Inspection System 공급계약", "25,440,000,000", "66,900,000,000", "38.02", "SK하이닉스", "대한민국"),
     25_440_000_000, "38.02", "SK Hynix"),
    (EXICON, "단일판매ㆍ공급계약체결",
     _kosdaq("메모리 테스터 공급", "8,037,400,000", "65,880,000,000", "12.2", "삼성전자", "대한민국"),
     8_037_400_000, "12.2", "Samsung Electronics"),
    (UNITEST, "단일판매ㆍ공급계약체결",
     _kosdaq("반도체 테스트장비 공급", "12,307,107,208", "110,182,000,000", "11.17",
             "Micron Semiconductor Technology India", "인도"),
     12_307_107_208, "11.17", "Micron Semiconductor Technology India"),
]


@pytest.mark.parametrize("issuer, report_nm, text, amount, ratio, counterparty", KOSDAQ_CONTRACTS)
def test_kosdaq_contracts_are_parsed_and_stay_high(issuer, report_nm, text, amount, ratio, counterparty):
    facts = D.parse_structured_fields(text)
    assert facts is not None and facts.template == D.SUPPLY_CONTRACT
    assert facts.amount_won == amount
    assert str(facts.ratio_percent) == ratio

    filing = _dart(issuer, report_nm, "20261204900141", "2026-12-04")
    assert map_dart_filing_to_candidate(filing, include_amendments=True) is not None
    story = _story(filing, text)
    assert event_tier(story) is H
    assert counterparty in story.headline
    assert f"{ratio}% of recent revenue" in story.headline
    assert "supply contract" in story.headline


def test_the_counterpartys_own_revenue_is_never_read_as_the_filers():
    """Samsung Electronics' ₩333.6tn follows its name on the form."""
    facts = D.parse_structured_fields(TECHWING_TEXT)
    assert facts.counterparty == "삼성전자 주식회사"
    assert facts.detail == "HBM 검사장비 공급계약 체결"
    assert facts.region == "한국"
    assert (facts.start_date, facts.end_date) == ("2026-12-03", "2027-10-30")
    assert "333,605,938,000,000" not in _story(_dart(TECHWING, "단일판매ㆍ공급계약체결", "1", "2026-12-04"), TECHWING_TEXT).headline


def test_the_techwing_headline():
    story = _story(_dart(TECHWING, "단일판매ㆍ공급계약체결(자율공시)", "20261204900141", "2026-12-04"), TECHWING_TEXT)
    assert story.headline.endswith("₩8.6bn supply contract with Samsung Electronics (5.39% of recent revenue)")


def test_a_latin_counterparty_keeps_its_own_brackets():
    """Techwing's Micron contract: "(SEZ Unit)" qualifies the name, it
    is not an English rendering of a Korean one."""
    name = "Micron Semiconductor Technology India Private Limited(SEZ Unit)"
    assert D.counterparty_for_display(name) == D.CounterpartyName(name, as_filed=False)


def test_a_korean_counterparty_with_its_english_in_brackets_still_shows_the_english():
    shown = D.counterparty_for_display("크로아티아 국방부 (The Ministry of Defence of the Republic of Croatia)")
    assert shown == D.CounterpartyName("The Ministry of Defence of the Republic of Croatia", as_filed=False)


@pytest.mark.parametrize("filed", ["삼성전자 주식회사", "삼성전자(주)", "삼성전자㈜", "삼성전자"])
def test_a_tracked_counterparty_is_found_whatever_legal_form_is_printed(filed):
    assert D.counterparty_for_display(filed) == D.CounterpartyName("Samsung Electronics", as_filed=False)


def test_the_kospi_form_is_unchanged():
    text = (
        "단일판매ㆍ공급계약체결 1. 판매ㆍ공급계약 구분 공사수주 - 체결계약명 초고압 변압기 공급계약 "
        "2. 계약내역 계약금액(원) 181,229,274,677 최근매출액(원) 4,520,000,000,000 매출액대비(%) 4.0"
    )
    facts = D.parse_structured_fields(text)
    assert facts.template == D.SUPPLY_CONTRACT
    assert facts.amount_won == 181_229_274_677


# --- EDGAR and EDINET are not touched -----------------------------------

def test_edgar_and_edinet_tiers_are_unchanged():
    pinned = {
        "governance_or_management_change": H, "material_agreement": H, "earnings_or_results": H,
        "acquisition_or_disposition": H, "financing_or_debt": H, "unregistered_equity_sale": E,
        "extraordinary_report": H, "annual_securities_report": H, "semi_annual_report": H,
        "securities_registration": H,
    }
    assert {k: FILING_CATEGORY_TIERS[k] for k in pinned} == pinned


def test_an_edgar_amendment_is_still_early():
    assert tier_for_amendment("earnings_or_results", "10-Q/A") is E
