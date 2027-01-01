"""Filing-classification leftovers (2027-01-01): one section per item.

1. DART/EDGAR High needs an excerpt from the filing or a checked
   field-table excerpt (else Watchlist; the field table is pinned in
   tests/test_dart_field_table.py).
2. KOSDAQ grouped-cell contract corrections are read.
3. A bare form name is never a filing headline.
4. An EDINET 臨時報告書 card quotes 【報告内容】, not the 提出理由 clause.
5. A bare group name ("Hanwha") is never a company alias.
6. A blocked source (The Robot Report) shows nothing.
7. A correction that changes no amount or counterparty is Background, with the reason.
8. "Being added" shows no last-scan line.
Plus the repair script's plan and its guarded apply.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from scripts import repair_filing_classification_leftovers as repair
from src.data_access.daily_news import (
    company_aliases,
    dart_event_fields,
    daily_news_backend,
    filing_event_headline,
    filing_signal_bridge as B,
    source_registry,
)
from src.data_access.daily_news.editorial_matching import match_companies
from src.logic import customer_coverage, filing_display
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier
from src.models.models import FilingEvent
from tests.edinet_real_excerpts import EXCERPTS as EDINET_EXCERPTS
from tests.filing_leftovers_excerpts import EXCERPTS

HIGH = NewsMaterialityTier.HIGH_SIGNAL
WATCH = NewsMaterialityTier.WATCHLIST
BACKGROUND = NewsMaterialityTier.BACKGROUND
NOW = "2027-01-01T00:00:00+00:00"


def _dart(rcept_no: str) -> tuple[FilingEvent, str]:
    corp_code, corp_name, stock_code, report_nm, rcept_dt, excerpt = EXCERPTS[rcept_no]
    filing = FilingEvent(
        rcept_no=rcept_no, corp_code=corp_code, corp_name=corp_name, stock_code=stock_code,
        report_nm=report_nm, rcept_dt=rcept_dt, flr_nm=corp_name, pblntf_ty="I", pblntf_detail_ty="I001",
        source_url="", retrieved_at=NOW, source_name="OpenDART / DART", original_language="Korean",
    )
    return filing, excerpt


def _edgar(**overrides) -> FilingEvent:
    base = dict(
        rcept_no="0001193125-26-000001", corp_code="0001045810", corp_name="NVIDIA CORP",
        stock_code="NVDA", report_nm="10-Q", pblntf_ty="10-Q", rcept_dt="2026-12-09",
        flr_nm="NVIDIA", source_name="SEC EDGAR",
        source_url="https://www.sec.gov/Archives/edgar/x", retrieved_at=NOW,
    )
    base.update(overrides)
    return FilingEvent(**base)


# --- 1. no evidence, no High -------------------------------------------------

def test_a_dart_high_story_with_neither_excerpt_nor_field_table_is_watchlist():
    """Without a translation and without a field-table excerpt that read
    back there is no evidence from the filing on the card, so a ₩-figure
    headline stays Watchlist at most."""
    filing = FilingEvent(
        rcept_no="20261215801504", corp_code="00105961", corp_name="LG이노텍", stock_code="011070",
        report_nm="신규시설투자등", rcept_dt="2026-12-15", flr_nm="LG이노텍", pblntf_ty="I",
        pblntf_detail_ty="I001", source_url="", retrieved_at=NOW, source_name="OpenDART / DART",
        original_language="Korean",
    )
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text=None) == B.TIER_CAP_NO_FILING_EXCERPT
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text="   ") == B.TIER_CAP_NO_FILING_EXCERPT
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text="The Company decided ...") is None
    assert B.evidence_tier_cap_reason(filing, WATCH, card_text=None) is None
    assert B.NO_EVIDENCE_TIER is WATCH


def test_a_10q_fallback_story_with_no_card_excerpt_is_watchlist_with_the_reason():
    story = B.build_filing_signal_story(
        _edgar(), matched_rules=("earnings_or_results:10-Q",), retrieved_at=NOW,
        excerpt="<xbrl>0001045810 us-gaap:Revenues 35082000000</xbrl>",
    )
    assert story is not None
    assert story.headline.endswith("— Results of operations (Form 10-Q)")
    assert not story.excerpt
    assert story.materiality_tier is WATCH
    assert f"filing_tier_cap:{B.TIER_CAP_NO_FILING_EXCERPT}" in story.materiality_reasons


def test_an_edgar_story_with_an_excerpt_keeps_high():
    corp_code, corp_name, stock_code, report_nm, rcept_dt, excerpt = EXCERPTS["0001104659-26-132343"]
    story = B.build_filing_signal_story(
        _edgar(rcept_no="0001104659-26-132343", corp_code=corp_code, corp_name=corp_name, stock_code=stock_code,
               report_nm=report_nm, pblntf_ty="8-K", rcept_dt=rcept_dt),
        matched_rules=("material_agreement:8-K item 1.01",), retrieved_at=NOW, excerpt=excerpt,
    )
    assert story is not None and story.excerpt
    assert story.materiality_tier is HIGH
    assert not any(r.startswith("filing_tier_cap:") for r in story.materiality_reasons)


def test_the_evidence_cap_does_not_apply_to_edinet():
    """EDINET keeps its own stricter cap (PR 176: Background)."""
    filing = SimpleNamespace(source_name="EDINET")
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text=None) is None


def test_an_8k_item_heading_alone_is_not_the_card_excerpt():
    """Under a fallback headline the statutory heading restated the
    headline and was the card's whole text; the filing's own event
    sentence follows it, and is what the card shows now."""
    corp_code, corp_name, stock_code, report_nm, rcept_dt, excerpt = EXCERPTS["0001104659-26-132343"]
    story = B.build_filing_signal_story(
        _edgar(rcept_no="0001104659-26-132343", corp_code=corp_code, corp_name=corp_name, stock_code=stock_code,
               report_nm=report_nm, pblntf_ty="8-K", rcept_dt=rcept_dt),
        matched_rules=("material_agreement:8-K item 1.01",), retrieved_at=NOW, excerpt=excerpt,
    )
    assert not story.excerpt.startswith("Item 1.01")
    assert story.excerpt.startswith("On November 20, 2026, Navitas Semiconductor USA, Inc.")
    assert B._without_item_heading("Item 1.01. Entry into a Material Definitive Agreement.") == (
        "Item 1.01. Entry into a Material Definitive Agreement."
    )


# --- 2. KOSDAQ grouped-cell corrections --------------------------------------

def test_ap_satellites_grouped_amount_correction_is_read():
    _filing, excerpt = _dart("20261217900152")
    facts = dart_event_fields.parse_contract_amendment(excerpt)
    assert facts is not None
    assert (facts.previous_amount_won, facts.amount_won) == (9_430_000_000, 10_002_000_000)
    assert facts.amount_filed.number == "10,002,000,000" and facts.previous_amount_filed.number == "9,430,000,000"


def test_ap_satellites_correction_publishes_as_watchlist_with_what_changed():
    filing, excerpt = _dart("20261217900152")
    story = B.build_filing_signal_story(
        filing, matched_rules=("supply_or_sales_contract:단일판매ㆍ공급계약체결", "amendment_or_correction"),
        retrieved_at=NOW, excerpt=excerpt,
    )
    assert story.headline == "Asia Pacific Satellite Inc. — contract amended to ₩10.0bn (from ₩9.4bn)"
    assert story.materiality_tier is WATCH
    assert "filing_headline:structured_fields" in story.materiality_reasons
    assert f"filing_amendment:{B.AMENDMENT_REASON_CHANGE_READ}" in story.materiality_reasons
    assert filing_event_headline.is_structured_headline_filed(
        story.headline, "Asia Pacific Satellite Inc.", dart_event_fields.parse_contract_amendment(excerpt),
    )


def test_gaonchips_newly_named_counterparty_is_read_from_the_grouped_cells():
    filing, excerpt = _dart("20261210900351")
    facts = dart_event_fields.parse_contract_amendment(excerpt)
    assert facts is not None and facts.amount_won is None
    assert facts.counterparty == "주식회사 퓨리오사에이아이"
    story = B.build_filing_signal_story(
        filing, matched_rules=("supply_or_sales_contract:단일판매ㆍ공급계약체결", "amendment_or_correction"),
        retrieved_at=NOW, excerpt=excerpt,
    )
    assert story.headline == "GAONCHIPS CO., LTD. — counterparty disclosed: 주식회사 퓨리오사에이아이 (as filed)"
    assert story.materiality_tier is WATCH


def test_the_third_grouped_correction_in_the_snapshot_is_read_too():
    _filing, excerpt = _dart("20261118900192")
    facts = dart_event_fields.parse_contract_amendment(excerpt)
    assert (facts.previous_amount_won, facts.amount_won) == (11_467_454_545, 11_911_780_000)


def test_the_kospi_row_layout_is_read_as_before():
    _filing, excerpt = _dart("20261204800005")
    facts = dart_event_fields.parse_contract_amendment(excerpt)
    assert (facts.previous_amount_won, facts.amount_won) == (134_885_748_000, 133_197_524_115)


def test_a_grouped_correction_of_a_date_only_is_not_read():
    """AP Satellite's other correction changes the end date only."""
    _filing, excerpt = _dart("20261217900689")
    assert dart_event_fields.parse_contract_amendment(excerpt) is None


