"""DART headline and tier gaps found by the Korea batch 2 backtest
(2026-12-16): eight of its 35 High cards failed the strict bar.

  1. A counterparty field holding a confidentiality sentence went into
     the headline (Sanil Electric, three times).
  2. Results filings whose figures were not read published as High with
     the bare document type (TCK, Sanil, Solus, FADU), and a forecast
     rode along under `earnings`.
  3. A derivatives trading loss had no headline and no threshold
     (ADTechnology).
  4. Supply contracts of ₩2.3bn-₩4.5bn were High on share of revenue
     alone (Contec, Openedges, ROBOTIS).

Every excerpt below is a real filing from tests/dart_real_excerpts.py.
Where a test changes one field of a real filing to reach a case no
stored filing shows (a different amount, a different heading), the
change is named on the line that makes it."""
from __future__ import annotations

import re

import pytest

from src.data_access.daily_news import dart_structured_fields as D
from src.data_access.daily_news.filing_signal_bridge import (
    DOCUMENT_FAILED,
    DOCUMENT_PENDING,
    FALLBACK_WAIT_EXPIRED,
    HELD_AWAITING_DOCUMENT,
    RESULTS_SIBLING_STANDALONE,
    RESULTS_SIBLING_WITHOUT_FIGURES,
    FilingDocumentContext,
    build_filing_signal_story,
    document_hold_decision,
    project_filing_signals_with_report,
    results_sibling_decisions,
    story_id_for,
)
from src.data_access.daily_news.filing_signal_tiers import (
    DERIVATIVES_LOSS_HIGH_PERCENT_OF_EQUITY,
    SUPPLY_CONTRACT_HIGH_FLOOR_WON,
    dart_title_requires_figures,
    tier_with_figures_invariant,
)
from src.data_access.dart import dart_rules
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import FilingEvent
from tests import dart_real_excerpts as X
from tests.filing_tier_helpers import event_tier

H = NewsMaterialityTier.HIGH_SIGNAL
E = NewsMaterialityTier.WATCHLIST
NOW = "2026-12-16T00:00:00+00:00"

SAMSUNG, SK_HYNIX, HANWHA_AERO, KAI, LG_INNOTEK = "005930", "000660", "012450", "047810", "011070"
EXICON, DOOSAN_ENERBILITY = "092870", "034020"
SANIL, TCK, ADTECH, CONTEC, OPENEDGES, ROBOTIS = "062040", "064760", "200710", "451760", "394280", "108490"

RESULTS_TITLE = "연결재무제표기준영업(잠정)실적(공정공시)"
SEPARATE_RESULTS_TITLE = "영업(잠정)실적(공정공시)"
FORECAST_TITLE = "연결재무제표기준영업실적등에대한전망(공정공시)"
DERIVATIVES_TITLE = "파생상품거래손실발생"
CONTRACT_TITLE = "단일판매ㆍ공급계약체결"
_HANGUL = re.compile(r"[가-힣]")


def _dart(stock_code: str, report_nm: str, rcept_no: str = "20261104000001", rcept_dt: str = "2026-11-04") -> FilingEvent:
    return FilingEvent(
        rcept_no=rcept_no, corp_code=f"C{stock_code}", corp_name=stock_code, stock_code=stock_code,
        report_nm=report_nm, pblntf_ty="", rcept_dt=rcept_dt, flr_nm=stock_code,
        source_name="OpenDART / DART",
        source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}", retrieved_at=NOW,
    )


def _rules(report_nm: str) -> tuple[str, ...]:
    return dart_rules.evaluate_report_name(report_nm).matched_rules


def _story(stock_code: str, report_nm: str, excerpt: str | None, rcept_no: str = "20261104000001"):
    filing = _dart(stock_code, report_nm, rcept_no)
    return build_filing_signal_story(filing, matched_rules=_rules(report_nm), retrieved_at=NOW, excerpt=excerpt)


# --- 1. a withheld counterparty is never free text in a headline ---------

