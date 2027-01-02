"""G-H2 (design/EVIDENCE_RULES.md, R3): the field note shows each figure
exactly as the filing states it, with the unit it was filed in, and
keeps the filing's 약 as "about". A won value converted from a larger
unit appears only after "Eeva's calculation", never under "as filed"."""
from __future__ import annotations

import pytest

from src.data_access.daily_news import dart_event_fields as V
from src.data_access.daily_news import dart_structured_fields as D
from src.logic.evidence_labels import COMPUTED_FIGURE_LABEL
from tests import dart_real_excerpts as X


def test_samsung_revenue_filed_in_hundred_millions_is_shown_as_filed():
    note = D.exact_figure_note(D.parse_provisional_results(X.SAMSUNG_RESULTS_HUNDRED_MILLIONS))
    assert note.startswith("Revenue as filed: 1,952,532 (₩100 million units).")
    # The conversion is there, but only as ours.
    assert "as filed: ₩195,253,200,000,000" not in note
    assert f"{COMPUTED_FIGURE_LABEL}: ₩195,253,200,000,000." in note


def test_operating_profit_is_shown_as_filed_too():
    note = D.exact_figure_note(D.parse_provisional_results(X.SAMSUNG_RESULTS_HUNDRED_MILLIONS))
    assert "Operating profit as filed: 1,074,405 (₩100 million units)." in note


def test_trillion_won_decimals_keep_the_filing_digits():
    note = D.exact_figure_note(D.parse_provisional_results(X.SAMSUNG_RESULTS_TRILLIONS))
    assert note.startswith("Revenue as filed: 195.00 (₩ trillion units).")


def test_about_is_kept_when_the_filing_says_yak():
    facts = V.parse_business_plan(X.SAMSUNG_2026_CAPEX_PLAN)
    note = D.exact_figure_note(facts)
    assert note.startswith("Planned investment as filed: about 84.4 (₩ trillion units).")
    assert f"{COMPUTED_FIGURE_LABEL}: about ₩84,400,000,000,000." in note
    # Segments, which the headline rounds, are shown as filed.
    assert "DS as filed: 76.8 (₩ trillion units)." in note
    assert "SDC as filed: 3.9 (₩ trillion units)." in note


def test_forecast_figures_are_shown_as_filed():
    note = D.exact_figure_note(V.parse_results_forecast(X.ISC_FORECAST))
    assert note.startswith("Revenue forecast as filed: 3,050 (₩100 million units).")
    assert "Operating profit forecast as filed: 1,000 (₩100 million units)." in note


def test_amendment_shows_the_before_figure_as_filed():
    note = D.exact_figure_note(V.parse_contract_amendment(X.UNITEST_AMOUNT_CUT))
    assert note == "Contract value as filed: ₩9,031,431,802. Before the correction, as filed: ₩26,867,000,000."


def test_paired_amendment_cells_drop_only_the_cell_unit_suffix():
    note = D.exact_figure_note(V.parse_contract_amendment(X.HANWHA_SYSTEMS_PAIRED_CELLS))
    assert note == "Contract value as filed: ₩669,971,869,736. Before the correction, as filed: ₩650,532,372,233."


def test_won_figures_need_no_calculation():
    note = D.exact_figure_note(V.parse_equity_acquisition(X.SAMSUNG_SEA_ACQUISITION))
    assert note == "Acquisition value as filed: ₩19,019,882,141,651."
    assert COMPUTED_FIGURE_LABEL not in note


@pytest.mark.parametrize("unit", sorted(D.FILED_UNIT_LABELS))
def test_every_scaled_unit_has_a_label_and_a_calculation(unit):
    facts = D.StructuredFilingFacts(
        template=D.PROVISIONAL_RESULTS, amount_won=12_000 * V._UNIT_MULTIPLIERS[unit],
        amount_filed=D.FiledFigure("12,000", unit),
    )
    note = D.exact_figure_note(facts)
    assert note.startswith(f"Revenue as filed: 12,000 ({D.FILED_UNIT_LABELS[unit]}).")
    assert COMPUTED_FIGURE_LABEL in note