@pytest.mark.parametrize("region", [
    # A text cell among the amounts: the split into cells is not unambiguous.
    "4. 정정사항 정정항목 정정전 정정후 2.계약내역 - 계약금액 총액(원) - 매출액 대비(%) 9,430,000,000 변경 10,002,000,000 22",
    # A label this reader does not know.
    "4. 정정사항 정정항목 정정전 정정후 2.계약내역 - 계약금액 총액(원) - 선급금 9,430,000,000 1 10,002,000,000 2",
    # Too few cells for the labels.
    "4. 정정사항 정정항목 정정전 정정후 2.계약내역 - 계약금액 총액(원) - 매출액 대비(%) 9,430,000,000 10,002,000,000 22",
])
def test_an_ambiguous_grouped_amount_is_not_read(region):
    assert dart_event_fields.parse_contract_amendment(region) is None


def test_a_grouped_counterparty_needs_the_observed_shape():
    """An extra bullet (회사와의 관계) changes the cell count: not read."""
    text = (
        "4. 정정사항 정정항목 정정전 정정후 3. 계약상대방 - 최근 매출액(원) - 주요사업 - 회사와의 관계 "
        "글로벌 기업 - - - 주식회사 에이 100 반도체 없음"
    )
    assert dart_event_fields.parse_contract_amendment(text) is None


