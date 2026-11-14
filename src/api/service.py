"""The two read operations, as pure functions.

No framework, no request object, no globals. `http.py` adapts WSGI onto
these; a test can call them directly. Both take an explicit principal,
so there is no code path that serves data without one having been
established.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.api.contracts import (
    LIMITATION_COLLECTION_IS_NOT_A_CENSUS,
    LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT,
    LIMITATION_CURSOR_IS_NOT_CONFIDENTIAL,
    LIMITATION_TOTAL_COUNT_UNAVAILABLE,
    ApiError,
    ApiErrorCode,
    Cursor,
    DetectionView,
    ExcerptView,
    FilingListQuery,
    FilingPage,
    FilingView,
    SourceLinkView,
    TranslationView,
    record_limitations,
)
from src.api.auth import Principal, Scope, require
from src.api.repository import FilingReadRepository, sort_key
from src.logic.market_map import jurisdiction_for_source
from src.logic.source_link import EDINET_PUBLIC_PORTAL_URL, public_source_url
from src.models.models import CandidateSignal, Translation

# --- provenance ----------------------------------------------------------
#
# Every projected field below traces to a model field or to a derivation
# stated here. Where neither exists the field is omitted or reported
# null — it is never filled from a plausible-looking assumption.
#
# LANGUAGE. The model stores no language for original text. The only
# language fields anywhere are `Translation.source_lang` /
# `target_lang`, which record what the translation call was told. So the
# original's language is reported ONLY when a translation exists to
# record it, and is null otherwise. An earlier version of this module
# inferred it from `source_name` via a hand-written table; that was an
# assumption dressed as data and is gone.
LANGUAGE_FROM_TRANSLATION = "declared source language of the stored translation"
LANGUAGE_UNRECORDED = "unrecorded"

# CONFIDENCE BASIS. Traced per source to the rule module that assigns
# the value, because the three differ and a single description would be
# wrong for two of them:
#
#   DART   (src/data_access/dart/dart_rules.py): counts DISTINCT
#          categories whose Korean keywords occur in the filing title
#          (`report_nm`). >=2 -> High, 1 -> Moderate. An amendment
#          marker is recorded in matched_rules but excluded from the
#          count.
#   EDGAR  (src/data_access/edgar/edgar_rules.py): >=2 distinct
#          categories -> High, else Moderate; a generic 8-K with no
#          category match is also "Moderate" on form type alone, and
#          scan_service substitutes "Low" where no confidence was
#          assigned. So it is NOT purely a title-keyword count.
#   EDINET (src/data_access/edinet/edinet_rules.py): >=2 distinct
#          categories -> High, else Moderate.
#
# Note for every source: `len(matched_rules)` is not the number that
# drove the label — matched_rules entries are category:rule:keyword
# triples and may include the amendment marker.
_CONFIDENCE_BASIS: dict[str, str] = {
    "OpenDART / DART": (
        "count of distinct detection categories whose keywords occur in the filing title; "
        "2 or more is High, 1 is Moderate. An amendment marker is listed in matched_rules "
        "but does not count toward the label."
    ),
    "SEC EDGAR": (
        "count of distinct detection categories matched is High at 2 or more, otherwise "
        "Moderate; a generic 8-K matching no category is also Moderate on form type alone, "
        "and Low is substituted where no confidence was assigned."
    ),
    "EDINET": (
        "count of distinct detection categories matched; 2 or more is High, 1 is Moderate."
    ),
}


def _safe_http_url(url: object) -> str | None:
    """Only http/https is ever handed back as a link — the same rule the
    UI's own `_safe_url` applies. Anything else becomes None so a client
    renders no link rather than an unsafe one.

    Mirrored rather than imported: `src/ui/components/cards.py` is a
    Streamlit module, and this package must not import the UI layer."""
    if not isinstance(url, str):
        return None
    stripped = url.strip()
    lowered = stripped.lower()
    if lowered.startswith("https://") or lowered.startswith("http://"):
        return stripped
    return None


def _source_link(signal: CandidateSignal) -> SourceLinkView:
    """The link, through the repository's own safety helper, plus
    whether it opens THIS document.

    `public_source_url` rewrites EDINET's key-required API host to the
    public portal root. That rewrite is the one case where the URL is
    deliberately not the document, so it is reported as such instead of
    being presented as a document link."""
    raw = _safe_http_url(signal.filing.source_url)
    if raw is None:
        return SourceLinkView(url=None, opens_this_document=False)
    public = public_source_url(raw)
    safe_public = _safe_http_url(public)
    opens_document = safe_public is not None and safe_public != EDINET_PUBLIC_PORTAL_URL
    return SourceLinkView(url=safe_public, opens_this_document=opens_document)


def _translation_view(translation: Translation | None) -> TranslationView | None:
    """Every field from the stored `Translation`. Nothing is defaulted
    from elsewhere: a blank `source_lang` on the record is served blank,
    because substituting a guess would misreport what the translator was
    actually told."""
    if translation is None:
        return None
    return TranslationView(
        text=translation.translated_text,
        provider=translation.provider,
        source_language=translation.source_lang,
        target_language=translation.target_lang,
        translated_at=translation.translated_at,
    )


def _recorded_language(translation: Translation | None) -> tuple[str | None, str]:
    """The only evidence-backed language available, with its provenance.

    Returns (language, provenance). `None` means no translation recorded
    one — not that the text has no language."""
    if translation is not None and (translation.source_lang or "").strip():
        return translation.source_lang.strip(), LANGUAGE_FROM_TRANSLATION
    return None, LANGUAGE_UNRECORDED


def _excerpt_view(signal: CandidateSignal) -> ExcerptView | None:
    """Present only when there is text.

    `None` and `""` are deliberately NOT the same thing here, and
    neither becomes an empty excerpt object: a record with no stored
    excerpt and a record whose stored excerpt is the empty string both
    project to `excerpt: null`, because an `ExcerptView` with empty text
    would read as "the filing says nothing". The distinction that
    survives is the one with meaning — `extraction_state` says whether
    text was ever produced."""
    text = signal.excerpt_original
    if text is None or not text.strip():
        return None
    language, provenance = _recorded_language(signal.excerpt_translation)
    return ExcerptView(
        text=text,
        state=signal.extraction_state,
        quality=signal.excerpt_quality,
        char_count=len(text),
        language=language,
        language_provenance=provenance,
    )


@dataclass(frozen=True)
class ProjectionPolicy:
    """Which classes of content a projection includes.

    This is NOT an entitlement system and decides nothing about who may
    see what: there is no rule engine, no per-caller lookup, and the
    default includes everything.

    Its purpose is that the content classes an eventual access or
    source-use rule would need to separate — metadata, original source
    excerpts, machine translations, and detection keywords — are
    already independently projectable, so adding such a rule later is a
    decision about policy rather than a rewrite of the projection.

    The three named policies, stated exactly, because the gaps matter:

      * `FULL_PROJECTION` — everything. The default, so no existing
        caller changes behaviour when a new flag is added here.
      * `METADATA_ONLY` — withholds `excerpt`, `excerpt_translation`,
        `title_translation`. STILL SERVES `detection.matched_rules`,
        whose entries carry a lexicon keyword that occurs in the
        filing's title, so the records carry
        `LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS`.
      * `PILOT_PROJECTION` — withholds all of the above AND
        `detection.matched_rules`, so no fragment of source text
        reaches a response through the detection block.

    What even `PILOT_PROJECTION` still serves: `title.text` and
    `issuer.name` — text the SOURCE returned, since `report_nm` is the
    disclosure title verbatim — and the validated source link. That is
    a PROVISIONAL PRODUCT SCOPE DECISION, not a property of this policy
    and not a clearance for external use. Nothing here establishes a
    right to redistribute a source's title.

    Metadata is always included; a filing with no metadata is not a
    resource."""

    include_original_excerpt: bool = True
    include_translations: bool = True
    # Entries are `category:rule:keyword` triples. The keyword is this
    # system's own lexicon term, but it appears only because it OCCURS
    # in the filing's title, so an entry discloses a fragment of that
    # title in the title's own language even when the title is
    # withheld. Independently switchable for exactly that reason.
    include_matched_rules: bool = True


FULL_PROJECTION = ProjectionPolicy()
METADATA_ONLY = ProjectionPolicy(include_original_excerpt=False, include_translations=False)
PILOT_PROJECTION = ProjectionPolicy(
    include_original_excerpt=False,
    include_translations=False,
    include_matched_rules=False,
)


def confidence_basis(source_name: str) -> str | None:
    """The traced basis for this source's confidence label, or None.

    None for an unrecognized source: the label is still served, but
    unqualified by a basis this module cannot demonstrate. Inventing a
    plausible one would be the error this function exists to avoid."""
    return _CONFIDENCE_BASIS.get(source_name or "")


def project(signal: CandidateSignal, policy: ProjectionPolicy = FULL_PROJECTION) -> FilingView:
    """`CandidateSignal` -> the public view.

    An allowlist by construction: every field is named here, so a field
    added to the model later is NOT served until someone adds it
    deliberately. Review notes, state-transition history and the DART
    corp_code join key are therefore absent — and the raw model is never
    serialized as a shortcut, which is what would undo that property."""
    filing = signal.filing
    link = _source_link(signal)
    excerpt = _excerpt_view(signal) if policy.include_original_excerpt else None
    title_language, title_language_provenance = _recorded_language(signal.title_translation)
    return FilingView(
        id=signal.id,
        source_name=filing.source_name or "",
        jurisdiction=jurisdiction_for_source(filing.source_name or ""),
        issuer_name=filing.corp_name or "",
        stock_code=filing.stock_code or "",
        title=filing.report_nm or "",
        title_language=title_language,
        title_language_provenance=title_language_provenance,
        filed_at=filing.rcept_dt or "",
        retrieved_at=filing.retrieved_at or "",
        status=signal.status,
        theme_slug=filing.theme_slug or None,
        source_link=link,
        detection=DetectionView(
            matched_rules=(
                tuple(signal.matched_rules or ()) if policy.include_matched_rules else None
            ),
            confidence=signal.confidence or "",
            confidence_basis=confidence_basis(filing.source_name or ""),
        ),
        title_translation=(
            _translation_view(signal.title_translation) if policy.include_translations else None
        ),
        excerpt=excerpt,
        excerpt_translation=(
            _translation_view(signal.excerpt_translation) if policy.include_translations else None
        ),
        translation_state=signal.translation_state,
        projection=policy,
        limitations=record_limitations(
            signal, link, excerpt,
            policy_includes_translations=policy.include_translations,
            policy_includes_matched_rules=policy.include_matched_rules,
        ),
    )


def _applied_filters(query: FilingListQuery) -> dict:
    """Echoed back so a caller can see exactly which filters took
    effect, rather than inferring it from the result set. The same
    normalized view the cursor is fingerprinted over, so the echo and
    the cursor binding cannot disagree."""
    return query.normalized_filters()


def list_filings(
    query: FilingListQuery, repository: FilingReadRepository, principal: Principal,
    policy: ProjectionPolicy = FULL_PROJECTION,
) -> FilingPage | ApiError:
    """One bounded page.

    The store is asked for `limit + 1` records: the extra one answers
    "is there more?" without a count query, and is never served."""
    denied = require(principal, Scope.READ_FILINGS)
    if denied is not None:
        return denied

    fetched = repository.list_filings(query, query.limit + 1)
    page = fetched[: query.limit]
    has_more = len(fetched) > query.limit

    next_cursor = None
    if has_more and page:
        filed_at, filing_id = sort_key(page[-1])
        next_cursor = Cursor(
            filed_at=filed_at, filing_id=filing_id, order=query.order,
            filters=query.fingerprint(),
        ).encode()

    return FilingPage(
        items=tuple(project(signal, policy) for signal in page),
        limit=query.limit,
        order=query.order,
        next_cursor=next_cursor,
        limitations=(
            LIMITATION_COLLECTION_IS_NOT_A_CENSUS,
            LIMITATION_TOTAL_COUNT_UNAVAILABLE,
            LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT,
            LIMITATION_CURSOR_IS_NOT_CONFIDENTIAL,
        ),
        applied_filters=_applied_filters(query),
    )


def get_filing(
    filing_id: str, repository: FilingReadRepository, principal: Principal,
    policy: ProjectionPolicy = FULL_PROJECTION,
) -> FilingView | ApiError:
    """One filing by its stable identifier.

    The identifier is `CandidateSignal.id`, which the pipeline assigns
    once and does not reuse. A miss is 404 with no detail about whether
    the id was never issued or is simply not visible — the two are not
    distinguished to the caller."""
    denied = require(principal, Scope.READ_FILINGS)
    if denied is not None:
        return denied
    if not (filing_id or "").strip():
        return ApiError(ApiErrorCode.INVALID_REQUEST, "a filing id is required", "id")

    signal = repository.get_filing(filing_id.strip())
    if signal is None:
        return ApiError(ApiErrorCode.NOT_FOUND, "no filing with that id is available")
    return project(signal, policy)