def test_a_figure_with_no_filed_form_is_left_out_not_reconstructed():
    facts = D.StructuredFilingFacts(template=D.PROVISIONAL_RESULTS, amount_won=195_253_200_000_000)
    assert D.exact_figure_note(facts) is None


# --- the stored-row repair, offline ---------------------------------------

from scripts import repair_filing_field_notes as note_repair  # noqa: E402
from src.data_access.daily_news import filing_signal_bridge as bridge  # noqa: E402
from src.models.models import (  # noqa: E402
    CandidateSignal,
    CandidateStatus,
    ExtractionState,
    FilingEvent,
    StateTransition,
)
from src.data_access.dart import dart_rules  # noqa: E402

_NOW = "2026-12-18T09:00:00+00:00"


def _samsung_results():
    report_nm = "연결재무제표기준영업(잠정)실적(공정공시)"
    filing = FilingEvent(
        rcept_no="20261029800001", corp_code="00126380", corp_name="삼성전자", stock_code="005930",
        report_nm=report_nm, pblntf_ty="I", rcept_dt="2026-10-29", flr_nm="삼성전자",
        source_name="OpenDART / DART",
        source_url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261029800001",
        retrieved_at="2026-10-29T08:00:00+00:00",
    )
    candidate = CandidateSignal(
        id="cand-1", filing=filing, matched_rules=list(dart_rules.evaluate_report_name(report_nm).matched_rules),
        confidence="Moderate", status=CandidateStatus.NEEDS_REVIEW, extraction_state=ExtractionState.EXTRACTED,
        excerpt_original=X.SAMSUNG_RESULTS_HUNDRED_MILLIONS,
        state_history=[
            StateTransition(CandidateStatus.CANDIDATE_DETECTED, _NOW),
            StateTransition(CandidateStatus.QUEUED_FOR_PROCESSING, _NOW),
            StateTransition(CandidateStatus.NEEDS_REVIEW, _NOW),
        ],
    )
    return filing, candidate


def test_the_note_repair_rewrites_a_converted_note_and_nothing_else():
    filing, candidate = _samsung_results()
    key = (filing.corp_code, filing.rcept_no)
    row = {
        "id": bridge.story_id_for(filing), "headline": "stored headline, untouched",
        "materiality_tier": "Watchlist", "field_note": "Revenue as filed: ₩195,253,200,000,000.",
    }
    (item,) = note_repair.plan([row], {key: filing}, {key: candidate}, {}, now=_NOW)
    assert isinstance(item, note_repair.NoteChange)
    assert item.old_note == "Revenue as filed: ₩195,253,200,000,000."
    # The rebuilt note is the filing's own results-table rows, the figure
    # in the unit it was filed in (dart_field_table, 2027-01-02).
    assert item.new_note.startswith(
        "매출액 당해실적 · Revenue, this period: 1,952,532 (단위 : 억원, ₩100 million units)\n"
        "Eeva's calculation: ₩195,253,200,000,000"
    )


def test_the_note_repair_leaves_a_current_note_and_skips_missing_filings():
    filing, candidate = _samsung_results()
    key = (filing.corp_code, filing.rcept_no)
    (first,) = note_repair.plan(
        [{"id": bridge.story_id_for(filing), "headline": "h", "materiality_tier": "Watchlist", "field_note": None}],
        {key: filing}, {key: candidate}, {}, now=_NOW,
    )
    current = {
        "id": bridge.story_id_for(filing), "headline": "h", "materiality_tier": "Watchlist",
        "field_note": first.new_note,
    }
    assert note_repair.plan([current], {key: filing}, {key: candidate}, {}, now=_NOW) == []
    (skip,) = note_repair.plan([current], {}, {}, {}, now=_NOW)
    assert isinstance(skip, note_repair.Skip)