# --- 3. bare form names ------------------------------------------------------

@pytest.mark.parametrize("headline", ["8-K", "FORM 8-K", "10-Q", "10-K", "20-F/A", "6-K", " form 8-k ", ""])
def test_a_bare_form_name_is_recognised(headline):
    assert filing_event_headline.is_bare_form_headline(headline)


@pytest.mark.parametrize("headline", [
    "NVIDIA — Results of operations (Form 10-Q)",
    "Qualcomm Incorporated — Change of directors or officers (Form 8-K Item 5.02)",
    "The Board of Directors of NVIDIA Corporation reinstated Jen-Hsun Huang",
])
def test_a_real_headline_is_not_a_bare_form(headline):
    assert not filing_event_headline.is_bare_form_headline(headline)


def test_a_headline_equal_to_the_report_title_is_bare():
    assert filing_event_headline.is_bare_form_headline("반기보고서", report_title="반기보고서 ")
    assert filing_event_headline.is_bare_form_headline("Form S-8", form_type="S-8")


def test_a_bare_form_from_any_path_becomes_the_edgar_fallback(monkeypatch):
    """The point-of-return check: whatever path produced "8-K", the
    story gets the company-named fallback instead."""
    monkeypatch.setattr(
        B, "_event_headline",
        lambda *a, **k: filing_event_headline.HeadlineResult("8-K", "native_title"),
    )
    story = B.build_filing_signal_story(
        _edgar(report_nm="8-K", pblntf_ty="8-K"), matched_rules=("earnings_or_results:8-K item 2.02",),
        retrieved_at=NOW, excerpt="Item 2.02. Results of Operations and Financial Condition. On December 9, 2026, "
        "NVIDIA Corporation issued a press release announcing its results.",
    )
    assert story is not None
    assert story.headline != "8-K"
    assert story.headline.endswith("(Form 8-K)") or "Form 8-K" in story.headline
    assert "filing_headline:fallback" in story.materiality_reasons


