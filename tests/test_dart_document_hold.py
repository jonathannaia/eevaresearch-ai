"""DART filings held until their documents are read.

Live, 2026-12-15 08:52 UTC: the first tick after the 44 Korea-expansion
issuers were resolved published five DART stories with the generic
fallback headline, because the radar worker reads five documents a tick
and 86 were queued. Every filing below is one of those five, with its
real receipt number, corp code and report name as stored (DART pads
some report names with trailing spaces, kept here)."""
from __future__ import annotations

import json
import math

import pytest

from scripts import repair_dart_document_stories as repair
from tests import dart_real_excerpts as X
from src.data_access.daily_news import filing_signal_bridge as bridge
from src.data_access.daily_news.filing_signal_tiers import DART_DOCUMENT_DEPENDENT_CATEGORIES
from src.data_access.dart import dart_rules, radar_pipeline, retry_policy
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExtractionState,
    FilingEvent,
    StateTransition,
)
from tests.filing_tier_helpers import event_tier

NOW = "2026-12-15T09:52:00+00:00"
DETECTED = "2026-12-15T08:50:52.254683+00:00"
PAD = "              "  # as stored

HD_HYUNDAI_ELECTRIC = ("01205851", "267260", "HD현대일렉트릭")
HANWHA_SYSTEMS = ("00339391", "272210", "한화시스템")
LG_INNOTEK = ("00105961", "011070", "LG이노텍")
NEXTIN = ("01080252", "348210", "넥스틴")

FACILITY = "신규시설투자등" + PAD
SUPPLY = "단일판매ㆍ공급계약체결" + PAD
BONUS_AMENDED = "[기재정정]주요사항보고서(무상증자결정)"

FACILITY_TEXT = (
    "HD현대일렉트릭/신규시설투자등/(2026.12.15)신규시설투자등 1. 투자구분 신규시설투자 "
    "- 투자대상 변압기 생산설비 증설 2. 투자내역 투자금액(원) 98,500,000,000 자기자본(원) "
    "1,850,000,000,000 자기자본대비(%) 5.32 대규모법인여부 해당 3. 투자목적 생산능력 확대 "
    "4. 투자기간 시작일 2026-12-15 종료일 2028-06-30"
)


def _filing(issuer, rcept_no: str, report_nm: str, rcept_dt: str = "2026-12-15", source="OpenDART / DART"):
    corp_code, stock_code, name = issuer
    return FilingEvent(
        rcept_no=rcept_no, corp_code=corp_code, corp_name=name, stock_code=stock_code,
        report_nm=report_nm, pblntf_ty="B", rcept_dt=rcept_dt, flr_nm=name, source_name=source,
        source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}",
        retrieved_at="2026-12-15T08:50:36.930729+00:00",
    )


def _rules(report_nm: str) -> tuple[str, ...]:
    return dart_rules.evaluate_report_name(report_nm).matched_rules


def _candidate(filing, status=CandidateStatus.PROCESSING_DEFERRED, *, excerpt=None,
               extraction=ExtractionState.NOT_FETCHED, attempts=0, detected=DETECTED):
    history = [StateTransition(CandidateStatus.CANDIDATE_DETECTED, detected)]
    history += [StateTransition(CandidateStatus.QUEUED_FOR_PROCESSING, NOW) for _ in range(attempts)]
    history.append(StateTransition(status, NOW))
    return CandidateSignal(
        id=f"cand-{filing.rcept_no}", filing=filing, matched_rules=list(_rules(filing.report_nm)),
        confidence="Moderate", status=status, extraction_state=extraction,
        excerpt_original=excerpt, state_history=history,
    )


def _decide(filing, document, now=NOW):
    return bridge.document_hold_decision(filing, _rules(filing.report_nm), document, now=now)


# --- the hold ---------------------------------------------------------

def test_the_0852_filings_are_held_while_their_documents_are_queued():
    for issuer, rcept_no, report_nm in [
        (HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY),
        (HD_HYUNDAI_ELECTRIC, "20261215801543", FACILITY),
        (LG_INNOTEK, "20261215801504", FACILITY),
        (HANWHA_SYSTEMS, "20261215800298", SUPPLY),
    ]:
        filing = _filing(issuer, rcept_no, report_nm)
        document = bridge.document_context_for(filing, _candidate(filing))
        assert _decide(filing, document) == (True, bridge.HELD_AWAITING_DOCUMENT), rcept_no


