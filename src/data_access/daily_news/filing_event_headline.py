"""An event headline for a filing card, grounded in the filing's own text.

THE PROBLEM. A filing's headline is its FORM NAME. Every SEC 8-K in the
feed is titled "8-K", so five cards in a row read "8-K", "8-K", "8-K" —
the reader cannot tell NVIDIA reinstating a chief executive from Dell
furnishing a quarterly press release without opening both.

WHAT THIS DOES NOT DO. It does not write a headline. There is no model
here and no paraphrase: an EDGAR headline produced by this module is a
CONTIGUOUS SPAN of the filing's own excerpt with three kinds of
material deleted — the date preamble, parenthetical asides, and
trailing clauses that push it past the length cap — and nothing added
except the company name the tracked registry already resolved. Deletion
preserves order, so every headline is a token subsequence of the
excerpt it came from, and is_grounded_in() proves exactly that, on
every call, before the headline is returned. A headline that fails that
check is discarded in favour of the fallback, so the invariant cannot
be violated by a future edit to the extraction rules either.

    "On November 22, 2026, the Board of Directors of NVIDIA Corporation
     reinstated Jen-Hsun Huang as NVIDIA's President, Chief Executive
     Officer and member of the Board of Directors, effective
     immediately."
      -> "The Board of Directors of NVIDIA Corporation reinstated
          Jen-Hsun Huang as NVIDIA's President, Chief Executive Officer
          and member of the Board of Directors"

Not "NVIDIA reinstates Jen-Hsun Huang as CEO". That reads better and
this module cannot produce it, because turning "reinstated" into
"reinstates" and "Chief Executive Officer" into "CEO" is writing, and
writing is the thing that can be wrong about a filing. Length is the
price of being checkable.

WHY NOT ENGLISH FOR DART AND EDINET. A Korean or Japanese filing's
excerpt is Korean or Japanese, and no translation of excerpt text is
approved (see summary_grounding.py's own note on the same boundary). An
extracted headline would therefore be a Korean sentence, which is no
more readable to this feed's reader than the form name is. Those cards
instead get the curated English document-type phrase that
filing_display.py already maintains, joined to the filing's own
title — the identical treatment the Radar card gives them, which is
established, tested and translated by hand rather than by inference.

WHEN NOTHING CAN BE EXTRACTED. The fallback is not a failure message.
"Analog Devices, Inc. — Results of operations (Form 10-K)" names the
company, the event type and the document, all of them already
established facts, and is a strictly better card than "10-K". Every
EDGAR filing therefore gets a headline; only the GROUNDING of that
headline varies, and `provenance` records which it was so the caller —
and a dry run — can tell them apart."""
from __future__ import annotations

import re
from dataclasses import dataclass

from src.logic.filing_display import is_abbreviation_word, native_category_title

#: A headline longer than this is trimmed by dropping trailing
#: comma-delimited clauses. Set from the real corpus rather than taste:
#: the shortest real 8-K event sentence in the 2026-11-18..25 window is
#: 115 characters and the longest that still reads as one statement is
#: 176, so a cap below ~160 would reject ordinary filings and a cap
#: above it would admit the 400-character compensation paragraphs.
EVENT_HEADLINE_MAX_CHARS = 160

#: Below this, a trimmed headline has lost too much to stand on its own
#: and the fallback is used instead.
EVENT_HEADLINE_MIN_CHARS = 50

#: How far past the date preamble to look for the end of the event
#: sentence. Bounded so a document with no sentence punctuation cannot
#: produce an unbounded headline.
_EVENT_SENTENCE_SEARCH_CHARS = 420

_PROVENANCE_EXCERPT = "excerpt"
_PROVENANCE_FALLBACK = "fallback"
#: Public name of the fallback provenance, for callers outside this module.
PROVENANCE_FALLBACK = _PROVENANCE_FALLBACK
_PROVENANCE_NATIVE = "native_title"
#: Built from a Korean disclosure's own field table — see
#: dart_structured_fields.py.
PROVENANCE_STRUCTURED = "structured_fields"
#: A Japanese extraordinary report's event, named by the reviewed label
#: of the ordinance clause its 提出理由 cites (edinet_event_fields.py),
#: with no figure or name from its fields.
PROVENANCE_ORDINANCE_CLAUSE = "ordinance_clause"