def test_a_bare_form_on_another_source_is_not_published(monkeypatch):
    monkeypatch.setattr(
        B, "_event_headline",
        lambda *a, **k: filing_event_headline.HeadlineResult("신규시설투자등", "native_title"),
    )
    filing = FilingEvent(
        rcept_no="20261215801504", corp_code="00105961", corp_name="LG이노텍", stock_code="011070",
        report_nm="신규시설투자등", rcept_dt="2026-12-15", flr_nm="LG이노텍", pblntf_ty="I",
        pblntf_detail_ty="I001", source_url="", retrieved_at=NOW, source_name="OpenDART / DART",
        original_language="Korean",
    )
    assert B.build_filing_signal_story(
        filing, matched_rules=("facility_investment:신규시설투자등",), retrieved_at=NOW, excerpt="x",
    ) is None


# --- 4. EDINET event section -------------------------------------------------

def test_nidecs_card_quotes_the_event_section_not_the_clause():
    _code, _name, _category, _title, original, translation = EDINET_EXCERPTS["S100ZOE2"]
    section = filing_display.edinet_event_section(translation, original)
    assert section is not None
    assert "Reason for Submission" not in section and "Cabinet Office Ordinance" not in section
    assert section.startswith("(1) Date of Occurrence of the Event: December 16, 2026")
    summary = filing_display.clause_cut_summary(section, long_window=True)
    assert "48,907 million yen" in summary
    assert "Article 19" not in summary


def test_the_event_section_needs_the_japanese_heading():
    _code, _name, _category, _title, _original, translation = EDINET_EXCERPTS["S100ZOE2"]
    assert filing_display.edinet_event_section(translation, "１【提出理由】 …") is None
    assert filing_display.edinet_event_section(None, "２【報告内容】") is None


@pytest.mark.parametrize("heading", [
    "2. [Report Contents]", "2 [Report Content]", "2 [Report Details]",
    "2. [Details of the Report]", "2 [Content of the Report]",
])
def test_every_observed_report_contents_heading_is_found(heading):
    text = f"1 [Reason for Submission] Pursuant to Article 19. {heading} (1) Date: December 1, 2026"
    assert filing_display.edinet_event_section(text, "２【報告内容】") == "(1) Date: December 1, 2026"


def test_an_edinet_extraordinary_report_story_uses_the_event_section():
    from tests.test_edinet_event_fields import _story

    story = _story("S100ZOE2")
    assert story.excerpt.startswith("(1) Date of Occurrence of the Event")
    assert story.materiality_tier is HIGH
    assert any(r.startswith("filing_edinet") or r.startswith("filing_event:") for r in story.materiality_reasons)


# --- 5. Hanwha group name ----------------------------------------------------

def test_no_company_alias_is_a_bare_group_name():
    for entry in company_aliases.build_company_alias_entries():
        for alias in (*entry.aliases, *entry.brand_aliases, *entry.native_aliases):
            assert not company_aliases.is_group_name(alias), (entry.company_name, alias)