# Doosan Enerbility's real 2026-11-30 KOSPI contract (rcept 20261130800764,
# verbatim through section 8), with its counterparty
# field (한국남부발전(주)) replaced by the confidentiality sentence Sanil
# Electric's three contracts carried. Only that sentence is Sanil's:
# its full excerpts were not available to this change.
DOOSAN_CONTRACT = (
    "두산에너빌리티/단일판매ㆍ공급계약체결/(2026.11.30)단일판매ㆍ공급계약체결 단일판매ㆍ공급계약 체결 "
    "1. 판매ㆍ공급계약 구분 공사수주 - 체결계약명 고양창릉복합 발전소 일괄 설치조건부 구매 2. 계약내역 "
    "계약금액(원) 541,818,181,819 최근매출액(원) 17,057,876,465,803 매출액대비(%) 3.17 대규모법인여부 해당 "
    "3. 계약상대 한국남부발전(주) - 회사와의 관계 - 4. 판매ㆍ공급지역 경기도 고양시 5. 계약기간 시작일 "
    "2027-01-02 종료일 2029-12-31 6. 주요 계약조건 계약금ㆍ선급금 유무 유 대금지급 조건 등 공정률 및 "
    "납품실적에 따라 기성지급 7. 계약(수주)일자 2026-11-30 8. 공시유보 관련내용 유보사유 - 유보기한 -"
)
WITHHELD_COUNTERPARTY_CONTRACT = DOOSAN_CONTRACT.replace(
    "3. 계약상대 한국남부발전(주) -",
    f"3. 계약상대 계약상대방과의 {X.SANIL_WITHHELD_COUNTERPARTY_SENTENCE}. -",
)


def test_a_confidentiality_sentence_is_a_withheld_counterparty():
    facts = D.parse_structured_fields(WITHHELD_COUNTERPARTY_CONTRACT)
    assert facts.counterparty is None
    assert "counterparty" in facts.withheld
    # The figures around it are still read.
    assert facts.amount_won == 541_818_181_819
    assert str(facts.ratio_percent) == "3.17"


def test_the_headline_says_undisclosed_and_carries_none_of_the_sentence():
    story = _story(SANIL, CONTRACT_TITLE, WITHHELD_COUNTERPARTY_CONTRACT)
    assert story.headline == (
        "SANIL ELECTRIC CO., LTD — ₩541.8bn supply contract with an undisclosed counterparty "
        "(3.17% of recent revenue)"
    )
    assert not _HANGUL.search(story.headline)
    assert event_tier(story) is H


@pytest.mark.parametrize("marker", ["보안유지", "비밀유지", "공시유보", "유보기한", "비공개", "공개될 예정", "미공개"])
def test_each_confidentiality_marker_withholds_the_counterparty(marker):
    text = DOOSAN_CONTRACT.replace("한국남부발전(주) -", f"{marker} 사유로 기재 생략 -")
    facts = D.parse_structured_fields(text)
    assert facts.counterparty is None and "counterparty" in facts.withheld, marker


def test_a_sentence_that_is_not_a_name_is_never_shown():
    text = DOOSAN_CONTRACT.replace("한국남부발전(주) -", "당사의 주요 고객사이며 상세 내용은 별도로 안내드립니다 -")
    facts = D.parse_structured_fields(text)
    assert facts.counterparty is None
    assert "counterparty" not in facts.withheld
    headline = D.structured_headline("X", facts)
    assert headline == "X — ₩541.8bn supply contract (3.17% of recent revenue)"


def test_confidentiality_elsewhere_in_the_body_does_not_hide_a_named_counterparty():
    """Hanwha Aerospace's real filing says 비공개 in section 9 about its
    contract VALUE; its counterparty is named and stays named."""
    facts = D.parse_structured_fields(X.HANWHA_AEROSPACE_INDRA_CONTRACT)
    assert facts.counterparty == "INDRA SISTEMAS S.A."
    assert "counterparty" not in facts.withheld
    story = _story(HANWHA_AERO, CONTRACT_TITLE, X.HANWHA_AEROSPACE_INDRA_CONTRACT)
    assert story.headline == (
        "Hanwha Aerospace Co., Ltd. — supply contract with INDRA SISTEMAS S.A. (contract value withheld)"
    )


def test_a_real_named_counterparty_is_unchanged():
    facts = D.parse_structured_fields(DOOSAN_CONTRACT)
    assert facts.counterparty == "한국남부발전(주)"
    assert facts.withheld == ()