@pytest.mark.parametrize("report_nm, category", [
    ("신규시설투자등", "capex_or_facility_investment"),
    ("단일판매ㆍ공급계약체결", "supply_or_sales_contract"),
    ("단일판매ㆍ공급계약체결(자율공시)", "supply_or_sales_contract"),
    ("연결재무제표기준영업(잠정)실적(공정공시)", "earnings"),
    ("현금ㆍ현물배당결정", "financing"),
    ("타법인주식및출자증권취득결정", "equity_or_jv_investment"),
])
def test_every_document_dependent_category_is_held(report_nm, category):
    filing = _filing(LG_INNOTEK, "20261215000001", report_nm)
    candidate = bridge._resolve_candidate(filing, _rules(report_nm))
    assert candidate.event_category == category
    assert category in DART_DOCUMENT_DEPENDENT_CATEGORIES
    assert _decide(filing, bridge.document_context_for(filing, _candidate(filing)))[0] is True


def test_treasury_filings_are_not_projected_today_but_would_be_held():
    """The DART adapter does not admit treasury_stock_activity, so
    there is nothing to hold now. It stays in the set so that admitting
    it later cannot reintroduce the 08:52 problem."""
    filing = _filing(LG_INNOTEK, "20261215000001", "주요사항보고서(자기주식취득결정)")
    assert bridge._resolve_candidate(filing, _rules(filing.report_nm)) is None
    assert "treasury_stock_activity" in DART_DOCUMENT_DEPENDENT_CATEGORIES


def test_a_filing_whose_document_is_read_is_not_held():
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    candidate = _candidate(filing, CandidateStatus.NEEDS_REVIEW, excerpt=FACILITY_TEXT,
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    assert _decide(filing, bridge.document_context_for(filing, candidate)) == (False, None)


def test_a_category_that_reads_nothing_from_the_document_is_not_held():
    """NEXTIN's amended bonus issue, also published at 08:52: neither its
    headline nor its tier is read from the document."""
    filing = _filing(NEXTIN, "20261214000468", BONUS_AMENDED, "2026-12-14")
    assert _decide(filing, bridge.document_context_for(filing, _candidate(filing))) == (False, None)


def test_edgar_and_edinet_are_never_held():
    filing = _filing(("0001045810", "NVDA", "NVIDIA"), "0001045810-26-000200", "8-K", source="SEC EDGAR")
    assert bridge.document_hold_decision(filing, (), bridge.FilingDocumentContext(), now=NOW) == (False, None)


def test_a_permanently_failed_document_is_published_with_the_fallback():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    parse_failed = _candidate(filing, CandidateStatus.PARSE_FAILED, extraction=ExtractionState.PARSE_FAILED, attempts=1)
    assert _decide(filing, bridge.document_context_for(filing, parse_failed)) == (False, bridge.FALLBACK_DOCUMENT_FAILED)


def test_after_48_hours_the_fallback_is_published():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    document = bridge.document_context_for(filing, _candidate(filing))
    assert _decide(filing, document, now="2026-12-17T08:50:00+00:00")[0] is True
    assert _decide(filing, document, now="2026-12-17T08:52:00+00:00") == (False, bridge.FALLBACK_WAIT_EXPIRED)


def test_a_filing_with_no_candidate_is_not_held_forever():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    assert _decide(filing, bridge.FilingDocumentContext()) == (False, bridge.FALLBACK_NO_DOCUMENT_COMING)


def test_an_unreadable_detection_time_is_not_held_forever():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    document = bridge.FilingDocumentContext(document_status=bridge.DOCUMENT_PENDING, awaiting_since="not a date")
    from dataclasses import replace
    assert _decide(replace(filing, retrieved_at=""), document) == (False, bridge.FALLBACK_WAIT_UNMEASURABLE)


# --- document status from the candidate's own record ---------------------

def test_document_status():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    status = bridge.candidate_document_status
    assert status(_candidate(filing)) == bridge.DOCUMENT_PENDING
    assert status(_candidate(filing, CandidateStatus.RETRIEVAL_FAILED,
                             extraction=ExtractionState.RETRIEVAL_FAILED, attempts=1)) == bridge.DOCUMENT_PENDING
    assert status(_candidate(filing, CandidateStatus.RETRIEVAL_FAILED,
                             extraction=ExtractionState.RETRIEVAL_FAILED,
                             attempts=retry_policy.MAX_RETRY_ATTEMPTS)) == bridge.DOCUMENT_FAILED
    assert status(_candidate(filing, CandidateStatus.PARSE_FAILED,
                             extraction=ExtractionState.PARSE_FAILED, attempts=1)) == bridge.DOCUMENT_FAILED
    assert status(_candidate(filing, extraction=ExtractionState.UNSUPPORTED_FORMAT)) == bridge.DOCUMENT_FAILED
    assert status(_candidate(filing, CandidateStatus.NEEDS_REVIEW, excerpt=FACILITY_TEXT,
                             extraction=ExtractionState.EXTRACTED)) == bridge.DOCUMENT_READ


def test_the_wait_starts_when_the_candidate_was_detected():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    assert bridge.candidate_detected_at(_candidate(filing)) == DETECTED


# --- the projection, end to end -------------------------------------------

def _project(pairs):
    filings = tuple((f, _rules(f.report_nm)) for f, _c in pairs)
    documents = {bridge.story_id_for(f): bridge.document_context_for(f, c) for f, c in pairs}
    return bridge.project_filing_signals_with_report(filings, retrieved_at=NOW, documents_by_story_id=documents)


def test_the_0852_tick_now_publishes_nothing_generic_and_says_why():
    pairs = [
        (f, _candidate(f)) for f in (
            _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY),
            _filing(HD_HYUNDAI_ELECTRIC, "20261215801543", FACILITY),
            _filing(LG_INNOTEK, "20261215801504", FACILITY),
            _filing(HANWHA_SYSTEMS, "20261215800298", SUPPLY),
        )
    ]
    nextin = _filing(NEXTIN, "20261214000468", BONUS_AMENDED, "2026-12-14")
    projection = _project(pairs + [(nextin, _candidate(nextin))])
    assert [s.id for s in projection.stories] == [bridge.story_id_for(nextin)]
    assert set(projection.withheld.values()) == {bridge.HELD_AWAITING_DOCUMENT}
    assert len(projection.withheld) == 4
    assert projection.published_without_document == {}