_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
)

#: "On November 22, 2026" / "Effective as of March 3, 2026". The event
#: sentence of an 8-K item begins here in every filing in the corpus,
#: which is what makes it a reliable anchor for skipping the statutory
#: item heading ("Item 5.02. Departure of Directors or Certain
#: Officers; ...") that precedes it and is identical on every filing of
#: that item.
_DATE_PREAMBLE_RE = re.compile(
    rf"\b(?:On|Effective(?:\s+as\s+of)?)\s+(?:{_MONTHS})\s+\d{{1,2}},\s+\d{{4}}\b"
)

#: A parenthetical immediately after the date — (the "Grant Date") — is
#: part of the preamble, not of the statement.
_TRAILING_PAREN_RE = re.compile(r"^\s*\([^()]{0,80}\)")

_PARENTHETICAL_RE = re.compile(r"\s*\([^()]{0,160}\)")
_PARENTHETICAL_MAX_PASSES = 3

#: A sentence ends at a period followed by whitespace and a capital, or
#: at the end of the text, unless the word before the period is an
#: abbreviation ("Inc. (the", "Mr. Eggers") or an initial.
#:
#: Initials (2026-12-18): "The Board of Directors of KLA Corporation
#: appointed Kirsten M. Spears to the Board" was cut at "Kirsten M", and
#: Corning's "elected Mr. Daniel L. Eggers as a director" at "Daniel L":
#: a single capital letter before a period is a middle initial, never a
#: sentence end. Dotted forms ("U.S.", "L.P.", "N.A.") are abbreviations
#: too, whatever their letters (filing_display.is_abbreviation_word, shared
#: with the card summary's cut points).
_SENTENCE_END_RE = re.compile(r"\.(?=\s+[A-Z(])|\.$")


#: A headline must assert that something HAPPENED. The statutory item
#: heading is a list of nouns ("Departure of Directors or Certain
#: Officers; Election of Directors; Appointment of Certain Officers"),
#: so requiring a finite verb is what keeps the heading from being
#: mistaken for the event.
_EVENT_VERBS: frozenset[str] = frozenset({
    "adopted", "agreed", "amended", "announced", "appointed", "approved",
    "authorized", "acquired", "closed", "commenced", "completed", "declared",
    "delivered", "determined", "elected", "entered", "established", "executed",
    "filed", "granted", "informed", "issued", "launched", "named", "notified",
    "priced", "promoted", "received", "reinstated", "reported", "resigned",
    "retired", "signed", "sold", "submitted", "terminated",
})

#: Event-type labels for the fallback headline. One entry per category
#: that filing_signal_tiers.py gives a tier to; a category with no entry
#: here falls through to a readable form of the category slug rather
#: than to a blank, so adding a category can never produce an empty
#: card — only a plainer one.
CATEGORY_EVENT_LABELS: dict[str, str] = {
    "governance_or_management_change": "Change of directors or officers",
    "material_agreement": "Material definitive agreement",
    "earnings_or_results": "Results of operations",
    "acquisition_or_disposition": "Acquisition or disposition of assets",
    "financing_or_debt": "Direct financial obligation",
    "unregistered_equity_sale": "Unregistered sale of equity securities",
}

_TOKEN_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.'’&/-]*")


@dataclass(frozen=True)
class HeadlineResult:
    """`provenance` is "excerpt" when the headline was extracted from
    the filing's own text and verified against it, "native_title" when
    it is the curated document-type phrase plus the filing's own title,
    and "fallback" when nothing could be extracted. `source_sentence` is
    the untouched sentence an extracted headline came from, so a review
    can put the two side by side without re-deriving anything."""

    headline: str
    provenance: str
    source_sentence: str | None = None
    rejected_because: str | None = None

    @property
    def is_extracted(self) -> bool:
        return self.provenance == _PROVENANCE_EXCERPT