def test_a_withheld_counterparty_and_no_figures_is_no_headline_at_all():
    """Nothing to say beyond the document type: the fallback stands."""
    text = WITHHELD_COUNTERPARTY_CONTRACT.replace("계약금액(원) 541,818,181,819", "계약금액(원) -").replace(
        "매출액대비(%) 3.17", "매출액대비(%) -")
    facts = D.parse_structured_fields(text)
    assert D.structured_headline("X", facts) is None


# --- 2. results: every unit, and never High without figures ---------------

@pytest.mark.parametrize("excerpt, revenue, operating, headline_tail", [
    # 조원 with decimals: Samsung, 2026-10-08.
    (X.SAMSUNG_RESULTS_TRILLIONS, 195_000_000_000_000, 107_400_000_000_000,
     "₩195.0tn provisional revenue (+126.59% year on year), ₩107.4tn operating profit (+782.50%)"),
    # 억원: Samsung, 2026-10-29.
    (X.SAMSUNG_RESULTS_HUNDRED_MILLIONS, 195_253_200_000_000, 107_440_500_000_000,
     "₩195.3tn provisional revenue (+126.88% year on year), ₩107.4tn operating profit (+783.11%)"),
    # 억원: Hanwha Aerospace, a fall.
    (X.HANWHA_AEROSPACE_RESULTS, 6_094_300_000_000, 452_000_000_000,
     "₩6.1tn provisional revenue (-6.0% year on year), ₩452.0bn operating profit (-46.2%)"),
    # 억원: KAI.
    (X.KAI_RESULTS, 1_064_300_000_000, 79_400_000_000,
     "₩1.1tn provisional revenue (+51.6% year on year), ₩79.4bn operating profit (+31.9%)"),
    # 백만원 printed inside the 구분 header: Wonik IPS.
    (X.WONIK_IPS_RESULTS, 337_787_000_000, 66_654_000_000,
     "₩337.8bn provisional revenue (+25.83% year on year), ₩66.7bn operating profit (+142.03%)"),
])
def test_results_in_every_unit_dart_prints_are_read(excerpt, revenue, operating, headline_tail):
    facts = D.parse_structured_fields(excerpt)
    assert facts.template == D.PROVISIONAL_RESULTS
    assert facts.amount_won == revenue
    assert facts.operating_profit_won == operating
    assert D.structured_headline("X", facts) == f"X — {headline_tail}"


@pytest.mark.parametrize("stock_code, excerpt, company", [
    (SAMSUNG, X.SAMSUNG_RESULTS_TRILLIONS, "Samsung Electronics"),
    (HANWHA_AERO, X.HANWHA_AEROSPACE_RESULTS, "Hanwha Aerospace Co., Ltd."),
    (KAI, X.KAI_RESULTS, "Korea Aerospace Industries, Ltd."),
])
def test_the_production_gap_is_closed_for_the_filings_that_hit_it(stock_code, excerpt, company):
    """On main these real filings parsed to nothing, and the bridge built
    "Earnings or Results Report — 연결재무제표기준영업(잠정)실적(공정공시)"
    at High with the document read."""
    story = _story(stock_code, RESULTS_TITLE, excerpt)
    assert event_tier(story) is H
    assert story.headline.startswith(f"{company} — ₩")
    assert "provisional revenue" in story.headline


def test_the_non_consolidated_form_is_read_like_the_consolidated_one():
    # LG Innotek's real table under the non-consolidated heading
    # (실적내용, not 연결실적내용) and title: the one change to the filing.
    text = X.LG_INNOTEK_RESULTS.replace("연결실적내용", "실적내용")
    facts = D.parse_structured_fields(text)
    assert facts.amount_won == 6_367_124_000_000
    story = _story(TCK, SEPARATE_RESULTS_TITLE, text)
    assert event_tier(story) is H
    assert story.headline.startswith("TOKAI CARBON KOREA CO., LTD — ₩6.4tn provisional revenue")


