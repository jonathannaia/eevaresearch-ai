"""Filings -> Signals bridge. Pure projection, no I/O.

A regulatory filing and a news story are different things, and this
project keeps Radar and Daily News deliberately separate. This module
does not merge them. It PROJECTS a filing that is already ingested,
already a candidate and already categorised into the one shape the
Signals feed renders, so a reader looking at the feed sees an issuer's
own 8-K next to a journalist's account of it.

WHY THIS EXISTS. NVIDIA's 2026-11-23 8-K reinstating its chief
executive was ingested, became a candidate, and could never appear in
Signals, because Signals reads editorial_stories and filings live in
candidates. The three adapters that map a filing into the Daily News
domain were built, tested, and run in shadow mode with their output
discarded. This connects the last step.

WHAT IT DOES NOT TOUCH. No scan, no pipeline, no candidate record, no
Radar surface. The adapters are called for their resolution work —
category, company identity, document URL — and the FilingDerivedNews
Candidate they return is read and dropped, never promoted or
persisted. That matters for EDINET in particular, whose candidates are
restricted to SHADOW status by validate_filing_candidate(); nothing
here changes that, because nothing here persists a candidate at all.

DORMANT BY DEFAULT. Gated on settings.filing_signals_enabled, off
unless explicitly set. The caller checks it; this module stays pure so
it can be exercised without a flag, a database or a worker."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from src.data_access.daily_news.dart_filing_candidate_adapter import map_dart_filing_to_candidate
from src.data_access.daily_news.edgar_filing_candidate_adapter import map_edgar_filing_to_candidate
from src.data_access.daily_news.edinet_filing_candidate_adapter import map_edinet_filing_to_candidate
from src.config.tracked_companies import get_tracked_companies_for_source
from src.data_access.daily_news.filing_signal_tiers import (
    AMENDMENT_CARD_LABEL,
    CATEGORY_CARD_LABELS,
    DART_DOCUMENT_DEPENDENT_CATEGORIES,
    DART_SUBSIDIARY_MARKERS,
    SUBSIDIARY_CARD_LABEL,
    base_category_of,
    dart_title_requires_figures,
    is_amendment_category,
    is_dart_subsidiary_filing,
    EDGAR_GOVERNANCE_CATEGORY,
    tier_at_most,
    tier_for_amendment,
    tier_for_edgar_governance,
    tier_for_filing_category,
    tier_for_structured_facts,
    tier_for_subsidiary_filing,
    tier_with_figures_invariant,
)
from src.data_access.daily_news import (
    dart_event_fields, dart_field_table, dart_structured_fields, edinet_event_fields, filing_event_headline,
)
from src.models.daily_news_models import NewsMaterialityTier
from src.data_access.dart import retry_policy
from src.data_access.edgar import edgar_rules
from src.logic.filing_display import (
    edinet_event_section,
    EDINET_SOURCE_NAME,
    clause_cut_summary,
    extractive_summary,
    is_readable_extracted_text,
    issuer_display_names,
    native_category_title,
    strip_dart_cover_page_header,
    strip_edinet_summary_artifacts,
    summary_is_substantive,
)
from src.logic.theme_taxonomy import themes_for_company
from src.models.daily_news_models import (
    EXCERPT_ORIGIN_MACHINE_TRANSLATION,
    EXCERPT_ORIGIN_VERBATIM,
    EditorialStory,
)
from src.models.models import FilingEvent

#: Publisher shown on the card. The filing's own venue, never an
#: outlet — a filing has no journalist.
_PUBLISHER_BY_SOURCE: dict[str, str] = {
    "SEC EDGAR": "SEC EDGAR",
    "OpenDART / DART": "OpenDART",
    "EDINET": "EDINET",
}

#: Feed id, so a filing-derived story is distinguishable from every
#: RSS source at a glance and in a query.
_FEED_ID_BY_SOURCE: dict[str, str] = {
    "SEC EDGAR": "filing-sec-edgar",
    "OpenDART / DART": "filing-opendart",
    "EDINET": "filing-edinet",
}

#: Prefix for the deterministic story id. A filing projected twice
#: produces the same id and upserts, never a duplicate card.
#: Public: editorial_reclassification.py identifies filing-derived
#: stories by this prefix, so the two cannot drift apart silently.
STORY_ID_PREFIX = "filing"
_STORY_ID_PREFIX = STORY_ID_PREFIX

#: The DART amendment marker, stripped when deriving the base title to
#: compare against.
_DART_AMENDMENT_MARKER = "[기재정정]"


# --- Pending-items 8-K re-check ---------------------------------------
# SEC publishes an 8-K's item numbers in its own `items` column, but
# not always at the moment the filing appears. When they are absent,
# edgar_rules classifies the filing "material_event_8k_pending_items"
# — items unknown — and the adapter correctly declines it, because an
# 8-K of unknown item could be anything from a change of auditor to a
# Reg FD slide deck.
#
# Nothing re-checked them. In the dry run of 2026-11-17..23 that was
# EIGHT of thirty-two filings, a quarter of the window, including
# Meta, AMD, Oracle and Western Digital — not unwanted, merely
# unresolved, and then lost permanently.
#
# The items are recoverable without a second SEC request: the filing's
# own excerpt carries them, and edgar_rules already knows how to read
# them (extract_item_numbers) and how to combine them with whatever
# scan time knew (merge_8k_item_evaluation). This re-runs that
# combination at projection time, on each tick, until it resolves.
#
# BOUNDED. An 8-K whose items never materialise is retried only within
# PENDING_RECHECK_MAX_DAYS of its filing date and then left alone. The
# alternative is re-deriving every unresolved 8-K in history on every
# tick, forever, for filings whose metadata is simply never coming.
PENDING_RECHECK_MAX_DAYS = 14

_PENDING_ITEMS_CATEGORY = "material_event_8k_pending_items"


@dataclass(frozen=True)
class FilingDocumentContext:
    """What the extraction path already knows about one filing's
    document, handed to the projection so it does not have to go and
    find it. All three fields are optional: a filing whose document was
    never successfully extracted still projects, it simply gets the
    fallback headline and no summary.

    `item_anchor` is the recorded evidence-location section ("Item
    5.02"), never a value parsed out of the excerpt text here."""

    excerpt: str | None = None
    excerpt_translated: str | None = None
    item_anchor: str | None = None
    #: DOCUMENT_PENDING or DOCUMENT_FAILED when the excerpt is missing,
    #: from candidate_document_status(); None when nothing is known (no
    #: candidate, so no document will ever be fetched).
    document_status: str | None = None
    #: When the filing was first detected, the start of its wait.
    awaiting_since: str | None = None


_NO_DOCUMENT = FilingDocumentContext()

DOCUMENT_READ = "read"
DOCUMENT_PENDING = "pending"
DOCUMENT_FAILED = "failed"


def candidate_document_status(candidate) -> str:
    """Where a DART candidate's document stands, from its own recorded
    state. FAILED only when no automatic attempt is left: a parse
    failure is never retried (the same bytes would fail the same way),
    an unsupported format never changes, and a retrieval failure is
    final once retry_policy.MAX_RETRY_ATTEMPTS attempts are used."""
    from src.models.models import CandidateStatus, ExtractionState

    if candidate.excerpt_original:
        return DOCUMENT_READ
    if candidate.extraction_state in (ExtractionState.PARSE_FAILED, ExtractionState.UNSUPPORTED_FORMAT):
        return DOCUMENT_FAILED
    if candidate.status == CandidateStatus.PARSE_FAILED:
        return DOCUMENT_FAILED
    if (
        candidate.status == CandidateStatus.RETRIEVAL_FAILED
        and retry_policy.attempts_used(candidate) >= retry_policy.MAX_RETRY_ATTEMPTS
    ):
        return DOCUMENT_FAILED
    return DOCUMENT_PENDING


def candidate_detected_at(candidate) -> str | None:
    """The first recorded transition: when the candidate was created."""
    history = getattr(candidate, "state_history", None) or []
    return history[0].at if history else None


def document_context_for(filing: FilingEvent, candidate) -> FilingDocumentContext:
    """What a candidate knows about its filing's document, as the
    projection takes it. One function, so the Daily News worker and
    scripts/repair_dart_document_stories.py read a document the same
    way. document_status is set for DART and EDINET, the two sources
    whose cards are read from their documents; EDGAR is never held
    (document_hold_decision)."""
    from src.logic.filing_display import item_anchor_label

    return FilingDocumentContext(
        excerpt=candidate.excerpt_original,
        excerpt_translated=(
            candidate.excerpt_translation.translated_text
            if candidate.excerpt_translation is not None else None
        ),
        item_anchor=item_anchor_label(candidate.evidence_location),
        document_status=(
            candidate_document_status(candidate) if filing.source_name in _HELD_SOURCES else None
        ),
        awaiting_since=candidate_detected_at(candidate),
    )


def dividend_entry_for(filing: FilingEvent, candidate) -> tuple[str, str, int] | None:
    """(corp_code, record date, won per share) for a DART cash dividend
    whose document has been read, else None: the input to
    dart_structured_fields.build_dividend_history."""
    facts = dart_structured_fields.parse_structured_fields(candidate.excerpt_original)
    if facts is None or facts.template != dart_structured_fields.CASH_DIVIDEND or facts.per_share_won is None:
        return None
    return (filing.corp_code, facts.record_date or filing.rcept_dt, facts.per_share_won)


def has_pending_items(matched_rules: tuple[str, ...] | None) -> bool:
    return any((rule or "").startswith(_PENDING_ITEMS_CATEGORY) for rule in (matched_rules or ()))


def _as_utc(value: str) -> datetime | None:
    """Parses an ISO timestamp OR a bare calendar date.

    filing.rcept_dt is a bare date ("2026-11-23") while `now` is a full
    aware timestamp, so a naive-vs-aware guard alone rejected every
    real comparison and silently disabled the whole re-check. A bare
    date is anchored at UTC midnight, which is the only reading
    available and is accurate to within a day — far inside a window
    measured in days."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def _days_between(earlier: str, later: str) -> float | None:
    """None when either value is missing or unparseable, which fails
    the window rather than opening it."""
    a, b = _as_utc(earlier), _as_utc(later)
    if a is None or b is None:
        return None
    return abs((b - a).total_seconds()) / 86400.0


def recheck_pending_8k_items(
    matched_rules: tuple[str, ...] | None,
    *,
    excerpt: str | None,
    filing_date: str,
    now: str,
    max_days: int = PENDING_RECHECK_MAX_DAYS,
) -> tuple[str, ...] | None:
    """Re-derived matched_rules when a pending 8-K's items can now be
    read from its excerpt, otherwise None (meaning: nothing changed,
    use what you had).

    Pure — reads the excerpt it is handed and performs no fetch. None
    for a filing that is not pending, has no excerpt, is outside the
    window, or whose excerpt still yields no items."""
    if not has_pending_items(matched_rules):
        return None
    if not excerpt:
        return None
    age_days = _days_between(filing_date, now)
    if age_days is None or age_days > max_days:
        return None

    excerpt_items = edgar_rules.extract_item_numbers(excerpt)
    if not excerpt_items:
        return None
    evaluation, newly_added = edgar_rules.merge_8k_item_evaluation((), excerpt_items)
    if not newly_added or not evaluation.matched_rules:
        return None
    return tuple(evaluation.matched_rules)


def story_id_for(filing: FilingEvent) -> str:
    """Deterministic and collision-free on the same key the filing
    store itself deduplicates by (source, corp_code, rcept_no) — never
    the title, which is neither unique nor stable."""
    return f"{_STORY_ID_PREFIX}:{filing.source_name}:{filing.corp_code}:{filing.rcept_no}"


def _resolve_candidate(filing: FilingEvent, matched_rules: tuple[str, ...] | None):
    """Routes to the one adapter that owns this source. Returns None
    for an unroutable source rather than guessing — a filing from a
    venue with no adapter is not projected."""
    if filing.source_name == "SEC EDGAR":
        return map_edgar_filing_to_candidate(filing, matched_rules or None)
    if filing.source_name == "EDINET":
        return map_edinet_filing_to_candidate(filing)
    if filing.source_name == "OpenDART / DART":
        # Amendments admitted here and nowhere else — see that
        # adapter's own docstring for why, and filing_signal_tiers for
        # how they are tiered once admitted.
        return map_dart_filing_to_candidate(filing, include_amendments=True)
    return None


def card_label_for(category: str) -> str | None:
    """A short label the card shows beside the tier, so an IPO
    registration does not read like an ordinary offering and an
    amendment does not read like an original filing."""
    if is_amendment_category(category):
        return AMENDMENT_CARD_LABEL
    return CATEGORY_CARD_LABELS.get(category)


#: The one source whose documents are English. Everything else gets the
#: curated document-type phrase instead of an extracted sentence — see
#: filing_event_headline.py for why.
_ENGLISH_NATIVE_SOURCE = "SEC EDGAR"


#: The Korean venue, whose major-decision disclosures carry a field
#: table the card can read directly.
_DART_SOURCE = "OpenDART / DART"

#: The sources whose projection waits for the document
#: (document_hold_decision).
_HELD_SOURCES = frozenset({_DART_SOURCE, EDINET_SOURCE_NAME})


def _dividend_change(filing: FilingEvent, facts, dividend_history):
    """How this dividend compares with the issuer's previous one.

    None for every filing that is not a dividend, and for the first
    dividend an issuer files — there is nothing to compare to, and a
    first filing is not a change."""
    if facts is None or dividend_history is None:
        return None
    prior = dart_structured_fields.prior_dividend(
        dividend_history, filing.corp_code, facts.record_date,
    )
    return dart_structured_fields.dividend_change(facts, prior)


def _dart_facts(filing: FilingEvent, excerpt: str | None):
    """The filing's own field table, parsed once per story.

    Three things need it — the tier, the headline and the exact figure
    on the card — and parsing it three times was both wasteful and a
    way for them to disagree after a future edit."""
    if filing.source_name != _DART_SOURCE:
        return None
    # The four document types dart_event_fields reads are chosen by
    # title; everything else is a field table or the results table.
    event = dart_event_fields.parse_event_fields(filing.report_nm, excerpt)
    if event is not None:
        return event
    if _DART_AMENDMENT_MARKER in (filing.report_nm or ""):
        # An amendment's figures are read only from its 정정사항 table
        # (above). The restated form below it says nothing about what
        # changed.
        return None
    return dart_structured_fields.parse_structured_fields(excerpt)


#: filing_amendment reasons: why a DART correction notice has its tier.
AMENDMENT_REASON_CHANGE_READ = "amount_or_counterparty_changed"
AMENDMENT_REASON_NOTHING_READ = "no_amount_or_counterparty_change"


def dart_amendment_reason(facts) -> str:
    """The reason tag for tier_for_dart_amendment's answer (2027-01-01),
    so a card and its revision rows say why a correction is Background."""
    if facts is not None and facts.template == dart_structured_fields.CONTRACT_AMENDMENT:
        return AMENDMENT_REASON_CHANGE_READ
    return AMENDMENT_REASON_NOTHING_READ


def tier_for_dart_amendment(facts) -> NewsMaterialityTier:
    """A DART correction notice ([기재정정]) is Background, unless its
    정정사항 table changes a contract's amount or names a counterparty
    that had been withheld (dart_event_fields.parse_contract_amendment):
    then Early, under a headline saying what changed. A new date, a
    later disclosure deadline or a contract name moves nothing a reader
    acts on (Korea batch 2, 2026-12-16)."""
    if facts is not None and facts.template == dart_structured_fields.CONTRACT_AMENDMENT:
        return NewsMaterialityTier.WATCHLIST
    return NewsMaterialityTier.BACKGROUND


def native_category_label(source_name: str, category: str) -> str:
    return native_category_title(source_name, category) or ""


def _structured_dart_headline(company: str, facts, change=None):
    """A headline built from the filing's own field table, or None.

    Tried before the curated document-type phrase because it is
    strictly more specific: "₩641.1bn supply contract with The Ministry
    of Defence of the Republic of Croatia (2.40% of recent revenue)"
    against "Supply or Sales Contract — 단일판매·공급계약체결". Returns
    None for every filing without a field table this module reads, for
    an amendment, and for a table whose figures were all withheld with
    no counterparty named — so the native-title path stays the default
    rather than the exception."""
    if facts is None:
        return None
    if facts.template in dart_structured_fields.EVENT_FIELD_TEMPLATES:
        headline = dart_event_fields.event_headline(company, facts)
    else:
        headline = dart_structured_fields.structured_headline(company, facts, change)
        if (
            headline is not None and change is not None
            and not filing_event_headline.is_structured_headline_filed(headline, company, facts)
        ):
            # "up from ₩374" is the issuer's PREVIOUS dividend filing,
            # not this one's field table, so it fails rule (b). The
            # comparison still sets the tier (tier_for_structured_facts);
            # the headline keeps only this filing's own figures
            # (design/EVIDENCE_RULES.md R2(b), 2026-12-16).
            headline = dart_structured_fields.structured_headline(company, facts, None)
    if headline is None:
        return None
    if not filing_event_headline.is_structured_headline_filed(headline, company, facts):
        # Fail closed: a number the filing's field table does not hold
        # never reaches a card. The document-type headline is used.
        return None
    return filing_event_headline.HeadlineResult(
        headline, filing_event_headline.PROVENANCE_STRUCTURED,
    )


def _dart_event_headline(filing: FilingEvent, candidate, category: str, facts, change):
    """A Korean filing's headline: its field-table template, else the
    fail-closed "[Company] — [document type]" fallback; None when
    neither can be built, and the story is then not published.

    Never the raw Korean report title (2026-12-18). The old path joined
    the document-type phrase to that title — "Supply or Sales Contract —
    [기재정정]단일판매ㆍ공급계약체결" — which named no company and put
    Korean text in an English headline. Whatever path built it, a
    headline that repeats the title falls back."""
    company = candidate.company_name
    report_title = candidate.title_native or filing.report_nm
    structured = _structured_dart_headline(company, facts, change)
    if structured is not None and not filing_event_headline.headline_repeats_report_title(
        structured.headline, report_title,
    ):
        return structured
    fallback = filing_event_headline.dart_fallback_headline(
        company=company, source_name=filing.source_name, category=category,
        report_title=report_title,
    )
    if fallback is None or filing_event_headline.headline_repeats_report_title(
        fallback.headline, report_title,
    ):
        return None
    return fallback


def _event_headline(
    filing: FilingEvent,
    candidate,
    category: str,
    excerpt: str | None,
    item_anchor: str | None,
    facts=None,
    change=None,
) -> filing_event_headline.HeadlineResult | None:
    """The card's title line. Never the bare form name.

    EDGAR goes through the extractive path, which returns a verified
    span of the filing's own text or a fallback naming the company, the
    event type and the document. DART goes through its field-table
    template or the company-named fallback (_dart_event_headline), and
    is None when neither exists. EDINET goes through its ordinance-clause
    event or the company-named fallback (edinet_event_headline), never
    its Japanese title (2026-12-18)."""
    company = candidate.company_name
    if filing.source_name == _DART_SOURCE:
        return _dart_event_headline(filing, candidate, category, facts, change)
    if filing.source_name == _ENGLISH_NATIVE_SOURCE:
        return filing_event_headline.edgar_event_headline(
            company=company,
            category=category,
            excerpt=excerpt,
            form_type=filing.pblntf_ty,
            item_anchor=item_anchor,
            excerpt_is_readable=bool(excerpt) and is_readable_extracted_text(excerpt),
        )
    if filing.source_name == EDINET_SOURCE_NAME:
        return filing_event_headline.edinet_event_headline(
            company=company, source_name=filing.source_name, category=category, facts=facts,
        )
    return filing_event_headline.native_filing_headline(
        source_name=filing.source_name,
        category=category,
        # The filing's own title, never a translation: a headline is the
        # source's words or a reviewed template (design/EVIDENCE_RULES.md,
        # R2), and a DeepL title would be neither.
        title=candidate.title_native,
    )


def _remaining_after(excerpt: str, sentence: str | None) -> str:
    """The excerpt with the sentence already used as the headline
    removed from the front.

    Without this the card reads the same thing twice: an extracted
    headline IS the excerpt's first event sentence, so showing the
    excerpt underneath it repeats it verbatim. What the reader wants
    below the headline is what came NEXT."""
    normalized = " ".join((excerpt or "").split())
    if not sentence:
        return normalized
    position = normalized.find(sentence)
    if position < 0:
        return normalized
    return normalized[position + len(sentence):].strip()


#: The statutory heading an 8-K item opens with — "Item 1.01. Entry
#: into a Material Definitive Agreement." — identical on every filing
#: of that item. No period inside: every heading in Form 8-K's list is
#: one phrase, its parts separated by semicolons.
_EDGAR_ITEM_HEADING_RE = re.compile(r"^Item\s+\d{1,2}\.\d{2}\.?\s+[A-Z][^.]{2,250}\.\s+")


def _without_item_heading(excerpt: str) -> str:
    """The excerpt without its leading 8-K item heading (2027-01-01).

    Under a fallback headline ("Navitas — Material definitive agreement
    (Form 8-K Item 1.01)") the heading was the card's whole text: it
    restates the headline, and it is no evidence of the event, so a
    High story showing only it had nothing to check. What follows it is
    the filing's own statement of the event."""
    normalized = " ".join((excerpt or "").split())
    match = _EDGAR_ITEM_HEADING_RE.match(normalized)
    if match is None or not normalized[match.end():].strip():
        return normalized
    return normalized[match.end():]


#: A translated cover page, once the issuer's own name and the form
#: version marker are discounted, is two or three words of document
#: type. Real content clears this easily — "Decision to Acquire Shares
#: and Equity Securities of Other Corporations" is nine.
_MIN_INFORMATIVE_SUMMARY_WORDS = 4

_FORM_VERSION_TOKEN = re.compile(r"^\d{1,3}\.\d{1,3}$")
_PLACEHOLDER_TOKEN = re.compile(r"^(?:0+|\d{8}|\d{6}-\d{7}|[A-Z])$")
_SUMMARY_WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def _is_translated_document_masthead(text: str, issuer_names: tuple[str, ...]) -> bool:
    """True for a translated DART/EDINET cover-page masthead — e.g.
    "Semiannual Report 6.7 LG Innotek Co., Ltd." — which is a document
    type, a form version and the issuer's own name, and tells the
    reader nothing the card's title has not already said.

    filing_display._is_dart_document_header() covers the same shape but
    recognises it either by a Korean corporate registry number, which a
    short masthead like the one above does not carry, or by matching
    the words before the version marker against the display title,
    which cannot work here: the summary is English and these filings'
    titles are not translated, so there is no English title to compare
    against. This reads the English text on its own terms instead."""
    issuer_words = {
        w.lower() for name in issuer_names for w in _SUMMARY_WORD.findall(name)
    }
    informative = 0
    for token in " ".join(text.split()).split():
        bare = token.strip(".,;:()[]{}\u00b7\u2014-/")
        if not bare or _FORM_VERSION_TOKEN.match(bare) or _PLACEHOLDER_TOKEN.match(bare):
            continue
        informative += sum(
            1 for w in _SUMMARY_WORD.findall(bare) if w.lower() not in issuer_words
        )
    return informative < _MIN_INFORMATIVE_SUMMARY_WORDS


#: 臨時報告書 — an extraordinary report, also in 訂正臨時報告書.
_EDINET_EXTRAORDINARY_REPORT = "臨時報告書"


def _card_excerpt(
    filing: FilingEvent,
    *,
    excerpt: str | None,
    excerpt_translated: str | None,
    headline: str,
    headline_sentence: str | None,
    facts=None,
) -> str | None:
    """The card's summary paragraph, or None.

    Was unconditionally None, with the comment that a filing's excerpt
    is extracted by a separate path — true, but the worker already HAS
    that path's output by the time it calls this module, so the card was
    showing no summary at all for every filing while the text sat one
    function call away.

    English-native text is shown directly. Korean and Japanese text is
    shown only when a translation already exists; the native excerpt is
    never shown untranslated, because an English feed's reader cannot
    use it and this module is not permitted to translate.

    Then the same three gates the Radar card applies, in the same
    order, because the first dry run showed what skipping them costs:
    nine of eighteen summaries were translated DART cover-page
    mastheads — "Semiannual Report 6.7 LG Innotek Co., Ltd." — which
    is a heading, a form-version marker and the issuer's own name, and
    says nothing the card's title does not. is_readable_extracted_text
    passes that text happily; summary_is_substantive is the function
    written for exactly it, and its own docstring names this string.
    Returning None here is the honest answer and leaves the card
    showing its headline alone."""
    is_english = filing.source_name == _ENGLISH_NATIVE_SOURCE

    # The exact filed figure is NOT part of this text any more. It was
    # put in front of the summary, so Eeva's own sentence ("Contract
    # value as filed: ₩…") sat inside a quote labelled as the filing's
    # verbatim words (design/EVIDENCE_RULES.md, G-C1). It is now
    # EditorialStory.field_note (card_field_note below), shown on its
    # own line. `facts` is still accepted so existing callers keep
    # working; it no longer changes the result.
    del facts

    text = excerpt if is_english else excerpt_translated
    if not text or not is_readable_extracted_text(text):
        return None

    if filing.source_name == EDINET_SOURCE_NAME and _EDINET_EXTRAORDINARY_REPORT in (filing.report_nm or ""):
        # The event, not the clause it is filed under (2027-01-01).
        text = edinet_event_section(text, excerpt)
        if not text:
            return None
    elif filing.source_name == EDINET_SOURCE_NAME:
        text = strip_edinet_summary_artifacts(text)
    elif not is_english:
        text = strip_dart_cover_page_header(text)
    elif headline_sentence:
        text = _remaining_after(text, headline_sentence)
    else:
        text = _without_item_heading(text)

    # EDINET: a translated 提出理由 is often one sentence longer than the
    # summary window, so its card text is cut at a clause boundary and
    # marked "…" (clause_cut_summary, 2026-12-18). DART and EDGAR are
    # unchanged.
    summary = (
        clause_cut_summary(text, long_window=_EDINET_EXTRAORDINARY_REPORT in (filing.report_nm or ""))
        if filing.source_name == EDINET_SOURCE_NAME else extractive_summary(text)
    )
    if not summary:
        return None
    issuers = issuer_display_names(filing)
    if not summary_is_substantive(
        summary, headline, issuers,
        dart_header_rules=not is_english and filing.source_name != EDINET_SOURCE_NAME,
    ):
        return None
    if not is_english and _is_translated_document_masthead(summary, issuers):
        return None
    return summary


def field_table_evidence(filing: FilingEvent, facts, excerpt: str | None) -> str | None:
    """The checked field-table excerpt for a DART card
    (dart_field_table, 2027-01-02): the rows behind the headline, each
    re-read where the filing prints it. None for any other source, or
    when the table cannot be read back whole."""
    if filing.source_name != _DART_SOURCE or facts is None:
        return None
    return dart_field_table.field_table_excerpt(facts, excerpt)


def card_field_note(facts, field_table: str | None = None) -> str | None:
    """EditorialStory.field_note, shown on the card under "From the
    filing's field table", never inside the quote.

    The checked field-table excerpt when there is one; otherwise the
    exact filed figure, whenever the headline carried a rounded one.
    Emitted independently of any translation: these disclosures
    frequently have no translated excerpt at all, and the bargain behind
    rounding the headline is that the filed number is always on the
    card (every field-table excerpt carries the headline's figures)."""
    if field_table:
        return field_table
    return dart_structured_fields.exact_figure_note(facts) if facts is not None else None


_LEGACY_FIELD_NOTE_RE = re.compile(
    r"^(?P<note>(?:"
    + "|".join(re.escape(label) for label in sorted(
        {*dart_structured_fields.EXACT_NOTE_LABELS.values(), "Value"}, key=len, reverse=True,
    ))
    + r") as filed: \u20a9\d{1,3}(?:,\d{3})*\."
    r"(?: Term: \d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2}\.)?"
    r"(?: Record date: \d{4}-\d{2}-\d{2}\.)?)"
    r"(?:\s+(?P<rest>.+))?$",
    re.DOTALL,
)


def split_legacy_field_note(excerpt: str | None) -> tuple[str | None, str | None]:
    """(field_note, quote) from an excerpt stored before field_note
    existed, when _card_excerpt put the exact filed figure in front of
    the translated summary. Exact-format match only: the note is
    recognised by the very shape exact_figure_note() writes (one of its
    labels, "as filed: ₩<grouped digits>.", then the optional term and
    record date). Text that does not start that way is returned whole as
    the quote, with no note — never guessed at."""
    if not excerpt:
        return None, None
    match = _LEGACY_FIELD_NOTE_RE.match(excerpt)
    if match is None:
        return None, excerpt
    rest = (match.group("rest") or "").strip()
    return match.group("note"), (rest or None)


def excerpt_origin_for(filing: FilingEvent) -> str:
    """EXCERPT_ORIGIN_VERBATIM for an English-native (EDGAR) filing,
    whose card text is a span of the filing itself;
    EXCERPT_ORIGIN_MACHINE_TRANSLATION for DART and EDINET, whose card
    text is only ever the DeepL translation (_card_excerpt never shows
    the native text)."""
    if filing.source_name == _ENGLISH_NATIVE_SOURCE:
        return EXCERPT_ORIGIN_VERBATIM
    return EXCERPT_ORIGIN_MACHINE_TRANSLATION


#: The tier of an EDINET story whose document was not read, or that has
#: no English text on its card (2026-12-18).
DOCUMENT_NOT_READ_TIER = NewsMaterialityTier.BACKGROUND
#: filing_tier_cap reasons.
TIER_CAP_DOCUMENT_NOT_READ = "document_not_read"
TIER_CAP_NO_CARD_EXCERPT = "no_card_excerpt"


def document_tier_cap_reason(filing: FilingEvent, *, excerpt: str | None, card_text: str | None) -> str | None:
    """Why a story may not be above Background, or None.

    An EDINET story whose document was not read has nothing on its card
    that says what happened, whatever its document type: it is
    Background (the document hold waits DOCUMENT_WAIT_MAX_HOURS for it
    first). It also needs English text on its card: its event and tier
    are read from a Japanese document, and with no translated excerpt
    shown the reader has nothing to check them against — three of the
    last twelve EDINET stories were High or Early with an empty excerpt
    (2026-12-18).

    EDINET only, deliberately. DART keeps its own rule — a card without
    its document is Early at most, and High only with filed figures in
    its headline (tier_with_figures_invariant) — and EDGAR's card text
    is the filing's own English. Extending this cap to them is a
    separate decision (design/DECISIONS.md, 2026-12-18)."""
    if filing.source_name != EDINET_SOURCE_NAME:
        return None
    if not (excerpt or "").strip():
        return TIER_CAP_DOCUMENT_NOT_READ
    if not (card_text or "").strip():
        return TIER_CAP_NO_CARD_EXCERPT
    return None


#: filing_tier_cap reason for a DART or EDGAR story held below High
#: because its card shows no excerpt from the filing (2027-01-01).
TIER_CAP_NO_FILING_EXCERPT = "no_filing_excerpt"
#: The highest tier such a story may have.
NO_EVIDENCE_TIER = NewsMaterialityTier.WATCHLIST
_EVIDENCE_CAPPED_SOURCES = frozenset({_DART_SOURCE, _ENGLISH_NATIVE_SOURCE})


def evidence_tier_cap_reason(
    filing: FilingEvent, tier: NewsMaterialityTier, *, card_text: str | None, field_table: str | None = None,
) -> str | None:
    """TIER_CAP_NO_FILING_EXCERPT when a DART or EDGAR story would be
    High with no evidence from the filing on its card, else None.

    High means material AND evidence-backed: the reader must be able to
    check the event against the filing itself. Two things count: an
    excerpt from the filing (its own words, or their labelled
    translation), or a checked excerpt of its own field table
    (dart_field_table: the rows behind the headline, values as filed,
    2027-01-02). A card with neither — a 10-K/10-Q fallback, a DART
    table that cannot be read back — has nothing to check, so it is
    Watchlist at most (2027-01-01). EDINET has its own, stricter cap
    (document_tier_cap_reason: Background)."""
    if filing.source_name not in _EVIDENCE_CAPPED_SOURCES or tier != NewsMaterialityTier.HIGH_SIGNAL:
        return None
    if (card_text or "").strip() or (field_table or "").strip():
        return None
    return TIER_CAP_NO_FILING_EXCERPT


def build_filing_signal_story(
    filing: FilingEvent,
    *,
    matched_rules: tuple[str, ...] | None,
    retrieved_at: str,
    excerpt: str | None = None,
    excerpt_translated: str | None = None,
    item_anchor: str | None = None,
    dividend_history: dict[str, list[tuple[str, int]]] | None = None,
) -> EditorialStory | None:
    """One filing -> one EditorialStory, or None.

    None whenever anything is unresolved: an unroutable source, an
    adapter that declines the filing, a category with no tier, or a
    company the tracked registry cannot name. Never a default tier and
    never an invented company — an unplaceable filing stays a filing."""
    # A pending-items 8-K gets one more chance per tick, from its own
    # excerpt, before the adapter is asked — see the re-check block
    # above for why these were being lost outright.
    recovered_rules = recheck_pending_8k_items(
        matched_rules, excerpt=excerpt,
        filing_date=filing.filed_at or filing.rcept_dt, now=retrieved_at,
    )
    if recovered_rules is not None:
        matched_rules = recovered_rules

    candidate = _resolve_candidate(filing, matched_rules)
    if candidate is None:
        return None

    category = candidate.event_category
    facts = _dart_facts(filing, excerpt)
    change = _dividend_change(filing, facts, dividend_history)

    # The filing's own figures come first: a treasury-share decision is
    # routine at ₩1bn and front-page at ₩15tn under one document type,
    # so where the filing states the size, the size decides. None from
    # here leaves the document-type table in charge, which is every
    # EDGAR and EDINET filing and most Korean ones.
    #
    # Except for a parent's report of a subsidiary's event, which is
    # Early whatever its figures say — it relays an event one level
    # down, and the subsidiary's own filing, when the subsidiary is
    # tracked, is the primary source.
    subsidiary_copy = filing.source_name == _DART_SOURCE and is_dart_subsidiary_filing(filing.report_nm)
    amendment_reason = None
    dart_amendment = filing.source_name == _DART_SOURCE and _DART_AMENDMENT_MARKER in (filing.report_nm or "")
    edinet_facts = (
        edinet_event_fields.parse_edinet_facts(category, candidate.title_native or filing.report_nm, excerpt)
        if filing.source_name == EDINET_SOURCE_NAME else None
    )
    if edinet_facts is not None:
        # A Japanese filing's tier comes from what its document says —
        # the ordinance clause, a parsed figure — never from its
        # document type alone (edinet_event_fields, 2026-12-18).
        tier = edinet_facts.tier
    elif dart_amendment:
        tier = tier_for_dart_amendment(facts)
        amendment_reason = dart_amendment_reason(facts)
    elif subsidiary_copy:
        tier = tier_for_subsidiary_filing(category)
    else:
        tier = tier_for_structured_facts(
            facts, change, filer_korean_name=filing.corp_name if filing.source_name == _DART_SOURCE else None,
        )
    if tier is None:
        if is_amendment_category(category) or _DART_AMENDMENT_MARKER in (filing.report_nm or ""):
            tier = tier_for_amendment(category, filing.report_nm or "")
        else:
            tier = tier_for_filing_category(category)
    if tier is None:
        # An unmapped category is not guessed at. See
        # filing_signal_tiers for why there is no default.
        return None
    governance_reason = None
    if filing.source_name == _ENGLISH_NATIVE_SOURCE and category == EDGAR_GOVERNANCE_CATEGORY:
        # 8-K Item 5.02: High only for a CEO or CFO change, Early for the
        # registrant's own President, read from the filing's dated event
        # sentence (2026-12-18).
        governance_tier, governance_reason = tier_for_edgar_governance(
            filing_event_headline.edgar_event_sentence(excerpt),
            tuple(name for name in (filing.corp_name, filing.flr_nm) if name),
        )
        tier = tier_at_most(tier, governance_tier)

    headline_result = _event_headline(
        filing, candidate, category, excerpt, item_anchor,
        edinet_facts if edinet_facts is not None else facts, change,
    )
    if headline_result is not None and filing_event_headline.is_bare_form_headline(
        headline_result.headline, form_type=filing.pblntf_ty, report_title=filing.report_nm,
    ):
        # Point-of-return check (2027-01-01): a form name alone ("8-K",
        # "FORM 10-Q") is never a headline, whichever path produced it.
        # EDGAR gets its company-named fallback; any other source is not
        # published without a real headline.
        headline_result = (
            filing_event_headline.HeadlineResult(
                filing_event_headline.fallback_headline(
                    candidate.company_name, category, filing.pblntf_ty, item_anchor,
                ),
                filing_event_headline.PROVENANCE_FALLBACK,
                rejected_because="bare form name",
            )
            if filing.source_name == _ENGLISH_NATIVE_SOURCE and candidate.company_name else None
        )
    if headline_result is None:
        # A DART card's title is never the filing's Korean title: with
        # no structured headline and no reviewed document-type label
        # (or no company name) to build the fallback from, the story is
        # not published. (Every lexicon category has a label; a test
        # holds that.)
        return None
    if filing.source_name == _DART_SOURCE:
        # THE invariant: High only with filed figures in the headline.
        tier = tier_with_figures_invariant(
            tier,
            headline_has_figures=(
                headline_result.provenance == filing_event_headline.PROVENANCE_STRUCTURED
                and facts is not None and facts.has_figures
            ),
        )

    company = candidate.company_name
    card_text = _card_excerpt(
        filing, excerpt=excerpt, excerpt_translated=excerpt_translated,
        headline=headline_result.headline,
        headline_sentence=headline_result.source_sentence,
    )
    field_table = field_table_evidence(filing, facts, excerpt)
    document_cap = document_tier_cap_reason(filing, excerpt=excerpt, card_text=card_text)
    if document_cap is not None:
        tier = DOCUMENT_NOT_READ_TIER
    else:
        document_cap = evidence_tier_cap_reason(filing, tier, card_text=card_text, field_table=field_table)
        if document_cap is not None:
            tier = NO_EVIDENCE_TIER

    reasons = [f"filing_event:{category}"]
    label = SUBSIDIARY_CARD_LABEL if subsidiary_copy else card_label_for(category)
    if label is not None:
        reasons.append(f"filing_label:{label}")
    if matched_rules:
        reasons.append(f"filing_rules:{','.join(matched_rules)}")

    if governance_reason is not None:
        reasons.append(f"filing_governance:{governance_reason}")
    if amendment_reason is not None:
        reasons.append(f"filing_amendment:{amendment_reason}")
    reasons.append(f"filing_headline:{headline_result.provenance}")
    if document_cap is not None:
        reasons.append(f"filing_tier_cap:{document_cap}")
    if field_table is not None:
        reasons.append(dart_field_table.FIELD_TABLE_EVIDENCE_REASON)
    return EditorialStory(
        id=story_id_for(filing),
        headline=headline_result.headline,
        publisher=_PUBLISHER_BY_SOURCE.get(filing.source_name, filing.source_name),
        source_url=candidate.official_document_url or filing.source_url or "",
        published_at=candidate.filing_date,
        retrieved_at=retrieved_at,
        excerpt=card_text,
        excerpt_origin=excerpt_origin_for(filing) if card_text else None,
        field_note=card_field_note(facts, field_table),
        matched_companies=(company,),
        # The themes the tracked company carries, from the issuer
        # registry — NOT inferred from the filing's text. A filing is
        # about its issuer, and the issuer's themes are already curated
        # and reviewed; classifying the prose instead would invent a
        # second, unreviewed taxonomy over the same companies.
        #
        # This was `()` until now, which quietly meant every per-theme
        # count across the app reported the news lane only and omitted
        # every filing. Stories persisted before this change keep their
        # empty list — upsert_new_stories() skips rows that already
        # exist — which is what scripts/backfill_filing_story_themes.py
        # is for.
        matched_themes=themes_for_company(company),
        source_feed_id=_FEED_ID_BY_SOURCE.get(filing.source_name, "filing-unknown"),
        materiality_tier=tier,
        materiality_reasons=tuple(reasons),
        identified_companies=(company,),
    )


# --- A parent's copy of a tracked subsidiary's own filing --------------
# A Korean holding company re-files its subsidiaries' major events under
# its own name: LS Corp. filed "단일판매ㆍ공급계약체결(자회사의 주요경영
# 사항)" for each of LS ELECTRIC's supply contracts, the same day, with
# the same figures, while LS ELECTRIC filed its own. When the subsidiary
# is tracked, the parent's copy is the same event twice, and only the
# subsidiary's — the primary source — is published.
#
# EVIDENCE, NOT GUESSWORK. The parent's copy names the subsidiary in its
# own text ("자회사인 엘에스일렉트릭 주식회사 의 주요경영사항신고"), and a
# copy is dropped only when ALL of these hold for some other filing in
# the same batch: a different issuer; not itself a subsidiary copy; the
# same report name once the subsidiary marker, (자율공시) and spacing are
# removed; filed within SUBSIDIARY_COPY_MAX_DAYS; and either the named
# subsidiary is that issuer (its DART Korean name or its registry name)
# or the two documents print the same exact figure of a million or more.
# The figure test is there for names DART spells two ways: SKC names
# ISC as "(주)아이에스시", while DART's own name for ISC is "ISC".
#
# HELD, NOT GUESSED. A copy that cannot be decided yet is not published
# this tick: its own document has not been read (so the subsidiary is
# unnamed), or a same-titled filing exists whose document has not been
# read either and no name matched. The projection re-runs every tick, so
# a held copy is decided once the documents arrive.
#
# WAITED FOR, NOT RACED. A copy that names a tracked subsidiary whose own
# filing is not in the batch yet is held too, for up to
# SUBSIDIARY_COPY_MAX_DAYS after it was filed: the two issuers are
# scanned separately, and a copy published one tick before the
# subsidiary's filing arrives would stay published (stories are only
# ever inserted). If the subsidiary's own filing has not arrived by
# then, the copy is published at Early. A copy whose subsidiary is not
# tracked, or that matches nothing, is published at Early at once.
SUBSIDIARY_COPY_MAX_DAYS = 3

#: Why a parent's copy was not projected.
SUBSIDIARY_COPY_DUPLICATE = "duplicate of a tracked subsidiary's own filing"
SUBSIDIARY_COPY_HELD = "subsidiary copy held until its documents are read"

_SUBSIDIARY_NAME_RE = re.compile(
    "(?:\uc790\ud68c\uc0ac|\uc885\uc18d\ud68c\uc0ac)\uc778\\s*(.+?)\\s*\uc758\\s*\uc8fc\uc694\uacbd\uc601\uc0ac\ud56d"
)  # (자회사|종속회사)인 <name> 의 주요경영사항
_LEGAL_FORM_TOKENS = ("\uc8fc\uc2dd\ud68c\uc0ac", "(\uc8fc)", "\u321c")  # 주식회사, (주), ㈜
_ENGLISH_LEGAL_TOKENS = frozenset({"CO", "LTD", "INC", "CORP", "CORPORATION", "COMPANY", "LIMITED"})
_SELF_DISCLOSURE = "(\uc790\uc728\uacf5\uc2dc)"  # (자율공시)
_FIGURE_RE = re.compile(r"\d{1,3}(?:,\d{3}){2,}")


def _within_days(a: FilingEvent, b: FilingEvent, days: int) -> bool:
    """False when either date is unreadable: no date, no match."""
    gap = _days_between(a.filed_at or a.rcept_dt, b.filed_at or b.rcept_dt)
    return gap is not None and gap <= days


def _base_report_name(report_nm: str) -> str:
    compact = "".join((report_nm or "").split())
    for marker in DART_SUBSIDIARY_MARKERS + (_SELF_DISCLOSURE,):
        compact = compact.replace(marker, "")
    return compact


def _name_key(name: str) -> str:
    text = name or ""
    for token in _LEGAL_FORM_TOKENS:
        text = text.replace(token, " ")
    words = re.findall(r"[0-9A-Za-z\uac00-\ud7a3]+", text.upper())
    return "".join(w for w in words if w not in _ENGLISH_LEGAL_TOKENS)


def named_subsidiary(excerpt: str | None) -> str | None:
    """The subsidiary a parent's copy names, as filed, or None."""
    match = _SUBSIDIARY_NAME_RE.search(" ".join((excerpt or "").split()))
    return match.group(1).strip() if match else None


def _tracked_name_keys() -> dict[str, frozenset[str]]:
    """KRX code -> the name keys a parent may call that issuer by: its
    DART Korean name and its registry name. Never a romanisation."""
    keys: dict[str, frozenset[str]] = {}
    for company in get_tracked_companies_for_source(_DART_SOURCE, active_only=False):
        names = {_name_key(company.name), _name_key(company.native_name)} - {""}
        keys[company.krx_code] = frozenset(names)
    return keys


def subsidiary_copy_decisions(
    filings: tuple[FilingEvent, ...] | list[FilingEvent],
    excerpts_by_story_id: dict[str, str | None],
    *,
    now: str,
) -> dict[str, str]:
    """story id -> SUBSIDIARY_COPY_DUPLICATE or SUBSIDIARY_COPY_HELD,
    for each parent's copy that must not be projected this time. Every
    filing not named here is projected as usual. Pure: `now` is passed
    in, and the registry is read, never written."""
    dart = [f for f in filings if f.source_name == _DART_SOURCE]
    copies = [f for f in dart if is_dart_subsidiary_filing(f.report_nm)]
    if not copies:
        return {}
    originals = [f for f in dart if not is_dart_subsidiary_filing(f.report_nm)]
    name_keys = _tracked_name_keys()
    decisions: dict[str, str] = {}
    for copy in copies:
        copy_id = story_id_for(copy)
        excerpt = excerpts_by_story_id.get(copy_id)
        same_event = [
            f for f in originals
            if f.stock_code != copy.stock_code
            and f.stock_code in name_keys
            and _base_report_name(f.report_nm) == _base_report_name(copy.report_nm)
            and _within_days(f, copy, SUBSIDIARY_COPY_MAX_DAYS)
        ]
        if not excerpt:
            if same_event:
                decisions[copy_id] = SUBSIDIARY_COPY_HELD
            # Nothing tracked filed this event: the copy cannot be a
            # duplicate, whatever subsidiary it names.
            continue
        named = _name_key(named_subsidiary(excerpt) or "")
        copy_figures = set(_FIGURE_RE.findall(excerpt))
        undecided = False
        named_tracked = {
            code for code, keys in name_keys.items() if named and named in keys and code != copy.stock_code
        }
        if named_tracked and not any(f.stock_code in named_tracked for f in same_event):
            gap = _days_between(copy.filed_at or copy.rcept_dt, now)
            # An unreadable date waits no longer: it is published, at
            # Early, rather than held forever.
            if gap is not None and gap <= SUBSIDIARY_COPY_MAX_DAYS:
                decisions[copy_id] = SUBSIDIARY_COPY_HELD
                continue
        for original in same_event:
            if named and named in name_keys.get(original.stock_code, frozenset()):
                decisions[copy_id] = SUBSIDIARY_COPY_DUPLICATE
                break
            original_excerpt = excerpts_by_story_id.get(story_id_for(original))
            if not original_excerpt:
                undecided = True
                continue
            if copy_figures & set(_FIGURE_RE.findall(original_excerpt)):
                decisions[copy_id] = SUBSIDIARY_COPY_DUPLICATE
                break
        else:
            if undecided:
                decisions[copy_id] = SUBSIDIARY_COPY_HELD
    return decisions


# --- Two results filings on one day -----------------------------------
# Korea batch 2's backtest: Sanil Electric filed two provisional-results
# disclosures on 2026-11-04. One was read into figures; the other parsed
# to nothing and would have been a second card for the same quarter
# under the bare document type. When an issuer files more than one
# provisional-results disclosure on the same day and at least one of
# them yields figures, the ones that yield none are not published. Both
# are published when both yield figures (a consolidated and a
# non-consolidated result are different numbers), and both when neither
# does (each then at Early, see tier_with_figures_invariant). Since
# 2026-12-16 a consolidated result with figures also displaces a
# same-day standalone one that has figures: one card per quarter.
#
# A sibling whose document has not been read yet is not decided here:
# the document hold covers it, and the projection re-runs every tick.
RESULTS_SIBLING_WITHOUT_FIGURES = "same-day results filing with figures published instead"
RESULTS_SIBLING_STANDALONE = "same-day consolidated results published instead"
RESULTS_SIBLING_AWAITING_CONSOLIDATED = "held until the same-day consolidated results are read"
_PROVISIONAL_RESULTS_MARKER = "(\uc7a0\uc815)\uc2e4\uc801"  # (잠정)실적
_CONSOLIDATED_MARKER = "\uc5f0\uacb0\uc7ac\ubb34\uc81c\ud45c"   # 연결재무제표


def _is_consolidated(filing: FilingEvent) -> bool:
    return _CONSOLIDATED_MARKER in "".join((filing.report_nm or "").split())


def _is_provisional_results_filing(filing: FilingEvent) -> bool:
    compact = "".join((filing.report_nm or "").split())
    return (
        filing.source_name == _DART_SOURCE
        and _PROVISIONAL_RESULTS_MARKER in compact
        and _DART_AMENDMENT_MARKER not in compact
    )


def _has_results_figures(excerpt: str | None) -> bool:
    facts = dart_structured_fields.parse_structured_fields(excerpt)
    return (
        facts is not None
        and facts.template == dart_structured_fields.PROVISIONAL_RESULTS
        and facts.has_headline_numbers
    )


def results_sibling_decisions(
    filings, excerpts_by_story_id: dict[str, str | None],
    awaiting_story_ids: frozenset[str] | set[str] = frozenset(),
) -> dict[str, str]:
    """story id -> reason for each same-issuer, same-day provisional-
    results filing that is not published. Pure.

    * When a consolidated sibling (연결재무제표기준…) has figures, every
      standalone sibling is withheld, with figures or without: one card
      per issuer per quarter, and the consolidated result is the one the
      market reads (Sanil Electric, 2026-11-04).
    * While a consolidated sibling is still held for its document
      (`awaiting_story_ids`), the standalone siblings wait too: stories
      are insert-only, so a standalone card published first would stay
      beside the consolidated one for good.
    * Otherwise, when any sibling has figures, the read siblings that
      yield none are withheld."""
    groups: dict[tuple[str, str], list[FilingEvent]] = {}
    for filing in filings:
        if _is_provisional_results_filing(filing):
            day = "".join(ch for ch in (filing.rcept_dt or "") if ch.isdigit())
            groups.setdefault((filing.corp_code, day), []).append(filing)
    decisions: dict[str, str] = {}
    for siblings in groups.values():
        if len(siblings) < 2:
            continue
        if any(_is_consolidated(f) and story_id_for(f) in awaiting_story_ids for f in siblings):
            for filing in siblings:
                if not _is_consolidated(filing) and story_id_for(filing) not in awaiting_story_ids:
                    decisions[story_id_for(filing)] = RESULTS_SIBLING_AWAITING_CONSOLIDATED
            continue
        parsed = {story_id_for(f): _has_results_figures(excerpts_by_story_id.get(story_id_for(f))) for f in siblings}
        if not any(parsed.values()):
            continue
        consolidated_with_figures = any(_is_consolidated(f) and parsed[story_id_for(f)] for f in siblings)
        for filing in siblings:
            story_id = story_id_for(filing)
            if consolidated_with_figures and not _is_consolidated(filing):
                decisions[story_id] = RESULTS_SIBLING_STANDALONE
                continue
            read = bool((excerpts_by_story_id.get(story_id) or "").strip())
            if read and not parsed[story_id]:
                decisions[story_id] = RESULTS_SIBLING_WITHOUT_FIGURES
    return decisions


# --- Held until the document is read ----------------------------------
# Live, 2026-12-15 08:52 UTC: the first tick after the 44 Korea-expansion
# issuers were resolved published five DART stories as "Facility
# Investment — 신규시설투자등" and "Supply or Sales Contract — 단일판매ㆍ
# 공급계약체결": no amount, counterparty or share of revenue. The radar
# worker reads five documents per tick and 86 were queued, so the bridge
# saw those filings before their documents, published the fallback, and
# — stories being insert-only — would have shown it forever.
#
# A DART filing in DART_DOCUMENT_DEPENDENT_CATEGORIES whose document has
# not been read is therefore HELD: not projected this tick, decided again
# next tick. It is published with the fallback only when waiting cannot
# help: the document failed permanently (candidate_document_status), no
# document will ever be fetched (no candidate), its wait cannot be
# measured, or DOCUMENT_WAIT_MAX_HOURS have passed since it was first
# detected. Each of those is a named reason the worker logs.
DOCUMENT_WAIT_MAX_HOURS = 48


def needs_document_for_feed(category: str, report_nm: str | None) -> bool:
    """Whether a DART filing's card is read from its document: its
    category is document-dependent, or its title is one whose figures
    decide the tier (a derivatives loss sits under risk_disclosure, a
    forecast under results_forecast — neither was held before Korea
    batch 2)."""
    return (
        base_category_of(category or "") in DART_DOCUMENT_DEPENDENT_CATEGORIES
        or dart_title_requires_figures(report_nm or "")
    )

HELD_AWAITING_DOCUMENT = "held until its document is read"
FALLBACK_DOCUMENT_FAILED = "document failed permanently"
FALLBACK_NO_DOCUMENT_COMING = "no candidate, so no document will be fetched"
FALLBACK_WAIT_EXPIRED = f"document not read within {DOCUMENT_WAIT_MAX_HOURS}h"
FALLBACK_WAIT_UNMEASURABLE = "detection time unreadable, wait cannot be measured"


def document_hold_decision(
    filing: FilingEvent,
    matched_rules: tuple[str, ...] | None,
    document: FilingDocumentContext,
    *,
    now: str,
) -> tuple[bool, str | None]:
    """(hold, reason). (True, HELD_AWAITING_DOCUMENT) to hold; (False,
    a FALLBACK_* reason) to publish without the document; (False, None)
    when the document is read or does not matter. Pure.

    EDINET is held like DART since 2026-12-18, whatever its document
    type: its headline and tier are read from the document (the 提出理由
    clause of an extraordinary report, the period of a periodic one), so
    a card projected before the document is read has neither. What is
    published without its document after the wait is Background
    (DOCUMENT_NOT_READ_TIER in build_filing_signal_story)."""
    if filing.source_name not in _HELD_SOURCES or (document.excerpt or "").strip():
        return False, None
    candidate = _resolve_candidate(filing, matched_rules)
    if candidate is None:
        return False, None
    if filing.source_name == _DART_SOURCE and not needs_document_for_feed(
        candidate.event_category, filing.report_nm,
    ):
        return False, None
    if document.document_status == DOCUMENT_FAILED:
        return False, FALLBACK_DOCUMENT_FAILED
    if document.document_status is None:
        return False, FALLBACK_NO_DOCUMENT_COMING
    waited = _days_between(document.awaiting_since or filing.retrieved_at or "", now)
    if waited is None:
        return False, FALLBACK_WAIT_UNMEASURABLE
    if waited * 24 > DOCUMENT_WAIT_MAX_HOURS:
        return False, FALLBACK_WAIT_EXPIRED
    return True, HELD_AWAITING_DOCUMENT


@dataclass(frozen=True)
class FilingProjection:
    stories: tuple[EditorialStory, ...]
    #: story id -> why it was not projected this tick (held or a
    #: subsidiary copy).
    withheld: dict[str, str]
    #: story id -> why it was projected without its document.
    published_without_document: dict[str, str]


def project_filing_signals(
    filings_with_rules: tuple[tuple[FilingEvent, tuple[str, ...]], ...],
    *,
    retrieved_at: str,
    documents_by_story_id: dict[str, FilingDocumentContext] | None = None,
    dividend_history: dict[str, list[tuple[str, int]]] | None = None,
) -> tuple[EditorialStory, ...]:
    """The stories alone; see project_filing_signals_with_report."""
    return project_filing_signals_with_report(
        filings_with_rules, retrieved_at=retrieved_at,
        documents_by_story_id=documents_by_story_id, dividend_history=dividend_history,
    ).stories


def project_filing_signals_with_report(
    filings_with_rules: tuple[tuple[FilingEvent, tuple[str, ...]], ...],
    *,
    retrieved_at: str,
    documents_by_story_id: dict[str, FilingDocumentContext] | None = None,
    dividend_history: dict[str, list[tuple[str, int]]] | None = None,
) -> FilingProjection:
    """Every projectable filing, in input order, one story per filing.

    DEDUPLICATION IS BY STORY ID, NOT BY HEADLINE, and that correction
    matters more than it looks. The first version of this function
    suppressed any filing whose (publisher, headline) pair had already
    been seen. A filing's headline is its FORM NAME: every SEC 8-K is
    titled "8-K". So one EDGAR 8-K survived per run and every other one
    — NVIDIA's Item 5.02 governance filing among them — was discarded
    as a duplicate of an unrelated company's 8-K.

    Observed live: 14 projectable EDGAR filings collapsed to 4, one per
    distinct form name ("8-K", "FORM 8-K", "10-K", "10-Q").

    story_id_for() is already derived from (source, corp_code,
    rcept_no), the same key the filing store itself deduplicates by, so
    it is both necessary and sufficient here: a filing projected twice
    produces the same id and upserts. The headline check added nothing
    and removed almost everything.

    No cross-check against NEWS headlines either, deliberately: a
    filing and a news item about the same event are not duplicates of
    each other. The filing is the primary source and the news is a
    third party's account of it, and showing both is the point."""
    seen_ids: set[str] = set()
    stories: list[EditorialStory] = []
    excerpts_by_story_id = {sid: doc.excerpt for sid, doc in (documents_by_story_id or {}).items()}
    batch = [filing for filing, _rules in filings_with_rules]
    withheld = subsidiary_copy_decisions(batch, excerpts_by_story_id, now=retrieved_at)
    awaiting = {
        story_id_for(filing) for filing, rules in filings_with_rules
        if document_hold_decision(
            filing, rules, (documents_by_story_id or {}).get(story_id_for(filing), _NO_DOCUMENT), now=retrieved_at,
        )[0]
    }
    for story_id, reason in results_sibling_decisions(batch, excerpts_by_story_id, awaiting).items():
        withheld.setdefault(story_id, reason)
    without_document: dict[str, str] = {}
    for filing, matched_rules in filings_with_rules:
        story_id = story_id_for(filing)
        if story_id in seen_ids or story_id in withheld:
            continue
        document = (documents_by_story_id or {}).get(story_id, _NO_DOCUMENT)
        hold, reason = document_hold_decision(filing, matched_rules, document, now=retrieved_at)
        if hold:
            withheld[story_id] = reason
            continue
        story = build_filing_signal_story(
            filing, matched_rules=matched_rules, retrieved_at=retrieved_at,
            excerpt=document.excerpt,
            excerpt_translated=document.excerpt_translated,
            item_anchor=document.item_anchor,
            dividend_history=dividend_history,
        )
        if story is None:
            continue
        seen_ids.add(story_id)
        stories.append(story)
        if reason is not None:
            without_document[story_id] = reason
    return FilingProjection(tuple(stories), withheld, without_document)