def test_once_the_document_is_read_the_full_headline_is_published():
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    candidate = _candidate(filing, CandidateStatus.NEEDS_REVIEW, excerpt=FACILITY_TEXT,
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    projection = _project([(filing, candidate)])
    (story,) = projection.stories
    assert "₩98.5bn" in story.headline
    assert story.headline != "Facility Investment — 신규시설투자등"
    assert event_tier(story) is NewsMaterialityTier.HIGH_SIGNAL


def test_a_fallback_publication_is_reported():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    failed = _candidate(filing, CandidateStatus.PARSE_FAILED, extraction=ExtractionState.PARSE_FAILED, attempts=1)
    projection = _project([(filing, failed)])
    assert [s.id for s in projection.stories] == [bridge.story_id_for(filing)]
    assert projection.published_without_document == {bridge.story_id_for(filing): bridge.FALLBACK_DOCUMENT_FAILED}


def test_the_stories_only_entry_point_is_unchanged_in_shape():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    stories = bridge.project_filing_signals(
        ((filing, _rules(FACILITY)),), retrieved_at=NOW,
        documents_by_story_id={bridge.story_id_for(filing): bridge.document_context_for(filing, _candidate(filing))},
    )
    assert stories == ()


# --- documents: budget and order ------------------------------------------

def test_a_backlog_like_the_0852_one_clears_in_a_few_ticks():
    assert math.ceil(86 / radar_pipeline.DEFAULT_MAX_CANDIDATES_PER_SCAN) <= 5
    assert radar_pipeline.clamp_max_candidates(radar_pipeline.DEFAULT_MAX_CANDIDATES_PER_SCAN) == (
        radar_pipeline.DEFAULT_MAX_CANDIDATES_PER_SCAN
    ), "the default must not be clamped below itself"


def test_documents_the_feed_waits_on_are_read_first_then_newest_first():
    old_supply = _candidate(_filing(HANWHA_SYSTEMS, "20261120000001", SUPPLY, "2026-11-20"))
    new_bonus = _candidate(_filing(NEXTIN, "20261214000468", BONUS_AMENDED, "2026-12-14"))
    new_facility = _candidate(_filing(HD_HYUNDAI_ELECTRIC, "20261215801543", FACILITY))
    older_facility = _candidate(_filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY))
    ordered = radar_pipeline.processing_order([old_supply, new_bonus, older_facility, new_facility])
    assert [c.filing.rcept_no for c in ordered] == [
        "20261215801543", "20261215801540", "20261120000001", "20261214000468",
    ]


