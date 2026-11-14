"""Request and response contracts for the read-only filing API.

Pure dataclasses and enums: no I/O, no framework, no Streamlit. Every
response type is JSON-ready through `to_dict()`, which is the only
serialization this package has.

The design rule throughout: a field that is not known is absent or
explicitly null, never defaulted to something that reads as a fact. A
field whose meaning is narrower than its name suggests carries its own
qualifier alongside it.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
from dataclasses import dataclass, field
from enum import Enum

from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExcerptQuality,
    ExtractionState,
    TranslationState,
)

API_VERSION = "v1"
CONTRACT_VERSION = "filing_read_api/contract/v1"

# Bounded pagination. A request over the maximum is REFUSED rather than
# silently clamped: a caller that asked for 500 and received 100 without
# being told has been given a wrong answer about how much data exists.
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100

# The excerpt cap every extractor applies (DART, EDGAR and EDINET all
# use 600). Imported rather than duplicated would be better, but the
# three extractors each define their own module-level constant and
# importing one of them here would tie this package to a single source's
# module; the value is asserted against all three by a test instead.
EXCERPT_CAP_CHARS = 600


class FilingSortOrder(str, Enum):
    """The only orders the cursor can encode. Both are total orders
    (filing date, then id), so a cursor cannot straddle ties."""

    FILED_AT_DESC = "filed_at_desc"
    FILED_AT_ASC = "filed_at_asc"


class ApiErrorCode(str, Enum):
    UNAUTHENTICATED = "unauthenticated"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    INVALID_REQUEST = "invalid_request"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    INTERNAL = "internal_error"


_STATUS_FOR_CODE: dict[ApiErrorCode, int] = {
    ApiErrorCode.UNAUTHENTICATED: 401,
    ApiErrorCode.FORBIDDEN: 403,
    ApiErrorCode.NOT_FOUND: 404,
    ApiErrorCode.INVALID_REQUEST: 400,
    ApiErrorCode.METHOD_NOT_ALLOWED: 405,
    ApiErrorCode.INTERNAL: 500,
}

# The ONLY body a 500 ever carries. Built as a constant rather than
# formatted from an exception, so there is no code path on which an
# exception string, a query, a token or an identifier can reach a
# client.
INTERNAL_ERROR_DETAIL = "the request could not be served"


@dataclass(frozen=True)
class ApiError:
    """Every failure is this shape. `detail` names what was wrong and,
    where a closed set applies, what the permitted values are — a
    caller should never have to guess a filter name from a 400."""

    code: ApiErrorCode
    detail: str
    field_name: str = ""

    @property
    def http_status(self) -> int:
        return _STATUS_FOR_CODE[self.code]

    def to_dict(self) -> dict:
        return {
            "error": {
                "code": self.code.value,
                "detail": self.detail,
                "field": self.field_name or None,
            }
        }


# --- the limitations vocabulary -------------------------------------------
#
# These are not disclaimers in the legal sense. Each one corresponds to a
# specific field whose plain reading overstates what the pipeline knows,
# and each is attached only when the field it concerns is present.

LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS = (
    "`detection.matched_rules` entries are `category:rule:keyword` triples. The keyword is "
    "this system's own lexicon term, not a span copied out of the filing — but a term only "
    "appears because it OCCURS in the filing's title, so an entry discloses a fragment of "
    "that title, in the title's own language, even when the title itself is withheld. A "
    "projection that withholds source text does not withhold this."
)
LIMITATION_CONFIDENCE_IS_KEYWORD_COUNT = (
    "`detection.confidence` is derived from how many detection rules matched the "
    "filing title. It is not a probability, a materiality judgement, or a model score."
)
LIMITATION_EXCERPT_IS_BOUNDED = (
    f"`excerpt.text` is a bounded extract capped at {EXCERPT_CAP_CHARS} characters, taken "
    "from the filing's primary document. It is not the filing, and it is not a summary of it."
)
LIMITATION_EXCERPT_COMPLETENESS_UNRECORDED = (
    "`excerpt.completeness` is `unrecorded` for every excerpt. The pipeline stores no "
    "truncation flag, so a short excerpt is NOT thereby complete: the extractor takes a "
    "bounded window around a matched heading, and a passage may continue past the window "
    "in either direction."
)
LIMITATION_EXCERPT_AT_CONFIGURED_CAP = (
    f"`excerpt.text` is at the currently configured {EXCERPT_CAP_CHARS}-character cap, which makes "
    "it likely, though not recorded, that content was cut. This is an additional warning for "
    "this record; its absence on another record means only that that excerpt is shorter than "
    "the cap, never that it is complete."
)
LIMITATION_EXCERPT_CAP_IS_CURRENT_POLICY = (
    "`excerpt.configured_cap_chars` is the cap in the code serving this response, not a "
    "property of this record. The cap in force when the excerpt was extracted is not stored "
    "(`cap_in_force_at_extraction` is null), so a record extracted under a different cap "
    "cannot be distinguished here."
)
LIMITATION_EXCERPT_QUALITY_IS_HEURISTIC = (
    "`excerpt.quality` is a shape heuristic over the extracted text (boilerplate, "
    "table-heavy, very short). It does not assess relevance or correctness."
)
LIMITATION_TRANSLATION_IS_MACHINE = (
    "Translated text is unreviewed machine output from the named provider. The "
    "original-language text is authoritative; the translation is not."
)
LIMITATION_LINK_IS_NOT_THIS_DOCUMENT = (
    "`source_link.url` opens the source's public portal, not this specific document. No "
    "per-document public URL is derivable for this source."
)
LIMITATION_TIMESTAMPS_HAVE_DIFFERENT_MEANINGS = (
    "`filed_at` is the date the source reports for the filing. `retrieved_at` is when this "
    "system fetched it. Neither is a publication time, and they are not interchangeable."
)
LIMITATION_STATUS_IS_PIPELINE_STATE = (
    "`status` is this system's own processing state for the record, not a statement about "
    "the filing or the issuer."
)
LIMITATION_COLLECTION_IS_NOT_A_CENSUS = (
    "A page of results reflects what this system has detected and stored for the filters "
    "given. It is not a complete record of filings matching those filters, and absence "
    "from the results is not evidence that no such filing exists."
)
LIMITATION_LANGUAGE_UNRECORDED = (
    "`title.language` / `excerpt.language` are reported from the stored translation's declared "
    "source language where one exists, and are null otherwise. A separate stored field, "
    "`FilingEvent.original_language`, does exist and is set correctly by all three current "
    "scanners — but both the model and the schema default it to \"Korean\", so a record "
    "written without it silently asserts Korean whatever its source. This API therefore does "
    "not derive language from that field. Neither source is the result of language "
    "identification."
)
LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT = (
    "Paging is keyset-based, not a snapshot. Records inserted, updated or deleted between "
    "pages are not isolated: a record that newly matches the filters can appear on a later "
    "page, one that stops matching or is deleted will be absent, and a record whose filing "
    "date changes can be seen twice or not at all. Within one page the result is consistent; "
    "across pages it is not, and no read-consistent view is implemented."
)
LIMITATION_CURSOR_IS_NOT_CONFIDENTIAL = (
    "`page.next_cursor` is an encoding, not a credential. It is reversible by design and "
    "neither authenticates nor conceals anything; it carries the position and a fingerprint "
    "of the query it was issued for, and it is validated, not trusted."
)
LIMITATION_TOTAL_COUNT_UNAVAILABLE = (
    "No total result count is returned. The store is not queried for one, so reporting a "
    "total would require a second scan whose result could already be stale."
)


# --- pagination -----------------------------------------------------------

# The scope a cursor was issued under. One value today, because this
# API has one read scope and serves every authenticated reader the same
# records. It is in the cursor's binding NOW so that adding a real
# access rule later makes a stale cursor fail validation instead of
# silently paging a reader through records their new scope no longer
# covers. See `Cursor.scope_fingerprint`.
GLOBAL_READ_SCOPE_FINGERPRINT = "filings:read/global/v1"

_CURSOR_VERSION = "1"
_CURSOR_SEPARATOR = "\x1f"
_CURSOR_FIELD_COUNT = 6


def filter_fingerprint(normalized: dict) -> str:
    """A stable fingerprint of the NORMALIZED filter set.

    Normalized, not raw: the query string is parsed into typed values
    first, so `status=new_filing_event` and `status=New%20filing%20event`
    fingerprint identically — they are the same query, and refusing the
    second one's cursor on the first one's scan would be a false
    rejection. Sorted keys and a fixed separator make the digest
    independent of parameter order."""
    material = _CURSOR_SEPARATOR.join(
        f"{key}={normalized[key]}" for key in sorted(normalized)
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Cursor:
    """A position in a total order, bound to the query that issued it.

    **Keyset, not offset.** It carries the sort key of the last item
    served, so a page boundary is defined by a record's own position
    rather than by a count. An offset would shift under inserts and
    deletes; this does not.

    **Tied sort keys are handled deterministically** because the key is
    `(filed_at, id)`, which is total: two filings on the same date are
    ordered by id, and the keyset comparison is strict, so a tie cannot
    straddle a boundary ambiguously. Filing dates in this corpus are
    dates, not timestamps, so ties are the common case rather than a
    corner one.

    **Bound to order, filters, and scope.** A cursor issued for one
    query is rejected on another: paging a descending cursor through an
    ascending scan, or a cursor issued with one filter set through a
    different one, would silently skip or repeat records. The binding
    is a fingerprint, so the rejection is explicit rather than a wrong
    answer.

    **Not confidential, and not a credential.** The encoding is
    reversible base64 by design — it is an encoding, not
    authentication or encryption. It carries no secret, and every field
    in it is validated on the way back in rather than trusted. A caller
    who decodes one learns the position and a digest, which is
    information they already supplied.

    **Not a snapshot.** See `LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT`: no
    read-consistent view is implemented, and none is claimed."""

    filed_at: str
    filing_id: str
    order: FilingSortOrder
    filters: str
    scope: str = GLOBAL_READ_SCOPE_FINGERPRINT

    def encode(self) -> str:
        raw = _CURSOR_SEPARATOR.join((
            _CURSOR_VERSION, self.order.value, self.filters, self.scope,
            self.filed_at, self.filing_id,
        ))
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")

    @staticmethod
    def decode(token: str) -> "Cursor | ApiError":
        malformed = ApiError(ApiErrorCode.INVALID_REQUEST, "cursor is malformed", "cursor")
        padded = token + "=" * (-len(token) % 4)
        try:
            raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return ApiError(ApiErrorCode.INVALID_REQUEST, "cursor is not decodable", "cursor")
        parts = raw.split(_CURSOR_SEPARATOR)
        if len(parts) != _CURSOR_FIELD_COUNT:
            return malformed
        version, order_value, filters, scope, filed_at, filing_id = parts
        if version != _CURSOR_VERSION:
            return ApiError(
                ApiErrorCode.INVALID_REQUEST,
                "cursor was issued by a different version of this API; restart the scan "
                "without a cursor",
                "cursor",
            )
        try:
            order = FilingSortOrder(order_value)
        except ValueError:
            return ApiError(ApiErrorCode.INVALID_REQUEST, "cursor carries an unknown order", "cursor")
        if not filed_at or not filing_id:
            return malformed
        return Cursor(
            filed_at=filed_at, filing_id=filing_id, order=order, filters=filters, scope=scope,
        )


# --- the query ------------------------------------------------------------

SUPPORTED_FILTERS: tuple[str, ...] = (
    "source_name", "status", "extraction_state", "translation_state",
    "theme_slug", "stock_code", "filed_from", "filed_to",
)
RESERVED_PARAMS: tuple[str, ...] = ("limit", "cursor", "order")


@dataclass(frozen=True)
class FilingListQuery:
    """A validated list request. Construct it with `parse`, which
    returns an `ApiError` rather than raising, and never silently drops
    an unrecognized parameter."""

    limit: int = DEFAULT_PAGE_SIZE
    cursor: Cursor | None = None
    order: FilingSortOrder = FilingSortOrder.FILED_AT_DESC
    source_name: str = ""
    status: CandidateStatus | None = None
    extraction_state: ExtractionState | None = None
    translation_state: TranslationState | None = None
    theme_slug: str = ""
    stock_code: str = ""
    filed_from: str = ""
    filed_to: str = ""

    def normalized_filters(self) -> dict:
        """The filters that actually took effect, as typed values
        rendered canonically. This is both what the response echoes and
        what the cursor is fingerprinted over, so the two can never
        disagree about which query a cursor belongs to."""
        out: dict = {}
        for name in ("source_name", "theme_slug", "stock_code", "filed_from", "filed_to"):
            value = getattr(self, name)
            if value:
                out[name] = value
        for name in ("status", "extraction_state", "translation_state"):
            value = getattr(self, name)
            if value is not None:
                out[name] = value.value
        return out

    def fingerprint(self) -> str:
        return filter_fingerprint(self.normalized_filters())


def _parse_enum(raw: str, enum_cls, field_name: str):
    """Accepts a wire value for a closed set, case-insensitively, and
    reports the permitted values on failure. The models' enum VALUES are
    human-facing strings ("New filing event"), so a slug form
    ("new_filing_event") is accepted too — a caller should not have to
    url-encode a sentence."""
    wanted = raw.strip().casefold()
    slugged = wanted.replace(" ", "_").replace("-", "_")
    for member in enum_cls:
        value = member.value.casefold()
        if wanted in (value, member.name.casefold()) or slugged == value.replace(" ", "_"):
            return member
    permitted = ", ".join(sorted(m.value for m in enum_cls))
    return ApiError(
        ApiErrorCode.INVALID_REQUEST,
        f"unsupported value {raw!r}; permitted values are: {permitted}",
        field_name,
    )


_ISO_DATE_LENGTH = 10


def _parse_iso_date(raw: str, field_name: str) -> str | ApiError:
    """Dates are compared as strings, which is only safe for a fixed
    `YYYY-MM-DD` shape — so anything else is refused rather than
    compared wrongly."""
    value = raw.strip()
    if len(value) != _ISO_DATE_LENGTH or value[4] != "-" or value[7] != "-":
        return ApiError(ApiErrorCode.INVALID_REQUEST, "expected YYYY-MM-DD", field_name)
    if not (value[:4].isdigit() and value[5:7].isdigit() and value[8:].isdigit()):
        return ApiError(ApiErrorCode.INVALID_REQUEST, "expected YYYY-MM-DD", field_name)
    return value


def parse_list_query(params: dict[str, list[str]]) -> FilingListQuery | ApiError:
    """Query string -> validated query, or the first error found.

    Three rules worth stating because each prevents a quiet wrong
    answer: an unknown parameter is an error (not ignored, which would
    silently return an unfiltered page); a repeated parameter is an
    error (not last-wins, which would apply a filter the caller did not
    see); and a limit above the maximum is an error (not clamped, which
    would misreport how much data exists)."""
    for name, values in params.items():
        if name not in SUPPORTED_FILTERS and name not in RESERVED_PARAMS:
            permitted = ", ".join(sorted(SUPPORTED_FILTERS + RESERVED_PARAMS))
            return ApiError(
                ApiErrorCode.INVALID_REQUEST,
                f"unknown parameter {name!r}; supported parameters are: {permitted}",
                name,
            )
        if len(values) > 1:
            return ApiError(
                ApiErrorCode.INVALID_REQUEST,
                f"parameter {name!r} was given more than once", name,
            )
        # A parameter present with an empty value is refused rather than
        # treated as absent. Silently falling back to the default would
        # answer a different question than the one asked — the same
        # reason an unknown parameter is an error above.
        if values and not values[0].strip():
            return ApiError(
                ApiErrorCode.INVALID_REQUEST,
                f"parameter {name!r} was given with an empty value", name,
            )

    def single(name: str) -> str:
        values = params.get(name) or []
        return values[0] if values else ""

    limit = DEFAULT_PAGE_SIZE
    raw_limit = single("limit")
    if raw_limit:
        if not raw_limit.strip().isdigit():
            return ApiError(ApiErrorCode.INVALID_REQUEST, "limit must be a positive integer", "limit")
        limit = int(raw_limit)
        if limit < 1:
            return ApiError(ApiErrorCode.INVALID_REQUEST, "limit must be at least 1", "limit")
        if limit > MAX_PAGE_SIZE:
            return ApiError(
                ApiErrorCode.INVALID_REQUEST,
                f"limit {limit} exceeds the maximum of {MAX_PAGE_SIZE}", "limit",
            )

    order = FilingSortOrder.FILED_AT_DESC
    raw_order = single("order")
    if raw_order:
        parsed = _parse_enum(raw_order, FilingSortOrder, "order")
        if isinstance(parsed, ApiError):
            return parsed
        order = parsed

    raw_cursor = single("cursor")
    decoded_cursor: Cursor | None = None
    if raw_cursor:
        decoded = Cursor.decode(raw_cursor)
        if isinstance(decoded, ApiError):
            return decoded
        if decoded.order is not order:
            return ApiError(
                ApiErrorCode.INVALID_REQUEST,
                "cursor was issued for a different order; restart the scan without a cursor",
                "cursor",
            )
        decoded_cursor = decoded

    enums: dict[str, object] = {}
    for name, enum_cls in (
        ("status", CandidateStatus),
        ("extraction_state", ExtractionState),
        ("translation_state", TranslationState),
    ):
        raw = single(name)
        if raw:
            parsed = _parse_enum(raw, enum_cls, name)
            if isinstance(parsed, ApiError):
                return parsed
            enums[name] = parsed

    dates: dict[str, str] = {}
    for name in ("filed_from", "filed_to"):
        raw = single(name)
        if raw:
            parsed_date = _parse_iso_date(raw, name)
            if isinstance(parsed_date, ApiError):
                return parsed_date
            dates[name] = parsed_date
    if dates.get("filed_from") and dates.get("filed_to") and dates["filed_from"] > dates["filed_to"]:
        return ApiError(
            ApiErrorCode.INVALID_REQUEST, "filed_from is after filed_to", "filed_from",
        )

    query = FilingListQuery(
        limit=limit, cursor=None, order=order,
        source_name=single("source_name").strip(),
        status=enums.get("status"),
        extraction_state=enums.get("extraction_state"),
        translation_state=enums.get("translation_state"),
        theme_slug=single("theme_slug").strip(),
        stock_code=single("stock_code").strip(),
        filed_from=dates.get("filed_from", ""),
        filed_to=dates.get("filed_to", ""),
    )
    if decoded_cursor is None:
        return query

    # The cursor is validated against the query it is being used with,
    # not trusted. A changed filter set or a changed scope means the
    # position no longer means what it meant when it was issued, so
    # continuing would silently skip or repeat records.
    if decoded_cursor.filters != query.fingerprint():
        return ApiError(
            ApiErrorCode.INVALID_REQUEST,
            "cursor was issued for a different filter set; restart the scan without a cursor",
            "cursor",
        )
    if decoded_cursor.scope != GLOBAL_READ_SCOPE_FINGERPRINT:
        return ApiError(
            ApiErrorCode.INVALID_REQUEST,
            "cursor was issued under a different access scope; restart the scan without a cursor",
            "cursor",
        )
    return FilingListQuery(
        limit=query.limit, cursor=decoded_cursor, order=query.order,
        source_name=query.source_name, status=query.status,
        extraction_state=query.extraction_state,
        translation_state=query.translation_state,
        theme_slug=query.theme_slug, stock_code=query.stock_code,
        filed_from=query.filed_from, filed_to=query.filed_to,
    )


# --- the projection -------------------------------------------------------

@dataclass(frozen=True)
class TranslationView:
    """A translation, always labelled as machine output. `provider` and
    `translated_at` come from the stored record; nothing is inferred."""

    text: str
    provider: str
    source_language: str
    target_language: str
    translated_at: str
    label: str = "unreviewed machine translation"

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "provider": self.provider,
            "source_language": self.source_language,
            "target_language": self.target_language,
            "translated_at": self.translated_at,
            "label": self.label,
        }


class ExcerptCompleteness(str, Enum):
    """Whether the excerpt is the whole of the relevant passage.

    One value, because the pipeline records no completeness anywhere:
    `ExtractionResult` has no truncation field, and nothing downstream
    adds one. Making this an enum with a single member rather than a
    bare string means a future COMPLETE/TRUNCATED cannot appear without
    someone adding it deliberately, and means every excerpt states the
    same honest thing instead of staying silent."""

    UNRECORDED = "unrecorded"


@dataclass(frozen=True)
class ExcerptView:
    """A bounded extract, with the facts a reader needs to size it.

    Two distinctions this type exists to keep straight:

    `completeness` is UNRECORDED for EVERY excerpt, long or short. An
    excerpt under the cap is not thereby complete — the extractor takes
    a window around a matched heading, so a 200-character excerpt may
    be a fragment of a longer passage. Reporting the at-cap flag alone
    would imply the complement.

    `configured_cap_chars` is the cap in the CURRENT code. The cap that
    was in force when this record was extracted is not stored, so
    `cap_in_force_at_extraction` is always None. A record extracted
    under a different cap would therefore be described by a policy it
    was never subject to, and the field says so rather than implying
    the current value is historical fact."""

    text: str
    state: ExtractionState
    quality: ExcerptQuality
    char_count: int
    language: str | None = None
    language_provenance: str = "unrecorded"
    completeness: ExcerptCompleteness = ExcerptCompleteness.UNRECORDED
    configured_cap_chars: int = EXCERPT_CAP_CHARS
    cap_in_force_at_extraction: int | None = None

    @property
    def at_configured_cap(self) -> bool:
        return self.char_count >= self.configured_cap_chars

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "language": self.language,
            "language_provenance": self.language_provenance,
            "state": self.state.value,
            "quality": self.quality.value,
            "char_count": self.char_count,
            "completeness": self.completeness.value,
            "configured_cap_chars": self.configured_cap_chars,
            "cap_in_force_at_extraction": self.cap_in_force_at_extraction,
            "at_configured_cap": self.at_configured_cap,
        }


@dataclass(frozen=True)
class SourceLinkView:
    """A link plus the one fact that decides how it may be presented:
    whether it opens THIS document."""

    url: str | None
    opens_this_document: bool

    def to_dict(self) -> dict:
        return {"url": self.url, "opens_this_document": self.opens_this_document}


@dataclass(frozen=True)
class DetectionView:
    """Why the pipeline kept this filing, with the basis of the
    confidence label stated next to it."""

    # None means WITHHELD by the projection, which is different from an
    # empty tuple meaning "the pipeline matched no rule". The two are
    # kept distinct because a client that cannot tell them apart would
    # read a withheld field as evidence of no detection.
    matched_rules: tuple[str, ...] | None
    confidence: str
    # None for a source whose rule module this API cannot trace. The
    # label is still served; it is simply not qualified by a basis
    # nobody demonstrated.
    confidence_basis: str | None = None

    def to_dict(self) -> dict:
        out: dict = {
            "confidence": self.confidence,
            "confidence_basis": self.confidence_basis,
            "matched_rules_count_is_not_the_basis": True,
        }
        if self.matched_rules is None:
            # The key is ABSENT rather than null or empty, and a sibling
            # flag says why. `projection.includes_matched_rules` in the
            # enclosing record says the same thing at the record level.
            out["matched_rules_withheld"] = True
        else:
            out["matched_rules"] = list(self.matched_rules)
        return out


@dataclass(frozen=True)
class FilingView:
    """One filing, as this API serves it.

    Deliberately NOT a dump of `CandidateSignal`: internal fields
    (review notes, state-transition history, the DART corp_code join
    key) are absent, and the fields that are present carry their own
    qualifiers."""

    id: str
    source_name: str
    jurisdiction: str | None
    issuer_name: str
    stock_code: str
    title: str
    title_language: str | None
    filed_at: str
    retrieved_at: str
    status: CandidateStatus
    source_link: SourceLinkView
    detection: DetectionView
    theme_slug: str | None = None
    title_translation: TranslationView | None = None
    excerpt: ExcerptView | None = None
    excerpt_translation: TranslationView | None = None
    translation_state: TranslationState = TranslationState.NOT_REQUESTED
    title_language_provenance: str = "unrecorded"
    # Which content classes this projection included. Present so a
    # consumer can tell "this record has no excerpt" from "this
    # projection did not include excerpts".
    projection: object | None = None
    limitations: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source": {"name": self.source_name, "jurisdiction": self.jurisdiction},
            "issuer": {"name": self.issuer_name, "stock_code": self.stock_code},
            "title": {
                "text": self.title,
                "language": self.title_language,
                "language_provenance": self.title_language_provenance,
                "is_original": True,
            },
            "title_translation": self.title_translation.to_dict() if self.title_translation else None,
            "filed_at": self.filed_at,
            "retrieved_at": self.retrieved_at,
            "status": self.status.value,
            "theme_slug": self.theme_slug,
            "source_link": self.source_link.to_dict(),
            "detection": self.detection.to_dict(),
            "excerpt": self.excerpt.to_dict() if self.excerpt else None,
            "excerpt_translation": self.excerpt_translation.to_dict() if self.excerpt_translation else None,
            "translation_state": self.translation_state.value,
            "projection": {
                "includes_original_excerpt": bool(
                    getattr(self.projection, "include_original_excerpt", True)
                ),
                "includes_translations": bool(
                    getattr(self.projection, "include_translations", True)
                ),
                "includes_matched_rules": bool(
                    getattr(self.projection, "include_matched_rules", True)
                ),
            },
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True)
class FilingPage:
    """One bounded page. `next_cursor` is None only when the store had
    nothing further for this query at this position."""

    items: tuple[FilingView, ...]
    limit: int
    order: FilingSortOrder
    next_cursor: str | None
    limitations: tuple[str, ...] = ()
    applied_filters: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "api_version": API_VERSION,
            "contract_version": CONTRACT_VERSION,
            "items": [item.to_dict() for item in self.items],
            "page": {
                "limit": self.limit,
                "order": self.order.value,
                "next_cursor": self.next_cursor,
                "has_more": self.next_cursor is not None,
                "total_count": None,
            },
            "applied_filters": dict(self.applied_filters),
            "limitations": list(self.limitations),
        }


def record_limitations(
    signal: CandidateSignal,
    link: SourceLinkView,
    excerpt: ExcerptView | None,
    *,
    policy_includes_translations: bool = True,
    policy_includes_matched_rules: bool = True,
) -> tuple[str, ...]:
    """The limits that actually apply to THIS record.

    Attached per record rather than globally, so a reader can tell a
    truncated excerpt from a complete one and a document link from a
    portal link, instead of being handed one blanket caveat for
    everything."""
    out: list[str] = [
        LIMITATION_TIMESTAMPS_HAVE_DIFFERENT_MEANINGS,
        LIMITATION_STATUS_IS_PIPELINE_STATE,
    ]
    if signal.matched_rules or signal.confidence:
        out.append(LIMITATION_CONFIDENCE_IS_KEYWORD_COUNT)
    if signal.matched_rules and policy_includes_matched_rules:
        # Only when they are actually served. A projection that withholds
        # them must not carry a limitation about keyword text it did not
        # disclose — that would be a warning with nothing behind it.
        out.append(LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS)
    if excerpt is not None:
        out.append(LIMITATION_EXCERPT_IS_BOUNDED)
        out.append(LIMITATION_EXCERPT_QUALITY_IS_HEURISTIC)
        # Applies to EVERY excerpt, so a short one is never read as
        # complete by the absence of a warning.
        out.append(LIMITATION_EXCERPT_COMPLETENESS_UNRECORDED)
        out.append(LIMITATION_EXCERPT_CAP_IS_CURRENT_POLICY)
        if excerpt.at_configured_cap:
            out.append(LIMITATION_EXCERPT_AT_CONFIGURED_CAP)
        if excerpt.language is None:
            out.append(LIMITATION_LANGUAGE_UNRECORDED)
    if policy_includes_translations and (
        signal.title_translation is not None or signal.excerpt_translation is not None
    ):
        out.append(LIMITATION_TRANSLATION_IS_MACHINE)
    if link.url and not link.opens_this_document:
        out.append(LIMITATION_LINK_IS_NOT_THIS_DOCUMENT)
    return tuple(out)