@pytest.mark.parametrize("report_nm", [RESULTS_TITLE, SEPARATE_RESULTS_TITLE, "연결재무제표 기준 영업(잠정)실적(공정공시)"])
def test_a_results_filing_without_figures_is_early_not_high(report_nm):
    """What TCK, Sanil, Solus and FADU got: the document fetched, nothing
    read, the bare document type at High."""
    unreadable = "x 1. 실적내용 표 형식 미확인"
    for excerpt in (None, unreadable):
        story = _story(TCK, report_nm, excerpt)
        assert story.materiality_tier is E, (report_nm, excerpt)
        # The company and the document type, never the Korean title (2026-12-18).
        assert story.headline == "TOKAI CARBON KOREA CO., LTD — Earnings or Results Report"


def test_after_the_hold_fallback_a_results_filing_is_still_not_high():
    """Production's question: once the 48h hold gives up, the filing is
    published without its document. It is Early, with the document type."""
    filing = _dart(TCK, RESULTS_TITLE)
    rules = _rules(RESULTS_TITLE)
    waited = FilingDocumentContext(document_status=DOCUMENT_PENDING, awaiting_since="2026-12-13T00:00:00+00:00")
    assert document_hold_decision(filing, rules, waited, now=NOW) == (False, FALLBACK_WAIT_EXPIRED)
    projection = project_filing_signals_with_report(
        ((filing, rules),), retrieved_at=NOW, documents_by_story_id={story_id_for(filing): waited},
    )
    (story,) = projection.stories
    assert story.materiality_tier is E
    failed = FilingDocumentContext(document_status=DOCUMENT_FAILED)
    projection = project_filing_signals_with_report(
        ((filing, rules),), retrieved_at=NOW, documents_by_story_id={story_id_for(filing): failed},
    )
    assert projection.stories[0].materiality_tier is E


def test_the_annual_report_is_not_held_but_is_early_without_figures():
    # Not held for figures by title. Its card is the document type, so
    # since 2026-12-16 it is Early (tier_with_figures_invariant).
    assert not dart_title_requires_figures("사업보고서 (2025.12)")
    story = _story(TCK, "사업보고서 (2025.12)", None)
    assert story.materiality_tier is E


def test_an_amended_results_filing_is_background():
    story = _story(SAMSUNG, "[기재정정]" + RESULTS_TITLE, None)
    assert story.materiality_tier is NewsMaterialityTier.BACKGROUND


# --- 2b. the forecast is its own category -----------------------------------

def test_the_forecast_is_not_earnings():
    categories = {r.split(":", 1)[0] for r in _rules(FORECAST_TITLE) if ":" in r}
    assert categories == {"results_forecast"}


def test_a_forecast_without_figures_is_early_under_its_own_label():
    story = _story(SANIL, FORECAST_TITLE, None)
    assert story.materiality_tier is E
    assert story.headline == "SANIL ELECTRIC CO., LTD — Results or Business Forecast"
    assert "filing_event:results_forecast" in story.materiality_reasons
    assert "filing_label:Forecast" in story.materiality_reasons


def test_a_forecast_waits_for_its_document_like_the_results_do():
    filing = _dart(SANIL, FORECAST_TITLE)
    pending = FilingDocumentContext(document_status=DOCUMENT_PENDING, awaiting_since="2026-12-15T23:00:00+00:00")
    assert document_hold_decision(filing, _rules(FORECAST_TITLE), pending, now=NOW) == (True, HELD_AWAITING_DOCUMENT)


# --- 2c. two results filings on one day -------------------------------------

def _sibling_projection(second_excerpt: str | None, first_excerpt: str | None = X.LG_INNOTEK_RESULTS):
    first = _dart(SANIL, RESULTS_TITLE, "20261104000001")
    second = _dart(SANIL, SEPARATE_RESULTS_TITLE, "20261104000002")
    documents = {
        story_id_for(first): FilingDocumentContext(excerpt=first_excerpt),
        story_id_for(second): FilingDocumentContext(
            excerpt=second_excerpt,
            document_status=None if second_excerpt else DOCUMENT_PENDING,
            awaiting_since="2026-12-15T23:00:00+00:00",
        ),
    }
    filings = ((first, _rules(RESULTS_TITLE)), (second, _rules(SEPARATE_RESULTS_TITLE)))
    return first, second, project_filing_signals_with_report(filings, retrieved_at=NOW, documents_by_story_id=documents)