# --- the repair script's plan, offline ------------------------------------

def _row(filing, headline, tier="High Signal"):
    return {
        "id": bridge.story_id_for(filing), "headline": headline, "excerpt": None,
        "materiality_tier": tier,
        "materiality_reasons": json.dumps(["filing_event:capex_or_facility_investment"]),
        "retrieved_at": "2026-12-15T08:52:16.631461+00:00",
    }


def _plan(pairs, rows):
    filings = {(f.corp_code, f.rcept_no): f for f, _c in pairs}
    candidates = {(f.corp_code, f.rcept_no): c for f, c in pairs}
    return repair.plan(rows, filings, candidates, {}, now=NOW)


def test_the_repair_rebuilds_a_story_whose_document_is_now_read():
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    candidate = _candidate(filing, CandidateStatus.NEEDS_REVIEW, excerpt=FACILITY_TEXT,
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    (item,) = _plan([(filing, candidate)], [_row(filing, "Facility Investment — 신규시설투자등")])
    assert isinstance(item, repair.Repair)
    assert item.before["headline"] == "Facility Investment — 신규시설투자등"
    assert "₩98.5bn" in item.after.headline
    # The document is Korean with no translation yet, so there is no
    # quote; the filing's own field-table rows are the field note, kept
    # out of the quote (design/EVIDENCE_RULES.md, G-C1; dart_field_table).
    assert item.after.excerpt is None
    assert item.after.field_note == (
        "투자금액(원) · Investment amount (KRW): 98,500,000,000\n"
        "자기자본대비(%) · Share of equity (%): 5.32"
    )
    assert item.after.id == item.story_id


def test_the_repair_skips_a_story_whose_document_is_still_queued():
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    (item,) = _plan([(filing, _candidate(filing))], [_row(filing, "Facility Investment — 신규시설투자등")])
    assert isinstance(item, repair.Skip)
    assert "document not read yet" in item.reason


def test_the_repair_skips_a_story_that_already_matches_its_document():
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    candidate = _candidate(filing, CandidateStatus.NEEDS_REVIEW, excerpt=FACILITY_TEXT,
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    (first,) = _plan([(filing, candidate)], [_row(filing, "x")])
    row = _row(filing, first.after.headline, first.after.materiality_tier.value) | {
        "excerpt": first.after.excerpt, "field_note": first.after.field_note,
        "excerpt_origin": first.after.excerpt_origin,
    }
    (second,) = _plan([(filing, candidate)], [row])
    assert isinstance(second, repair.Skip) and second.reason == "already matches its document"


def test_the_repair_leaves_subsidiary_copies_and_missing_filings_alone():
    copy = _filing(("00105952", "006260", "LS"), "20261001000101", "단일판매ㆍ공급계약체결(자회사의 주요경영사항)")
    candidate = _candidate(copy, CandidateStatus.NEEDS_REVIEW, excerpt="자회사인 엘에스일렉트릭 주식회사 의 주요경영사항신고",
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    missing = _filing(LG_INNOTEK, "20261215999999", FACILITY)
    items = _plan([(copy, candidate)], [_row(copy, "h"), _row(missing, "h"), {**_row(copy, "h"), "id": "news:1"}])
    assert [type(i) for i in items] == [repair.Skip, repair.Skip, repair.Skip]
    assert "subsidiary copy" in items[0].reason
    assert "not in the store" in items[1].reason
    assert "not a DART filing story" in items[2].reason


# --- --high-without-figures (2026-12-16) ------------------------------------
# Rows shaped as production stores them: the bare-title ones carry no
# filing_headline provenance, as the bridge wrote them before PR 135.

SK_HYNIX = ("00164779", "000660", "SK하이닉스")
SAMSUNG = ("00126380", "005930", "삼성전자")


def _stored(filing, headline, tier, reasons):
    return {
        "id": bridge.story_id_for(filing), "headline": headline, "excerpt": None,
        "materiality_tier": tier, "materiality_reasons": json.dumps(reasons),
        "retrieved_at": "2026-11-24T16:25:54.029259+00:00",
    }


def test_the_figures_selector_takes_high_generic_and_bare_titles_only():
    results = _filing(SK_HYNIX, "20260729800013", "연결재무제표기준영업(잠정)실적(공정공시)" + PAD)
    amended = _filing(SK_HYNIX, "20260831800858", "[기재정정]단일판매ㆍ공급계약체결" + PAD)
    copy = _filing(SAMSUNG, "20261209800009", "타법인주식및출자증권취득결정(종속회사의주요경영사항)")
    good = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    early_native = _filing(SAMSUNG, "20261214800841", "[기재정정]단일판매ㆍ공급계약체결")
    rows = [
        _stored(results, "연결재무제표기준영업(잠정)실적(공정공시)" + PAD, "High Signal", ["filing_event:earnings"]),
        _stored(amended, "[기재정정]단일판매ㆍ공급계약체결" + PAD, "Watchlist", ["filing_event:supply_or_sales_contract"]),
        _stored(copy, "Equity Stake or Investment Decision — 타법인주식및출자증권취득결정(종속회사의주요경영사항)",
                "High Signal", ["filing_event:equity_or_jv_investment", "filing_headline:native_title"]),
        _stored(good, "HD Hyundai Electric Co., Ltd. — ₩98.5bn new facility investment (5.32% of equity)",
                "High Signal", ["filing_headline:structured_fields"]),
        _stored(early_native, "Supply or Sales Contract — [기재정정]단일판매ㆍ공급계약체결", "Watchlist",
                ["filing_headline:native_title"]),
        {**_stored(good, "x", "High Signal", []), "id": "filing:SEC EDGAR:0001045810:x"},
    ]
    picked = [r["id"] for r in repair.select(rows, [], None, True)]
    assert picked == [rows[0]["id"], rows[1]["id"], rows[2]["id"]]
    assert repair.select(rows, [], None, False) == []


def test_the_figures_repair_rebuilds_a_subsidiary_copy_too():
    copy = _filing(SAMSUNG, "20261209800009", "타법인주식및출자증권취득결정(종속회사의주요경영사항)")
    candidate = _candidate(copy, CandidateStatus.NEEDS_REVIEW, excerpt=X.SAMSUNG_MODEXUS_SUBSIDIARY_COPY,
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    row = _stored(copy, "Equity Stake or Investment Decision — 타법인주식및출자증권취득결정(종속회사의주요경영사항)",
                  "High Signal", ["filing_headline:native_title"])
    pairs = [(copy, candidate)]
    filings = {(f.corp_code, f.rcept_no): f for f, _c in pairs}
    candidates = {(f.corp_code, f.rcept_no): c for f, c in pairs}
    (skipped,) = repair.plan([row], filings, candidates, {}, now=NOW)
    assert isinstance(skipped, repair.Skip)
    (item,) = repair.plan([row], filings, candidates, {}, now=NOW, include_subsidiary_copies=True)
    assert isinstance(item, repair.Repair)
    assert item.after.materiality_tier.value == "Watchlist"
    assert item.after.headline == (
        "Samsung Electronics — subsidiary Samsung Electronics America, Inc.: ₩19.0tn acquisition of shares "
        "in Modexus Solutions, Inc. (stake after 100%)"
    )


def test_a_stored_bare_title_rebuilds_to_a_real_headline_from_its_document():
    results = _filing(SK_HYNIX, "20260729800013", "연결재무제표기준영업(잠정)실적(공정공시)" + PAD)
    candidate = _candidate(results, CandidateStatus.NEEDS_REVIEW, excerpt=X.SK_HYNIX_RESULTS_2026Q2,
                           extraction=ExtractionState.EXTRACTED, attempts=1)
    (item,) = _plan([(results, candidate)], [_stored(
        results, "연결재무제표기준영업(잠정)실적(공정공시)" + PAD, "High Signal", ["filing_event:earnings"],
    )])
    assert item.before["headline"].endswith(PAD)
    assert event_tier(item.after) is NewsMaterialityTier.HIGH_SIGNAL
    assert item.after.headline.startswith("SK Hynix — ₩79.3tn provisional revenue")


def test_the_figures_mode_records_its_own_reason():
    assert repair.FIGURES_REPAIR_REASON == "repair_dart_figures_invariant"
    assert repair.FIGURES_REPAIR_REASON != repair.REPAIR_REASON


def test_the_repair_story_id_format_is_the_bridges():
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    assert bridge.story_id_for(filing) == "filing:OpenDART / DART:01205851:20261215801540"
    assert repair.parse_story_id(bridge.story_id_for(filing)) == ("01205851", "20261215801540")
    assert repair.parse_story_id("filing:SEC EDGAR:0001045810:x") is None


def test_the_repair_refuses_to_run_without_a_selector(capsys):
    with pytest.raises(SystemExit):
        repair.main([])
    assert "never repairs every story" in capsys.readouterr().err


def test_the_repair_imports_no_writer_but_its_own():
    import pathlib

    source = pathlib.Path(repair.__file__).read_text(encoding="utf-8")
    code = source.split('"""', 2)[2]  # past the module docstring
    assert "upsert_new_stories" not in code
    assert code.count("UPDATE editorial_stories") == 1
    assert "DELETE" not in source


# --- the Daily News worker: what it logs -----------------------------------

class _Stories:
    def __init__(self, existing=()):
        self.stored = {s: None for s in existing}

    def load_stories(self):
        return dict(self.stored)

    def upsert_new_stories(self, stories):
        for story in stories:
            self.stored.setdefault(story.id, story)
        return dict(self.stored)


def _run_worker(monkeypatch, capsys, pairs, stories, now=NOW):
    """Runs one worker tick at a fixed clock (NOW unless given), so the
    48-hour document hold is measured from the fixture's own times and
    never from the date the suite happens to run."""
    from datetime import datetime
    from types import SimpleNamespace

    from scripts import daily_news_worker
    from src.data_access import backend_factory
    from src.data_access.daily_news import daily_news_backend

    by_source = {"OpenDART / DART": pairs}
    monkeypatch.setattr(daily_news_backend, "get_editorial_story_repository", lambda _s: stories)
    monkeypatch.setattr(
        backend_factory, "get_filing_event_repository",
        lambda _s, source: SimpleNamespace(load_filing_events=lambda: tuple(f for f, _c in by_source.get(source, []))),
    )
    monkeypatch.setattr(
        backend_factory, "get_candidate_repository",
        lambda _s, source: SimpleNamespace(load_candidates=lambda: {c.id: c for _f, c in by_source.get(source, [])}),
    )
    settings = SimpleNamespace(filing_signals_enabled=True, filing_signals_lookback_days=10_000)
    daily_news_worker._run_filing_signal_projection(settings, now=datetime.fromisoformat(now))
    return capsys.readouterr().out


def test_the_worker_holds_the_0852_filings_and_says_so(monkeypatch, capsys):
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    stories = _Stories()
    out = _run_worker(monkeypatch, capsys, [(filing, _candidate(filing))], stories)
    assert stories.stored == {}
    assert f"filing signals held=1 — 1 {bridge.HELD_AWAITING_DOCUMENT}" in out
    assert "fallback headline" not in out


def test_the_worker_stops_holding_once_the_48_hour_wait_has_passed(monkeypatch, capsys):
    """The same filing, one tick after the wait expired: published with
    the fallback headline and logged once. Pins the boundary the test
    above relies on, instead of whatever day the suite runs."""
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    stories = _Stories()
    late = "2026-12-17T08:51:00+00:00"  # DETECTED + 48h + a few seconds
    out = _run_worker(monkeypatch, capsys, [(filing, _candidate(filing, detected=DETECTED))], stories, now=late)
    assert bridge.story_id_for(filing) in stories.stored
    assert f"({bridge.FALLBACK_WAIT_EXPIRED})" in out


def test_the_worker_logs_a_fallback_publication_once(monkeypatch, capsys):
    filing = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    failed = _candidate(filing, CandidateStatus.PARSE_FAILED, extraction=ExtractionState.PARSE_FAILED, attempts=1)
    stories = _Stories()
    out = _run_worker(monkeypatch, capsys, [(filing, failed)], stories)
    line = (f"filing published with fallback headline — {bridge.story_id_for(filing)} "
            f"({bridge.FALLBACK_DOCUMENT_FAILED})")
    assert line in out
    assert bridge.story_id_for(filing) in stories.stored
    again = _run_worker(monkeypatch, capsys, [(filing, failed)], stories)
    assert "fallback headline" not in again, "logged again on a later tick"


# --- the repair's write, against a real schema ------------------------------
# Skips (never fails) unless the disposable Postgres container is running;
# see tests/_postgres_test_support.py.

from tests._postgres_test_support import pg_isolated_dsn  # noqa: E402,F401 — pytest fixture

FALLBACK = "Facility Investment — 신규시설투자등"


@pytest.fixture
def seeded_repair_dsn(pg_isolated_dsn, monkeypatch):  # noqa: F811
    import psycopg
    from psycopg.rows import dict_row

    from src.data_access.postgres_state_db import candidate_repository as pg_candidates
    from src.data_access.postgres_state_db import schema as postgres_schema

    read = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    queued = _filing(LG_INNOTEK, "20261215801504", FACILITY)
    with psycopg.connect(pg_isolated_dsn, row_factory=dict_row) as conn:
        postgres_schema.migrate(conn)
        pg_candidates.upsert_new_candidates(conn, "OpenDART / DART", [
            _candidate(read, CandidateStatus.NEEDS_REVIEW, excerpt=FACILITY_TEXT,
                       extraction=ExtractionState.EXTRACTED, attempts=1),
            _candidate(queued),
        ])
        for filing in (read, queued):
            conn.execute(
                """
                INSERT INTO editorial_stories (
                    id, headline, publisher, source_url, published_at, retrieved_at, excerpt,
                    matched_companies_json, matched_themes_json, source_feed_id,
                    materiality_tier, materiality_reasons
                ) VALUES (%s, %s, 'DART', %s, '2026-12-15', '2026-12-15T08:52:16.631461+00:00', NULL,
                          '["HD Hyundai Electric"]', '[]', 'filing-opendart', 'High Signal', '[]')
                """,
                (bridge.story_id_for(filing), FALLBACK, filing.source_url),
            )
        conn.commit()

    class _S:
        state_db_url = pg_isolated_dsn

    monkeypatch.setattr(repair, "get_settings", lambda: _S())
    return pg_isolated_dsn, read, queued


def _story_row(dsn, filing):
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute("SELECT * FROM editorial_stories WHERE id = %s", (bridge.story_id_for(filing),)).fetchone()


def test_v33_adds_the_old_headline_and_excerpt_columns(seeded_repair_dsn):
    import psycopg

    dsn, _read, _queued = seeded_repair_dsn
    with psycopg.connect(dsn) as conn:
        cols = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'editorial_story_revisions'"
        ).fetchall()}
    assert {"old_headline", "old_excerpt", "old_field_note"} <= cols


def test_a_dry_run_writes_nothing(seeded_repair_dsn, capsys):
    dsn, read, _queued = seeded_repair_dsn
    assert repair.main(["--retrieved-at-prefix", "2026-12-15T08:52", "--dry-run"]) == 0
    assert _story_row(dsn, read)["headline"] == FALLBACK
    assert "DRY RUN" in capsys.readouterr().out


def test_apply_repairs_the_read_story_in_place_and_records_what_it_replaced(seeded_repair_dsn):
    import psycopg
    from psycopg.rows import dict_row

    dsn, read, queued = seeded_repair_dsn
    assert repair.main(["--retrieved-at-prefix", "2026-12-15T08:52", "--apply"]) == 0
    fixed = _story_row(dsn, read)
    assert "₩98.5bn" in fixed["headline"] and fixed["field_note"] == "Investment as filed: ₩98,500,000,000."
    assert fixed["retrieved_at"] == "2026-12-15T08:52:16.631461+00:00", "only headline/excerpt/tier/reasons change"
    assert _story_row(dsn, queued)["headline"] == FALLBACK, "a story whose document is unread is left for later"
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        (revision,) = conn.execute(
            "SELECT * FROM editorial_story_revisions WHERE reason = %s", (repair.REPAIR_REASON,)
        ).fetchall()
    assert revision["story_id"] == bridge.story_id_for(read)
    assert revision["old_headline"] == FALLBACK and revision["old_excerpt"] is None
    assert repair.main(["--retrieved-at-prefix", "2026-12-15T08:52", "--apply"]) == 0  # second run: no-op
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        assert conn.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (repair.REPAIR_REASON,)
        ).fetchone()["n"] == 1