#: Trailing punctuation is stripped before comparison so that "2026"
#: and "2026." are the same token. Without this the grounding check
#: fails on every headline whose last word happens to end a sentence in
#: the excerpt — which is most of them.
_TOKEN_EDGE_PUNCTUATION = ".'\u2019&/-"


def tokens(text: str) -> list[str]:
    found = (
        t.strip(_TOKEN_EDGE_PUNCTUATION).lower()
        for t in _TOKEN_RE.findall(text or "")
    )
    return [t for t in found if t]


def is_grounded_in(headline_body: str, excerpt: str) -> bool:
    """True when every token of `headline_body` appears in `excerpt`, in
    the same order — i.e. the headline is obtainable from the excerpt by
    deleting words and nothing else.

    This is the whole safety property of the extraction path, so it is
    checked at the point of return and not merely in a test. Greedy
    matching is exact for a subsequence test: advancing on the first
    available match can never make a later match impossible."""
    wanted = tokens(headline_body)
    if not wanted:
        return False
    index = 0
    for token in tokens(excerpt):
        if token == wanted[index]:
            index += 1
            if index == len(wanted):
                return True
    return False


#: A figure as a structured headline prints it: "₩641.1bn", "₩4,601",
#: "₩-1.2bn", "+12.3%", "2.40%", "1,234,567", "2026".
#: A grouping comma counts only between digits, so "₩4,601, up from"
#: reads "₩4,601".
_HEADLINE_FIGURE_RE = re.compile(r"₩?[+-]?\d(?:[\d,]*\d)?(?:\.\d+)?(?:tn|bn|m|%)?")


def _won_renderings(value: int) -> set[str]:
    from src.data_access.daily_news.dart_structured_fields import exact_won, rounded_won

    return {rounded_won(value), exact_won(value), rounded_won(abs(value)), exact_won(abs(value))}


def _percent_renderings(value, *, growth: bool) -> set[str]:
    """A growth rate carries its sign ("+12.3%"); a share of revenue or
    equity does not, so "+2.40% of recent revenue" is refused."""
    rendered = {f"{value}%"}
    if growth and value >= 0:
        rendered.add(f"+{value}%")
    return rendered


def filed_figure_renderings(facts) -> set[str]:
    """Every form in which a structured headline may print a number of
    THIS filing's field table (dart_structured_fields.
    StructuredFilingFacts): a won value rounded or exact, a percentage
    with or without its sign, a share count, the plan or forecast year.
    Nothing from any other filing is in it."""
    allowed: set[str] = set()
    for won in (facts.amount_won, facts.per_share_won, facts.operating_profit_won, facts.previous_amount_won):
        if won is not None:
            allowed |= _won_renderings(won)
    for _, won in facts.segments:
        allowed |= _won_renderings(won)
    from src.data_access.daily_news.dart_structured_fields import PROVISIONAL_RESULTS

    growth_ratio = facts.template == PROVISIONAL_RESULTS
    for percent, growth in (
        (facts.ratio_percent, growth_ratio), (facts.stake_after_percent, False), (facts.operating_profit_yoy, True),
    ):
        if percent is not None:
            allowed |= _percent_renderings(percent, growth=growth)
    if facts.shares is not None:
        allowed |= {f"{facts.shares:,}", str(facts.shares)}
    if facts.period:
        allowed.add(facts.period)
    return allowed


def _names_in_structured_headline(company: str, facts) -> list[str]:
    """Text a structured headline copies whole rather than as a figure:
    the registry's company name, and the names the field table gives
    (counterparty, acquiring subsidiary, the filing's own Latin segment
    codes). A digit inside a name ("3M", "M17") is part of the name."""
    from src.data_access.daily_news.dart_structured_fields import counterparty_for_display

    names = [company]
    for raw in (facts.counterparty, facts.detail):
        shown = counterparty_for_display(raw) if raw else None
        if shown is not None:
            names.append(shown.text)
    names.extend(code for code, _ in facts.segments)
    return [name for name in names if name]


