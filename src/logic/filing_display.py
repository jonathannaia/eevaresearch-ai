"""Public filing-card display helpers — title, Summary, the raw-
extraction quality gate, an EDINET-only machine-artifact cleanup, an
excerpt-completeness disclosure, and a compact official-filing-reference
line. Pure functions only: no Streamlit, no I/O, no translation-provider
calls, no state writes. Generic, deterministic heuristics only
(regex-based structural signals) — never issuer- or filing-specific
rules, never a fabricated or inferred claim.

Fixes the raw-XBRL-in-the-public-card defect (some EDGAR filings, e.g. a
Form 10-Q, store an extraction dominated by XML/XBRL tags, taxonomy
namespace prefixes, and machine identifiers instead of readable prose —
see `is_readable_extracted_text`) and the "8-K filing"-style non-title
EDGAR `report_nm` defect (see `display_title`/`_edgar_display_title`).

Filing-card machine-artifact / excerpt-honesty fix (design/DECISIONS.md):
adds `strip_edinet_machine_artifacts` (start-anchored removal of
EDINET's own leaked cover-page document-title-timestamp label and/or
leading item-heading bracket — see that function's own comment),
`excerpt_may_be_incomplete` (an honest, hedged signal that an excerpt may
have been cut by the shared extraction cap), and
`official_filing_reference` (a provider-accurate compact metadata line).
None of these three call each other or `extractive_summary`/
`is_readable_extracted_text` — the caller (radar_card.py) sequences them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from src.config.tracked_companies import get_tracked_companies
from src.data_access.edgar.edgar_rules import normalize_form_type
from src.logic import dart_summary
from src.logic.evidence_labels import TRANSLATION_UNAVAILABLE_TEXT
from src.models.models import CandidateSignal, EvidenceLocation, FilingEvent, LocationKind

EDGAR_SOURCE_NAME = "SEC EDGAR"
EDINET_SOURCE_NAME = "EDINET"

# Deterministic, source-safe display titles for the SEC form types this
# app already recognizes (see edgar_rules.FORM_TYPE_CATEGORIES/_FORM_
# ALIASES — normalize_form_type is reused so the same real-world spelling
# variance that module already resolves, e.g. SEC's live "SCHEDULE 13G"
# vs. the abbreviated "SC 13G", is handled identically here) plus the
# four milestone-8-brief examples (10-K/10-Q/8-K/6-K). Every phrase below
# is SEC's own well-known, universally-documented description of what
# the form type legally is (an annual/quarterly/current report, a
# registration statement, a prospectus supplement, a beneficial-ownership
# report) — never an inferred subject, outcome, or characterization of
# THIS specific filing's content. The form identifier is always preserved
# verbatim in the phrase.
_EDGAR_FORM_TITLES: dict[str, str] = {
    "10-K": "Annual Report — Form 10-K",
    "10-K/A": "Annual Report (Amendment) — Form 10-K/A",
    "10-Q": "Quarterly Report — Form 10-Q",
    "10-Q/A": "Quarterly Report (Amendment) — Form 10-Q/A",
    "8-K": "Current Report — Form 8-K",
    "8-K/A": "Current Report (Amendment) — Form 8-K/A",
    "6-K": "Foreign Private Issuer Report — Form 6-K",
    "6-K/A": "Foreign Private Issuer Report (Amendment) — Form 6-K/A",
    "SC 13D": "Beneficial Ownership Report — Schedule 13D",
    "SC 13D/A": "Beneficial Ownership Report (Amendment) — Schedule 13D/A",
    "SC 13G": "Beneficial Ownership Report — Schedule 13G",
    "SC 13G/A": "Beneficial Ownership Report (Amendment) — Schedule 13G/A",
    "S-1": "Registration Statement — Form S-1",
    "S-1/A": "Registration Statement (Amendment) — Form S-1/A",
    "S-3": "Registration Statement — Form S-3",
    "S-3/A": "Registration Statement (Amendment) — Form S-3/A",
    "424B1": "Prospectus Supplement — Form 424B1",
    "424B2": "Prospectus Supplement — Form 424B2",
    "424B3": "Prospectus Supplement — Form 424B3",
    "424B4": "Prospectus Supplement — Form 424B4",
    "424B5": "Prospectus Supplement — Form 424B5",
}


# Cross-market filing-card title clarity fix (design/DECISIONS.md):
# DART/EDINET titles previously fell straight back to the raw native
# report_nm (or its literal translation) with no English event-type
# description at all — unlike EDGAR, which always shows a deterministic
# "Annual Report — Form 10-K"-style phrase via _EDGAR_FORM_TITLES above.
# These two small tables give DART/EDINET filings the same treatment,
# but only for a category a rule engine has ALREADY, independently
# established for this specific candidate — never a new inference made
# here. Each key is a category slug from the matched_rules format both
# dart_rules.py (`category:rule_name:keyword`) and edinet_rules.py
# (`category:ordinanceCode:formCode:docTypeCode`) already produce and
# store on CandidateSignal.matched_rules; a coverage test
# (test_filing_display.py) asserts every real category in each rules
# module has an entry here, so the two can never silently drift apart.
# Phrasing choices: DART entries are plain-English renderings of each
# rule's own already-approved rule_name; EDINET entries reuse the exact
# official English document-type names already documented in
# edinet_rules.py's own DEFAULT_CODE_CATEGORY_MAP comments (independently
# live-verified there, not invented here).
_DART_CATEGORY_TITLES: dict[str, str] = {
    "earnings": "Earnings or Results Report",
    "guidance": "Forward-Looking Business Plan",
    "capex_or_facility_investment": "Facility Investment",
    "supply_or_sales_contract": "Supply or Sales Contract",
    "equity_or_jv_investment": "Equity Stake or Investment Decision",
    # "... or Treasury Stock Action" was dropped from this label (DART
    # low-value filing suppression design, design/DART_LOW_VALUE_FILING_
    # SUPPRESSION_DESIGN_2026_09_17.md): treasury-share keywords moved to
    # their own `treasury_stock_activity` category below, so this
    # category's real remaining keywords are capital-raise/dividend terms
    # only.
    "financing": "Capital Raise or Dividend Decision",
    "treasury_stock_activity": "Treasury Stock Disposal or Acquisition",
    "listing_or_market_event": "Listing Decision",
    "ownership_change": "Major Shareholder Change",
    "risk_disclosure": "Risk or Incident Disclosure",
    "market_rumor_response": "Rumor Inquiry or Response",
    # v2 lexicon (2026-12-15) — each the statutory document's own name.
    "interim_report": "Quarterly or Semi-Annual Report",
    "results_date_notice": "Results Announcement Date Notice",
    "securities_issuance_report": "Securities Issuance Results Report",
    "debt_securities_registration": "Debt Securities Registration Statement",
    "bonus_issue": "Bonus Issue Decision",
    # v3 lexicon (2026-12-16).
    "results_forecast": "Results or Business Forecast",
}
_EDINET_CATEGORY_TITLES: dict[str, str] = {
    "annual_securities_report": "Annual Securities Report",
    "share_buyback_status": "Status Report of Purchase of Own Shares",
    "extraordinary_report": "Extraordinary Report",
    # Filings -> Signals bridge (2026-11-24). EDINET's own English
    # naming for each statutory document, so a card names the document
    # a reader would find on EDINET rather than an inferred meaning —
    # the same discipline the three titles above already follow.
    "semi_annual_report": "Semi-Annual Report",
    "securities_registration": "Securities Registration Statement",
    "ipo_registration": "Securities Registration Statement (IPO)",
    "shelf_registration": "Shelf Registration Statement",
    "shelf_registration_supplement": "Shelf Registration Supplement",
    "parent_company_status": "Parent Company Status Report",
    "amended_extraordinary_report": "Extraordinary Report (amended)",
    "amended_annual_securities_report": "Annual Securities Report (amended)",
    "amended_semi_annual_report": "Semi-Annual Report (amended)",
    "amended_securities_registration": "Securities Registration Statement (amended)",
    "amended_shelf_registration": "Shelf Registration Statement (amended)",
}


def _mapped_category_title(
    candidate: CandidateSignal | None, category_titles: dict[str, str],
) -> str | None:
    """The first matched_rules entry (see the two tables above for the
    `category:...` format both rule engines share) whose leading category
    slug is one of these curated, human-phrased entries — never just
    matched_rules[0] blindly, so a future non-category marker
    (e.g. dart_rules.py's own bare "amendment_or_correction" entry, which
    carries no category prefix) can never be mistaken for one. None when
    `candidate` is None or nothing matches — the caller's existing
    fallback (translated_text or report_nm) is unaffected either way."""
    if candidate is None:
        return None
    for rule in candidate.matched_rules:
        category = rule.split(":", 1)[0]
        mapped = category_titles.get(category)
        if mapped:
            return mapped
    return None


def is_english_native(filing: FilingEvent) -> bool:
    return filing.original_language == "English"


def _edgar_display_title(filing: FilingEvent) -> str:
    """A known form type always wins deterministically (see
    _EDGAR_FORM_TITLES's own docstring for why: `report_nm` for a
    standard periodic report is usually just the bare form code itself —
    SEC's `primaryDocDescription` rarely adds anything for these — so
    always preferring the curated phrase is both the common case and the
    correct one). For a form type this table doesn't recognize, prefers
    `report_nm` when it is a genuinely distinct, already-human-readable
    official description (not just the form code restated) — appending
    the form identifier so it's always preserved either way. Never
    invents a description for an unrecognized, description-less form."""
    raw_form = (filing.pblntf_ty or "").strip()
    normalized_form = normalize_form_type(raw_form) if raw_form else ""
    mapped = _EDGAR_FORM_TITLES.get(normalized_form)
    if mapped:
        return mapped

    description = (filing.report_nm or "").strip()
    is_bare_form_code = bool(description) and description.upper() in {raw_form.upper(), normalized_form.upper()}
    if description and not is_bare_form_code:
        return f"{description} — Form {raw_form}" if raw_form else description
    if raw_form:
        return f"Form {raw_form}"
    return description or "Filing"


def display_title(filing: FilingEvent, candidate: CandidateSignal | None, prefer_translated: bool = True) -> str:
    """The public card's one title line.

    EDGAR (English-native): a deterministic, source-safe mapping from
    the official SEC form type — see _edgar_display_title; `prefer_
    translated` has no effect here (EDGAR never requests a translation).
    DART/EDINET: the stored title translation when `prefer_translated` is
    True AND one exists, otherwise the filing's own native official title
    verbatim — call this `native_or_translated` below. `prefer_
    translated` defaults to True (the original, pre-toggle behavior every
    existing call site relied on) — the Dashboard/Filings usability
    pass's own per-card Original/English toggle (radar_card.py) is the
    only caller that ever passes False.

    Cross-market filing-card title clarity fix (design/DECISIONS.md):
    when this candidate's matched_rules already establish a known event
    category (see _mapped_category_title/_DART_CATEGORY_TITLES/
    _EDINET_CATEGORY_TITLES above), that category's plain-English phrase
    is prefixed onto native_or_translated — e.g. "Status Report of
    Purchase of Own Shares — 自己株券買付状況報告書" — so the title always
    explains what KIND of filing this is, never just the raw native form
    name alone, without ever discarding that native/translated text
    itself. Falls back to native_or_translated unchanged whenever no
    category is known (including every EDGAR call, and any DART/EDINET
    candidate whose matched category isn't one of the curated entries
    above) or when native_or_translated is empty. Never a fabricated or
    inferred title — the category itself was already independently
    established by dart_rules.py/edinet_rules.py, never guessed here."""
    if is_english_native(filing):
        return _edgar_display_title(filing)

    native_or_translated = filing.report_nm
    if prefer_translated and candidate is not None and candidate.title_translation is not None:
        native_or_translated = candidate.title_translation.translated_text

    category_titles = _EDINET_CATEGORY_TITLES if filing.source_name == EDINET_SOURCE_NAME else _DART_CATEGORY_TITLES
    mapped = _mapped_category_title(candidate, category_titles)
    if mapped and native_or_translated and mapped.strip() != native_or_translated.strip():
        return f"{mapped} — {native_or_translated}"
    return mapped or native_or_translated


def native_category_title(source_name: str, category: str) -> str | None:
    """The curated English document-type phrase for a DART or EDINET
    category — the same table display_title() prefixes onto a native
    title. Public so the Signals filing card can name a filing exactly
    as the Radar card names it, instead of keeping a second copy of
    these hand-written translations that would drift. None for an
    unmapped category, never a guess."""
    table = _EDINET_CATEGORY_TITLES if source_name == EDINET_SOURCE_NAME else _DART_CATEGORY_TITLES
    return table.get(category)


def display_category_label(filing: FilingEvent, candidate: CandidateSignal | None) -> str | None:
    """The filing's category as a standalone chip label (redesign v2):
    for DART/EDINET the same curated category phrase display_title()
    prefixes onto the title (so a treasury-only candidate reads
    "Treasury Stock Disposal or Acquisition", never the financing
    label); for EDGAR the official form type (e.g. "8-K"). None when
    no category is established or no form type is stored — never
    guessed from the title text."""
    if is_english_native(filing):
        raw_form = (filing.pblntf_ty or "").strip()
        # "Form 8-K", never the bare code alone (the card's tested rule).
        return f"Form {normalize_form_type(raw_form)}" if raw_form else None
    category_titles = _EDINET_CATEGORY_TITLES if filing.source_name == EDINET_SOURCE_NAME else _DART_CATEGORY_TITLES
    return _mapped_category_title(candidate, category_titles)


# ============================================================
# Extraction quality gate (C) — reject raw XML/XBRL/tag-heavy content
# ============================================================

# Any XML/SGML-style tag, e.g. "<us-gaap:Revenues ...>" or "</xbrli:context>".
_XML_TAG_PATTERN = re.compile(r"</?[a-zA-Z][\w:\-]*(?:\s+[^<>]*)?/?>")
# A colon-delimited namespace:localname token, the XBRL element-naming
# convention generically (e.g. "xbrli:context", "us-gaap:Revenues",
# "dei:EntityRegistrantName") — ASCII-only so it never fires on Korean/
# Japanese prose (which has no colon-joined Latin identifiers).
_NAMESPACE_TOKEN_PATTERN = re.compile(r"\b[a-zA-Z][\w\-]{1,20}:[A-Za-z][\w\-]{1,60}\b")
# A taxonomy/schema URL — the exact "http://fasb.org/" example the spec
# names, generalized to the handful of real, well-known XBRL taxonomy
# hosts (never issuer-specific).
_TAXONOMY_URL_PATTERN = re.compile(
    r"https?://[^\s\"'<>]*(?:fasb\.org|xbrl\.sec\.gov|xbrl\.us|xbrl\.org|sec\.gov/(?:cgi-bin|Archives)\S*\.xsd)\S*",
    re.IGNORECASE,
)
_ANY_URL_PATTERN = re.compile(r"https?://\S+")
# A long, unbroken, letter-led ASCII token — the shape of an XBRL
# element/context/unit identifier (e.g.
# "RevenueFromContractWithCustomerExcludingAssessedTax",
# "FD2026Q3QTD_us-gaap_StatementClassOfStockAxis"). ASCII-only and
# letter-led so it never matches an ordinary unbroken run of Korean/
# Japanese characters (those scripts have no inter-word spaces, so a
# normal CJK sentence is itself one long \w+ run — an ASCII-restricted
# pattern is what keeps this generic check language-agnostic).
_LONG_MACHINE_TOKEN_PATTERN = re.compile(r"\b[A-Za-z][A-Za-z0-9_\-.]{19,}\b")
# A "word" in any script — Python's Unicode-aware \w already treats
# Hangul/Kanji/Hiragana/Katakana as letters, so this needs no per-
# language special-casing.
_WORD_PATTERN = re.compile(r"[^\W\d_]{2,}")
# Sentence-ending punctuation, Latin and the CJK equivalents, followed by
# whitespace or end-of-string (a bare decimal point, e.g. "Item 2.02",
# never counts — the digit after it fails this pattern).
_SENTENCE_END_PATTERN = re.compile(r"[.!?。！？](?:\s|$)")

# A period that belongs to an abbreviation, not to the end of a
# sentence. "On November 20, 2026, Navitas Semiconductor USA, Inc.
# (“Assignee”), a Delaware corporation ... entered into a Patent
# Assignment Agreement" was cut to "...Navitas Semiconductor USA,
# Inc." and shown as if that were the whole statement — observed live
# on this filing's card.
#
# DELIBERATELY NOT APPLIED TO _SENTENCE_END_PATTERN ITSELF.
# is_readable_extracted_text() uses that pattern to ask whether a
# boundary EXISTS anywhere, as one of several shape signals for "is
# this prose or is it XBRL". Narrowing it there would newly fail text
# whose only period happens to follow an abbreviation, changing a
# readability verdict to fix a cut point. These are cut-point filters
# and are used only where a cut is being chosen.
#
# Initials (2026-12-18): "appointed Kirsten M. Spears to the Board" was
# cut at "Kirsten M" in KLA's 8-K headline. A single capital letter
# before a period is a middle initial, and any dotted form ("U.S.",
# "L.P.", "N.A.") is an abbreviation. filing_event_headline's headline
# splitter uses is_abbreviation_word too, so the headline and the card
# summary cut at the same places.
_ABBREVIATIONS: frozenset[str] = frozenset({
    "assn", "bros", "co", "col", "corp", "cos", "dept", "dr", "esq", "etc", "gen", "hon", "inc", "jr",
    "llc", "lp", "lt", "ltd", "messrs", "mr", "mrs", "ms", "no", "nos", "plc", "prof", "rev", "sr", "st", "vs",
})
_DOTTED_ABBREVIATION_PATTERN = re.compile(r"^(?:[A-Za-z]\.)+[A-Za-z]$")


def is_abbreviation_word(word: str) -> bool:
    """True when `word`, the text before a period (without that period),
    is an abbreviation ("Inc", "Mr", "No", "U.S") or a single-capital
    initial ("M" in "Kirsten M. Spears"), so the period does not end a
    sentence. Pure."""
    word = word.strip("(\"\u201c\u2018'[")
    if not word:
        return False
    if len(word) == 1:
        return word.isalpha() and word.isupper()
    if _DOTTED_ABBREVIATION_PATTERN.match(word):
        return True
    return word.lower() in _ABBREVIATIONS


def _is_abbreviation_boundary(normalized: str, end: int) -> bool:
    """True when the period ending at `end` closes an abbreviation
    rather than a sentence.

    A period at the very end of the text is always a real terminator,
    whatever word precedes it — otherwise a document closing on "...
    and so on, etc." would be judged to have no boundary at all and
    lose its summary entirely."""
    if end >= len(normalized.rstrip()):
        return False
    preceding = normalized[:end].rstrip(".!?。！？")
    last_word = preceding.rsplit(" ", 1)[-1] if " " in preceding else preceding
    return is_abbreviation_word(last_word)

_MARKUP_DENSITY_PER_100_CHARS_LIMIT = 1.5
_URL_DENSITY_PER_200_CHARS_LIMIT = 1.0
_MIN_NATURAL_LANGUAGE_CHAR_RATIO = 0.45
_SENTENCE_CHECK_MIN_LENGTH = 200


def is_readable_extracted_text(text: str | None) -> bool:
    """True only for text a reader could plausibly read as prose — never
    for text substantially dominated by XML/XBRL markup, taxonomy URLs,
    long machine-style identifiers, excessive URL/tag density, or
    unnaturally low natural-language word/sentence density. Every check
    is a generic structural/statistical signal over the text itself —
    never an issuer-, company-, or filing-specific rule. Ordinary
    financial/legal prose (short sentences, the occasional decimal
    number, a citation) is never over-filtered; language-agnostic (a
    Korean or Japanese excerpt is judged the same way as an English one,
    never by counting ASCII letters alone)."""
    if not text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    length = len(stripped)

    xml_tag_hits = len(_XML_TAG_PATTERN.findall(stripped))
    namespace_hits = len(_NAMESPACE_TOKEN_PATTERN.findall(stripped))
    long_token_hits = len(_LONG_MACHINE_TOKEN_PATTERN.findall(stripped))
    markup_density = (xml_tag_hits + namespace_hits + long_token_hits) / max(1, length / 100)
    if markup_density > _MARKUP_DENSITY_PER_100_CHARS_LIMIT:
        return False

    if _TAXONOMY_URL_PATTERN.search(stripped):
        return False

    any_url_hits = len(_ANY_URL_PATTERN.findall(stripped))
    if any_url_hits / max(1, length / 200) > _URL_DENSITY_PER_200_CHARS_LIMIT:
        return False

    words = _WORD_PATTERN.findall(stripped)
    natural_language_ratio = sum(len(w) for w in words) / length
    if natural_language_ratio < _MIN_NATURAL_LANGUAGE_CHAR_RATIO:
        return False

    if length > _SENTENCE_CHECK_MIN_LENGTH and not _SENTENCE_END_PATTERN.search(stripped):
        return False

    return True


# ============================================================
# Summary (B)
# ============================================================

_SUMMARY_MAX_CHARS = 320
# Filing-card summary/translation presentation fix (design/DECISIONS.md):
# a bounded, secondary search window only — never unbounded — used solely
# to let a summary that must run slightly past the target still end on a
# complete sentence rather than being cut. Not a second, looser target;
# _SUMMARY_MAX_CHARS above remains the normal length every summary aims
# for first.
_SUMMARY_MAX_SEARCH_CHARS = 640

# A numbered section/list marker — "1.", "12." — standing on its own as a
# token, not a completed sentence. DART's disclosure bodies are numbered
# ("1. 제목 ... 2. 내용 ..." / "1. Content ... 2. Media Outlet ..."), and
# _SENTENCE_END_PATTERN matches the marker's period exactly like a full
# stop, so a summary could be cut at — and end on — a dangling "1.".
#
# Deliberately NARROW, and deliberately not "a digit before a period is
# never a sentence end":
#   * the number must be a STANDALONE token (start-of-text or whitespace
#     before it), so "$4.5", "2026.08.10" and "No. 1" are untouched;
#   * at most two digits, so a sentence ending in a year ("... August 10,
#     2026.") still ends a sentence and is still a valid cut point;
#   * anchored to the END of the candidate cut, so a marker occurring
#     anywhere inside the retained text is left exactly as it is — this
#     only decides where a cut may land, never what the text says.
#
# Accepted trade-off, stated rather than hidden: a genuine sentence whose
# final word is a bare one- or two-digit number ("The ratio is 1.") is
# not used as a cut point either, because no textual signal separates it
# from a list marker. The effect is only a shorter or absent summary,
# never altered or invented content.
_STANDALONE_LIST_MARKER_END_RE = re.compile(r"(?:^|\s)\d{1,2}\.$")
# Any standalone numbering, anywhere — used ONLY by the substantiveness
# check below, never to cut displayed text.
_BARE_NUMBERING_RE = re.compile(r"(?:^|\s)\d{1,2}\.(?=\s|$)")
# A trailing alphabetic SUB-marker ("... Investment Decisions a."). Only
# a-h, only at the very end, and only inside a document that already has a
# numbered field run — so an initial ("John F.") or an abbreviation in
# ordinary prose is never touched, and a meaningful enumerated clause in
# the middle of the text is left alone.
_TRAILING_ALPHA_MARKER_RE = re.compile(r"(?:^|\s)[a-h]\.$", re.IGNORECASE)
# A form/version marker such as "6.1" or "6.7" printed on a DART cover
# heading. Recognised ONLY for the substantiveness judgement below — it is
# never removed from displayed text, and a real decimal amount keeps its
# surrounding words, which is what that judgement actually counts.
_FORM_VERSION_TOKEN_RE = re.compile(r"^\d{1,3}\.\d{1,3}$")
# The same form/version marker, found in running text rather than tested
# as a whole token, plus the Korean CORPORATE REGISTRY number that DART's
# cover-page masthead prints immediately after the issuer's legal name:
#
#   "Semiannual Report 6.7 Wonik IPS Co., Ltd. Y 131311-0163174 ..."
#   "Semiannual Report 6.7 Doosan Robotics Y 110111-5798272 ..."
#
# Exactly six digits, a hyphen, exactly seven digits. Deliberately NOT
# the 3-2-5 business-registration number ("116-81-03693") that appears
# inside real large-holdings FIELD BODIES, which must keep working.
_DART_FORM_VERSION_IN_TEXT_RE = re.compile(r"(?<![\w.])\d{1,3}\.\d{1,3}(?![\w.])")
_DART_CORPORATE_REGISTRY_NO_RE = re.compile(r"(?<!\d)\d{6}-\d{7}(?!\d)")
# The marker must sit near the very start, and the registry number close
# behind it — the masthead is "<form name> <version> <issuer> <flag>
# <registry no>", never a sentence.
_DART_MASTHEAD_MAX_LEAD_TOKENS = 14
_DART_MASTHEAD_MAX_GAP_TOKENS = 10
_PLACEHOLDER_DIGITS_RE = re.compile(r"^0+$|^\d{8}$")
_WORD_TOKEN_RE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
# A summary whose own opening phrase is printed again later is a repeated
# document heading, not prose — but only when almost nothing else is
# there. See summary_is_substantive for why both conditions are required.
_HEADING_PHRASE_WORDS = 5
_COLON_LABEL_RE = re.compile(r"[^\W\d_]\s*[:：]")


def _repeats_its_opening_phrase(text: str) -> bool:
    tokens = text.split()
    if len(tokens) < _HEADING_PHRASE_WORDS * 2:
        return False
    opening = " ".join(tokens[:_HEADING_PHRASE_WORDS])
    return text.count(opening) > 1


def _is_numbered_field_document(text: str) -> bool:
    return bool(dart_summary.marker_end_positions(" ".join(text.split())))


def _is_dart_cover_page_masthead(normalized: str) -> bool:
    """The "<form name> <version> <issuer> <flag> <registry no>" masthead
    DART prints at the head of a report's cover page.

    Issuer-independent, title-independent, registry-independent: it reads
    only the shape. Both parts are required, the version marker must be
    near the start, and the registry number must follow close behind it,
    so an amount ("4.5 trillion won") or a percentage ("2.40") in real
    prose can never produce a match on its own."""
    for marker in _DART_FORM_VERSION_IN_TEXT_RE.finditer(normalized):
        if len(normalized[: marker.start()].split()) > _DART_MASTHEAD_MAX_LEAD_TOKENS:
            return False
        registry = _DART_CORPORATE_REGISTRY_NO_RE.search(normalized, marker.end())
        if registry is None:
            continue
        if len(normalized[marker.end(): registry.start()].split()) <= _DART_MASTHEAD_MAX_GAP_TOKENS:
            return True
    return False


def _is_dart_document_header(text: str, title_words: set[str]) -> bool:
    """True for a DART cover HEADING printed as if it were content.

    THREE registry-independent shapes, all observed live. None depends on
    recognising the issuer, so a company missing from the tracked
    registry, or filed under a mismatched code, is judged the same way.

      a) the heading is printed twice —
         "Report on Large Holdings ... 6.1 <issuer> 0000 0000
          Report on Large Holdings of Stocks, etc."
      b) a form/version marker ("6.7") whose ENTIRE preceding text is
         words the display title already contains —
         "Semiannual Report 6.7 <issuer>"
      c) the cover-page MASTHEAD: a form/version marker near the start,
         followed close behind by the Korean corporate registry number —
         "Semiannual Report 6.7 <issuer legal name> Y 131311-0163174"

    Order of evaluation, which differs per shape and is deliberate:

      * A NUMBERED FIELD DOCUMENT is excluded first, for every shape.
        That is what a real DART disclosure body looks like, and no
        shape below may override it.
      * Shape (c) is then evaluated BEFORE the colon-label guard. Every
        observed cover page carries an administrative label ("Fiscal
        Year:", "To:", "Company Name:"), so the guard made this shape
        unreachable unless the summary happened to be cut before the
        first label — which is why the identical form was rejected for
        one issuer and accepted for another.
      * Shapes (a) and (b) keep their EXISTING guards unchanged: both
        are still skipped for text carrying colon-delimited field
        labels, which is what real DART field bodies look like.

    Shape (c) is a masthead test, not general cover-page detection: it
    requires a nearby 6-7 corporate registry number, so a cover page
    without one is not covered by it, and a decimal followed closely by
    that number can match. A match only suppresses a summary into the
    honest fallback — it can never produce misleading content — but it
    can cost a useful one."""
    normalized = " ".join(text.split())
    if _is_numbered_field_document(normalized):
        return False
    # Shape (c) FIRST, because it is the one the colon guard below hides:
    # every observed semiannual cover page carries an administrative
    # "Fiscal Year:" / "To:" / "Company Name:" label, so the guard made
    # this class unreachable for most issuers and the outcome depended on
    # where the summary happened to be cut. This shape needs no issuer
    # name, no registry lookup and no title spelling, so the same form
    # now behaves the same way for every issuer.
    if _is_dart_cover_page_masthead(normalized):
        return True
    if _COLON_LABEL_RE.search(normalized):
        return False
    if _repeats_its_opening_phrase(normalized):
        return True
    for token in normalized.split():
        bare = token.strip(".,;:()[]{}·—-")
        if not _FORM_VERSION_TOKEN_RE.match(bare):
            continue
        before = normalized[: normalized.find(token)]
        words = _WORD_TOKEN_RE.findall(before)
        # "The contract is valued at 4.5 trillion won." keeps words the
        # title does not contain, so only a pure heading matches here.
        if words and all(w.lower() in title_words for w in words):
            return True
        break
    return False


def _drop_trailing_alpha_marker(result: str, markers: frozenset[int]) -> str:
    """Removes a dangling alphabetic sub-marker from the END only, and
    only when the text is a numbered field document (`markers` non-empty).
    Observed live: "... 4. Other Important Matters Related to Investment
    Decisions a." """
    if not markers:
        return result
    cleaned = result.rstrip()
    match = _TRAILING_ALPHA_MARKER_RE.search(cleaned)
    return cleaned[: match.start()].rstrip() if match else cleaned


def _drop_trailing_run_marker(result: str, markers: frozenset[int]) -> str:
    """Final guard: a summary never ends on a dangling FIELD marker.

    `markers` holds the end offsets of an ascending numbered run only, so
    a sentence genuinely ending in a number ("The ratio is 1.") is never
    trimmed. Bounded, never an unbounded loop."""
    cleaned = result.rstrip()
    for _ in range(3):
        if len(cleaned) not in markers:
            break
        match = _STANDALONE_LIST_MARKER_END_RE.search(cleaned)
        if not match:
            break
        cleaned = cleaned[: match.start()].rstrip()
    return cleaned


def extractive_summary(text: str) -> str:
    """A concise summary grounded ONLY in `text` itself — literally a
    leading substring of it, never a paraphrase, inference, or generated
    claim. Stops at the last complete sentence boundary at or before
    _SUMMARY_MAX_CHARS when one exists there. When none exists inside
    that target window, searches forward — bounded by
    _SUMMARY_MAX_SEARCH_CHARS, never unbounded — for the first sentence
    boundary beyond the target, so a summary that must run slightly long
    still ends on a complete sentence. If no sentence boundary exists
    anywhere inside that bounded window either, returns "" rather than a
    word-boundary-truncated excerpt plus an ellipsis: this function has
    no access to the filing/title/date needed to build the metadata-only
    fallback itself, so an empty return is the caller's signal to use
    that fallback instead. Text that already fits within
    _SUMMARY_MAX_CHARS with no sentence boundary at all is returned
    verbatim, unchanged from before — nothing about it needed cutting, so
    it is not a truncation case. Caller is responsible for only ever
    passing text that has already passed `is_readable_extracted_text`."""
    normalized = " ".join(text.split())
    if not normalized:
        return ""

    # Context, not a bare digit test: only periods belonging to an
    # ASCENDING run starting at 1, with at least two members, are field
    # markers. "The deadline is 10." in ordinary prose is not in such a
    # run, so it stays a sentence ending and a valid cut point.
    markers = dart_summary.marker_end_positions(normalized)

    boundary = None
    for match in _SENTENCE_END_PATTERN.finditer(normalized):
        if match.end() > _SUMMARY_MAX_CHARS:
            break
        if match.start() + 1 in markers:
            continue
        if _is_abbreviation_boundary(normalized, match.start() + 1):
            continue
        boundary = match.end()
    if boundary:
        return _drop_trailing_alpha_marker(
            _drop_trailing_run_marker(normalized[:boundary].strip(), markers), markers)

    if len(normalized) <= _SUMMARY_MAX_CHARS:
        return _drop_trailing_alpha_marker(_drop_trailing_run_marker(normalized, markers), markers)

    for match in _SENTENCE_END_PATTERN.finditer(normalized):
        if match.end() > _SUMMARY_MAX_SEARCH_CHARS:
            break
        if match.start() + 1 in markers:
            continue
        if _is_abbreviation_boundary(normalized, match.start() + 1):
            continue
        return _drop_trailing_alpha_marker(
            _drop_trailing_run_marker(normalized[:match.end()].strip(), markers), markers)

    return ""


#: Where clause_cut_summary may cut (2026-12-18): a Japanese or full-width
#: comma, full stop or semicolon; an ASCII comma or semicolon followed by
#: a space (so "19,019,882" is never cut); or a closing bracket followed
#: by a space or the end.
_CLAUSE_BOUNDARY_RE = re.compile(r"[、。，；]|[,;](?=\s)|[)\]）」】〕>](?=\s|$)")
#: A closing bracket that only closes a list marker, "(1)", "(ii)", "(a)":
#: a cut there would end the card on a dangling number.
_LIST_MARKER_BRACKET_RE = re.compile(r"[(（][0-9０-９a-zA-Zⅰ-ⅻ]{1,4}[)）]$")
#: Trailing punctuation dropped before the ellipsis: the cut text ends on
#: the clause's last word, not on a comma.
_CLAUSE_TRAILING_PUNCT = "、，；,; "
CUT_MARK = "\u2026"


def _last_clause_cut(text: str, limit: int) -> int | None:
    cut = None
    for match in _CLAUSE_BOUNDARY_RE.finditer(text):
        if match.end() > limit:
            break
        if _LIST_MARKER_BRACKET_RE.search(text[: match.end()]):
            continue
        cut = match.end()
    return cut


def clause_cut_summary(text: str, *, long_window: bool = False) -> str:
    """extractive_summary, and when that finds no sentence end, the text
    cut at its last clause boundary, marked with "…" (2026-12-18; EDINET
    card text only: the caller decides).

    A machine translation of a Japanese filing often runs past 640
    characters before its first full stop, because the 提出理由 is one
    sentence. extractive_summary then returns "" and the card has no
    text at all (Nidec S100ZOE2, Renesas S100ZO38). Here the cut is:
    the last clause boundary (、。,; or a closing bracket, never one that
    only closes a "(1)" list marker) within _SUMMARY_MAX_CHARS, else
    within _SUMMARY_MAX_SEARCH_CHARS, else the last word boundary within
    _SUMMARY_MAX_CHARS. A cut is not a sentence, so it does not run to
    the longer window first.

    The result, without its trailing "…", is a contiguous leading span
    of the whitespace-normalised text: nothing is reworded, reordered or
    added except the mark that says it was cut. "" for empty text."""
    summary = extractive_summary(text)
    if summary:
        return summary
    normalized = " ".join((text or "").split())
    if not normalized:
        return ""
    # long_window (2027-01-01): an extraordinary report's 【報告内容】 is
    # usually one sentence with its amounts past the first 320
    # characters (Nidec S100ZOE2: ¥23,914m at ~420), so its cut may use
    # the longer window a whole sentence already may.
    cut = (None if long_window else _last_clause_cut(normalized, _SUMMARY_MAX_CHARS)) or _last_clause_cut(
        normalized, _SUMMARY_MAX_SEARCH_CHARS)
    if cut is None:
        space = normalized.rfind(" ", 0, _SUMMARY_MAX_CHARS + 1)
        if space <= 0:
            return ""
        cut = space
    head = normalized[:cut].rstrip(_CLAUSE_TRAILING_PUNCT)
    return f"{head}{CUT_MARK}" if head else ""


#: The 臨時報告書's second section, 【報告内容】, as DeepL renders its
#: heading. Every extraordinary report in the 2026-12 production corpus
#: (23 of 23) uses one of these five wordings.
_EDINET_REPORT_CONTENTS_HEADING_RE = re.compile(
    r"(?:^|\s)2\s*[.．]?\s*\[\s*(?:Report\s+(?:Contents?|Details)"
    r"|(?:Details|Contents?|Description)\s+of\s+(?:the\s+)?Report)\s*\]\s*",
    re.IGNORECASE,
)
#: A leading "<Item 12: Events Having a Significant Impact…>" (〈第12号
#: …〉): the clause's own label, which is the tier reason, not the event.
_EDINET_ITEM_SUBHEADING_RE = re.compile(r"^[<〈][^<>〈〉]{1,200}[>〉]\s*")
#: The same section in the filing's own Japanese.
EDINET_REPORT_CONTENTS_MARKER = "報告内容"


def edinet_event_section(translated: str | None, original: str | None) -> str | None:
    """The translated 【報告内容】 section of an extraordinary report,
    from just after its heading, or None (2027-01-01).

    A 臨時報告書 opens with 1【提出理由】, which only cites the ordinance
    clause the report is filed under ("…pursuant to Article 19,
    Paragraph 2, Item 12 of the Cabinet Office Ordinance…"). The event
    itself — its date, what happened, the amounts — is in 2【報告内容】.
    The clause is already the story's tier reason; the card quotes the
    section that states the event. Read only when the filing's own
    Japanese has 報告内容, so the heading found is that section's; None
    otherwise, and the caller shows no excerpt rather than the clause."""
    if not translated or EDINET_REPORT_CONTENTS_MARKER not in (original or ""):
        return None
    match = _EDINET_REPORT_CONTENTS_HEADING_RE.search(translated)
    if match is None:
        return None
    section = _EDINET_ITEM_SUBHEADING_RE.sub("", translated[match.end():].strip(), count=1).strip()
    return section or None


def prefer_metadata_only_summary(evidence_location: EvidenceLocation | None) -> bool:
    """Filing-card summary/boilerplate fix (design/DECISIONS.md): True
    only when a pipeline has already, reliably, recorded that a
    candidate's document excerpt was extracted WITHOUT a known Item-
    header anchor (evidence_location.kind == UNAVAILABLE) — the
    documented "8-K cover-page prefix" failure mode (see
    document_extractor.py's own module docstring), which
    is_readable_extracted_text() alone cannot detect since a cover page
    is grammatically ordinary prose, not markup.

    Deliberately conservative: evidence_location is set exactly once, at
    a candidate's first successful extraction (edgar_pipeline.py), and is
    never retroactively computed for a candidate whose one-and-only
    extraction ran before this field existed. `evidence_location is None`
    is therefore never treated as "confirmed unanchored" here — it is
    genuinely unknown for that historic case, and this function returns
    False for it, leaving is_readable_extracted_text() as the sole,
    unchanged decision exactly as before this fix. Only a real, stored
    UNAVAILABLE value (a positive, already-recorded fact) ever returns
    True — never an absence, never a guess, never a new fetch/parse."""
    return evidence_location is not None and evidence_location.kind == LocationKind.UNAVAILABLE


#: A stored section that already reads "Item 2.02". See
#: item_anchor_label for why this is checked rather than assumed away.
_ALREADY_ITEM_PREFIXED_RE = re.compile(r"^item\s", re.IGNORECASE)


def item_anchor_label(evidence_location: EvidenceLocation | None) -> str | None:
    """"Item X.XX" only when the pipeline already recorded a genuine
    Item-header anchor for this excerpt (evidence_location.kind ==
    SECTION with a non-empty section) — read directly from already-
    persisted evidence metadata, never derived or inferred from raw
    excerpt text at display time. None otherwise (including the unknown/
    historic-candidate case, same conservative discipline as
    prefer_metadata_only_summary above).

    IDEMPOTENT, because the stored value already carries the word.
    edgar/document_extractor.extract_excerpt() writes
    location_section=f"Item {anchor_item}", so prefixing "Item " here
    produced "Item Item 2.02" on every anchored 8-K card — observed on
    all five anchored filings in the 2026-11-18..25 production window.

    Fixed here rather than at the extractor because EvidenceLocation is
    write-once by construction (models.record_excerpt), so every row
    already stored carries the prefixed form and always will; and
    because `section` is not an EDGAR-only field — EDINET writes a
    Japanese statutory heading into it (edinet_pipeline.py), which is
    why this reads the stored value instead of reformatting a number it
    assumes is there."""
    if evidence_location is None or evidence_location.kind != LocationKind.SECTION:
        return None
    section = (evidence_location.section or "").strip()
    if not section:
        return None
    return section if _ALREADY_ITEM_PREFIXED_RE.match(section) else f"Item {section}"


def trim_excerpt_for_display(text: str) -> str:
    """Presentation-only: returns `text` cut back to its LAST complete
    sentence boundary — the mirror image of extractive_summary()'s own
    forward search for the FIRST reasonable boundary. Used only when a
    displayed excerpt may have been cut by the shared extraction cap
    (see excerpt_may_be_incomplete below), to discard a trailing
    partial-sentence fragment without ever discarding, paraphrasing, or
    translating any complete sentence that precedes it. Reuses the exact
    same _SENTENCE_END_PATTERN as extractive_summary()/
    is_readable_extracted_text() — already language-agnostic across
    English, Japanese, and Korean (Korean uses the same ASCII
    terminators this pattern already matches; Japanese's full-width
    equivalents are already in the same character class), so no new
    per-language logic is needed here.

    Returns "" when no sentence boundary exists anywhere in the text —
    the caller's signal to show its own honest fallback instead of a
    broken raw fragment, the same "empty means fall back" contract
    extractive_summary() already uses."""
    normalized = " ".join(text.split())
    if not normalized:
        return ""

    last_boundary = None
    for match in _SENTENCE_END_PATTERN.finditer(normalized):
        if _is_abbreviation_boundary(normalized, match.start() + 1):
            continue
        last_boundary = match.end()
    if last_boundary is None:
        return ""

    return normalized[:last_boundary].strip()


# ============================================================
# EDINET-only machine-artifact cleanup (D)
# ============================================================

# EDINET's inline-XBRL cover page embeds its own internal machine-
# generated document-title cell (e.g. native "臨時報告書_20260909153311"
# / translated "Extraordinary Report_20260909153311" — a short label
# followed by "_" and a 14-digit YYYYMMDDHHMMSS timestamp) directly as
# visible text. The shared, deliberately lenient HTML-to-text extractor
# (dart/document_extractor.py's _LenientHtmlTextExtractor, reused by
# EDINET's own extractor) has no cover-page awareness the way DART's own
# SECTION-1 skip or EDGAR's own Item-header anchoring do, so this label
# is captured verbatim into excerpt_original and, sitting at the very
# front of the bounded excerpt, translated verbatim too. Evidenced live
# for docID S100Z0OT — EDINET-specific, deliberately never applied to
# DART/EDGAR, whose own extraction already keeps this class of artifact
# out (see each provider's own document_extractor.py).
#
# Bounded to a short run of plain words with no embedded underscore or
# punctuation of their own — specifically so this can never consume real
# mid-sentence prose that merely happens to contain a "word_14digits"
# shape somewhere later in the text. Only a genuine leading label, never
# anything else, can ever match starting at position 0.
_EDINET_TITLE_TIMESTAMP_PREFIX_RE = re.compile(r"^[^\W_]+(?: [^\W_]+){0,6}_\d{14}\s*")
# EDINET's native item-heading convention numbers each disclosure item
# and wraps its heading in full-width brackets (e.g. "１【提出理由】");
# DeepL's English translation of that same heading typically renders as
# an ASCII-bracketed "1 [Reason for Submission]". Both bracket styles are
# handled by one pattern; \d here already matches EDINET's own full-width
# numerals (e.g. "１") under Python's default Unicode \d behavior — no
# ASCII-only restriction needed, the same principle dedup.py's own
# Unicode-safe normalizer already relies on. Anchored to the very start
# of the text only — a bracketed reference occurring anywhere else in
# real prose (e.g. "[Note 1]" mid-sentence) can never match this pattern.
_EDINET_ITEM_HEADING_PREFIX_RE = re.compile(r"^\d{1,2}\s*[\[【][^\]】]{1,80}[\]】]\s*")
_EDINET_ARTIFACT_STRIP_MAX_ITERATIONS = 3
# Live regression (docID S100Z0OT, found after PR #16): EDINET's exported
# text can carry a leading U+FEFF (a zero-width, invisible Unicode BOM/
# format character) before the cover-page artifacts above — e.g.
# "\ufeff Extraordinary Report_20260909153311 1 [Reason for Submission]".
# Neither _EDINET_TITLE_TIMESTAMP_PREFIX_RE nor _EDINET_ITEM_HEADING_
# PREFIX_RE can match past it: U+FEFF is a Cf (format) character, neither
# `\w` nor `\s` under Python's default Unicode regex behavior (verified
# empirically), so their own `^` anchors land one character short of the
# real artifact every time. This pattern removes ONLY a leading run of
# U+FEFF and/or plain whitespace, and ONLY once, immediately before the
# main loop below runs — never touching a U+FEFF or other format
# character occurring anywhere else in the text, which is why this is a
# separate, narrowly-scoped step rather than a body-wide
# text.replace("\ufeff", "") (an interior U+FEFF is a legitimate Unicode
# character in real prose and must never be altered).
_LEADING_BOM_AND_WHITESPACE_RE = re.compile(r"^[\ufeff\s]+")


def strip_edinet_machine_artifacts(text: str) -> str:
    """Removes, from the START of `text` only, EDINET's own machine-
    generated cover-page document-title-timestamp label and/or a leading
    numbered item-heading bracket — never touching either shape wherever
    it occurs elsewhere in the text. First strips a leading U+FEFF/
    whitespace run (once, start-of-text only — see
    _LEADING_BOM_AND_WHITESPACE_RE's own comment), then runs in a small,
    bounded loop (never unbounded) so a title-timestamp prefix
    immediately followed by a heading prefix are both removed, in
    whichever order they appear. A no-op (returns `text` unchanged, past
    the BOM/whitespace strip) whenever neither artifact pattern matches
    at the current start — including every already-clean text, and any
    text where a matching shape exists but not at position 0.

    This function has no notion of source/provider — the caller decides
    WHEN to call it (EDINET only; never DART or EDGAR, see this
    function's own module-level comment above for why)."""
    if not text:
        return text
    cleaned = text
    bom_match = _LEADING_BOM_AND_WHITESPACE_RE.match(cleaned)
    if bom_match:
        cleaned = cleaned[bom_match.end():]
    for _ in range(_EDINET_ARTIFACT_STRIP_MAX_ITERATIONS):
        match = _EDINET_TITLE_TIMESTAMP_PREFIX_RE.match(cleaned) or _EDINET_ITEM_HEADING_PREFIX_RE.match(cleaned)
        if not match:
            break
        cleaned = cleaned[match.end():]
    return cleaned


# ------------------------------------------------------------
# EDINET: two further machine artifacts, SUMMARY PATH ONLY
# ------------------------------------------------------------
#
# Observed live (2026-10-28 read-only UI baseline) and NOT matched by
# strip_edinet_machine_artifacts above:
#
#   a) a document-title-timestamp whose title is a single whitespace-free
#      CJK token carrying full-width parentheses, so the existing
#      space-separated word-token pattern cannot reach it:
#        "自己株券買付状況報告書（法24条の６第１項に基づくもの）_20261015090441"
#   b) the exported HTML member's own FILENAME, left at the head of the
#      extracted text:
#        "0101010_honbun_0088405703810.htm"
#        "0100000_honbun_0596300283810.htm"
#
# These are applied to the SUMMARY working copy only — never to the text
# the excerpt toggles render. strip_edinet_machine_artifacts above keeps
# its existing, separately-tested reach over both (a live regression
# fixed earlier required those two shapes to disappear from the card
# entirely); this function deliberately does not widen that reach, so no
# excerpt view changes.
#
# Removing an artifact establishes NOTHING about what is left:
# summary_is_substantive still judges the remainder on its own, and a
# text that was only an artifact collapses to the honest fallback.

# One CJK/kana/Hangul character — enough to mark a token as a native
# document title rather than ordinary ASCII content.
_CJK_TITLE_CHAR = "぀-ヿ㐀-䶿一-鿿가-힯"
# (a) start-anchored, whitespace-free, must contain a native character,
# and must end on exactly the 14-digit stamp EDINET appends.
_EDINET_CJK_TITLE_TIMESTAMP_RE = re.compile(
    rf"^[^\s]{{0,100}}[{_CJK_TITLE_CHAR}][^\s]{{0,100}}_\d{{14}}(?=\s|$)\s*"
)
# (b) start-anchored exported-member filename: digits _ word _ digits
# .htm/.html. Narrow on purpose — every part is required.
_EDINET_MEMBER_FILENAME_RE = re.compile(
    r"^\d{4,12}_[A-Za-z][A-Za-z0-9]{0,30}_\d{6,24}\.html?(?=\s|$)\s*"
)
# (c) the TRANSLATED document-title label. Shape (a) requires the run to
# be whitespace-free and to contain a native character, which is right
# for EDINET's own Japanese title — "臨時報告書_20261125112259" — and
# cannot match once that title has been machine-translated into English:
# "Extraordinary Report_20261125112259" has a space and no CJK, and
# "Registration Statement (Stock Certificates, Corporate Bonds,
# etc.)_20261118134108" has spaces, commas, brackets and a period.
# Both were observed live in the 2026-11-18..25 window, reaching the
# card with the stamp intact.
#
# The "_" + exactly-14-digit stamp is doing the identification here, and
# it is a strong signal on its own: EDINET appends it to the document
# title and ordinary prose does not contain word_14digits. The two extra
# constraints keep it from ever eating real text — the run must start at
# position 0 and must contain no sentence break, so a stamp appearing
# after a first sentence leaves that sentence alone.
_EDINET_TRANSLATED_TITLE_TIMESTAMP_RE = re.compile(r"^([^\n]{1,160}?)_\d{14}(?=\s|$)\s*")

#: Lower-case words a title may legitimately contain. Anything else
#: lower-case means the run is a sentence, not a title.
_TITLE_CASE_EXEMPT_WORDS: frozenset[str] = frozenset({
    "a", "an", "and", "as", "at", "by", "etc", "for", "from", "in", "of",
    "on", "or", "the", "to", "with",
})
_TITLE_WORD_RE = re.compile(r"[A-Za-z][A-Za-z.'\u2019-]*")


def _reads_as_a_document_title(run: str) -> bool:
    """True when every word in `run` is either capitalised or one of the
    small words a title may carry in lower case.

    This is what separates EDINET's translated title label from ordinary
    prose that happens to contain an underscore and fourteen digits.
    Without it, "The lender is ABC_Bank_20260909153311 and the note
    applies" is stripped down to "and the note applies" — the stamp
    alone is not enough of a signal, because a reader's own sentence can
    contain one.

      "Extraordinary Report"                                  -> True
      "Registration Statement (Stock Certificates, ... etc.)" -> True
      "The lender is ABC_Bank"                                -> False
    """
    words = _TITLE_WORD_RE.findall(run)
    if not words:
        return False
    return all(
        word[0].isupper() or word.strip(".'\u2019-").lower() in _TITLE_CASE_EXEMPT_WORDS
        for word in words
    )


def _translated_title_stamp_match(text: str):
    match = _EDINET_TRANSLATED_TITLE_TIMESTAMP_RE.match(text)
    if match is None or not _reads_as_a_document_title(match.group(1)):
        return None
    return match
_EDINET_SUMMARY_ARTIFACT_MAX_ITERATIONS = 3


def strip_edinet_summary_artifacts(text: str) -> str:
    """Removes, from the START of `text` only, the two further EDINET
    machine artifacts above. For the SUMMARY working copy only — the
    caller never passes the text an excerpt toggle renders.

    A no-op for every already-clean text, and for any text where a
    matching shape exists but not at position 0. Bounded loop, never
    unbounded. No provider knowledge: the caller decides when to call
    it (EDINET only).

    The leading U+FEFF run is stripped first, once, exactly as
    strip_edinet_machine_artifacts() has always done — see
    _LEADING_BOM_AND_WHITESPACE_RE's own comment for why every
    start-anchored pattern below is otherwise defeated by it. That step
    was present in the sibling function and missing here, which is why
    EDINET summaries reached the card still carrying their title
    stamp even for the Japanese shape (a) this function was written
    for."""
    if not text:
        return text
    cleaned = _LEADING_BOM_AND_WHITESPACE_RE.sub("", text, count=1)
    for _ in range(_EDINET_SUMMARY_ARTIFACT_MAX_ITERATIONS):
        match = (
            _EDINET_CJK_TITLE_TIMESTAMP_RE.match(cleaned)
            or _translated_title_stamp_match(cleaned)
            or _EDINET_MEMBER_FILENAME_RE.match(cleaned)
        )
        if not match:
            break
        cleaned = cleaned[match.end():]
    return cleaned


# ============================================================
# DART cover-page header cleanup (filing-summary quality fix)
# ============================================================
#
# DART's document extractor keeps the cover page whenever a filing has
# exactly ONE <SECTION-1> element (dart/document_extractor.py's
# section-skip heuristic drops the first section only when more than one
# exists). That cover page prints, as running text:
#
#   "{issuer}/{title}/({filed date}){title} {title} 1. ... 2. ..."
#
# so the stored excerpt — and its translation — begin with the filing's
# own title repeated two or three times, with the issuer and date. Under
# the "Filing summary" heading that reads as the title restated, and on
# a short disclosure it can consume the whole summary window, pushing the
# issuer's actual statement past the cut.
#
# This is display-time cleanup over a local copy only. It never touches
# a stored record, and the separate "View original/translated filing
# excerpt" toggles keep showing the stored text exactly as persisted.
#
# POSITIVE identification only. The header run must be
# "<segment>/<segment>/(<parenthesised run containing a 4-digit year>)"
# at position 0 — a shape a reader's prose does not take. There is no
# generic slash splitting, no "drop everything before the first
# sentence", and no global title replacement: a title occurring later in
# real prose is never removed, and any text that does not match this
# exact leading shape is returned completely unchanged.
# The parenthesised run must be an actual FILED DATE in one of the two
# shapes DART prints — "(2026.08.10)" natively, "(August 10, 2026)" once
# translated. Requiring merely "a 4-digit year somewhere in brackets" was
# overbroad: it stripped genuine opening prose such as
# "Revenue / cost / (margin 2026) analysis follows ...".
_DART_FILED_DATE = r"\(\s*(?:\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}|[A-Z][a-z]+\.?\s+\d{1,2},\s*\d{4})\s*\)"
_DART_COVER_PAGE_HEADER_RE = re.compile(
    r"^\s*[^/\n]{1,60}?\s*/\s*(?P<title>[^/\n]{1,120}?)\s*/\s*" + _DART_FILED_DATE + r"\s*"
)
_DART_TITLE_REPEAT_MAX_ITERATIONS = 3


def _strip_leading_repeat(text: str, phrase: str) -> str | None:
    """Removes ONE leading occurrence of `phrase` from `text`, comparing
    with whitespace ignored, and returns None when `text` does not start
    with it.

    Whitespace-insensitive because the cover page's own repeats are not
    byte-identical: the translated form of one observed filing renders
    "... Reports (Unconfirmed) ... Reports(Unconfirmed)" — the same title
    with and without a space before the bracket. A byte comparison would
    silently leave the second copy in place."""
    phrase_chars = [c for c in phrase if not c.isspace()]
    if not phrase_chars:
        return None
    matched = 0
    for index, char in enumerate(text):
        if char.isspace():
            continue
        if char != phrase_chars[matched]:
            return None
        matched += 1
        if matched == len(phrase_chars):
            return text[index + 1:].lstrip()
    return None


def strip_dart_cover_page_header(text: str) -> str:
    """Removes, from the START of `text` only, DART's cover-page
    "{issuer}/{title}/({date})" run and the title repetitions that
    immediately follow it. Returns `text` unchanged whenever that exact
    leading shape is absent — every already-clean excerpt, every text
    whose first sentence merely contains a slash or a date, and every
    non-DART provider (the caller decides when to call this; this
    function has no notion of source, exactly like
    strip_edinet_machine_artifacts above).

    Only leading repeats are removed, and only while they immediately
    follow one another, in a small bounded loop. Body content — dates,
    monetary amounts, numbered sections, the issuer's own statement — is
    never inspected and never altered."""
    if not text:
        return text
    match = _DART_COVER_PAGE_HEADER_RE.match(text)
    if not match:
        return text
    cleaned = text[match.end():]
    title = match.group("title").strip()
    for _ in range(_DART_TITLE_REPEAT_MAX_ITERATIONS):
        stripped = _strip_leading_repeat(cleaned, title)
        if stripped is None:
            break
        cleaned = stripped
    # Returned even when empty: a cover page with nothing after it is a
    # title-only excerpt, and "" is the honest result the caller's own
    # substantiveness check turns into the unavailable presentation.
    # Falling back to the raw text here would reinstate the exact defect.
    return cleaned


def issuer_display_names(filing: FilingEvent) -> tuple[str, ...]:
    """Names this issuer is printed under, for the substantiveness
    judgement only. The source-native name comes from the filing itself;
    the English name comes from the tracked registry, because a DART
    cover heading prints the translated legal name ("Korea Aerospace
    Industries, Ltd.") while FilingEvent stores the Korean one."""
    names = [(filing.corp_name or "").strip(), (filing.flr_nm or "").strip()]
    code = (filing.stock_code or "").strip()
    if code:
        for company in get_tracked_companies(active_only=False):
            if company.krx_code == code:
                names.append(company.name)
                break
    return tuple(n for n in names if n)


# ============================================================
# Honest "no substantive summary" presentation
# ============================================================
#
# Replaces metadata_only_summary() under the "Filing summary" heading.
# That sentence ("{Company} filed {title} on {date}.") restates the
# title already displayed directly above the heading, so a reader is
# shown metadata labelled as a summary. These two lines say plainly that
# no summary could be produced and point at the filing itself, which
# stays linked on the card either way.
#
# Deliberately makes no claim about WHY — not "extraction failed", not
# "translation pending". The card cannot distinguish a failed
# extraction from a filing whose body is only a cover page, and the
# existing accurate diagnostics (the excerpt toggles, the
# "Excerpt may be incomplete" notice) are untouched.
SUMMARY_UNAVAILABLE_TEXT = "Summary unavailable."
SUMMARY_UNAVAILABLE_ACTION = "Open the original filing for details."


# ============================================================
# Original-language availability
# ============================================================
#
# A filing can have a readable ORIGINAL-language excerpt and no usable
# ENGLISH translation of it. The card used to show the honest fallback
# and nothing else in that case — truthful, but needlessly empty: the
# original text is already stored, already readable, and already one
# toggle below. What was missing was not the content but the labelling
# that makes showing it honest.
#
# Nothing here translates, generates, paraphrases or infers. The label
# names the language the FILING ITSELF declares (FilingEvent.
# original_language, set by each source's own scan service), and the
# notice states only what the stored artifacts show.

ORIGINAL_LANGUAGE_LABEL_PREFIX = "Original language"
# The card's English section states this under its "English" heading
# (2026-12-18); the wording lives in evidence_labels.
ENGLISH_TRANSLATION_UNAVAILABLE_TEXT = TRANSLATION_UNAVAILABLE_TEXT


def original_language_label(original_language: str | None) -> str:
    """"Original language — Korean" / "... — Japanese", or the bare
    prefix when the filing declares no language. Never inferred from the
    text itself — a language is named only because the filing says so."""
    language = (original_language or "").strip()
    if not language:
        return ORIGINAL_LANGUAGE_LABEL_PREFIX
    return f"{ORIGINAL_LANGUAGE_LABEL_PREFIX} \u2014 {language}"


# What the card may say about WHY no English is shown — and, much more
# importantly, what it may NOT say.
#
# `translation_state` is a SINGLE candidate-level value, and inspecting
# how it is actually written shows it cannot establish the status of THIS
# excerpt's translation at render time:
#
#   * DART writes it from `primary_attempt = excerpt_attempt if
#     candidate.excerpt_original else title_attempt`
#     (dart/radar_pipeline.py). A candidate whose excerpt arrived only
#     after that write carries a state describing the TITLE attempt, and
#     nothing re-scopes it when an excerpt later appears.
#   * EDINET sets PENDING to mean "no provider configured — no call
#     attempted" (edinet/edinet_pipeline.py), not "an attempt is in
#     flight".
#   * NOT_REQUESTED is the dataclass DEFAULT, so it is also what an
#     object carries when no pipeline ever wrote a state at all. It
#     cannot distinguish a deliberate decision from an absent one.
#
# So "a usable translation is absent" is the only thing the card can
# actually see, and the primary notice already says exactly that. No
# state-derived detail is emitted. The ONE detail that is established is
# read off the rendered object itself, at render time: whether a title
# translation exists while an excerpt translation does not.
#
# No retry, no ETA, no "being prepared", no failure category, no provider
# name, no state name, no operational detail of any kind reaches the card.
_TITLE_ONLY_TRANSLATION_DETAIL = "The title was translated; the excerpt was not."


def original_language_notice(
    *,
    has_title_translation: bool,
    has_excerpt_translation: bool,
) -> tuple[str, tuple[str, ...]]:
    """(primary, details) for a card presenting original-language text.

    The primary line is unconditional and makes no claim about why. The
    only detail distinguishes a translated title from an untranslated
    excerpt, because that is visible in the stored artifacts themselves.
    Deliberately takes no translation state: see the comment above for
    why a candidate-level state cannot support a per-artifact claim."""
    details: list[str] = []
    if has_title_translation and not has_excerpt_translation:
        details.append(_TITLE_ONLY_TRANSLATION_DETAIL)
    return ENGLISH_TRANSLATION_UNAVAILABLE_TEXT, tuple(details)


def summary_is_substantive(
    summary: str,
    display_title_text: str,
    issuer_names: tuple[str, ...] = (),
    dart_header_rules: bool = False,
) -> bool:
    """True when `summary` says something the title does not already say.

    NOT a minimum-length rule: a short real statement ("We are reviewing
    various measures, but nothing has been determined to date.") is
    substantive and passes. What fails is content that, once leading
    title repetitions and bare numbered markers are removed, has nothing
    left — the title echoed back under a summary heading."""
    if not summary or not summary.strip():
        return False
    remainder = " ".join(summary.split())
    title = " ".join((display_title_text or "").split())
    if title:
        for _ in range(_DART_TITLE_REPEAT_MAX_ITERATIONS + 1):
            stripped = _strip_leading_repeat(remainder, title)
            if stripped is None:
                break
            remainder = stripped
    remainder = _drop_trailing_run_marker(remainder, dart_summary.marker_end_positions(remainder))
    # Whatever survives the title strip is judged on whether it carries
    # any WORD. Bare numbering left over from a field list is not content.
    # This only decides substantiveness — it never cuts displayed text, so
    # a real sentence such as "Revenue rose to 25." still qualifies on its
    # words alone.
    remainder = _BARE_NUMBERING_RE.sub(" ", remainder)
    if not remainder.strip():
        return False

    # Observed live on DART "6.x" cover headings, e.g.
    #   "Semiannual Report 6.7 Korea Aerospace Industries, Ltd."
    #   "Report on Large Holdings ... 6.1 Korea Aerospace Industries, Ltd.
    #    0000 0000 Report on Large Holdings of Stocks, etc."
    # Both are a heading, the issuer name, a form/version marker and
    # placeholder digits — nothing the title does not already say.
    #
    # This COUNTS tokens; it deletes nothing from displayed text. Only
    # whole tokens that are exactly a form/version marker ("6.1"), a run
    # of zeros, or an 8-digit date are discounted, so a real amount such
    # as "4.5 trillion won" keeps "trillion" and "won" and still counts.
    title_words = {w.lower() for w in _WORD_TOKEN_RE.findall(title)}
    issuer_words: set[str] = set()
    for name in issuer_names:
        issuer_words |= {w.lower() for w in _WORD_TOKEN_RE.findall(name)}
    informative = 0
    for token in remainder.split():
        bare = token.strip(".,;:()[]{}·—-")
        if not bare or _FORM_VERSION_TOKEN_RE.match(bare) or _PLACEHOLDER_DIGITS_RE.match(bare):
            continue
        for word in _WORD_TOKEN_RE.findall(bare):
            if word.lower() not in title_words and word.lower() not in issuer_words:
                informative += 1
    if informative == 0:
        return False
    # DART-only, so EDGAR's item-anchored excerpts and EDINET's Japanese
    # bodies keep their existing behaviour untouched. The issuer-name
    # discount above is a refinement; these two shape rules are what
    # actually carry the judgement, and neither needs the registry.
    if dart_header_rules and _is_dart_document_header(remainder, title_words):
        return False
    return True


# ============================================================
# Excerpt-completeness disclosure (E)
# ============================================================

# Mirrors, rather than imports, the 600-char MAX_EXCERPT_CHARS constant
# independently defined in dart/edgar/edinet's own document_extractor.py
# modules (the same accepted duplication already used for that constant
# across all three) — this module stays a pure presentation layer with
# no dependency on extraction internals. An excerpt_original at or above
# this length was almost certainly cut by that hard character-count
# extraction cap; a real document's extractable content coincidentally
# ending at exactly this length is not a realistic case.
#
# EDGAR's own 8-K item-anchored extraction path uses a separate, larger
# cap (edgar/document_extractor.py's EIGHT_K_ITEM_EXCERPT_CHARS, 1200)
# that this presentation layer has no way to know was used for any given
# excerpt without a new extraction-side field (out of scope for this
# batch). Checking only against the smaller, shared 600-char cap means
# this can, in that one narrow EDGAR sub-case, under-flag a genuinely
# complete excerpt rather than ever falsely asserting incompleteness as
# an unqualified fact; the required wording is deliberately hedged ("may
# be incomplete") for exactly this reason and must stay that way.
_KNOWN_EXTRACTION_CAP_CHARS = 600


def excerpt_may_be_incomplete(excerpt_original: str | None) -> bool:
    """True only when `excerpt_original` (the ORIGINAL-language excerpt's
    own length — never a translation's) is at or beyond the shared
    extraction cap. Never call this with a translated string: translation
    changes character count independent of whether the source itself was
    truncated, so only the original's length is a meaningful signal."""
    return len(excerpt_original or "") >= _KNOWN_EXTRACTION_CAP_CHARS


# ============================================================
# Official filing reference (F)
# ============================================================


def official_filing_reference(filing: FilingEvent, filed_label: str | None) -> str:
    """A compact, labeled line of official identifying metadata for the
    reference block shown near the card's source action — built only
    from FilingEvent's own already-stored fields (see FilingEvent's own
    docstring for the source_name-dependent meaning of corp_code/
    stock_code/rcept_no), never a new fetch or an inferred value.

    Provider-accurate labels only: EDINET's corp_code is genuinely its
    own EDINET issuer code; DART's and EDGAR's corp_code are their own,
    different provider-specific issuer identifiers and are never
    mislabeled as an "EDINET" value. Any field that is empty/absent for
    this filing is simply omitted, never shown as a placeholder."""
    if filing.source_name == EDINET_SOURCE_NAME:
        issuer_label, doc_label = "EDINET issuer code", "Document ID"
    elif filing.source_name == EDGAR_SOURCE_NAME:
        issuer_label, doc_label = "CIK", "Accession number"
    else:
        issuer_label, doc_label = "DART issuer code", "Receipt number"

    parts = [f"Provider: {filing.source_name}"]
    if filing.corp_code:
        parts.append(f"{issuer_label}: {filing.corp_code}")
    if filing.stock_code:
        parts.append(f"Securities code: {filing.stock_code}")
    if filing.rcept_no:
        parts.append(f"{doc_label}: {filing.rcept_no}")
    if filed_label:
        parts.append(f"Filed: {filed_label}")
    return " · ".join(parts)


# ============================================================
# EDINET filing-source usability fix (design/
# EDINET_FILING_SOURCE_USABILITY_DESIGN.md) — a user-facing 4-digit
# securities code, a bilingual filing-type/title display, and a
# filing-specific EDINET portal instruction, used wherever a filing's
# stored source_url is the credentialed EDINET API host and has already
# been rewritten to the bare public portal root (see
# src.logic.source_link.public_source_url) with no per-document URL to
# fall back on. Pure functions only, same discipline as the rest of this
# module: never a new fetch, never an invented translation or mapping.
# ============================================================


def edinet_display_securities_code(stock_code: str) -> str:
    """The public, user-facing 4-digit TSE securities code, derived from
    EDINET's own stored 5-character, zero-padded internal representation
    (e.g. "40630") by the one documented convention this app already
    relies on for lookup-matching (src.data_access.edinet.
    edinet_code_resolver._normalize_lookup_code: a 4-character code
    normalizes to "<code>0" for matching — confirmed live, e.g.
    "9984" -> "99840", "285A" -> "285A0"). Defensive, not a blind slice:
    only strips the trailing character when the stored value is exactly
    5 characters AND that trailing character is genuinely "0" — any
    other shape (already 4 characters, an unexpected length, or a
    5-character value that doesn't end in "0") is returned unchanged
    rather than guessed at."""
    code = (stock_code or "").strip()
    if len(code) == 5 and code.endswith("0"):
        return code[:-1]
    return code


def edinet_curated_type_label(filing: FilingEvent) -> str | None:
    """The curated English category phrase for this filing's own
    ordinance_code/pblntf_ty(formCode)/pblntf_detail_ty(docTypeCode)
    triplet, when it is one of the few live-verified entries in
    edinet_rules.DEFAULT_CODE_CATEGORY_MAP — None otherwise, never a
    guess. Independently recomputes the same routing edinet_rules.
    evaluate_document() already performs at scan time (the identical
    function/table scan_service.py used to establish this filing's own
    category), directly from FilingEvent's own stored fields — unlike
    _mapped_category_title above (which reads an already-promoted
    candidate's matched_rules), this needs no CandidateSignal at all, so
    it works for the two Dashboard surfaces that only ever load a bare
    FilingEvent."""
    from src.data_access.edinet import edinet_rules

    evaluation = edinet_rules.evaluate_document(filing.ordinance_code, filing.pblntf_ty, filing.pblntf_detail_ty)
    if not evaluation.matched_rules:
        return None
    category = evaluation.matched_rules[0].split(":", 1)[0]
    return _EDINET_CATEGORY_TITLES.get(category)


def edinet_translated_type_label(native_title: str, translated_title: str | None) -> str:
    """The native title, with an already-stored translation appended and
    explicitly labeled as a translation of the TITLE — never presented
    as a description or summary of the filing's own content, and never
    invented when no translation is stored. For callers that only carry
    a bilingual title pair (e.g. Signal.title_native/title_translated)
    rather than a full FilingEvent/CandidateSignal — see
    edinet_type_label below for the richer, curated-label-aware version
    built on top of this."""
    native = (native_title or "").strip()
    translated = (translated_title or "").strip() if translated_title else ""
    if translated and translated != native:
        # The shared machine-translation label (design/EVIDENCE_RULES.md,
        # R4), so a DeepL title on Today's Regional Brief, theme activity
        # and the Radar card's EDINET locator reads the same as
        # everywhere else.
        from src.logic.evidence_labels import FILING_MACHINE_TRANSLATION_LABEL

        note = f"Title — {FILING_MACHINE_TRANSLATION_LABEL}: {translated}"
        return f"{native} ({note})" if native else note
    return native


def edinet_type_label(filing: FilingEvent, candidate: CandidateSignal | None = None) -> str:
    """A concise, source-honest filing-type/title display for EDINET:
    the curated English category phrase (edinet_curated_type_label)
    when this filing's own triplet is one of the few live-verified
    entries, prefixed onto the native title exactly like display_title's
    own convention; otherwise the native report_nm, with any
    already-stored title translation appended and explicitly labeled
    (edinet_translated_type_label) rather than shown bare and
    unqualified. `candidate` is optional — omit it entirely (the two
    Dashboard surfaces that only ever load a FilingEvent) and this still
    returns the curated label when the filing's own triplet supports it,
    or the bare native title otherwise, since there is then no
    translation available to label."""
    native = (filing.report_nm or "").strip()
    curated = edinet_curated_type_label(filing)
    if curated:
        return f"{curated} — {native}" if native and curated.strip() != native else curated

    translated = candidate.title_translation.translated_text if (candidate is not None and candidate.title_translation is not None) else None
    return edinet_translated_type_label(native, translated)


def edinet_source_instruction(
    filing: FilingEvent, candidate: CandidateSignal | None = None, filed_label: str | None = None,
) -> str:
    """A concise, filing-specific instruction for locating this exact
    filing on the public EDINET disclosure portal
    (disclosure2.edinet-fsa.go.jp) — used wherever a filing's stored
    source_url is the credentialed, non-public EDINET API host (see
    src.logic.source_link.public_source_url) and a reader needs enough
    context to actually find the filing there themselves, since no
    derivable per-document public URL exists. Built only from
    FilingEvent's own already-stored fields (issuer name, the 4-digit
    securities code, the filing's own type/title via edinet_type_label,
    and the EDINET document ID) plus the caller's own already-computed
    filed-date label — never a new fetch, never a guessed or fabricated
    detail. Any clause whose underlying field is empty/absent is simply
    omitted, never shown as a placeholder."""
    clauses: list[str] = []
    issuer = (filing.corp_name or "").strip()
    code = edinet_display_securities_code(filing.stock_code)
    if issuer and code:
        clauses.append(f"{issuer} (securities code {code})")
    elif issuer:
        clauses.append(issuer)
    elif code:
        clauses.append(f"securities code {code}")

    type_label = edinet_type_label(filing, candidate)
    if type_label:
        clauses.append(type_label)

    if filed_label:
        clauses.append(f"filed {filed_label}")

    if filing.rcept_no:
        clauses.append(f"document ID {filing.rcept_no}")

    subject = ", ".join(clauses)
    if subject:
        return f"Search EDINET (disclosure2.edinet-fsa.go.jp) for {subject}."
    return "Search EDINET (disclosure2.edinet-fsa.go.jp) for this filing."


def metadata_only_summary(filing: FilingEvent, display_title_text: str, filed_label: str | None) -> str:
    """The neutral, factual fallback Summary used whenever no readable
    source text is available: exactly "{Company} filed {display title}
    on {filed date}." (or, with no parseable filed date, "{Company}
    filed {display title}." — never a fabricated date). States only what
    official metadata already establishes — never an investment
    conclusion, an inferred financial result, a characterization of
    importance, or any technical/process label describing the fallback
    itself (no "metadata-only", "pending", "unavailable", etc.)."""
    company = filing.corp_name.strip() or "The company"
    if filed_label:
        return f"{company} filed {display_title_text} on {filed_label}."
    return f"{company} filed {display_title_text}."


# ============================================================
# G: "Review needed" badge (design/DECISIONS.md)
# ============================================================
#
# Deliberately narrow scope, grounded in a real architectural audit, not
# a new identity-resolution/admission system: every tracked-company
# code-resolution path in this codebase (dart/corp_code_resolver.py,
# edinet/edinet_code_resolver.py, edgar/cik_resolver.py) already excludes
# a company ENTIRELY — never scanned, never a FilingEvent — the moment
# its own identifier can't be resolved unambiguously (a zero match or an
# "ambiguous multi-match" is left unresolved, not guessed). Company
# Discovery's own separate QUARANTINED status (entity_resolution.py, for
# the Simmtech-style parent/subsidiary case) works the same way: a
# quarantined candidate never becomes a tracked company, so it never
# reaches Radar either. Both of the literal trigger cases this badge was
# originally scoped around are therefore, by this app's own existing
# design, already impossible to reach a real FilingEvent/CandidateSignal
# — not a gap this badge fixes, a property of the fail-closed resolution
# architecture that predates it.
#
# The one trigger that CAN genuinely vary per already-persisted
# FilingEvent, with no new resolution/scoring/admission logic and no
# change to what gets scanned: this specific record's own stored
# corp_code (issuer code) or stock_code (exchange/ticker) is blank.
# Every entry in tracked_companies.py has both fields populated by
# construction, and every resolver above excludes rather than proceeds
# on an unresolved code, so this is a real, currently-dormant safety net
# against a future/imported/malformed record — never a rendering
# artifact, never a manual toggle, never a change to what gets
# published. A "review needed" filing is still fully published,
# displayed, and readable exactly like any other — this is advisory
# metadata only.
REVIEW_NEEDED_TOOLTIP = "Issuer or role unresolved. Evidence collected, mapping under review."


@dataclass(frozen=True)
class ReviewNeededFlag:
    flagged: bool
    reason: str | None = None  # "missing_issuer_code" | "missing_exchange_ticker" | "missing_issuer_code_and_ticker"


def review_needed(filing: FilingEvent) -> ReviewNeededFlag:
    """Pure, deterministic, no I/O — reads only two fields FilingEvent
    already stores. See this section's own module-level comment above
    for the full architectural rationale (why this is the one legitimate
    trigger, and why issuer-identity ambiguity and discovery-quarantine
    cases cannot reach this function's input at all today)."""
    missing_issuer_code = not (filing.corp_code or "").strip()
    missing_ticker = not (filing.stock_code or "").strip()
    if missing_issuer_code and missing_ticker:
        return ReviewNeededFlag(True, "missing_issuer_code_and_ticker")
    if missing_issuer_code:
        return ReviewNeededFlag(True, "missing_issuer_code")
    if missing_ticker:
        return ReviewNeededFlag(True, "missing_exchange_ticker")
    return ReviewNeededFlag(False, None)
