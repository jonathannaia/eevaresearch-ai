"""A DART card's checked excerpt from the filing's own field table
(2027-01-02): the rows behind the headline, values exactly as filed,
Korean labels with reviewed English; no excerpt when the table cannot be
read back, and then the evidence rule holds the story at Watchlist."""
from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from scripts import repair_filing_classification_leftovers as repair
from src.data_access.dart import dart_rules
from src.data_access.daily_news import dart_field_table as F
from src.data_access.daily_news import dart_structured_fields as D
from src.data_access.daily_news import filing_signal_bridge as B
from src.logic import evidence_labels
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier
from src.models.models import FilingEvent
from src.ui.components.primitives import field_note_html
from tests import dart_real_excerpts as X
from tests.filing_leftovers_excerpts import EXCERPTS

HIGH = NewsMaterialityTier.HIGH_SIGNAL
WATCH = NewsMaterialityTier.WATCHLIST
NOW = "2027-01-02T00:00:00+00:00"
KAI, HYOSUNG, DAEDUCK = "20261218800717", "20261218800784", "20261218800679"
SANIL, FADU, SAMSUNG_RESULTS = "20261218800369", "20261224900125", "20260730800077"


def _dart(rcept_no: str, excerpt: str | None = None) -> tuple[FilingEvent, str]:
    corp_code, corp_name, stock_code, report_nm, rcept_dt, original = EXCERPTS[rcept_no]
    filing = FilingEvent(
        rcept_no=rcept_no, corp_code=corp_code, corp_name=corp_name, stock_code=stock_code,
        report_nm=report_nm, rcept_dt=rcept_dt, flr_nm=corp_name, pblntf_ty="I", pblntf_detail_ty="I001",
        source_url="", retrieved_at=NOW, source_name="OpenDART / DART", original_language="Korean",
    )
    return filing, original if excerpt is None else excerpt


def _story(rcept_no: str, excerpt: str | None = None, excerpt_translated: str | None = None):
    filing, text = _dart(rcept_no, excerpt)
    return B.build_filing_signal_story(
        filing, matched_rules=tuple(dart_rules.evaluate_report_name(filing.report_nm).matched_rules),
        retrieved_at=NOW, excerpt=text, excerpt_translated=excerpt_translated,
    )


def _excerpt(text: str) -> str | None:
    return F.field_table_excerpt(D.parse_structured_fields(text), text)


# --- the rows: values as filed ---------------------------------------------

def test_kai_boeing_rows_are_the_filings_own_cells():
    assert _excerpt(EXCERPTS[KAI][5]) == (
        "계약금액(원) · Contract amount (KRW): 233,916,415,040\n"
        "매출액대비(%) · Share of recent revenue (%): 6.3\n"
        "계약상대 · Counterparty: The Boeing Company\n"
        "계약기간 시작일 · Contract period, start: 2028-01-01\n"
        "계약기간 종료일 · Contract period, end: 2033-12-31"
    )


def test_hyosung_rows_keep_the_counterparty_as_filed_and_skip_dates_filed_as_a_hyphen():
    assert _excerpt(EXCERPTS[HYOSUNG][5]) == (
        "계약금액(원) · Contract amount (KRW): 255,300,000,000\n"
        "매출액대비(%) · Share of recent revenue (%): 4.28\n"
        "계약상대 · Counterparty: 트리니티에셋매니지먼트 주식회사"
    )


def test_daeduck_facility_investment_rows():
    assert _excerpt(EXCERPTS[DAEDUCK][5]) == (
        "투자금액(원) · Investment amount (KRW): 504,000,000,000\n"
        "자기자본대비(%) · Share of equity (%): 56.17"
    )


def test_kosdaq_labels_are_printed_as_the_kosdaq_form_prints_them():
    note = _excerpt(EXCERPTS[FADU][5])
    assert note.splitlines()[:3] == [
        "계약금액 총액(원) · Total contract amount (KRW): 47,239,216,640",
        "매출액 대비(%) · Share of recent revenue (%): 51.11",
        "계약상대방 · Counterparty: 해외 Nand Flash Memory 제조사",
    ]


def test_a_withheld_counterparty_is_the_filed_hyphen_not_a_sentence_from_the_notes():
    """Sanil files "3. 계약상대 -" and explains in note 나 ("계약상대방은 …");
    the row is the table's own cell."""
    note = _excerpt(EXCERPTS[SANIL][5])
    assert "계약상대 · Counterparty: - (withheld)" in note.splitlines()
    assert "보안유지" not in note


