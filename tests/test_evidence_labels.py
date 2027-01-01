"""design/EVIDENCE_RULES.md, G-C1 and G-H10: a machine translation is
never labelled verbatim, every translation is labelled where it stands,
and Eeva's own field-table sentence never sits inside a quote.

Pins the bridge (what is stored), the shared labels, every renderer of a
filing row (Compact table, Cards view, Company timeline), the Signals,
Today and drawer title notes, and the repair plan for rows stored before
the split.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from scripts import repair_translated_filing_quotes as quote_repair
from src.data_access.daily_news import filing_signal_bridge as bridge
from src.logic import evidence_labels
from src.logic.evidence_labels import (
    FIELD_TABLE_LABEL,
    FILING_MACHINE_TRANSLATION_LABEL,
    SOURCE_MACHINE_TRANSLATION_LABEL,
)
from src.models.daily_news_models import (
    EXCERPT_ORIGIN_MACHINE_TRANSLATION,
    EXCERPT_ORIGIN_VERBATIM,
    EditorialStory,
    NewsMaterialityTier,
)
from src.ui.components import editorial_coverage, feed_rows
from tests.test_dart_document_hold import (
    FACILITY,
    FACILITY_TEXT,
    HD_HYUNDAI_ELECTRIC,
    NOW,
    _candidate,
    _filing,
    _rules,
)

ROOT = Path(__file__).resolve().parent.parent

_TRANSLATION = (
    "HD Hyundai Electric decided on a new facility investment to expand its transformer production "
    "capacity at the Cheongju plant, with construction scheduled to begin in early 2027."
)
_EDINET_API_URL = "https://api.edinet-fsa.go.jp/api/v2/documents/S100ZLYR"


def _filing_story(**overrides) -> EditorialStory:
    defaults = dict(
        id="filing:OpenDART / DART:00126566:20260911800004",
        headline="Hanwha Aerospace Co., Ltd. — ₩641.1bn supply contract with The Ministry of Defence",
        publisher="OpenDART", source_url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260911800004",
        published_at="2026-12-15T00:00:00+00:00", retrieved_at="2026-12-15T00:00:00+00:00",
        excerpt="1. Type of Sales and Supply Contract Product Supply.",
        matched_companies=("Hanwha Aerospace",), matched_themes=("defense",),
        source_feed_id="filing-opendart", materiality_tier=NewsMaterialityTier.HIGH_SIGNAL,
        excerpt_origin=EXCERPT_ORIGIN_MACHINE_TRANSLATION,
        field_note="Contract value as filed: ₩641,095,389,786. Term: 2026-09-10 to 2030-09-09.",
    )
    defaults.update(overrides)
    return EditorialStory(**defaults)


def _edgar_story(**overrides) -> EditorialStory:
    defaults = dict(
        id="filing:SEC EDGAR:0001045810:0001045810-26-000200",
        headline="NVIDIA — the Board reinstated Jen-Hsun Huang as President",
        publisher="SEC EDGAR", source_url="https://www.sec.gov/Archives/edgar/x",
        published_at="2026-12-15T00:00:00+00:00", retrieved_at="2026-12-15T00:00:00+00:00",
        excerpt="On November 22, 2026, the Board of Directors reinstated Jen-Hsun Huang.",
        matched_companies=("NVIDIA",), matched_themes=("ai-buildout",),
        source_feed_id="filing-sec-edgar", materiality_tier=NewsMaterialityTier.HIGH_SIGNAL,
    )
    defaults.update(overrides)
    return EditorialStory(**defaults)


def _entry(story: EditorialStory) -> feed_rows.FeedEntry:
    return feed_rows.build_entry("editorial", story, story.materiality_tier)


# --- the label itself -------------------------------------------------------

def test_the_label_names_the_provider_and_says_it_is_not_the_filings_words():
    assert FILING_MACHINE_TRANSLATION_LABEL == "Machine translation (DeepL) · not the filing's own words"
    assert FIELD_TABLE_LABEL == "From the filing's field table"


def test_deepl_is_the_only_translation_provider_so_the_label_stays_true():
    """The label names DeepL. If another TranslationProvider appears,
    the label would be wrong for its output: this fails first."""
    providers = []
    for path in (ROOT / "src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and any(
                getattr(base, "id", getattr(base, "attr", None)) == "TranslationProvider" for base in node.bases
            ):
                providers.append(node.name)
    assert providers == ["DeepLProvider"]


# --- what the bridge stores ------------------------------------------------

def _dart_story(excerpt_translated):
    filing = _filing(HD_HYUNDAI_ELECTRIC, "20261215801540", FACILITY)
    return bridge.build_filing_signal_story(
        filing, matched_rules=_rules(FACILITY), retrieved_at=NOW,
        excerpt=FACILITY_TEXT, excerpt_translated=excerpt_translated,
    )


_FACILITY_ROWS = (
    "투자금액(원) · Investment amount (KRW): 98,500,000,000\n"
    "자기자본대비(%) · Share of equity (%): 5.32"
)


def test_a_dart_story_stores_the_translation_and_the_note_apart():
    story = _dart_story(_TRANSLATION)
    assert story.excerpt == _TRANSLATION
    assert "as filed" not in story.excerpt
    assert story.excerpt_origin == EXCERPT_ORIGIN_MACHINE_TRANSLATION
    # The field note is the filing's own field-table rows (dart_field_table).
    assert story.field_note == _FACILITY_ROWS


def test_a_dart_story_with_no_translation_keeps_only_the_note():
    story = _dart_story(None)
    assert story.excerpt is None and story.excerpt_origin is None
    assert story.field_note == _FACILITY_ROWS


def test_an_edgar_story_is_verbatim_and_has_no_note():
    from tests.test_filing_signal_bridge import _edgar

    excerpt = (
        "Item 5.02 Departure of Directors. On November 22, 2026, the Board of Directors of NVIDIA "
        "Corporation reinstated Jen-Hsun Huang as President and Chief Executive Officer of the company."
    )
    story = bridge.build_filing_signal_story(
        _edgar(), matched_rules=("governance_or_management_change:8-K item 5.02",),
        retrieved_at=NOW, excerpt=excerpt,
    )
    assert story.field_note is None
    assert story.excerpt is None or story.excerpt_origin == EXCERPT_ORIGIN_VERBATIM


# --- the feed row: Compact table and Company timeline ----------------------

def test_a_translated_filing_row_is_labelled_a_machine_translation_never_verbatim():
    entry = _entry(_filing_story())
    assert entry.quote_label == FILING_MACHINE_TRANSLATION_LABEL
    assert entry.quote_is_machine_translation and entry.original_language == "Korean"
    html = feed_rows.feed_table_html([entry])
    assert "verbatim" not in html.lower()
    assert "Machine translation (DeepL) · not the filing&#x27;s own words" in html
    assert "Original (Korean): <a href=\"https://dart.fss.or.kr/" in html


def test_the_field_note_is_its_own_line_outside_the_quote():
    html = feed_rows.feed_table_html([_entry(_filing_story())])
    quote_start = html.index('class="er-row-quote er-row-quote-translation"')
    note_start = html.index('class="er-row-field-note"')
    quote_block = html[quote_start:note_start]
    assert "as filed" not in quote_block, "the note must not sit inside the quote"
    assert "From the filing&#x27;s field table" in html[note_start:]
    assert "Contract value as filed: ₩641,095,389,786." in html[note_start:]


def test_a_row_with_only_the_note_shows_no_quote_and_the_note_labelled():
    html = feed_rows.feed_table_html([_entry(_filing_story(excerpt=None, excerpt_origin=None))])
    assert 'class="er-row-quote-text"' not in html
    assert "From the filing&#x27;s field table" in html


def test_a_legacy_dart_row_with_no_stored_origin_is_still_labelled_a_translation():
    """Fail closed: rows stored before excerpt_origin existed are
    translations whenever they are not EDGAR."""
    entry = _entry(_filing_story(excerpt_origin=None, field_note=None))
    assert entry.quote_label == FILING_MACHINE_TRANSLATION_LABEL


def test_a_stored_verbatim_origin_on_a_dart_row_is_not_believed():
    entry = _entry(_filing_story(excerpt_origin=EXCERPT_ORIGIN_VERBATIM))
    assert entry.quote_label == FILING_MACHINE_TRANSLATION_LABEL


def test_an_edgar_row_stays_verbatim():
    entry = _entry(_edgar_story())
    assert entry.quote_label == "Fact · verbatim from SEC EDGAR filing"
    assert not entry.quote_is_machine_translation


def test_an_edinet_row_links_to_the_public_portal_and_names_the_document():
    entry = _entry(_filing_story(
        id="filing:EDINET:E01708:S100ZLYR", publisher="EDINET", source_url=_EDINET_API_URL,
        source_feed_id="filing-edinet", field_note=None,
    ))
    assert entry.url == "https://disclosure2.edinet-fsa.go.jp/"
    assert entry.original_language == "Japanese"
    html = feed_rows.feed_table_html([entry])
    assert "api.edinet-fsa.go.jp" not in html
    assert "EDINET document ID S100ZLYR" in html


def test_the_company_timeline_never_puts_a_translation_in_a_blockquote():
    html = feed_rows.timeline_html([_entry(_filing_story())])
    assert "<blockquote" not in html
    assert "Machine translation (DeepL)" in html
    assert "From the filing&#x27;s field table" in html
    edgar = feed_rows.timeline_html([_entry(_edgar_story())])
    assert "<blockquote" in edgar and "Fact · verbatim from SEC EDGAR filing" in edgar


# --- the Cards view ---------------------------------------------------------

def test_the_cards_view_labels_a_translation_and_keeps_the_note_apart():
    story = _filing_story()
    assert editorial_coverage._excerpt_label(story) == (
        "Machine translation (DeepL) · not the filing&#x27;s own words"
    )
    assert "Open the original filing" in editorial_coverage._original_filing_html(story)
    assert "Contract value as filed" in editorial_coverage._field_note_html(story)
    edgar = _edgar_story()
    assert editorial_coverage._excerpt_label(edgar) == "Verbatim from the filing · SEC EDGAR"
    assert editorial_coverage._original_filing_html(edgar) == ""


def test_the_cards_view_never_links_the_edinet_api_host():
    story = _filing_story(publisher="EDINET", source_url=_EDINET_API_URL, source_feed_id="filing-edinet")
    assert editorial_coverage._story_link(story) == "https://disclosure2.edinet-fsa.go.jp/"
    assert "EDINET document ID S100ZLYR" in editorial_coverage._original_filing_html(story)


# --- Signals, Today, drawer -------------------------------------------------

def test_a_translated_signal_title_carries_the_label_and_the_original():
    from src.models.models import Direction, Horizon, Signal, Strength
    from src.ui.components.translation_notes import translated_title_note_html

    signal = Signal(
        id="sig-1", title="Decision on new facility investment", theme_slug="ai-buildout", subtheme_slug=None,
        direction=Direction.EMERGING, strength=Strength.MODERATE, horizon=Horizon.MULTI_WEEK,
        interpretation="x", evidence_count=1, related_tickers=[], last_updated="2026-12-15",
        contrary_evidence="", validation_criteria="", invalidation_criteria="", is_demo=False,
        title_native="신규시설투자등", title_translated="Decision on new facility investment",
        original_language="Korean",
    )
    note = translated_title_note_html(signal)
    assert "Machine translation (DeepL) · not the filing's own words" in note
    assert "Original (Korean)" in note and "신규시설투자등" in note
    untranslated = Signal(**{**signal.__dict__, "title_translated": None})
    assert translated_title_note_html(untranslated) == ""


# --- the repair plan --------------------------------------------------------

@pytest.mark.parametrize("excerpt, note, quote", [
    ("Investment as filed: ₩1,049,200,000,000.", "Investment as filed: ₩1,049,200,000,000.", None),
    (
        "Dividend total as filed: ₩2,455,894,601,644. Record date: 2026-06-30.",
        "Dividend total as filed: ₩2,455,894,601,644. Record date: 2026-06-30.", None,
    ),
    (
        "Value as filed: ₩19,019,882,141,651. Decision to Acquire Shares and Equity Interests",
        "Value as filed: ₩19,019,882,141,651.", "Decision to Acquire Shares and Equity Interests",
    ),
    (
        "Contract value as filed: ₩27,361,420,800. Term: 2026-12-08 to 2028-12-31. 1. Details of the Sales",
        "Contract value as filed: ₩27,361,420,800. Term: 2026-12-08 to 2028-12-31.", "1. Details of the Sales",
    ),
    ("Class of Stock: Common Stock 1 [Acquisition Status]", None, "Class of Stock: Common Stock 1 [Acquisition Status]"),
    # A sentence that merely mentions "as filed" is not the note.
    ("The amount as filed was revised.", None, "The amount as filed was revised."),
])
def test_the_legacy_note_is_split_off_only_in_its_exact_shape(excerpt, note, quote):
    assert bridge.split_legacy_field_note(excerpt) == (note, quote)


def _row(story_id, excerpt, feed="filing-opendart", **extra):
    return {
        "id": story_id, "source_feed_id": feed, "headline": "h", "excerpt": excerpt,
        "field_note": None, "excerpt_origin": None, "materiality_tier": "High Signal",
        "materiality_reasons": "[]", "matched_companies_json": "[]",
    } | extra


def test_the_repair_moves_the_note_out_and_marks_the_rest_a_translation():
    planned = quote_repair.plan([
        _row("a", "Investment as filed: ₩214,700,000,000."),
        _row("b", "Value as filed: ₩19,376,497,986. Correction Report (Notification)."),
        _row("c", "Class of Stock: Common Stock 1", feed="filing-edinet"),
        _row("d", "On November 22 the Board met.", feed="filing-sec-edgar"),
        _row("e", "x", excerpt_origin=EXCERPT_ORIGIN_MACHINE_TRANSLATION),
    ])
    a, b, c, d, e = planned
    assert (a.new_excerpt, a.new_field_note, a.new_origin) == (None, "Investment as filed: ₩214,700,000,000.", None)
    assert (b.new_excerpt, b.new_field_note, b.new_origin) == (
        "Correction Report (Notification).", "Value as filed: ₩19,376,497,986.", EXCERPT_ORIGIN_MACHINE_TRANSLATION,
    )
    assert (c.new_excerpt, c.new_field_note, c.new_origin) == (
        "Class of Stock: Common Stock 1", None, EXCERPT_ORIGIN_MACHINE_TRANSLATION,
    )
    assert isinstance(d, quote_repair.Skip) and isinstance(e, quote_repair.Skip)


def test_the_repair_moves_text_and_never_rewrites_it():
    for excerpt in (
        "Value as filed: ₩19,600,706,306. Correction Report (Notification) Regarding the Execution.",
        "Revenue as filed: ₩216,472,000,000. Operating (Preliminary) Results.",
    ):
        (item,) = quote_repair.plan([_row("x", excerpt)])
        assert f"{item.new_field_note} {item.new_excerpt}" == excerpt


# --- the schema -------------------------------------------------------------

def test_v34_is_registered_and_only_adds_columns():
    from src.data_access.postgres_state_db import schema

    versions = [v for v, _ in schema._MIGRATIONS]
    assert versions[-1] == schema.CURRENT_SCHEMA_VERSION >= 34
    assert dict(schema._MIGRATIONS)[34] is schema._V34_STATEMENTS
    assert schema._V34_STATEMENTS == (
        "ALTER TABLE editorial_stories ADD COLUMN excerpt_origin TEXT",
        "ALTER TABLE editorial_stories ADD COLUMN field_note TEXT",
        "ALTER TABLE editorial_story_revisions ADD COLUMN old_field_note TEXT",
    )


def test_the_json_store_round_trips_the_new_fields(tmp_path):
    from src.data_access.daily_news import editorial_story_store

    story = _filing_story()
    editorial_story_store.save_stories(tmp_path, {story.id: story})
    loaded = editorial_story_store.load_stories(tmp_path)[story.id]
    assert loaded.excerpt_origin == EXCERPT_ORIGIN_MACHINE_TRANSLATION
    assert loaded.field_note == story.field_note


def test_no_ui_code_hard_codes_a_verbatim_label_for_filings():
    """The verbatim wording lives in evidence_labels and the one
    EDGAR-gated branch of the Cards view; nothing else may write it."""
    offenders = [
        str(path.relative_to(ROOT)) for path in (ROOT / "src" / "ui").rglob("*.py")
        if "Fact · verbatim from" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
    assert evidence_labels.verbatim_filing_label("SEC EDGAR") == "Fact · verbatim from SEC EDGAR filing"


def test_the_source_label_is_for_news_not_filings():
    assert SOURCE_MACHINE_TRANSLATION_LABEL == "Machine translation (DeepL) · not the source's own words"
