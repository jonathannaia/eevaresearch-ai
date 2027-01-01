"""EDINET filings in English (2026-12-18): the ordinance-clause event,
the headline, the tier, and the empty-excerpt cap.

The clause table is checked against the ordinance's own text, kept in
tests/fixtures/edinet_ordinance_article19_paragraph2.json (e-Gov 法令検索,
law ID 348M50000040005, 第十九条第二項各号). The filings are real
production excerpts (tests/edinet_real_excerpts.py)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.data_access.daily_news import edinet_event_fields as E
from src.data_access.daily_news import filing_event_headline as H
from src.data_access.daily_news import filing_signal_bridge as B
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import FilingEvent
from tests.edinet_real_excerpts import EXCERPTS

HIGH = NewsMaterialityTier.HIGH_SIGNAL
EARLY = NewsMaterialityTier.WATCHLIST
BACKGROUND = NewsMaterialityTier.BACKGROUND

_ORDINANCE = json.loads(
    (Path(__file__).parent / "fixtures" / "edinet_ordinance_article19_paragraph2.json").read_text(encoding="utf-8")
)

_TRIPLETS = {
    "extraordinary_report": ("010", "053000", "180"),
    "annual_securities_report": ("010", "030000", "120"),
    "semi_annual_report": ("010", "043A00", "160"),
    "securities_registration": ("010", "023000", "030"),
    "shelf_registration": ("010", "110000", "080"),
    "amended_shelf_registration": ("010", "113001", "090"),
    "share_buyback_status": ("010", "170000", "220"),
}

_STOCK_CODES = {
    "E01955": "69650", "E01708": "63150", "E01975": "65940", "E02081": "67230", "E35948": "285A0",
    "E01991": "69200", "E01739": "65030", "E00776": "40630", "E01950": "68570", "E00775": "40620",
    "E02652": "80350", "E37584": "93480",
}


# --- the clause table is the ordinance's ------------------------------------

def test_every_item_of_the_paragraph_is_mapped_and_nothing_else():
    assert set(E.ORDINANCE_CLAUSES) == set(_ORDINANCE["items"])


@pytest.mark.parametrize("key", sorted(E.ORDINANCE_CLAUSES))
def test_each_label_is_anchored_in_its_items_own_text(key):
    clause = E.ORDINANCE_CLAUSES[key]
    assert clause.ordinance_phrase in _ORDINANCE["items"][key], (key, clause.ordinance_phrase)


def test_the_source_is_cited():
    assert "348M50000040005" in E.ORDINANCE_SOURCE
    assert _ORDINANCE["law_revision_id"] in E.ORDINANCE_SOURCE
    assert "348M50000040005" in (E.__doc__ or "")


def test_the_routine_clauses_are_background_and_the_named_events_high():
    assert E.ORDINANCE_CLAUSES["2-2"].tier == BACKGROUND
    assert E.ORDINANCE_CLAUSES["9-2"].tier == BACKGROUND
    for key in ("3", "4", "8-2", "9", "16-2"):
        assert E.ORDINANCE_CLAUSES[key].tier == HIGH, key
    for key in ("12", "19"):
        assert E.ORDINANCE_CLAUSES[key].tier == EARLY
        assert E.ORDINANCE_CLAUSES[key].high_needs_loss_figure


# --- reading the clause from 提出理由 ----------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("１【提出理由】…企業内容等の開示に関する内閣府令第19条第２項第12号及び第19号の規定に基づき… ２【報告内容】", ("12", "19")),
    ("１【提出理由】…内閣府令第19条第１項及び同条第２項第１号の規定に基づき… ２【報告内容】", ("1",)),
    ("１【提出理由】…内閣府令第19条第２項第２号の２の規定に基づき… ２【報告内容】", ("2-2",)),
    ("１【提出理由】…内閣府令第19条第２項第16号の２の規定に基づき…", ("16-2",)),
    ("１【提出理由】…内閣府令第十九条第二項第九号の規定に基づき…", ("9",)),
    ("１【提出理由】…内閣府令第19条第2項第9号の2の規定に基づき…", ("9-2",)),
    ("１【提出理由】…内閣府令第19条第２項第３号、第12号及び第19号の規定に基づき…", ("3", "12", "19")),
])
def test_cited_clauses(text, expected):
    assert E.cited_clauses(text) == expected


def test_another_articles_numbers_are_never_taken_for_a_clause():
    # 金融商品取引法第24条の５第４項 precedes the ordinance's clause in every report.
    assert E.cited_clauses("金融商品取引法第24条の５第４項の規定に基づき") == ()


def test_a_clause_after_the_report_contents_heading_is_not_the_reason():
    text = "１【提出理由】 当社は… ２【報告内容】 …内閣府令第19条第２項第９号…"
    assert E.cited_clauses(text) == ()


# --- the production filings ---------------------------------------------------

def _facts(doc_id: str):
    _code, _name, category, title, original, _translation = EXCERPTS[doc_id]
    return E.parse_edinet_facts(category, title, original)


@pytest.mark.parametrize("doc_id, clauses, tier", [
    ("S100ZP3N", ("2-2",), BACKGROUND),        # Hamamatsu: restricted stock for directors
    ("S100Z2DU", ("2-2",), BACKGROUND),        # Shin-Etsu: stock options
    ("S100Z822", ("1",), BACKGROUND),          # Renesas: RSU treasury disposal abroad
    ("S100Z4BX", ("9-2",), BACKGROUND),        # AGM voting results
    ("S100ZLYR", ("4",), HIGH),                # TOWA: change of major shareholder
    ("S100Z570", ("9",), HIGH),                # Nidec: change of representative director
    ("S100Z7D6", ("3",), HIGH),                # Nidec: sale of a specified subsidiary
    ("S100ZO38", ("16-2",), HIGH),             # Renesas: Aras acquisition
    ("S100ZOE2", ("12", "19"), HIGH),          # Nidec: ¥23.9bn extraordinary loss
    ("S100ZJWK", ("12",), EARLY),              # Kioxia: dividend from a subsidiary, no loss
    ("S100ZHS4", ("12", "19"), EARLY),         # FX loss, not extraordinary or impairment
])
def test_extraordinary_report_tiers(doc_id, clauses, tier):
    facts = _facts(doc_id)
    assert facts.clauses == clauses
    assert facts.tier == tier


def test_a_major_shareholder_change_carries_the_name_and_ratios_as_filed():
    facts = _facts("S100ZLYR")
    assert facts.body == (
        "Effissimo Capital Management Pte. Ltd. becomes a major shareholder (9.55% → 11.15% of voting rights)"
    )
    assert {"9.55%", "11.15%"} <= facts.figures


def test_a_loss_is_read_with_its_label_and_rounded_only_from_the_filed_figure():
    facts = _facts("S100ZOE2")
    assert facts.body == "Event with a significant financial impact: ¥23.9bn extraordinary loss"
    assert "¥23,914,000,000" in facts.figures  # 239億14百万円


def test_the_acquired_company_is_named_only_from_its_latin_trade_name():
    facts = _facts("S100ZO38")
    assert facts.names == ("Aras Corporation",)
    assert facts.body == "Acquisition of a subsidiary through a consolidated subsidiary: Aras Corporation"


@pytest.mark.parametrize("doc_id, qualifier", [
    ("S100ZOOR", "FY ending 2026-09"),
    ("S100ZOBD", "FY ending 2027-03"),
    ("S100ZLYU", "as of 2026-11-30"),
])
def test_periods_come_from_the_filing(doc_id, qualifier):
    assert _facts(doc_id).qualifier == qualifier


@pytest.mark.parametrize("doc_id, tier", [
    ("S100ZOOR", BACKGROUND),   # annual report
    ("S100ZOBD", BACKGROUND),   # semi-annual report
    ("S100ZIGD", BACKGROUND),   # shelf, no amount in the document
    ("S100ZO3A", BACKGROUND),   # amended shelf
    ("S100ZMI9", BACKGROUND),   # registration for restricted stock
    ("S100ZLYU", EARLY),        # buyback status, unchanged
])
def test_document_tiers(doc_id, tier):
    assert _facts(doc_id).tier == tier


def test_a_shelf_with_a_parsed_amount_is_early():
    facts = E.parse_edinet_facts("shelf_registration", "発行登録書（株券、社債券等）", "【発行予定額又は発行残高の上限】 発行予定額 50,000百万円")
    assert facts.tier == EARLY
    assert facts.detail == "planned issue ¥50.0bn"


@pytest.mark.parametrize("category", [
    "extraordinary_report", "annual_securities_report", "semi_annual_report", "securities_registration",
    "ipo_registration", "shelf_registration", "shelf_registration_supplement", "parent_company_status",
    "share_buyback_status", "amended_extraordinary_report", "amended_annual_securities_report",
])
def test_the_document_type_alone_never_makes_high(category):
    for excerpt in (None, "", "本書は…"):
        assert E.parse_edinet_facts(category, "書類", excerpt).tier != HIGH


def test_an_amended_extraordinary_report_is_early_at_most():
    _code, _name, _category, title, original, _ = EXCERPTS["S100Z570"]
    facts = E.parse_edinet_facts("amended_extraordinary_report", title, original)
    assert facts.tier == EARLY
    assert facts.qualifier == "amended report"


# --- headlines ------------------------------------------------------------------

@pytest.mark.parametrize("doc_id", sorted(EXCERPTS))
def test_every_production_headline_starts_with_the_company_and_has_no_japanese(doc_id):
    _code, name, category, _title, _original, _ = EXCERPTS[doc_id]
    result = H.edinet_event_headline(company=name, source_name="EDINET", category=category, facts=_facts(doc_id))
    assert result is not None
    assert result.headline.startswith(f"{name} — ")
    assert not E.contains_japanese(result.headline)
    assert H.is_structured_headline_filed(result.headline, name, _facts(doc_id))


@pytest.mark.parametrize("doc_id, expected", [
    ("S100ZP3N", "HAMAMATSU PHOTONICS K.K. — Restricted stock or stock-option compensation: treasury share disposal of 78,404 shares, ¥176.6m"),
    ("S100ZLYR", "TOWA Corporation — Effissimo Capital Management Pte. Ltd. becomes a major shareholder (9.55% → 11.15% of voting rights)"),
    ("S100Z570", "Nidec Corporation — Change of representative director"),
    ("S100ZOOR", "HAMAMATSU PHOTONICS K.K. — Annual Securities Report (FY ending 2026-09)"),
    ("S100ZOBD", "Nidec Corporation — Semi-Annual Report (FY ending 2027-03)"),
    ("S100ZIGD", "Tokyo Electron Limited — Shelf Registration Statement"),
    ("S100ZO3A", "Renesas Electronics Corporation — Shelf Registration Statement (amended)"),
])
def test_headlines(doc_id, expected):
    _code, name, category, _title, _original, _ = EXCERPTS[doc_id]
    assert H.edinet_event_headline(company=name, source_name="EDINET", category=category, facts=_facts(doc_id)).headline == expected


def test_a_figure_the_filing_does_not_hold_fails_the_check():
    facts = _facts("S100ZLYR")
    assert H.is_structured_headline_filed("TOWA Corporation — X (9.55% → 11.15% of voting rights)", "TOWA Corporation", facts)
    assert not H.is_structured_headline_filed("TOWA Corporation — X (9.55% → 12.15% of voting rights)", "TOWA Corporation", facts)
    assert not H.is_structured_headline_filed("TOWA Corporation — X (2025-09)", "TOWA Corporation", facts)


def test_a_detail_that_fails_the_check_falls_back_to_the_clause_label():
    facts = _facts("S100ZOE2")
    tampered = E.EdinetFacts(
        category=facts.category, clauses=facts.clauses, event_label=facts.event_label,
        body=facts.body.replace("23.9", "24.9"), tier=facts.tier, figures=facts.figures,
    )
    result = H.edinet_event_headline(company="Nidec Corporation", source_name="EDINET", category="extraordinary_report", facts=tampered)
    assert result.headline == "Nidec Corporation — Event with a significant financial impact"
    assert result.provenance == H.PROVENANCE_ORDINANCE_CLAUSE


def test_a_japanese_company_name_is_never_published():
    facts = _facts("S100Z570")
    assert H.edinet_event_headline(company="ニデック株式会社", source_name="EDINET", category="extraordinary_report", facts=facts) is None


# --- the bridge: tier, empty excerpt, document hold ------------------------------

def _filing(doc_id: str, *, retrieved_at: str = "2026-12-18T04:00:00+00:00") -> tuple[FilingEvent, tuple[str, ...]]:
    code, name, category, title, _original, _ = EXCERPTS[doc_id]
    ordinance, form, doc_type = _TRIPLETS[category]
    filing = FilingEvent(
        rcept_no=doc_id, corp_code=code, corp_name=name, stock_code=_STOCK_CODES[code], report_nm=title,
        rcept_dt="2026-12-18", flr_nm=name, pblntf_ty=form, pblntf_detail_ty=doc_type, ordinance_code=ordinance,
        source_url="", retrieved_at=retrieved_at, source_name="EDINET", original_language="Japanese",
    )
    return filing, (f"{category}:{ordinance}:{form}:{doc_type}",)


def _story(doc_id: str, *, with_document: bool = True, with_translation: bool = True):
    filing, rules = _filing(doc_id)
    _code, _name, _category, _title, original, translation = EXCERPTS[doc_id]
    return B.build_filing_signal_story(
        filing, matched_rules=rules, retrieved_at="2026-12-18T04:00:00+00:00",
        excerpt=original if with_document else None,
        excerpt_translated=translation if (with_document and with_translation) else None,
    )


def test_hamamatsus_restricted_stock_report_is_background_with_an_english_headline():
    story = _story("S100ZP3N")
    assert story.materiality_tier == BACKGROUND
    assert story.headline.startswith("HAMAMATSU PHOTONICS K.K. — Restricted stock")
    assert "filing_headline:structured_fields" in story.materiality_reasons


def test_towas_major_shareholder_change_is_high_with_its_card_text():
    story = _story("S100ZLYR")
    assert story.materiality_tier == HIGH
    assert story.excerpt


def test_an_unread_document_is_never_above_background():
    story = _story("S100ZLYR", with_document=False)
    assert story.materiality_tier == BACKGROUND
    assert f"filing_tier_cap:{B.TIER_CAP_DOCUMENT_NOT_READ}" in story.materiality_reasons
    assert story.headline == "TOWA Corporation — Extraordinary Report"


def test_no_english_on_the_card_is_never_above_background():
    story = _story("S100ZLYR", with_translation=False)
    assert story.excerpt is None
    assert story.materiality_tier == BACKGROUND
    assert f"filing_tier_cap:{B.TIER_CAP_NO_CARD_EXCERPT}" in story.materiality_reasons


def test_an_edinet_filing_is_held_until_its_document_is_read():
    filing, rules = _filing("S100ZLYR", retrieved_at="2026-12-18T04:00:00+00:00")
    pending = B.FilingDocumentContext(document_status=B.DOCUMENT_PENDING, awaiting_since="2026-12-18T04:00:00+00:00")
    assert B.document_hold_decision(filing, rules, pending, now="2026-12-18T10:00:00+00:00") == (
        True, B.HELD_AWAITING_DOCUMENT,
    )
    assert B.document_hold_decision(filing, rules, pending, now="2026-12-21T10:00:00+00:00") == (
        False, B.FALLBACK_WAIT_EXPIRED,
    )
    read = B.FilingDocumentContext(excerpt="１【提出理由】…", document_status=B.DOCUMENT_READ)
    assert B.document_hold_decision(filing, rules, read, now="2026-12-18T10:00:00+00:00") == (False, None)


def test_the_cap_is_edinets_alone():
    dart = FilingEvent(
        rcept_no="20261209800011", corp_code="00126380", corp_name="Samsung Electronics", stock_code="005930",
        report_nm="유상증자결정", rcept_dt="2026-12-09", flr_nm="삼성전자", pblntf_ty="B", pblntf_detail_ty="B001",
        source_url="", retrieved_at="2026-12-09T00:00:00+00:00", source_name="OpenDART / DART",
        original_language="Korean",
    )
    assert B.document_tier_cap_reason(dart, excerpt=None, card_text=None) is None


# --- card text cut at a clause boundary (2026-12-18) -----------------------------

from src.logic import filing_display as D  # noqa: E402


def _normalized_translation(doc_id: str) -> str:
    return " ".join(D.strip_edinet_summary_artifacts(EXCERPTS[doc_id][5]).split())


@pytest.mark.parametrize("doc_id", ["S100ZOE2", "S100ZO38"])
def test_a_translation_without_a_sentence_end_still_gets_card_text(doc_id):
    text = _normalized_translation(doc_id)
    assert D.extractive_summary(text) == ""
    cut = D.clause_cut_summary(text)
    assert cut.endswith(D.CUT_MARK)
    body = cut[: -len(D.CUT_MARK)]
    # A contiguous leading span of the stored translation: nothing
    # reworded or added but the mark.
    assert text.startswith(body)
    assert len(body) <= 320


def test_the_cut_lands_on_the_last_clause_boundary_and_drops_its_comma():
    text = "Alpha beta, gamma delta; epsilon " + "zeta " * 120
    assert D.clause_cut_summary(text) == "Alpha beta, gamma delta…"


def test_a_list_marker_bracket_is_never_a_cut():
    text = "Heading text (1) " + "word " * 100
    cut = D.clause_cut_summary(text)
    assert not cut[:-1].endswith("(1)")


def test_a_thousands_separator_is_never_a_cut():
    text = "Funds for securities 19,019,882,141,651 " + "word " * 100
    assert "19,019" not in D.clause_cut_summary(text)[:-1].split()[-1:]


def test_without_any_clause_boundary_the_cut_is_at_a_word():
    text = "word " * 100
    cut = D.clause_cut_summary(text)
    assert cut.endswith("word…") and len(cut) <= 321


def test_a_sentence_end_wins_over_a_cut():
    assert D.clause_cut_summary("A short sentence. Another one.") == "A short sentence. Another one."


@pytest.mark.parametrize("doc_id", ["S100ZOE2", "S100ZO38"])
def test_nidec_and_renesas_are_high_with_their_cut_card_text(doc_id):
    story = _story(doc_id)
    assert story.materiality_tier == HIGH
    # Since 2027-01-01 the card quotes 【報告内容】 (the event), not the
    # 提出理由 clause; Renesas's section fits the window whole.
    assert story.excerpt.startswith("(1) ")
    assert "Reason for Submission" not in story.excerpt and "Article 19" not in story.excerpt
    assert story.excerpt.endswith(D.CUT_MARK) or story.excerpt.endswith(".")
    assert not any(r.startswith("filing_tier_cap:") for r in story.materiality_reasons)