def test_withheld_figures_are_shown_as_the_filed_hyphen():
    """A "contract value withheld" headline rests on the filed "-" cells
    (Hanwha Aerospace–INDRA, 2026-08-31, files 계약금액(원) - and
    매출액대비(%) -); they are shown as filed, marked withheld."""
    text = EXCERPTS[KAI][5].replace("계약금액(원) 233,916,415,040", "계약금액(원) -").replace(
        "매출액대비(%) 6.3", "매출액대비(%) -")
    facts = D.parse_structured_fields(text)
    assert set(facts.withheld) >= {"amount", "ratio"}
    assert F.field_table_excerpt(facts, text).splitlines()[:2] == [
        "계약금액(원) · Contract amount (KRW): - (withheld)",
        "매출액대비(%) · Share of recent revenue (%): - (withheld)",
    ]
    # A withheld field whose cell is a figure after all does not read back.
    assert F.field_table_excerpt(facts, EXCERPTS[KAI][5]) is None


def test_results_rows_show_the_filed_unit_and_label_the_conversion_as_ours():
    note = _excerpt(EXCERPTS[SAMSUNG_RESULTS][5])
    lines = note.splitlines()
    assert lines[0] == "매출액 당해실적 · Revenue, this period: 1,714,995 (단위 : 억원, ₩100 million units)"
    assert lines[1] == f"{evidence_labels.COMPUTED_FIGURE_LABEL}: ₩171,499,500,000,000"
    assert lines[2] == "매출액 전년동기대비 증감율(%) · Revenue, change on the same period a year earlier (%): 130.00"
    # The filing prints 1,813.83; the parser holds 1813.83. The row is the filing's.
    assert lines[-1].endswith(": 1,813.83")


def test_dividend_and_derivatives_loss_rows():
    assert _excerpt(X.SAMSUNG_DIVIDEND_2026Q2).splitlines() == [
        "1주당 배당금(원) 보통주식 · Dividend per share, common (KRW): 374",
        "시가배당률(%) 보통주식 · Market dividend yield, common (%): 0.1",
        "배당금총액(원) · Total dividend (KRW): 2,455,894,601,644",
        "배당기준일 · Record date: 2026-06-30",
    ]
    assert _excerpt(X.SK_HYNIX_DERIVATIVES_LOSS).splitlines() == [
        "손실발생금액(원) · Loss amount (KRW): 3,977,121,095,025",
        "자기자본대비(%) · Share of equity (%): 3.3",
    ]


@pytest.mark.parametrize("rcept_no", [KAI, HYOSUNG, DAEDUCK, SANIL, FADU, SAMSUNG_RESULTS])
def test_every_value_shown_is_a_run_of_that_filings_own_text(rcept_no):
    text = " ".join(EXCERPTS[rcept_no][5].split())
    rows = F.field_table_rows(D.parse_structured_fields(text), text)
    assert rows
    for row in rows:
        assert row.value in text
        assert all(part in text for part in row.label_ko.split())
        assert F.english_label(row.label_ko) == row.label_en


def test_every_english_label_is_a_reviewed_entry():
    """No label is composed on the fly: each row's English is a key of
    FIELD_LABELS_EN (the curated table), whatever the template."""
    for spec_rows in F._ROW_SPECS.values():
        for spec in spec_rows:
            for parts in spec.labels:
                assert F.english_label(" ".join(parts)) is not None, parts


# --- fail closed -----------------------------------------------------------

def test_a_value_from_another_filing_is_not_shown():
    """Facts from KAI's table checked against Hyosung's: no row reads back."""
    kai = D.parse_structured_fields(EXCERPTS[KAI][5])
    assert F.field_table_excerpt(kai, EXCERPTS[HYOSUNG][5]) is None


def test_a_parsed_value_the_table_does_not_print_next_to_its_label_means_no_excerpt():
    facts = D.parse_structured_fields(EXCERPTS[KAI][5])
    from dataclasses import replace
    tampered = replace(facts, amount_filed=D.FiledFigure("233,916,415,041", facts.amount_filed.unit))
    assert F.field_table_excerpt(tampered, EXCERPTS[KAI][5]) is None