def test_of_two_same_day_results_only_the_one_with_figures_publishes():
    # Consolidated with figures, standalone unreadable: the standalone
    # is withheld (the consolidated-first rule covers it).
    first, second, projection = _sibling_projection("x 1. 실적내용 표 형식 미확인")
    assert [s.id for s in projection.stories] == [story_id_for(first)]
    assert event_tier(projection.stories[0]) is H
    assert projection.withheld == {story_id_for(second): RESULTS_SIBLING_STANDALONE}


def test_a_standalone_with_figures_publishes_when_the_consolidated_has_none():
    first, second, projection = _sibling_projection(
        X.LG_INNOTEK_RESULTS.replace("연결실적내용", "실적내용"), first_excerpt="x 실적내용 ?",
    )
    assert [s.id for s in projection.stories] == [story_id_for(second)]
    assert projection.withheld == {story_id_for(first): RESULTS_SIBLING_WITHOUT_FIGURES}


def test_neither_with_figures_means_both_publish_at_early():
    first = _dart(SANIL, RESULTS_TITLE, "20261104000001")
    second = _dart(SANIL, SEPARATE_RESULTS_TITLE, "20261104000002")
    excerpts = {story_id_for(first): "x 실적내용 ?", story_id_for(second): "y 실적내용 ?"}
    assert results_sibling_decisions([first, second], excerpts) == {}


def test_results_on_different_days_or_issuers_are_not_siblings():
    a = _dart(SANIL, RESULTS_TITLE, "20261104000001", "2026-11-04")
    b = _dart(SANIL, SEPARATE_RESULTS_TITLE, "20261105000002", "2026-11-05")
    c = _dart(TCK, SEPARATE_RESULTS_TITLE, "20261104000003", "2026-11-04")
    excerpts = {story_id_for(a): X.LG_INNOTEK_RESULTS, story_id_for(b): "?", story_id_for(c): "?"}
    assert results_sibling_decisions([a, b, c], excerpts) == {}


# --- 3. derivatives trading loss --------------------------------------------

def test_sk_hynixs_real_derivatives_loss_is_read():
    facts = D.parse_structured_fields(X.SK_HYNIX_DERIVATIVES_LOSS)
    assert facts.template == D.DERIVATIVES_LOSS
    # "(기신고분 제외)" between label and figure is skipped, not read.
    assert facts.amount_won == 3_977_121_095_025
    assert str(facts.ratio_percent) == "3.3"


def test_sk_hynixs_loss_is_non_cash_and_early_whatever_its_size():
    """The filing says so itself: "1. 파생상품거래 종류 교환사채", "회계적
    으로 인식한 손실", "실질적인 현금 유출은 없습니다". An exchangeable
    bond's option revalued: an accounting entry, not a trading loss."""
    facts = D.parse_structured_fields(X.SK_HYNIX_DERIVATIVES_LOSS)
    assert facts.non_cash and facts.cause_visible
    story = _story(SK_HYNIX, DERIVATIVES_TITLE, X.SK_HYNIX_DERIVATIVES_LOSS)
    assert story.headline == "SK Hynix — ₩4.0tn non-cash derivatives loss (3.3% of equity)"
    assert story.materiality_tier is E
    big = X.SK_HYNIX_DERIVATIVES_LOSS.replace("자기자본대비(%) 3.3", "자기자본대비(%) 12.4")
    assert _story(SK_HYNIX, DERIVATIVES_TITLE, big).materiality_tier is E


# SK Hynix's real form with its instrument and cause replaced by a
# currency-forward trading loss: the one case no stored filing shows.
TRADING_LOSS = (
    X.SK_HYNIX_DERIVATIVES_LOSS
    .replace("파생상품거래 종류 교환사채", "파생상품거래 종류 통화선도")
    .split("3. 손실발생 주요원인")[0]
    + "3. 손실발생 주요원인 - 환율 급등에 따른 통화선도 계약 정산 손실 4. 손실발생(확인)일자 2026-08-14"
)


