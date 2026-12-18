"""G-H1 (design/EVIDENCE_RULES.md, R5): our own sentence is never shown
as the publisher's summary. A release with no description has no
summary; rows stored with the old fallback sentence show none, and the
repair script clears them."""
from __future__ import annotations

from scripts import repair_fallback_summaries as repair
from src.logic import evidence_labels
from src.models.daily_news_models import NewsMaterialityTier
from src.ui.components import feed_rows
from tests.test_feed_compact_view import _release

LEGACY = evidence_labels.LEGACY_FALLBACK_SUMMARY


def test_publisher_summary_text_keeps_a_real_excerpt():
    assert evidence_labels.publisher_summary_text("Samsung appointed new heads.", False) == "Samsung appointed new heads."


def test_publisher_summary_text_drops_fallback_rows_and_the_legacy_sentence():
    assert evidence_labels.publisher_summary_text(LEGACY, True) is None
    # Even a row whose flag was not set: the sentence is ours.
    assert evidence_labels.publisher_summary_text(LEGACY, False) is None
    assert evidence_labels.publisher_summary_text(None, True) is None
    assert evidence_labels.publisher_summary_text("   ", False) is None


def test_feed_row_shows_no_summary_and_no_publisher_label_for_a_fallback_row():
    entry = feed_rows.build_entry(
        "issuer", _release(eeva_summary=LEGACY, is_fallback_summary=True), NewsMaterialityTier.WATCHLIST,
    )
    assert entry.quote_text is None
    assert entry.quote_label is None


def test_feed_row_labels_a_real_excerpt_with_its_publisher():
    entry = feed_rows.build_entry("issuer", _release(), NewsMaterialityTier.WATCHLIST)
    assert entry.quote_text == "Samsung appointed new business heads."
    assert entry.quote_label == "Summary · Samsung Newsroom"


def _row(story_id, summary, flag=True):
    return {"id": story_id, "company_name": "NVIDIA", "headline": "h", "status": "Published",
            "version": 3, "eeva_summary": summary, "is_fallback_summary": int(flag)}


def test_repair_plans_only_rows_carrying_the_legacy_sentence():
    planned = repair.plan([
        _row("a", LEGACY), _row("b", "A real excerpt.", flag=False), _row("c", None, flag=False),
        _row("d", LEGACY, flag=False),
    ])
    assert [p.story_id for p in planned] == ["a", "d"]
    assert [p.is_fallback_summary for p in planned] == [True, False]