def test_a_table_cut_before_a_headline_row_means_no_excerpt():
    """The ratio the headline carries must have its row: a text that the
    parser reads but whose 매출액대비 cell is not where the table puts it
    has no excerpt at all, never a partial one."""
    text = EXCERPTS[KAI][5]
    facts = D.parse_structured_fields(text)
    broken = text.replace("매출액대비(%) 6.3", "매출액대비(%) - 6.3")
    assert F.field_table_excerpt(facts, broken) is None


def test_an_unparseable_table_has_no_excerpt():
    assert F.field_table_excerpt(None, EXCERPTS[KAI][5]) is None
    assert F.field_table_excerpt(D.parse_structured_fields(EXCERPTS[KAI][5]), "") is None
    assert D.parse_structured_fields("신규시설투자등 표를 읽을 수 없음") is None


def test_templates_without_a_reviewed_row_spec_have_no_excerpt():
    facts = SimpleNamespace(template="treasury_acquisition", amount_filed=None)
    assert F.field_table_excerpt(facts, "자기주식취득 결정 1. 취득예정주식(주) 보통주식 1,000") is None


# --- the story: evidence for High ------------------------------------------

@pytest.mark.parametrize("rcept_no,amount", [
    (KAI, "₩233.9bn"), (HYOSUNG, "₩255.3bn"), (DAEDUCK, "₩504.0bn"),
])
def test_the_three_named_stories_stay_high_on_their_field_table(rcept_no, amount):
    story = _story(rcept_no)
    assert amount in story.headline
    assert not story.excerpt  # no translation: the card's evidence is the table
    assert story.materiality_tier is HIGH
    assert F.FIELD_TABLE_EVIDENCE_REASON in story.materiality_reasons
    assert not any(r.startswith("filing_tier_cap:") for r in story.materiality_reasons)
    assert story.field_note == _excerpt(EXCERPTS[rcept_no][5])


def test_every_headline_figure_is_in_a_row_of_the_excerpt():
    story = _story(KAI)
    note = story.field_note
    assert "233,916,415,040" in note  # behind "₩233.9bn"
    assert "6.3" in note              # behind "(6.3% of recent revenue)"
    assert "The Boeing Company" in note


def test_an_unparseable_table_means_no_excerpt_and_watchlist():
    """The same filing with its field table cut to the cover: the title
    still names a supply contract, but no figure and no row reads back."""
    filing, text = _dart(KAI)
    cut = text.split(" 2. 계약내역")[0]
    story = _story(KAI, excerpt=cut)
    assert D.parse_structured_fields(cut) is None
    assert story.headline == "Korea Aerospace Industries, Ltd. — Supply or Sales Contract"
    assert story.materiality_tier is WATCH
    assert story.field_note is None
    assert F.FIELD_TABLE_EVIDENCE_REASON not in story.materiality_reasons


def test_a_table_that_parses_but_does_not_read_back_is_watchlist_with_the_reason(monkeypatch):
    """The cap's own path: High by the event rules, no translation, and
    the field-table check fails — Watchlist, filing_tier_cap:no_filing_excerpt."""
    monkeypatch.setattr(F, "field_table_excerpt", lambda facts, original: None)
    story = _story(KAI)
    assert story.materiality_tier is WATCH
    assert f"filing_tier_cap:{B.TIER_CAP_NO_FILING_EXCERPT}" in story.materiality_reasons
    assert F.FIELD_TABLE_EVIDENCE_REASON not in story.materiality_reasons
    # The headline's bargain still holds: the exact filed figure is on the card.
    assert story.field_note == "Contract value as filed: ₩233,916,415,040. Term: 2028-01-01 to 2033-12-31."


def test_the_evidence_rule_accepts_either_kind_of_evidence():
    filing, _ = _dart(KAI)
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text=None, field_table=None) == B.TIER_CAP_NO_FILING_EXCERPT
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text=None, field_table="계약금액(원) · …: 1") is None
    assert B.evidence_tier_cap_reason(filing, HIGH, card_text="The Company …", field_table=None) is None


def test_edgar_gets_no_field_table_excerpt():
    filing = SimpleNamespace(source_name="SEC EDGAR")
    assert B.field_table_evidence(filing, D.parse_structured_fields(EXCERPTS[KAI][5]), EXCERPTS[KAI][5]) is None


def test_the_field_table_label_is_the_evidence_labels_wording():
    assert evidence_labels.FIELD_TABLE_LABEL == "From the filing's field table"