def test_hanwha_corporation_would_not_strip_to_a_bare_hanwha():
    assert company_aliases._aliases_for("Hanwha Corporation") == ("Hanwha Corporation",)
    assert company_aliases._aliases_for("Hanwha Ocean Co., Ltd.") == ("Hanwha Ocean Co., Ltd.", "Hanwha Ocean")


@pytest.mark.parametrize("text", [
    "Hanwha Wins First U.S. Navy Shipbuilding Contract Since Acquiring Philly Shipyard",
    "Hanwha unveils space-powered defense vision at K-DEX 2026",
    "LIG D&A and KAI Unions Oppose Hanwha's Bid for KAI Control",
])
def test_a_bare_hanwha_tags_no_hanwha_company(text):
    tagged = match_companies(text)
    assert not any("hanwha" in name.lower() for name in tagged)


def test_the_full_names_still_tag():
    tagged = match_companies("Hanwha Aerospace and Hanwha Systems to participate in K-DEX 2026")
    assert "Hanwha Aerospace Co., Ltd." in tagged and "HANWHA SYSTEMS Co., Ltd." in tagged


# --- 6. blocked source -------------------------------------------------------

def test_the_robot_report_is_blocked_with_its_reason():
    entry = next(e for e in source_registry.EDITORIAL_SOURCE_REGISTRY if e.source_id == "robot-report-rss")
    assert entry.enabled is False
    assert "403" in entry.enable_blocked_reason
    assert not source_registry.is_eligible_for_polling(entry)
    assert source_registry.validate_source_entry(entry) == ()
    assert "robot-report-rss" in source_registry.blocked_source_ids()


def _story(story_id: str, feed: str, duplicate_of: str | None = None) -> EditorialStory:
    return EditorialStory(
        id=story_id, headline=f"Headline {story_id}", publisher="P", source_url=f"https://example.com/{story_id}",
        published_at="2026-12-30T00:00:00+00:00", retrieved_at="2026-12-30T00:00:00+00:00", excerpt=None,
        matched_companies=(), matched_themes=(), source_feed_id=feed, duplicate_of_story_id=duplicate_of,
    )


def test_a_blocked_source_shows_nothing_and_its_duplicates_stand_alone():
    stories = {
        "robot": _story("robot", "robot-report-rss"),
        "dup": _story("dup", "techcrunch-rss", duplicate_of="robot"),
        "other": _story("other", "techcrunch-rss"),
        "dup-other": _story("dup-other", "techcrunch-rss", duplicate_of="other"),
    }
    shown = daily_news_backend.without_blocked_sources(stories)
    assert set(shown) == {"dup", "other", "dup-other"}
    assert shown["dup"].duplicate_of_story_id is None
    assert shown["dup-other"].duplicate_of_story_id == "other"


def test_the_json_repository_hides_blocked_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(
        daily_news_backend.editorial_story_store, "load_stories",
        lambda _cache_dir: {"robot": _story("robot", "robot-report-rss"), "ok": _story("ok", "techcrunch-rss")},
    )
    repo = daily_news_backend.JsonEditorialStoryRepository(cache_dir=tmp_path)
    assert set(repo.load_stories()) == {"ok"}
    from datetime import date
    assert set(repo.load_stories_published_since(date(2026, 12, 1))) == {"ok"}


def test_the_postgres_repository_hides_blocked_sources(monkeypatch):
    rows = {"robot": _story("robot", "robot-report-rss"), "ok": _story("ok", "techcrunch-rss")}
    monkeypatch.setattr(daily_news_backend.postgres_editorial_story, "load_stories", lambda _c: dict(rows))
    monkeypatch.setattr(
        daily_news_backend.postgres_editorial_story, "load_stories_published_since", lambda _c, _s: dict(rows),
    )
    repo = daily_news_backend.PostgresEditorialStoryRepository(conn=None)
    from datetime import date
    assert set(repo.load_stories()) == {"ok"}
    assert set(repo.load_stories_published_since(date(2026, 12, 1))) == {"ok"}