@pytest.mark.parametrize("ratio, tier", [("5.0", H), ("12.4", H), ("4.99", E)])
def test_a_trading_loss_at_or_above_five_percent_of_equity_is_high(ratio, tier):
    text = TRADING_LOSS.replace("자기자본대비(%) 3.3", f"자기자본대비(%) {ratio}")
    facts = D.parse_structured_fields(text)
    assert not facts.non_cash and facts.cause_visible
    story = _story(ADTECH, DERIVATIVES_TITLE, text)
    assert event_tier(story) is tier, ratio
    assert story.headline.startswith("ADTechnology Co., Ltd. — ₩4.0tn derivatives trading loss")


def test_a_loss_whose_cause_the_excerpt_does_not_reach_is_never_high():
    text = TRADING_LOSS.replace("자기자본대비(%) 3.3", "자기자본대비(%) 12.4").split("3. 손실발생 주요원인")[0]
    facts = D.parse_structured_fields(text)
    assert not facts.cause_visible
    assert _story(ADTECH, DERIVATIVES_TITLE, text).materiality_tier is E


# The KOSDAQ form, as the batch 2 backtest printed its labels for
# ADTechnology (5.56%) and Hana Materials (6.81%): 손실누계잔액(원)(기신고분
# 제외) and 자기자본대비(%). Their full excerpts did not reach this
# change; the rest of the table is SK Hynix's real KOSPI form.
def _kosdaq(ratio: str, cause: str) -> str:
    return (
        "에이디테크놀로지/파생상품거래손실발생/파생상품거래손실발생 1. 파생상품거래 종류 통화선도 "
        "2. 손실발생내역 손실누계잔액(원)(기신고분 제외) 4,212,000,000 자기자본(원) 75,755,395,683 "
        f"자기자본대비(%) {ratio} 대규모법인여부 미해당 3. 손실발생 주요원인 {cause} "
        "4. 손실발생(확인)일자 2026-11-18"
    )


def test_the_kosdaq_form_is_read():
    facts = D.parse_structured_fields(_kosdaq("5.56", "- 환율 변동에 따른 통화선도 정산 손실"))
    assert facts.template == D.DERIVATIVES_LOSS
    assert facts.amount_won == 4_212_000_000
    assert str(facts.ratio_percent) == "5.56"
    story = _story(ADTECH, DERIVATIVES_TITLE, _kosdaq("5.56", "- 환율 변동에 따른 통화선도 정산 손실"))
    assert story.headline == "ADTechnology Co., Ltd. — ₩4.2bn derivatives trading loss (5.56% of equity)"
    assert event_tier(story) is H


@pytest.mark.parametrize("cause", [
    "- 전환사채 관련 파생상품 평가손실",
    "- 교환사채에 부여된 내재파생상품의 평가손실",
    "- 회계상 손실로 현금 유출은 없습니다",
    "- 비현금성 평가손실",
])
def test_a_kosdaq_valuation_loss_is_early_however_large(cause):
    story = _story(ADTECH, DERIVATIVES_TITLE, _kosdaq("6.81", cause))
    assert story.materiality_tier is E
    assert "non-cash derivatives loss (6.81% of equity)" in story.headline


def test_the_threshold_is_krxs_five_percent():
    assert DERIVATIVES_LOSS_HIGH_PERCENT_OF_EQUITY == 5


def test_a_derivatives_loss_without_its_share_of_equity_is_early():
    text = TRADING_LOSS.replace("자기자본대비(%) 3.3", "자기자본대비(%) -")
    story = _story(ADTECH, DERIVATIVES_TITLE, text)
    assert story.materiality_tier is E
    assert story.headline == "ADTechnology Co., Ltd. — ₩4.0tn derivatives trading loss"


def test_a_derivatives_loss_without_figures_is_early():
    story = _story(ADTECH, DERIVATIVES_TITLE, None)
    assert story.materiality_tier is E
    assert story.headline == "ADTechnology Co., Ltd. — Risk or Incident Disclosure"


def test_a_derivatives_loss_now_waits_for_its_document():
    """risk_disclosure was never held, so the loss published at once
    with the bare title and, stories being insert-only, kept it."""
    filing = _dart(ADTECH, DERIVATIVES_TITLE)
    pending = FilingDocumentContext(document_status=DOCUMENT_PENDING, awaiting_since="2026-12-15T23:00:00+00:00")
    assert document_hold_decision(filing, _rules(DERIVATIVES_TITLE), pending, now=NOW) == (True, HELD_AWAITING_DOCUMENT)


