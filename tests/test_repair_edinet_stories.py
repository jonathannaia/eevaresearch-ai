"""scripts/repair_edinet_stories.py: the plan it makes for stored EDINET
stories (2026-12-18)."""
from __future__ import annotations

import json

from scripts import repair_edinet_stories as repair
from src.data_access.daily_news import filing_signal_bridge as bridge
from src.models.models import (
    CandidateSignal, CandidateStatus, ExtractionState, FilingEvent, StateTransition, Translation,
)
from tests.edinet_real_excerpts import EXCERPTS

_NOW = "2026-12-18T09:00:00+00:00"
_TRIPLETS = {
    "extraordinary_report": ("010", "053000", "180"),
    "annual_securities_report": ("010", "030000", "120"),
}
_STOCK_CODES = {"E01955": "69650", "E01708": "63150"}


def _pair(doc_id: str, *, translated: bool = True):
    code, name, category, title, original, translation = EXCERPTS[doc_id]
    ordinance, form, doc_type = _TRIPLETS[category]
    filing = FilingEvent(
        rcept_no=doc_id, corp_code=code, corp_name=name, stock_code=_STOCK_CODES[code], report_nm=title,
        rcept_dt="2026-12-17", flr_nm=name, pblntf_ty=form, pblntf_detail_ty=doc_type, ordinance_code=ordinance,
        source_url="", retrieved_at="2026-12-17T04:00:00+00:00", source_name="EDINET", original_language="Japanese",
    )
    candidate = CandidateSignal(
        id=f"cand-{doc_id}", filing=filing, matched_rules=[f"{category}:{ordinance}:{form}:{doc_type}"],
        confidence="Moderate", status=CandidateStatus.NEEDS_REVIEW, extraction_state=ExtractionState.EXTRACTED,
        excerpt_original=original,
        excerpt_translation=(
            Translation(translated_text=translation, provider="DeepL", source_lang="ja", target_lang="en",
                        translated_at=_NOW) if translated else None
        ),
        state_history=[StateTransition(CandidateStatus.CANDIDATE_DETECTED, _NOW)],
    )
    return filing, candidate


def _row(filing, *, headline="Extraordinary Report — 臨時報告書", tier="High Signal", excerpt="stored excerpt",
         reasons=None, **extra):
    row = {
        "id": bridge.story_id_for(filing), "headline": headline, "materiality_tier": tier,
        "materiality_reasons": reasons if reasons is not None else json.dumps([
            "filing_event:extraordinary_report", "filing_rules:x", "filing_headline:native_title",
        ]),
        "matched_companies_json": "[]", "excerpt": excerpt, "excerpt_origin": "translation",
        "duplicate_of_story_id": None,
    }
    row.update(extra)
    return row


def _plan(filing, candidate, row):
    key = (filing.corp_code, filing.rcept_no)
    return repair.plan([row], {key: filing}, {key: candidate}, now=_NOW)


def test_hamamatsus_restricted_stock_report_moves_to_background_with_an_english_headline():
    filing, candidate = _pair("S100ZP3N")
    (item,) = _plan(filing, candidate, _row(filing))
    assert isinstance(item, repair.StoryChange)
    assert item.old_tier == "High Signal" and item.new_tier == "Background"
    assert item.new_headline.startswith("HAMAMATSU PHOTONICS K.K. — Restricted stock or stock-option compensation")
    reasons = json.loads(item.new_reasons_json)
    # Only the headline provenance is replaced; every other stored reason
    # keeps its place.
    assert reasons[:2] == ["filing_event:extraordinary_report", "filing_rules:x"]
    assert "filing_headline:native_title" not in reasons
    assert any(r.startswith("filing_headline:") for r in reasons)
    # A stored excerpt is never replaced.
    assert item.new_excerpt == "stored excerpt"


def test_towa_stays_high_with_the_shareholder_and_ratios():
    filing, candidate = _pair("S100ZLYR")
    (item,) = _plan(filing, candidate, _row(filing))
    assert item.new_tier == "High Signal"
    assert item.new_headline == (
        "TOWA Corporation — Effissimo Capital Management Pte. Ltd. becomes a major shareholder "
        "(9.55% → 11.15% of voting rights)"
    )


def test_an_empty_stored_excerpt_is_filled_from_the_rebuild():
    filing, candidate = _pair("S100ZLYR")
    (item,) = _plan(filing, candidate, _row(filing, excerpt=None, excerpt_origin=None))
    assert item.old_excerpt is None and item.new_excerpt
    assert item.new_excerpt_origin


def test_no_english_on_the_card_records_the_cap():
    filing, candidate = _pair("S100ZLYR", translated=False)
    (item,) = _plan(filing, candidate, _row(filing, excerpt=None, excerpt_origin=None))
    assert item.new_tier == "Background"
    assert f"filing_tier_cap:{bridge.TIER_CAP_NO_CARD_EXCERPT}" in json.loads(item.new_reasons_json)
    assert item.new_excerpt is None


def test_a_stale_cap_is_replaced_not_duplicated():
    filing, candidate = _pair("S100ZLYR")
    reasons = json.dumps(["filing_headline:native_title", "filing_tier_cap:no_card_excerpt", "keep"])
    (item,) = _plan(filing, candidate, _row(filing, reasons=reasons))
    new = json.loads(item.new_reasons_json)
    assert not any(r.startswith("filing_tier_cap:") for r in new)
    assert new[-1] == "keep"


def test_an_unchanged_story_and_a_linked_duplicate_are_not_planned():
    filing, candidate = _pair("S100ZLYR")
    (change,) = _plan(filing, candidate, _row(filing))
    current = _row(
        filing, headline=change.new_headline, tier=change.new_tier, reasons=change.new_reasons_json,
    )
    assert _plan(filing, candidate, current) == []
    assert _plan(filing, candidate, _row(filing, duplicate_of_story_id="filing:EDINET:other")) == []
    dup_reason = json.dumps(["same_story_duplicate_of:x"])
    assert _plan(filing, candidate, _row(filing, reasons=dup_reason)) == []


def test_a_story_without_its_filing_is_skipped():
    filing, _candidate = _pair("S100ZLYR")
    (item,) = repair.plan([_row(filing)], {}, {}, now=_NOW)
    assert isinstance(item, repair.Skip)


def test_story_ids_are_parsed():
    assert repair.parse_story_id("filing:EDINET:E01955:S100ZP3N") == ("E01955", "S100ZP3N")
    assert repair.parse_story_id("filing:OpenDART / DART:00126380:1") is None
    assert repair.parse_story_id("filing:EDINET:E01955") is None