# --- 7. corrections that change nothing read --------------------------------

@pytest.mark.parametrize("rcept_no, headline", [
    ("20261214800841", "Korea Aerospace Industries, Ltd. — Supply or Sales Contract (correction)"),
    ("20261214000468", "NEXTIN Inc. — Bonus Issue Decision (correction)"),
])
def test_kai_and_nextin_corrections_are_background_with_the_reason(rcept_no, headline):
    filing, excerpt = _dart(rcept_no)
    category = "supply_or_sales_contract" if "단일판매" in filing.report_nm else "capital_raise_or_dividend"
    story = B.build_filing_signal_story(
        filing, matched_rules=(f"{category}:{filing.report_nm}", "amendment_or_correction"),
        retrieved_at=NOW, excerpt=excerpt,
    )
    assert story is not None
    assert story.materiality_tier is BACKGROUND
    assert f"filing_amendment:{B.AMENDMENT_REASON_NOTHING_READ}" in story.materiality_reasons


def test_the_amendment_reason_follows_the_tier():
    assert B.dart_amendment_reason(None) == B.AMENDMENT_REASON_NOTHING_READ
    facts = SimpleNamespace(template=dart_event_fields.CONTRACT_AMENDMENT)
    assert B.dart_amendment_reason(facts) == B.AMENDMENT_REASON_CHANGE_READ
    assert B.tier_for_dart_amendment(facts) is WATCH


# --- 8. Being added: no last-scan line --------------------------------------

def test_no_last_scan_line_before_any_successful_scan():
    never = customer_coverage.SourceScan(source="SEC EDGAR", available=True, last_success_at=None)
    live = customer_coverage.SourceScan(source="SEC EDGAR", available=True, last_success_at="2027-01-01T00:00:00+00:00")
    failed = customer_coverage.SourceScan(source="SEC EDGAR", available=False, last_success_at=None)
    assert not customer_coverage.shows_last_scan_line(never)
    assert customer_coverage.shows_last_scan_line(live)
    assert customer_coverage.shows_last_scan_line(failed)  # "unavailable": fail closed


def _company_body(status: str, scan) -> str:
    from src.ui.pages import company

    original = customer_coverage.company_source_status
    try:
        customer_coverage.company_source_status = lambda _i, _r: customer_coverage.CompanySourceStatus(
            source="SEC EDGAR", status=status, scan=scan,
        )
        return company._customer_source_status_body(None, [])
    finally:
        customer_coverage.company_source_status = original


def test_the_company_page_shows_no_last_scan_line_for_being_added():
    scan = customer_coverage.SourceScan(source="SEC EDGAR", available=True, last_success_at=None)
    body = _company_body(customer_coverage.BEING_ADDED, scan)
    assert "Being added" in body
    assert "Last successful scan" not in body


def test_the_company_page_keeps_the_line_for_a_live_company():
    scan = customer_coverage.SourceScan(source="SEC EDGAR", available=True, last_success_at="2027-01-01T00:00:00+00:00")
    body = _company_body(customer_coverage.LIVE, scan)
    assert "Live" in body and "Last successful scan" in body


# --- repair script -----------------------------------------------------------

def _row(story_id: str, **overrides) -> dict:
    base = dict(
        id=story_id, headline="", excerpt=None, excerpt_origin=None, field_note=None,
        materiality_tier="High Signal", materiality_reasons=json.dumps(["filing_event:x"]),
        matched_companies_json="[]",
    )
    base.update(overrides)
    return base


def _built(**overrides) -> EditorialStory:
    base = dict(
        id="s", headline="H", publisher="P", source_url="https://example.com/x", published_at=NOW,
        retrieved_at=NOW, excerpt=None, matched_companies=(), matched_themes=(), source_feed_id="f",
        materiality_tier=WATCH, materiality_reasons=("filing_event:x",),
    )
    base.update(overrides)
    return EditorialStory(**base)