def test_a_serious_accident_is_not_held_and_is_early_without_figures():
    """Not held for its document, as before; no parser reads figures from
    it, so under the 2026-12-16 invariant its card is Early."""
    story = _story(ADTECH, "중대재해발생", None)
    assert story.materiality_tier is E
    filing = _dart(ADTECH, "중대재해발생")
    pending = FilingDocumentContext(document_status=DOCUMENT_PENDING, awaiting_since="2026-12-15T23:00:00+00:00")
    assert document_hold_decision(filing, _rules("중대재해발생"), pending, now=NOW) == (False, None)


def test_the_radar_reads_a_derivatives_loss_document_first():
    from src.data_access.dart import radar_pipeline
    from src.models.models import CandidateSignal, CandidateStatus

    def candidate(report_nm, rcept_no):
        return CandidateSignal(
            id=rcept_no, filing=_dart(ADTECH, report_nm, rcept_no, "2026-11-01"),
            matched_rules=list(_rules(report_nm)), confidence="Moderate",
            status=CandidateStatus.CANDIDATE_DETECTED,
        )

    loss = candidate(DERIVATIVES_TITLE, "20261101000001")
    newer_other = candidate("최대주주등소유주식변동신고서", "20261102000002")
    assert radar_pipeline.processing_order([newer_other, loss])[0] is loss


# --- 4. the ₩5bn contract floor ---------------------------------------------

@pytest.mark.parametrize("amount, stock_code, tier", [
    ("4,500,000,000", CONTEC, E),       # Contec's ₩4.5bn
    ("2,300,000,000", OPENEDGES, E),    # Openedges' ₩2.3bn
    ("4,000,000,000", ROBOTIS, E),      # ROBOTIS' ₩4.0bn
    ("4,999,999,999", CONTEC, E),
    ("5,000,000,000", CONTEC, H),
    ("8,037,400,000", EXICON, H),       # Exicon's own, unchanged
])
def test_a_contract_under_five_billion_won_is_early_whatever_its_share(amount, stock_code, tier):
    # Exicon's real KOSDAQ filing (12.2% of revenue) with its amount set
    # to each case: the one edit. 12.2% would have made every one High.
    text = X.EXICON_CONTRACT.replace("8,037,400,000", amount)
    story = _story(stock_code, CONTRACT_TITLE, text)
    assert event_tier(story) is tier, amount
    assert "12.2% of recent revenue" in story.headline


def test_the_floor_is_five_billion_won():
    assert SUPPLY_CONTRACT_HIGH_FLOOR_WON == 5_000_000_000


def test_a_withheld_value_is_early_under_the_invariant():
    """Hanwha Aerospace's withheld value is not under the floor (the floor
    does not decide it), but its headline carries no figure: Early."""
    story = _story(HANWHA_AERO, CONTRACT_TITLE, X.HANWHA_AEROSPACE_INDRA_CONTRACT)
    assert story.materiality_tier is E


def test_every_stored_contract_clears_the_floor():
    """Production's supply contracts on 2026-12-16 (read-only): the
    smallest is UniTest's ₩5,728,120,000, so the floor moves none of
    them."""
    stored = [
        5_728_120_000, 8_037_400_000, 8_580_000_000, 12_307_107_208, 18_400_000_000,
        109_085_117_769, 112_513_604_983, 129_244_545_455, 150_000_000_000,
        271_773_857_932, 334_972_727_272, 541_818_181_819, 641_095_389_786,
    ]
    assert min(stored) >= SUPPLY_CONTRACT_HIGH_FLOOR_WON


# --- the rule itself ------------------------------------------------------------

def test_the_figures_invariant_only_ever_lowers():
    assert tier_with_figures_invariant(None, headline_has_figures=False) is None
    assert tier_with_figures_invariant(NewsMaterialityTier.BACKGROUND, headline_has_figures=False) is NewsMaterialityTier.BACKGROUND
    assert tier_with_figures_invariant(E, headline_has_figures=False) is E
    assert tier_with_figures_invariant(H, headline_has_figures=True) is H
    assert tier_with_figures_invariant(H, headline_has_figures=False) is E
