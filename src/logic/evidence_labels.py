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

#: Next to a machine-translated news or company-release headline, which
#: is a publisher's text, not a filing's.
SOURCE_MACHINE_TRANSLATION_LABEL = (
    f"Machine translation ({MACHINE_TRANSLATION_PROVIDER}) · not the source's own words"
)

#: Above text Eeva composed from a filing's structured field table (the
#: exact filed figure behind a rounded DART headline). Never inside a quote.
FIELD_TABLE_LABEL = "From the filing's field table"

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