def test_repair_caps_a_stored_high_story_without_an_excerpt():
    row = _row("filing:OpenDART / DART:1:2", headline="X — ₩1.0tn new facility investment")
    change = repair.plan_one(row, SimpleNamespace(report_nm="신규시설투자등", pblntf_ty="I"), _built(materiality_tier=HIGH))
    assert change.fixes == (repair.FIX_NO_FILING_EXCERPT,)
    assert (change.old_tier, change.new_tier) == ("High Signal", "Watchlist")
    assert json.loads(change.new_reasons_json)[-1] == "filing_tier_cap:no_filing_excerpt"
    assert change.new_headline == change.old_headline and change.new_excerpt is None


def test_repair_judges_evidence_on_the_stored_excerpt_not_the_rebuild():
    """ADTechnology's stored card has a field-table excerpt that today's
    summariser would not produce: it is what the reader sees, so High stays."""
    row = _row("filing:OpenDART / DART:1:2", headline="X — ₩41.6bn supply contract", excerpt="1. Details ...")
    assert repair.plan_one(row, SimpleNamespace(report_nm="단일판매ㆍ공급계약체결", pblntf_ty="I"), _built()) is None


def test_repair_replaces_a_bare_form_headline_from_the_rebuild():
    row = _row("filing:SEC EDGAR:1:2", headline="8-K")
    built = _built(headline="NVIDIA Corporation ... announcing its results", excerpt="The press release ...",
                   excerpt_origin="filing", materiality_tier=HIGH,
                   materiality_reasons=("filing_event:earnings_or_results", "filing_headline:excerpt"))
    change = repair.plan_one(row, SimpleNamespace(report_nm="8-K", pblntf_ty="8-K"), built)
    assert change.fixes == (repair.FIX_BARE_FORM,)
    assert change.new_headline == built.headline and change.new_excerpt == built.excerpt
    assert change.new_tier == "High Signal" and change.new_excerpt_origin == "filing"


def test_repair_moves_a_no_change_correction_to_background_with_the_reason():
    row = _row("filing:OpenDART / DART:1:2", materiality_tier="Watchlist",
               headline="KAI — Supply or Sales Contract (correction)")
    built = _built(headline=row["headline"], materiality_tier=BACKGROUND,
                   materiality_reasons=("filing_event:x", "filing_amendment:no_amount_or_counterparty_change"))
    change = repair.plan_one(row, SimpleNamespace(report_nm="[기재정정]단일판매ㆍ공급계약체결", pblntf_ty="I"), built)
    assert change.fixes == (repair.FIX_AMENDMENT_NO_CHANGE,)
    assert change.new_tier == "Background"
    assert "filing_amendment:no_amount_or_counterparty_change" in json.loads(change.new_reasons_json)
    assert change.revision_reason == "repair_filing_classification_leftovers:amendment_no_change"


def test_repair_takes_a_grouped_correction_headline_from_the_rebuild():
    row = _row("filing:OpenDART / DART:1:2", materiality_tier="Background", excerpt="stored",
               headline="Asia Pacific Satellite Inc. — Supply or Sales Contract (correction)")
    built = _built(headline="Asia Pacific Satellite Inc. — contract amended to ₩10.0bn (from ₩9.4bn)",
                   field_note="Contract value as filed: ₩10,002,000,000",
                   materiality_reasons=("filing_event:x", "filing_amendment:amount_or_counterparty_changed",
                                        "filing_headline:structured_fields"))
    change = repair.plan_one(row, SimpleNamespace(report_nm="[기재정정]단일판매ㆍ공급계약체결", pblntf_ty="I"), built)
    assert change.fixes == (repair.FIX_GROUPED_CORRECTION,)
    assert change.new_headline == built.headline and change.new_tier == "Watchlist"
    assert change.new_excerpt == "stored" and change.new_field_note == built.field_note


