"""The machine-translation label as it sits beside translated text on
the Signals, Today and drawer surfaces (design/EVIDENCE_RULES.md, R4).

Every translated title or excerpt carries the same words —
evidence_labels.FILING_MACHINE_TRANSLATION_LABEL — directly next to it,
together with the original-language text, so a DeepL rendering is never
read as the filing's own words.
"""
from __future__ import annotations

import html

from src.logic.evidence_labels import FILING_MACHINE_TRANSLATION_LABEL
from src.models.models import Signal
from src.ui.components.primitives import cjk_html, esc


def translated_title_note_html(signal: Signal) -> str:
    """Under a title that is a machine translation (signal.title is the
    translation whenever title_translated is set — signal_promotion.
    _title): the label and the original title. Empty otherwise."""
    if not signal.title_translated:
        return ""
    language = f" ({esc(signal.original_language)})" if signal.original_language else ""
    original = cjk_html(signal.title_native, signal.original_language) if signal.title_native else "unavailable"
    return (
        f'<div class="er-mt-label">Title: {html.escape(FILING_MACHINE_TRANSLATION_LABEL, quote=False)} · '
        f"Original{language}: {original}</div>"
    )


def translated_text_note_html() -> str:
    """Under a machine-translated excerpt, whose original is shown
    beside it."""
    return (
        f'<div class="er-mt-label">{html.escape(FILING_MACHINE_TRANSLATION_LABEL, quote=False)}. '
        "The original below is the evidence.</div>"
    )