# --- rendering -------------------------------------------------------------

def test_the_card_shows_one_row_per_line_escaped_with_korean_tagged():
    html = field_note_html("계약상대 · Counterparty: <b>X</b>\nEeva's calculation: ₩1")
    assert html.count("<br>") == 1
    assert "&lt;b&gt;" in html and "<b>" not in html
    assert '<span lang="ko">계약상대</span>' in html


def test_the_feed_row_renders_the_rows_under_the_field_table_label():
    from src.ui.components import feed_rows
    entry = SimpleNamespace(kind=feed_rows.KIND_FILING, field_note="a · A: 1\nb · B: 2")
    html = feed_rows.field_note_html(entry)
    assert evidence_labels.FIELD_TABLE_LABEL.replace("'", "&#x27;") in html
    assert re.search(r"a · A: 1<br>b · B: 2", html)


# --- repair ------------------------------------------------------------------

def _row(**overrides) -> dict:
    base = dict(
        id="filing:OpenDART / DART:00309503:20261218800717",
        headline="KAI — ₩233.9bn supply contract", excerpt=None, excerpt_origin=None,
        field_note="Contract value as filed: ₩233,916,415,040.",
        materiality_tier="High Signal", materiality_reasons=json.dumps(["filing_event:x"]),
        matched_companies_json="[]",
    )
    base.update(overrides)
    return base


def _built(**overrides) -> EditorialStory:
    base = dict(
        id="s", headline="KAI — ₩233.9bn supply contract", publisher="P", source_url="https://example.com/x",
        published_at=NOW, retrieved_at=NOW, excerpt=None, matched_companies=(), matched_themes=(),
        source_feed_id="f", materiality_tier=HIGH, field_note="계약금액(원) · Contract amount (KRW): 233,916,415,040",
        materiality_reasons=("filing_event:x", F.FIELD_TABLE_EVIDENCE_REASON),
    )
    base.update(overrides)
    return EditorialStory(**base)


_SUPPLY = SimpleNamespace(report_nm="단일판매ㆍ공급계약체결", pblntf_ty="I")


def test_repair_writes_the_field_table_excerpt_and_keeps_high():
    change = repair.plan_one(_row(), _SUPPLY, _built())
    assert change.fixes == (repair.FIX_FIELD_TABLE_EXCERPT,)
    assert change.new_field_note == "계약금액(원) · Contract amount (KRW): 233,916,415,040"
    assert (change.old_tier, change.new_tier) == ("High Signal", "High Signal")
    assert json.loads(change.new_reasons_json)[-1] == F.FIELD_TABLE_EVIDENCE_REASON
    assert change.new_headline == change.old_headline and change.new_excerpt is None


def test_repair_writes_no_rows_under_a_headline_the_rebuild_does_not_write():
    """The rows must back the headline on the card: a stored headline the
    rebuild no longer writes keeps its note, and is then capped."""
    change = repair.plan_one(_row(headline="KAI — older headline"), _SUPPLY, _built())
    assert change.fixes == (repair.FIX_NO_FILING_EXCERPT,)
    assert change.new_field_note == change.old_field_note
    assert change.new_tier == "Watchlist"


def test_repair_caps_a_high_story_whose_table_does_not_read_back():
    built = _built(materiality_reasons=("filing_event:x",), field_note="Contract value as filed: ₩233,916,415,040.")
    change = repair.plan_one(_row(), _SUPPLY, built)
    assert change.fixes == (repair.FIX_NO_FILING_EXCERPT,)
    assert change.new_tier == "Watchlist"


def test_repair_leaves_a_story_that_already_has_its_field_table_excerpt():
    row = _row(
        field_note="계약금액(원) · Contract amount (KRW): 233,916,415,040",
        materiality_reasons=json.dumps(["filing_event:x", F.FIELD_TABLE_EVIDENCE_REASON]),
    )
    assert repair.plan_one(row, _SUPPLY, _built()) is None


def test_repair_writes_the_excerpt_on_a_watchlist_story_without_changing_its_tier():
    change = repair.plan_one(_row(materiality_tier="Watchlist"), _SUPPLY, _built(materiality_tier=WATCH))
    assert change.fixes == (repair.FIX_FIELD_TABLE_EXCERPT,)
    assert change.new_tier == "Watchlist"