_EDINET_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?(?:tn|bn|m|%)?")


def _is_edinet_headline_filed(headline: str, company: str, facts) -> bool:
    """is_structured_headline_filed for an EDINET filing: every number
    left once the company, the filing's own Latin names and its dates
    (the period from its title, the as-of date from its text) are set
    aside must be a rendering of a figure parsed from THIS filing
    (edinet_event_fields.EdinetFacts.figures)."""
    remainder = headline
    removable = [company, *facts.names, *(f for f in facts.figures if "-" in f)]
    for text in sorted((t for t in removable if t), key=len, reverse=True):
        remainder = remainder.replace(text, " ")
    remainder = remainder.replace("¥", "")
    allowed = {f.lstrip("¥") for f in facts.figures}
    return all(match.group(0) in allowed for match in _EDINET_NUMBER_RE.finditer(remainder))


def is_structured_headline_filed(headline: str, company: str, facts) -> bool:
    """Rule (b) of design/EVIDENCE_RULES.md R2, the twin of
    is_grounded_in() for rule (a): a structured-field headline is fixed,
    reviewed English labels plus numbers copied from the filing's own
    field table. True only when every number left in `headline`, once
    the names it carries are set aside, is a rendering of a value parsed
    from THIS filing (filed_figure_renderings). Anything else — a figure
    from another filing, a computed one, a typo in a template — and it
    is False, and the caller falls back to the document-type headline.

    Checked at the point of return, like is_grounded_in(), so a future
    template cannot print a number the filing does not contain."""
    if facts is None or not headline:
        return False
    from src.data_access.daily_news.edinet_event_fields import EdinetFacts

    if isinstance(facts, EdinetFacts):
        return _is_edinet_headline_filed(headline, company, facts)
    remainder = headline
    # Longest first, so a name containing another is removed whole.
    for name in sorted(_names_in_structured_headline(company, facts), key=len, reverse=True):
        remainder = remainder.replace(name, " ")
    allowed = filed_figure_renderings(facts)
    return all(match.group(0) in allowed for match in _HEADLINE_FIGURE_RE.finditer(remainder))


def _sentence_bounds(excerpt: str, start: int) -> int | None:
    """End offset of the sentence beginning at `start`, or None when no
    sentence boundary exists inside the bounded search window."""
    window = excerpt[start : start + _EVENT_SENTENCE_SEARCH_CHARS]
    for match in _SENTENCE_END_RE.finditer(window):
        preceding = window[: match.start()]
        last_word = preceding.rsplit(" ", 1)[-1] if preceding else ""
        if is_abbreviation_word(last_word):
            continue
        return start + match.end()
    return None


def _strip_parentheticals(text: str) -> str:
    for _ in range(_PARENTHETICAL_MAX_PASSES):
        stripped = _PARENTHETICAL_RE.sub("", text)
        if stripped == text:
            break
        text = stripped
    return text


