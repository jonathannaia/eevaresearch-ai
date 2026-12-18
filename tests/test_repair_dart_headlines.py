"""scripts/repair_dart_headlines.py: the plan it makes for stored DART
headlines that carry the filing's raw Korean report title (2026-12-18)."""
from __future__ import annotations

import json

from scripts import repair_dart_headlines as repair
from src.data_access.daily_news import filing_signal_bridge as bridge
from src.data_access.dart import dart_rules
from src.models.models import CandidateSignal, CandidateStatus, ExtractionState, FilingEvent, StateTransition
from tests import dart_real_excerpts as X

_NOW = "2026-12-18T09:00:00+00:00"
_AMENDED = "[기재정정]단일판매ㆍ공급계약체결"
#: As production stores it for filing:OpenDART / DART:00126566:20261204800005.
_STORED = "Supply or Sales Contract — [기재정정]단일판매ㆍ공급계약체결"
_STORED_REASONS = json.dumps([
    "filing_event:material_agreement", "filing_label:Correction",
    "filing_rules:dart_kr_material_agreement", "filing_headline:native_title",
])


def _hanwha(excerpt: str | None = X.HANWHA_AEROSPACE_GE_AMOUNT_CUT):
    filing = FilingEvent(
        rcept_no="20261204800005", corp_code="00126566", corp_name="한화에어로스페이스", stock_code="012450",
        report_nm=_AMENDED, pblntf_ty="B", rcept_dt="2026-12-04", flr_nm="한화에어로스페이스",
        source_name="OpenDART / DART",
        source_url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261204800005",
        retrieved_at="2026-12-04T00:30:00+00:00",
    )
    history = [
        StateTransition(CandidateStatus.CANDIDATE_DETECTED, _NOW),
        StateTransition(CandidateStatus.NEEDS_REVIEW, _NOW),
    ]
    candidate = CandidateSignal(
        id="cand-hanwha", filing=filing, matched_rules=list(dart_rules.evaluate_report_name(_AMENDED).matched_rules),
        confidence="Moderate", status=CandidateStatus.NEEDS_REVIEW,
        extraction_state=ExtractionState.EXTRACTED,
        excerpt_original=excerpt, state_history=history,
    )
    return filing, candidate


def _row(filing, headline=_STORED, reasons=_STORED_REASONS, tier="Watchlist"):
    return {
        "id": bridge.story_id_for(filing), "headline": headline,
        "materiality_reasons": reasons, "materiality_tier": tier, "matched_companies_json": "[]",
    }


def test_the_hanwha_amendment_gets_its_structured_headline():
    filing, candidate = _hanwha()
    key = (filing.corp_code, filing.rcept_no)
    (item,) = repair.plan([_row(filing)], {key: filing}, {key: candidate}, {}, now=_NOW)
    assert isinstance(item, repair.HeadlineChange)
    assert item.old_headline == _STORED
    assert item.new_headline == "Hanwha Aerospace Co., Ltd. — contract amended to ₩133.2bn (from ₩134.9bn)"
    # Only the headline's provenance entry changes; every other reason
    # keeps its place.
    assert json.loads(item.new_reasons_json) == [
        "filing_event:material_agreement", "filing_label:Correction",
        "filing_rules:dart_kr_material_agreement", "filing_headline:structured_fields",
    ]


def test_without_a_document_the_headline_falls_back_and_has_no_korean():
    filing, candidate = _hanwha(excerpt=None)
    key = (filing.corp_code, filing.rcept_no)
    (item,) = repair.plan([_row(filing)], {key: filing}, {key: candidate}, {}, now=_NOW)
    assert item.new_headline == "Hanwha Aerospace Co., Ltd. — Supply or Sales Contract (correction)"
    assert "filing_headline:fallback" in json.loads(item.new_reasons_json)


def test_a_headline_without_the_title_is_not_selected():
    filing, candidate = _hanwha()
    key = (filing.corp_code, filing.rcept_no)
    rows = [
        _row(filing, headline="Hanwha Aerospace Co., Ltd. — contract amended to ₩133.2bn (from ₩134.9bn)"),
        # A Korean counterparty name a structured headline copies as filed.
        _row(filing, headline="HANWHA SYSTEMS Co., Ltd. — ₩1.0bn contract with 조달청 (as filed)"),
    ]
    assert repair.plan(rows, {key: filing}, {key: candidate}, {}, now=_NOW) == []


def test_a_story_without_its_filing_is_skipped_and_reported():
    filing, _candidate = _hanwha()
    (skip,) = repair.plan([_row(filing)], {}, {}, {}, now=_NOW)
    assert isinstance(skip, repair.Skip)
    assert skip.reason == "filing or candidate not in the store"


def test_a_rebuilt_tier_is_reported_but_never_written():
    filing, candidate = _hanwha()
    key = (filing.corp_code, filing.rcept_no)
    (item,) = repair.plan([_row(filing, tier="Background")], {key: filing}, {key: candidate}, {}, now=_NOW)
    assert item.stored_tier == "Background"
    assert item.rebuilt_tier == "Watchlist"
