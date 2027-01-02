"""The labels that say what a piece of reader-facing text is.

design/EVIDENCE_RULES.md: every string a reader sees has one origin, and
each origin has one label. This module holds the labels that several
surfaces share, so a machine translation reads the same on the Feed, the
Radar card, Today and Recently Updated, and none of them can drift back
to calling it "verbatim".

Pure: no Streamlit, no I/O.
"""
from __future__ import annotations

from urllib.parse import urlparse

from src.models.daily_news_models import (
    EXCERPT_ORIGIN_MACHINE_TRANSLATION,
    EXCERPT_ORIGIN_VERBATIM,
    EditorialStory,
)

#: The only translation provider in the code (src/data_access/
#: translation/deepl_provider.py). tests/test_evidence_labels.py fails if
#: another provider appears, because the label below would then be wrong.
MACHINE_TRANSLATION_PROVIDER = "DeepL"

#: Next to every machine-translated piece of a filing (R4).
FILING_MACHINE_TRANSLATION_LABEL = (
    f"Machine translation ({MACHINE_TRANSLATION_PROVIDER}) · not the filing's own words"
)

#: The heading of a non-English filing card's English section, under
#: the original-language summary (2026-12-18).
ENGLISH_SECTION_HEADING = "English"

#: What the English section says when no usable machine translation is
#: stored. Never an empty heading (2026-12-18).
TRANSLATION_UNAVAILABLE_TEXT = "Translation unavailable"

#: Next to a machine-translated news or company-release headline, which
#: is a publisher's text, not a filing's.
SOURCE_MACHINE_TRANSLATION_LABEL = (
    f"Machine translation ({MACHINE_TRANSLATION_PROVIDER}) · not the source's own words"
)

#: Above a DART filing's field note: the checked excerpt of its own field
#: table (dart_field_table: Korean label, reviewed English label, value
#: as filed, one row per line), or, where the table does not read back,
#: the exact filed figure behind a rounded headline. Never inside a quote.
FIELD_TABLE_LABEL = "From the filing's field table"

#: Inside a field note, before a won figure Eeva computed from a figure
#: filed in a larger unit (억원, 조원, …): the filed number is shown as
#: filed, and the conversion is ours (R3, G-H2). The same words the
#: published thesis uses for its own arithmetic.
COMPUTED_FIGURE_LABEL = "Eeva's calculation"

#: The sentence the issuer lane stored as a "summary" when a release had
#: no description, until 2026-12-18 (G-H1). It is ours, not the
#: publisher's, and it is untrue for newsroom feeds, so it is never
#: shown; kept only to recognise rows stored before the fix.
LEGACY_FALLBACK_SUMMARY = (
    "The company published this update through its official Investor Relations channel."
)


def publisher_summary_label(publisher: str) -> str:
    """Above an extractive excerpt of a release's own description."""
    return f"Summary · {publisher}"


def publisher_summary_text(summary: str | None, is_fallback: bool) -> str | None:
    """The stored summary when it really is an excerpt of the
    publisher's text, else None: a fallback row, the legacy fallback
    sentence, or nothing stored. The UI shows no summary for None and
    never puts the publisher's name over text that is ours (R5)."""
    if is_fallback or not summary or not summary.strip():
        return None
    if summary.strip() == LEGACY_FALLBACK_SUMMARY:
        return None
    return summary


#: The analyst-written evidence on a research thesis (R7).
ANALYST_NOTE_LABEL = "Analyst note · Eeva's reading of the filing, not a quotation"

#: Feed ids the filing bridge writes (filing_signal_bridge._FEED_ID_BY_SOURCE).
EDGAR_FEED_ID = "filing-sec-edgar"
DART_FEED_ID = "filing-opendart"
EDINET_FEED_ID = "filing-edinet"

_ORIGINAL_LANGUAGE_BY_FEED: dict[str, str] = {
    DART_FEED_ID: "Korean",
    EDINET_FEED_ID: "Japanese",
}


def verbatim_filing_label(publisher: str) -> str:
    """Above a span of an English-native filing's own text (R1)."""
    return f"Fact · verbatim from {publisher} filing"


def filing_excerpt_origin(story: EditorialStory) -> str:
    """Where a filing story's excerpt came from.

    The stored excerpt_origin when there is one. Otherwise decided by the
    feed, failing closed: only an EDGAR filing can be verbatim, because
    the bridge only ever shows DART and EDINET text in translation. A
    row stored before excerpt_origin existed is therefore never labelled
    verbatim unless it is an EDGAR filing."""
    if story.excerpt_origin in (EXCERPT_ORIGIN_VERBATIM, EXCERPT_ORIGIN_MACHINE_TRANSLATION):
        if story.excerpt_origin == EXCERPT_ORIGIN_VERBATIM and story.source_feed_id != EDGAR_FEED_ID:
            return EXCERPT_ORIGIN_MACHINE_TRANSLATION
        return story.excerpt_origin
    if story.source_feed_id == EDGAR_FEED_ID:
        return EXCERPT_ORIGIN_VERBATIM
    return EXCERPT_ORIGIN_MACHINE_TRANSLATION


def filing_original_language(source_feed_id: str | None) -> str | None:
    """"Korean" for a DART filing, "Japanese" for EDINET, None otherwise."""
    return _ORIGINAL_LANGUAGE_BY_FEED.get(source_feed_id or "")


def edinet_document_id(source_url: str | None) -> str | None:
    """The EDINET document id (e.g. "S100XXXX") from a stored EDINET API
    URL (…/api/v2/documents/{doc_id}), or None. The public portal has no
    per-document URL, so a reader needs the id to find the filing."""
    if not source_url:
        return None
    path = urlparse(source_url).path.rstrip("/")
    if "/documents/" not in path:
        return None
    doc_id = path.rsplit("/", 1)[-1].strip()
    return doc_id or None