def _tidy(text: str) -> str:
    text = " ".join(text.split())
    text = re.sub(r"\s+([,;.])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    return text.strip().strip(",;").strip()


#: Capitalised words that are roles, bodies or document furniture
#: rather than the name of a person or a company. Without this list a
#: dropped ", effective immediately as Chief Executive Officer" would
#: read as dropping a named person and send an otherwise good headline
#: to the fallback.
#: Board committees ("appointed him to the Audit Committee and the
#: Finance Committee", Corning, 2026-12-18) are bodies, not names.
_NON_NAME_CAPITALISED: frozenset[str] = frozenset({
    "amended", "and", "audit", "award", "awards", "board", "chairman", "chief", "committee",
    "committees", "company", "compensation", "corporate", "director", "directors", "exchange",
    "executive", "finance", "financial", "general", "governance", "incentive", "nominating",
    "officer", "officers", "operating", "plan", "president", "registrant", "restated", "risk",
    "secretary", "senior", "the", "treasurer", "vice",
})

_CAPITALISED_TOKEN_RE = re.compile(r"\b[A-Z][\w.'\u2019-]*")


def _introduces_a_name(dropped: str, kept: str) -> bool:
    """True when the text trimmed off the end names a person or an
    entity that the surviving headline does not.

    Qualcomm's 8-K is the case this exists for: one sentence grants
    awards to Cristiano Amon AND Akash Palkhiwala, only the first fits
    the cap, and a headline naming one of two officers misstates who
    the filing is about — an ellipsis is not enough of a warning for
    that. Deliberately over-eager: a capitalised word it cannot place
    counts as a name, because the cost of a false positive is the
    fallback headline and the cost of a false negative is a wrong one."""
    kept_tokens = set(tokens(kept))
    for match in _CAPITALISED_TOKEN_RE.finditer(dropped):
        word = match.group().strip(".,;:'\u2019-")
        if not word:
            continue
        lowered = word.lower()
        if lowered in _NON_NAME_CAPITALISED or lowered in kept_tokens:
            continue
        return True
    return False


def _trim_to_cap(body: str) -> tuple[str, bool, str]:
    """Drops trailing comma-delimited clauses until the body fits the
    cap. Returns the body, whether anything was dropped, and the text
    that was dropped — a dropped clause is always marked with an
    ellipsis, and a clause that names someone new is not dropped at
    all (see _introduces_a_name)."""
    original = body
    truncated = False
    while len(body) > EVENT_HEADLINE_MAX_CHARS and "," in body:
        body = body[: body.rindex(",")].rstrip()
        truncated = True
    return body, truncated, original[len(body):] if truncated else ""


def _has_event_verb(body: str) -> bool:
    return any(token in _EVENT_VERBS for token in tokens(body))


def _humanized_category(category: str) -> str:
    text = (category or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Filing"


def normalized_item_anchor(item_anchor: str | None) -> str | None:
    """"Item 5.02" from "Item 5.02", "5.02" or "Item Item 5.02".

    filing_display.item_anchor_label() prefixes "Item " onto a stored
    evidence_location.section, and in production those sections are
    themselves stored as "Item 2.02" — so its output is "Item Item
    2.02". That is a defect in the Radar card's own label and is being
    tracked separately; this function is defensive so a filing card
    never repeats it."""
    text = (item_anchor or "").strip()
    if not text:
        return None
    while text.lower().startswith("item "):
        text = text[5:].strip()
    return f"Item {text}" if text else None


#: A form name and nothing else: "8-K", "FORM 8-K", "10-Q", "20-F/A",
#: "6-K". Stories stored before the event-headline rule (cc25f5d,
#: 2026-11-25) carried exactly this as their headline.
_BARE_FORM_RE = re.compile(r"(?:form\s+)?\d{1,2}-[a-z]{1,3}(?:/a)?", re.IGNORECASE)


def is_bare_form_headline(headline: str | None, *, form_type: str | None = None, report_title: str | None = None) -> bool:
    """True when a headline is only the filing's form or document name,
    which says nothing about what happened. Never a valid headline: the
    caller uses the fallback instead (2027-01-01)."""
    text = " ".join((headline or "").split()).strip(" .:—-")
    if not text:
        return True
    if _BARE_FORM_RE.fullmatch(text):
        return True
    folded = text.casefold().removeprefix("form ").strip()
    for name in (form_type, report_title):
        other = " ".join((name or "").split()).casefold().removeprefix("form ").strip()
        if other and folded == other:
            return True
    return False


def fallback_headline(
    company: str, category: str, form_type: str | None, item_anchor: str | None,
) -> str:
    """"[Company] — [event label] (Form 8-K Item 5.02)". Every part is
    a fact already established elsewhere: the company by the tracked
    registry, the category by the rule engine, the form by SEC's own
    metadata, the item by the recorded extraction anchor. Nothing is
    read out of the document text, so this is safe for a filing whose
    excerpt is raw XBRL."""
    label = CATEGORY_EVENT_LABELS.get(category) or _humanized_category(category)
    qualifiers = []
    form = (form_type or "").strip()
    if form:
        qualifiers.append(f"Form {form}")
    item = normalized_item_anchor(item_anchor)
    if item:
        qualifiers.append(item)
    suffix = f" ({' '.join(qualifiers)})" if qualifiers else ""
    return f"{company} — {label}{suffix}"


#: Words that appear in so many company names that matching on them
#: says nothing about identity. Without this list "Cisco Systems, Inc."
#: counts as named by a sentence about "Dell Technologies Inc.", purely
#: because both end in "Inc.", and the card then omits the prefix that
#: would have told the reader whose filing it is.
_GENERIC_COMPANY_TOKENS: frozenset[str] = frozenset({
    "ag", "and", "co", "company", "corp", "corporation", "electronics", "gmbh",
    "group", "holdings", "inc", "incorporated", "industries", "international",
    "kk", "limited", "llc", "lp", "ltd", "nv", "of", "plc", "sa", "se",
    "semiconductor", "semiconductors", "systems", "technologies", "technology", "the",
})


def _distinctive_tokens(company: str) -> set[str]:
    all_tokens = set(tokens(company))
    distinctive = all_tokens - _GENERIC_COMPANY_TOKENS
    # A name made entirely of generic words is better matched on all of
    # them than on nothing at all.
    return distinctive or all_tokens


def _prefixed_with_company(body: str, company: str) -> str:
    """The company name is prefixed only when the extracted sentence
    does not already name it. It comes from the tracked registry rather
    than the document, which is why is_grounded_in() is run on the body
    alone — prefixing is the one and only addition this module makes,
    and it is made from an already-resolved fact, never from the text."""
    distinctive = _distinctive_tokens(company)
    if distinctive and distinctive & set(tokens(body)):
        return body
    return f"{company} — {body}"


def edgar_event_sentence(excerpt: str | None) -> str | None:
    """The 8-K item's dated event sentence ("On December 15, 2026, the
    Board ... appointed Kirsten M. Spears to the Board, effective
    immediately."), exactly as filed, or None when the excerpt has no
    dated sentence with a boundary in range. The same sentence
    edgar_event_headline() takes its headline from."""
    text = " ".join((excerpt or "").split())
    preamble = _DATE_PREAMBLE_RE.search(text)
    if preamble is None:
        return None
    end = _sentence_bounds(text, preamble.start())
    if end is None:
        return None
    return text[preamble.start() : end].strip()


def edgar_event_headline(
    *,
    company: str,
    category: str,
    excerpt: str | None,
    form_type: str | None = None,
    item_anchor: str | None = None,
    excerpt_is_readable: bool = True,
) -> HeadlineResult:
    """An extracted, verified event headline, or the fallback.

    `excerpt_is_readable` is the caller's already-computed
    filing_display.is_readable_extracted_text() verdict. A 10-K excerpt
    in this corpus is raw XBRL — "adi-20261031 0000006281 False 2026 FY
    http://fasb.org/us-gaap/2026#AccruedIncomeTaxesCurrent ..." — and
    passing it through the extraction rules would at best waste work and
    at worst surface a namespace URL as a headline."""
    fallback = fallback_headline(company, category, form_type, item_anchor)

    def give_up(reason: str) -> HeadlineResult:
        return HeadlineResult(fallback, _PROVENANCE_FALLBACK, rejected_because=reason)

    text = " ".join((excerpt or "").split())
    if not text:
        return give_up("no excerpt")
    if not excerpt_is_readable:
        return give_up("excerpt is not readable prose")

    preamble = _DATE_PREAMBLE_RE.search(text)
    if preamble is None:
        return give_up("no dated event sentence")

    source_sentence = edgar_event_sentence(text)
    if source_sentence is None:
        return give_up("event sentence has no boundary in range")

    body = source_sentence[preamble.end() - preamble.start() :]
    body = _TRAILING_PAREN_RE.sub("", body)
    body = _strip_parentheticals(body)
    body = _tidy(body).rstrip(".")
    if not body:
        return give_up("nothing left after removing the preamble")
    if not _has_event_verb(body):
        return give_up("no event verb")

    body, truncated, dropped = _trim_to_cap(body)
    if truncated and _introduces_a_name(dropped, body):
        return give_up("trimming would drop a named person or entity")
    if len(body) < EVENT_HEADLINE_MIN_CHARS:
        return give_up("too short after trimming to the cap")
    if len(body) > EVENT_HEADLINE_MAX_CHARS:
        return give_up("too long and no clause boundary to trim at")
    if not _has_event_verb(body):
        return give_up("event verb lost while trimming")

    if not is_grounded_in(body, text):
        # Unreachable by construction — every step above is a deletion.
        # Kept as the enforcement point rather than an assertion so a
        # future rule that stops being deletion-only degrades to the
        # fallback instead of publishing an ungrounded headline.
        return give_up("failed the grounding check")

    headline = body[:1].upper() + body[1:]
    if truncated:
        headline = f"{headline}…"
    headline = _prefixed_with_company(headline, company)
    return HeadlineResult(headline, _PROVENANCE_EXCERPT, source_sentence=source_sentence)


#: Any Hangul syllable or jamo. A published DART headline is English:
#: the raw Korean report title never reaches it (2026-12-18).
_HANGUL_RE = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")

#: DART's correction marker, the prefix of an amended report's title.
_DART_CORRECTION_MARKER = "[기재정정]"

#: The reporting period DART appends to a periodic report's title —
#: "반기보고서 (2026.06)". Digits and a dot only, so copying it carries
#: no Korean text.
_DART_PERIOD_RE = re.compile(r"\((\d{4}\.\d{2})\)\s*$")


def contains_hangul(text: str | None) -> bool:
    return bool(_HANGUL_RE.search(text or ""))


def dart_fallback_headline(
    *, company: str, source_name: str, category: str, report_title: str | None,
) -> HeadlineResult | None:
    """"[Company] — [document type] (correction, subsidiary)" for a Korean filing
    with no structured headline: the fail-closed fallback, like
    fallback_headline() for EDGAR.

    Every part is already established: the company by the tracked
    registry, the document type by filing_display.py's reviewed
    English table, "(correction)" by DART's own [기재정정] marker,
    "(subsidiary)" by its (자회사의/종속회사의 주요경영사항) marker and
    the period by the digits DART appends to a periodic report's title.
    The raw Korean report title is never part of it (design/
    EVIDENCE_RULES.md R2, 2026-12-18): it named no company, and a
    Korean phrase is not a headline an English reader can use. None for
    a category with no reviewed label, so the story is not published
    rather than titled with a guess."""
    label = native_category_title(source_name, category)
    name = (company or "").strip()
    if not label or not name:
        return None
    from src.data_access.daily_news.filing_signal_tiers import is_dart_subsidiary_filing

    title = (report_title or "").strip()
    qualifiers = []
    if _DART_CORRECTION_MARKER in title:
        qualifiers.append("correction")
    if is_dart_subsidiary_filing(title):
        # "(종속회사의주요경영사항)": the parent relaying a subsidiary's
        # event. Without the qualifier the card reads as the parent's own
        # decision (2026-12-18).
        qualifiers.append("subsidiary")
    period = _DART_PERIOD_RE.search(title)
    if period:
        qualifiers.append(period.group(1))
    suffix = f" ({', '.join(qualifiers)})" if qualifiers else ""
    headline = f"{name} — {label}{suffix}"
    if contains_hangul(headline):
        # A registry name or a label in Korean would break the rule as
        # surely as the title; neither exists today, and neither is
        # published if one is ever added.
        return None
    return HeadlineResult(headline, _PROVENANCE_FALLBACK)


def headline_repeats_report_title(headline: str, report_title: str | None) -> bool:
    """True when a headline carries the filing's raw report title, or
    any Hangul from it. The last check on every DART headline, whatever
    path built it: the structured templates never copy the title, and
    this keeps a future template from starting to."""
    title = (report_title or "").strip()
    if not title:
        return False
    compact = re.sub(r"\s+", "", headline or "")
    bare_title = re.sub(r"\s+", "", title.replace(_DART_CORRECTION_MARKER, ""))
    if bare_title and contains_hangul(bare_title) and bare_title in compact:
        return True
    title_words = {w for w in re.split(r"[\s()\[\]·ㆍ,]+", title) if contains_hangul(w)}
    return any(w in (headline or "") for w in title_words if len(w) >= 2)


def native_filing_headline(
    *, source_name: str, category: str, title: str | None,
) -> HeadlineResult:
    """The curated English document-type phrase joined to the filing's
    own title — "Risk or Incident Disclosure — 중대재해 발생".

    The phrase comes from filing_display.py's hand-written tables, the
    same ones the Radar card uses, so the two surfaces cannot drift into
    describing one filing two ways."""
    native = (title or "").strip()
    label = native_category_title(source_name, category)
    if label and native and label != native:
        return HeadlineResult(f"{label} — {native}", _PROVENANCE_NATIVE)
    return HeadlineResult(label or native, _PROVENANCE_NATIVE)


def edinet_event_headline(
    *, company: str, source_name: str, category: str, facts,
) -> HeadlineResult | None:
    """A Japanese filing's headline: "[Company] — [event]", built from
    edinet_event_fields.EdinetFacts, else the fail-closed "[Company] —
    [document type]" fallback; None when neither can be built, and the
    story is then not published (2026-12-18).

    The event is the reviewed English label of the ordinance clause the
    filing cites, with a structured phrase only from its parsed fields;
    a periodic report gets its period from EDINET's title, a buyback
    status report its as-of date. Every number must pass
    is_structured_headline_filed, and no Japanese text is ever part of
    it: the old "Extraordinary Report — 臨時報告書" named no company and
    no event."""
    from src.data_access.daily_news.edinet_event_fields import contains_japanese

    name = (company or "").strip()
    label = native_category_title(source_name, category)
    if not name:
        return None

    def build(body: str | None, qualifier: str | None) -> str | None:
        if not body:
            return None
        suffix = f" ({qualifier})" if qualifier else ""
        return f"{name} — {body}{suffix}"

    def acceptable(headline: str | None) -> bool:
        return bool(headline) and len(headline) <= EVENT_HEADLINE_MAX_CHARS and not contains_japanese(headline) and (
            is_structured_headline_filed(headline, name, facts)
        )

    if facts is not None:
        if facts.body:
            body = facts.body
            provenance = PROVENANCE_STRUCTURED if (facts.figures or facts.names) else PROVENANCE_ORDINANCE_CLAUSE
        elif facts.detail and label:
            body = f"{label}: {facts.detail}"
            provenance = PROVENANCE_STRUCTURED if facts.figures else _PROVENANCE_FALLBACK
        else:
            body, provenance = label, _PROVENANCE_FALLBACK
        headline = build(body, facts.qualifier)
        if acceptable(headline):
            return HeadlineResult(headline, provenance)
        if facts.event_label:
            # The detail failed (a figure not filed, a name too long):
            # the clause's label alone still names the event.
            headline = build(facts.event_label, facts.qualifier)
            if acceptable(headline):
                return HeadlineResult(headline, PROVENANCE_ORDINANCE_CLAUSE)
        headline = build(label, facts.qualifier)
        if acceptable(headline):
            return HeadlineResult(headline, _PROVENANCE_FALLBACK)
    headline = build(label, None)
    if headline and not contains_japanese(headline):
        return HeadlineResult(headline, _PROVENANCE_FALLBACK)
    return None