def test_repair_takes_the_edinet_event_section_excerpt_and_keeps_the_tier():
    row = _row("filing:EDINET:E1:S1", headline="Nidec — ¥23.9bn", excerpt="1. [Reason for Submission] ...",
               excerpt_origin="machine_translation")
    built = _built(headline="Nidec — ¥23.9bn", excerpt="(1) Date of Occurrence ...", excerpt_origin="machine_translation",
                   materiality_tier=HIGH)
    change = repair.plan_one(row, SimpleNamespace(report_nm="臨時報告書", pblntf_ty="x"), built)
    assert change.fixes == (repair.FIX_EDINET_EVENT_SECTION,)
    assert change.new_excerpt == "(1) Date of Occurrence ..." and change.new_tier == "High Signal"
    # An empty rebuilt section never blanks a card.
    assert repair.plan_one(row, SimpleNamespace(report_nm="臨時報告書", pblntf_ty="x"), _built(excerpt=None)) is None


def test_repair_skips_rows_it_cannot_rebuild_and_rows_without_a_tier():
    rows = [_row("filing:SEC EDGAR:1:2", headline="8-K", materiality_tier=None), _row("filing:SEC EDGAR:3:4")]
    candidate = SimpleNamespace(
        filing=SimpleNamespace(report_nm="8-K", pblntf_ty="8-K"), matched_rules=(),
    )
    original = repair.rebuild
    try:
        repair.rebuild = lambda _c, **_k: _built(headline="NVIDIA — Results of operations (Form 8-K)")
        planned = repair.plan(rows, {"filing:SEC EDGAR:1:2": candidate}, now=NOW)
    finally:
        repair.rebuild = original
    assert [type(p).__name__ for p in planned] == ["Skip", "Skip"]
    assert planned[0].reason == repair.NO_STORED_TIER


class _Conn:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append((" ".join(sql.split()), params))
        rowcount = self.rowcounts.pop(0) if sql.lstrip().startswith("UPDATE") else 1
        return SimpleNamespace(rowcount=rowcount)

    def transaction(self):
        import contextlib
        return contextlib.nullcontext()


def _change() -> repair.StoryChange:
    return repair.StoryChange(
        story_id="filing:SEC EDGAR:1:2", fixes=(repair.FIX_NO_FILING_EXCERPT,),
        old_headline="H", new_headline="H", old_excerpt=None, new_excerpt=None,
        old_excerpt_origin=None, new_excerpt_origin=None, old_field_note=None, new_field_note=None,
        old_tier="High Signal", new_tier="Watchlist", old_reasons_json="[]",
        new_reasons_json='["filing_tier_cap:no_filing_excerpt"]', companies_json="[]",
    )


def test_apply_guards_every_column_it_read_and_writes_a_revision_row(monkeypatch):
    import contextlib
    monkeypatch.setattr(repair, "transaction", lambda _conn: contextlib.nullcontext())
    conn = _Conn([1])
    assert repair.apply(conn, [_change()], NOW) == 1
    update, insert = conn.statements
    for column in ("headline", "excerpt", "excerpt_origin", "field_note", "materiality_tier", "materiality_reasons"):
        assert f"AND {column} IS NOT DISTINCT FROM" in update[0] or f"id = %s AND {column}" in update[0]
    assert "INSERT INTO editorial_story_revisions" in insert[0]
    assert "repair_filing_classification_leftovers:no_filing_excerpt" in insert[1]


def test_apply_aborts_when_a_row_changed_since_it_was_read(monkeypatch):
    import contextlib
    monkeypatch.setattr(repair, "transaction", lambda _conn: contextlib.nullcontext())
    with pytest.raises(RuntimeError, match="changed since it was read"):
        repair.apply(_Conn([0]), [_change()], NOW)


def test_the_repair_refuses_to_run_without_a_database(monkeypatch, capsys):
    monkeypatch.setattr(repair, "get_settings", lambda: SimpleNamespace(state_db_url=""))
    assert repair.main([]) == 2
    assert "Refusing to run" in capsys.readouterr().err
