"""Editorial Daily News v1 (design/DECISIONS.md) — one bounded discovery
pass across EDITORIAL_SOURCE_REGISTRY's issuer-agnostic feeds. Manual/
on-demand only, same "no autonomous scheduling lives here" discipline as
daily_news_pipeline.run_discovery() — see
scripts/run_daily_news_discovery.py's own --editorial-only flag.

Reuses, unmodified: rss_atom_client.fetch_entries() (fetch+parse),
canonical_url.validate_canonical_url() (the hard per-item URL gate,
using each entry's own domains — never a different allowlist),
source_registry.normalize_source_url() (URL-normalization for dedup),
dedup.normalize_title_unicode() (title-normalization for dedup).

Zero import of daily_news_pipeline.py, daily_news_store.py, or
NewsStory — this pipeline persists only EditorialStory, via
editorial_story_store.py's own separate cache file. The existing issuer
pipeline, store, and worker are completely untouched by this module.

Freshness (72h) IS applied here (an item older than the window is never
even a persistence candidate), and so is the per-source cap of 5 — see
_PER_SOURCE_CAP below: at most 5 NEW stories may be persisted per feed
in one discovery run, applied after the canonical-URL gate, freshness,
fail-closed matching, and dedup, and before persistence. This is a
per-RUN cap, not a per-source total-ever-stored cap — a feed's own
already-stored items from an earlier run are untouched and can still
accumulate past 5 in the store over multiple runs; see
select_visible_editorial_stories() below, which applies its own
separate, always-current per-source/total DISPLAY cap against the full
store contents for exactly that reason. The overall 20-card total cap
remains display-only (a cross-feed presentation limit, not an ingestion
one).

Government / Public Sector Daily News lane (design/DECISIONS.md) — one
specific, hardcoded exception to the fail-closed company-or-theme
matching gate below, for exactly `_NIST_SOURCE_ID`. Deliberately NOT a
category-based or generically-extensible bypass (e.g. no
`_ALWAYS_ELIGIBLE_SOURCE_IDS` frozenset) — every other existing and
future editorial source, including any other entry that happens to use
SourceCategory.GOVERNMENT_POLICY, still goes through the exact same
matched_companies_and_themes() gate unchanged. `_NIST_SOURCE_ID` may
publish only when `_matches_nist_allow_list()` returns True — a pure,
source-scoped, strict CHIPS/semiconductor allow-list, checked only
against the item's own real title/summary, never a fetched article
body; this source never calls assess_admission() at all, unchanged
from before this module's own admission-precision fix.

Signals admission precision fix (P0.3, design/SIGNALS_ADMISSION_
MATERIALITY_CALIBRATION_2026_09_15.md / design/CURRENT_SIGNALS_POLICY_
AND_GAP_INVENTORY_2026_09_15.md) — `_SPACEFORCE_SOURCE_ID` no longer
has an unconditional admission bypass. It keeps a narrow exemption from
the fail-closed matched_companies/matched_themes PRECONDITION only
(every item in that feed is still inherently in-scope for
consideration, since a routine personnel note or a genuine funded-
program item alike rarely names a tracked company or a narrow theme
phrase) — but every Space Force item is now always routed through the
same assess_admission() call every other non-NIST source already uses.
editorial_admission.py's own theme-aware personnel-announcement
exception (unmodified by this fix) is what actually decides
eligibility: a routine executive/leadership/portfolio/board/
organizational announcement with no disclosed contract, funded
program, procurement, mission milestone, regulatory action, or
measurable operating/capacity change is rejected; a concrete-agency
item, or a personnel item directly coupled to one, remains eligible.
matched_companies/matched_themes are still computed and stored for
both sources (harmless, usually empty; correctly tags the rare item
that does name a tracked company)."""
from __future__ import annotations

import hashlib
import html
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from src.data_access.daily_news import (
    canonical_url,
    same_story_dedup,
    dedup,
    editorial_story_store,
    rss_atom_client,
)
from src.data_access.daily_news.editorial_admission import assess_admission
from src.data_access.daily_news.editorial_matching import matched_companies_and_themes
from src.data_access.daily_news.materiality_classification import (
    cap_without_tracked_company,
    classify_editorial_story,
    flag_vague_headline,
)
from src.data_access.daily_news.source_registry import (
    EDITORIAL_SOURCE_REGISTRY,
    DailyNewsSourceEntry,
    eligible_for_polling,
    normalize_source_url,
)
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier

if TYPE_CHECKING:
    from src.data_access.daily_news.daily_news_backend import EditorialStoryRepositoryProtocol

_MAX_EXCERPT_CHARS = 400
_PER_SOURCE_CAP = 5  # enforced both at persistence time (run_editorial_discovery) and display time (select_visible_editorial_stories)
_TOTAL_DISPLAY_CAP = 20
_FRESHNESS_WINDOW_HOURS = 72
#: High and Early stories are shown for this many days on every view, with
#: no per-source or total cap (Signals selection fix, 2026-12-18). The
#: same 7 days as the issuer lane. Background keeps _FRESHNESS_WINDOW_HOURS.
SIGNAL_WINDOW_DAYS = 7
# Controlled dry-run harness (design/DECISIONS.md) — bounds
# EditorialScanReport.admitted_examples/rejected_examples; a reporting
# sample size only, never a gate/cap on what actually qualifies.
_DRY_RUN_SAMPLE_SIZE = 5

# Government / Public Sector Daily News lane (design/DECISIONS.md) — see
# this module's own docstring for why these are two named, hardcoded
# source_ids, not a generic/extensible mechanism.
_SPACEFORCE_SOURCE_ID = "spaceforce-news-rss"
_NIST_SOURCE_ID = "nist-news-rss"

# Strict, source-scoped allow-list for _NIST_SOURCE_ID only — approved
# terms exactly, never broadened without a separate proposal (same
# discipline editorial_matching.THEME_KEYWORDS' own docstring
# establishes for that separate, general-purpose table, which this list
# is deliberately kept apart from). Deliberately excludes "advanced
# manufacturing" (too broad — NIST publishes general-manufacturing
# content unrelated to semiconductors), bare "chip" (ambiguous), and
# bare "CHIPS" alone without "Act"/"for America" (collides with NIST's
# own generic navigation/boilerplate text).
_NIST_ALLOW_LIST_TERMS: tuple[str, ...] = (
    "CHIPS Act", "CHIPS for America", "semiconductor", "semiconductors",
    "semiconductor manufacturing", "semiconductor fabrication",
    "wafer fabrication", "microelectronics",
)
_NIST_ALLOW_LIST_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE) for term in _NIST_ALLOW_LIST_TERMS
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")

# Content-boundary fix (Signals precision follow-up, design/SIGNALS_
# PRECISION_FOLLOWUP_RETAIL_BOILERPLATE_GUIDANCE_2026_09_16.md) — a
# small, curated, general (never publisher-specific) set of navigational
# markers publishers commonly append after their own real reporting
# ("related articles"/premium-upsell/read-next blocks). HTML-tag
# stripping alone does not remove these — the marker and everything
# after it is genuine, human-readable text once tags are gone (a
# different article's own linked headline, e.g. "...the worsening
# Nexperia and DRAM crisis"), not markup. Matched case-insensitively so
# this is never accidentally scoped to one source's own exact casing.
_RELATED_CONTENT_MARKERS: tuple[str, ...] = (
    "go deeper with", "related:", "read more:", "continue reading:",
    "read next:", "more from", "you might also like",
)
_RELATED_CONTENT_MARKER_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(marker) for marker in _RELATED_CONTENT_MARKERS) + r")", re.IGNORECASE,
)


@dataclass(frozen=True)
class EditorialScanReport:
    """Mirrors DailyNewsScanReport's own shape and safe-strings-only
    discipline — never a raw exception, feed content, or credential."""

    scan_id: str
    started_at: str
    completed_at: str
    sources_polled: int
    items_fetched: int  # raw feed entries seen, across every source, before any gate
    items_no_valid_url: int
    items_stale: int
    items_no_match: int  # fail-closed: zero company and zero theme match
    # Precision-first admission gate (design/DECISIONS.md, the Nintendo/
    # Amazon false-positive audit) — distinct from items_no_match: this
    # counts an item that DID match a company or theme keyword but was
    # rejected because that match wasn't admission-worthy (an incidental
    # mention, a consumer/editorial format, an ambiguous alias with no
    # supporting evidence, ...). See editorial_admission.py.
    items_not_subject_relevant: int
    items_duplicate: int
    items_already_seen: int  # idempotency: same story_id already in the store
    items_capped: int  # qualified (passed every gate) but excluded by the 5-per-feed persistence cap this run
    stories_published: int  # newly persisted this run
    source_failures: dict[str, str]  # source_id -> sanitized failure_code
    # Controlled dry-run harness (design/DECISIONS.md) — populated ONLY
    # when run_editorial_discovery(dry_run=True); empty tuples for every
    # normal (non-dry-run) call, including every existing production
    # worker tick, which never sets dry_run and never reads these two
    # fields. A small, bounded sample (see _DRY_RUN_SAMPLE_SIZE) of
    # admitted headlines and (rejected headline, reason) pairs — reuses
    # the exact same admission/materiality reasons this module already
    # computes for every item, never a separate/duplicated gate.
    admitted_examples: tuple[str, ...] = ()
    rejected_examples: tuple[tuple[str, str], ...] = ()
    # Source-lifecycle enforcement (design/DAILY_NEWS_SOURCE_ADMISSION_
    # POLICY.md) — how many of the entries this run was HANDED were
    # skipped before any fetch because source_registry.
    # is_eligible_for_polling() rejected them (disabled, FAILING,
    # RETIRED, or a format no fetch client implements). Additive with a
    # default, so every existing construction and assertion is
    # unaffected; `sources_polled` above continues to mean what its
    # name says — the number actually polled — so a skipped source is
    # never silently indistinguishable from a polled one.
    sources_skipped_ineligible: int = 0


def _story_id(canonical_link: str) -> str:
    digest = hashlib.sha256(normalize_source_url(canonical_link).encode("utf-8")).hexdigest()[:16]
    return f"editorial-{digest}"


def _strip_html(text: str) -> str:
    unescaped = html.unescape(text)
    no_tags = _HTML_TAG_RE.sub(" ", unescaped)
    return _WHITESPACE_RE.sub(" ", no_tags).strip()


def _classification_text(raw_description: str | None) -> str | None:
    """The text eligible for entity/theme matching and materiality
    classification (Signals precision follow-up, design/SIGNALS_
    PRECISION_FOLLOWUP_RETAIL_BOILERPLATE_GUIDANCE_2026_09_16.md,
    content-boundary fix) — title is always used as-is (an RSS title
    carries no markup); this covers the description/summary field
    only. Reuses this module's own _strip_html() (the same cleaning
    already applied to the display excerpt below) and additionally
    trims a trailing related-content/navigation block via
    _RELATED_CONTENT_MARKER_RE, so classification never sees raw HTML
    markup or a different, incidentally-linked article's own headline.
    Deliberately NOT length-truncated (unlike _extractive_excerpt,
    a display-only concern) — a genuine fact appearing later in a long
    article must remain fully eligible. Returns None (never a
    fabricated value) when the description is empty or strips to
    nothing, matching _extractive_excerpt's own discipline."""
    if not raw_description:
        return None
    cleaned = _strip_html(raw_description)
    if not cleaned:
        return None
    marker = _RELATED_CONTENT_MARKER_RE.search(cleaned)
    trimmed = cleaned[:marker.start()].strip() if marker else cleaned
    return trimmed or None



def _linked_duplicate(entry, story_id: str, source, survivor_id: str, reason: str) -> EditorialStory:
    """A duplicate, kept with everything it was published with and
    linked to the story it duplicates. Deliberately NOT classified:
    its tier follows from being a duplicate, not from its own text, so
    none of the gates run on it and none of their reasons appear. The
    single reason recorded says what it duplicates and by which
    route."""
    return EditorialStory(
        id=story_id, headline=entry.title, publisher=source.attribution_label,
        source_url=entry.link, published_at=entry.published_at,
        retrieved_at=datetime.now(timezone.utc).isoformat(),
        excerpt=_extractive_excerpt(entry.summary),
        identified_companies=(), matched_companies=(), matched_themes=(),
        source_feed_id=source.source_id,
        materiality_tier=NewsMaterialityTier.BACKGROUND,
        materiality_reasons=(reason,),
        duplicate_of_story_id=survivor_id,
    )


def _extractive_excerpt(raw_description: str | None) -> str | None:
    """Mirrors summary_grounding.py's own extractive approach (HTML-strip,
    trim to a sentence boundary, bounded length) — a deliberate, small,
    self-contained copy rather than a cross-module import: that module's
    own generate_summary() has a fallback-sentence/translation-detection
    contract this project's issuer lane needs and Editorial Daily News v1
    explicitly does not (the approved requirement is "omit the excerpt
    entirely" when unusable, never a fallback sentence) — reusing it
    wholesale would risk pulling in behavior that doesn't fit, and this
    module must never touch summary_grounding.py or risk the issuer
    lane's own summary behavior. Returns None (never a fabricated
    sentence) when the description is empty or strips to nothing."""
    if not raw_description:
        return None
    cleaned = _strip_html(raw_description)
    if not cleaned:
        return None
    if len(cleaned) <= _MAX_EXCERPT_CHARS:
        return cleaned
    excerpt = ""
    for sentence in _SENTENCE_END_RE.split(cleaned):
        candidate = f"{excerpt} {sentence}".strip() if excerpt else sentence
        if len(candidate) > _MAX_EXCERPT_CHARS:
            break
        excerpt = candidate
    if not excerpt:
        excerpt = cleaned[:_MAX_EXCERPT_CHARS].rsplit(" ", 1)[0]
    return excerpt.strip() or None


def _is_fresh(published_at: str, now: datetime, window_hours: int = _FRESHNESS_WINDOW_HOURS) -> bool:
    try:
        dt = datetime.fromisoformat(published_at)
    except (ValueError, TypeError):
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).total_seconds() <= window_hours * 3600


def _matches_nist_allow_list(title: str, summary: str | None) -> bool:
    """Pure, source-scoped (see _NIST_SOURCE_ID) allow-list check —
    word-boundary, case-insensitive, against only the item's own real
    title and summary, never a fetched article body. Fails closed: an
    empty/None title and summary, or any text matching none of
    _NIST_ALLOW_LIST_TERMS, returns False."""
    combined = title if not summary else f"{title}\n{summary}"
    if not combined.strip():
        return False
    return any(pattern.search(combined) for pattern in _NIST_ALLOW_LIST_PATTERNS)


def run_editorial_discovery(
    cache_dir: Path,
    source_entries: tuple[DailyNewsSourceEntry, ...] = EDITORIAL_SOURCE_REGISTRY,
    editorial_repository: "EditorialStoryRepositoryProtocol | None" = None,
    dry_run: bool = False,
) -> EditorialScanReport:
    """One bounded discovery run across every ELIGIBLE editorial feed.
    One source's fetch failure is isolated (recorded in source_failures)
    and never blocks the others — same discipline as
    daily_news_pipeline.run_discovery().

    Polling eligibility is enforced here, on whatever `source_entries`
    this call was given, via source_registry.eligible_for_polling() — a
    disabled, FAILING, RETIRED, or non-RSS/Atom entry is skipped before
    any fetch is attempted and counted in `sources_skipped_ineligible`.
    A caller cannot opt out of that contract by passing its own list.
    No entry is ever modified: an ineligible source stays in the
    registry exactly as authored, for audit/provenance history.

    `dry_run` (default False — controlled dry-run harness, design/
    DECISIONS.md): when True, every real fetch/match/materiality/
    admission step still runs exactly as normal — the only difference is
    that the final persistence call (editorial_story_store.
    upsert_new_stories()/editorial_repository.upsert_new_stories()) is
    skipped. The returned EditorialScanReport's stories_published still
    reports the count that WOULD have been persisted, for an accurate
    dry-run summary. Existing callers omitting this parameter are
    completely unaffected."""
    scan_id = f"editorial-scan-{uuid.uuid4().hex[:12]}"
    started_at = datetime.now(timezone.utc).isoformat()
    now = datetime.now(timezone.utc)

    if editorial_repository is None:
        store = editorial_story_store.load_stories(cache_dir)
    else:
        store = editorial_repository.load_stories()

    existing_urls = {normalize_source_url(s.source_url) for s in store.values()}
    existing_title_publisher = {
        (dedup.normalize_title_unicode(s.headline), s.publisher) for s in store.values()
    }
    # Near-duplicate detection needs the publication time, which the
    # exact-match sets above discard, and the publisher for reporting
    # which story a suppressed one matched. Built once per run and
    # extended in place as this run persists, so one story carried
    # twice within a SINGLE run dedupes against itself and not only
    # against earlier runs.
    existing_publisher_headline_time = [
        (s.id, s.publisher, s.headline, s.published_at) for s in store.values()
    ]
    # Same-event corpus (same_story_dedup Route 3). Separate from the
    # headline corpus above because this route runs later in the loop:
    # it needs the attributed companies and the materiality reasons,
    # neither of which exists until after classification and admission.
    # Same build-once-extend-in-place contract.
    existing_same_event = [
        (
            s.id, s.publisher, s.headline, s.published_at, s.matched_companies,
            same_story_dedup.event_category(s.materiality_reasons),
        )
        for s in store.values()
    ]

    items_fetched = 0
    items_no_valid_url = 0
    items_stale = 0
    items_no_match = 0
    items_not_subject_relevant = 0
    items_duplicate = 0
    items_already_seen = 0
    items_capped = 0
    newly_published: list[EditorialStory] = []
    duplicate_stories: list[EditorialStory] = []
    source_failures: dict[str, str] = {}
    admitted_examples: list[str] = []
    rejected_examples: list[tuple[str, str]] = []

    # Source-lifecycle enforcement, applied here rather than in the
    # worker's own source assembly (design/DAILY_NEWS_SOURCE_ADMISSION_
    # POLICY.md). This function is the single point every real caller
    # passes through — scripts/daily_news_worker.py (assembled list),
    # scripts/run_daily_news_discovery.py (no override at all, so it
    # relies on this function's own EDITORIAL_SOURCE_REGISTRY default),
    # and both dry-run harnesses — so filtering the worker's assembly
    # alone would leave the other three able to poll an entry the
    # registry has disabled or retired. Enforced BEFORE the fetch loop,
    # so an ineligible source costs exactly zero network calls.
    eligible_entries = eligible_for_polling(source_entries)
    sources_skipped_ineligible = len(source_entries) - len(eligible_entries)

    for source in eligible_entries:
        fetch_result = rss_atom_client.fetch_entries(source.canonical_url)
        if fetch_result.failure_code is not None:
            source_failures[source.source_id] = fetch_result.failure_code
            continue

        # Collected first, capped after — the 5-per-feed persistence cap
        # (requirement: applied after the URL gate, freshness, matching,
        # and dedup, before persistence) needs every qualifying entry for
        # this source gathered before deciding which 5 (newest) survive.
        qualifying: list[tuple] = []

        for entry in fetch_result.entries:
            items_fetched += 1
            if not entry.title:
                items_no_valid_url += 1
                continue

            if not canonical_url.validate_canonical_url(entry.link, source.domains, source.canonical_url):
                items_no_valid_url += 1
                continue

            if not entry.published_at or not _is_fresh(entry.published_at, now):
                items_stale += 1
                continue

            story_id = _story_id(entry.link)
            if story_id in store:
                items_already_seen += 1
                continue

            normalized_url = normalize_source_url(entry.link)
            normalized_title = dedup.normalize_title_unicode(entry.title)
            if normalized_url in existing_urls or (normalized_title, source.attribution_label) in existing_title_publisher:
                items_duplicate += 1
                continue

            # Near-duplicate same-story suppression. The check above is
            # an EXACT title match, so two differently-worded takes on
            # one story always passed it — which is how two Russia
            # satellite stories, published minutes apart by the same
            # outlet, both reached live High Signals on 2026-11-23.
            # Narrow by construction: see same_story_dedup.py for every
            # gate that must hold, and for why publisher is not one of
            # them. First-seen wins, matching dedup.py's own
            # convention; nothing is merged onto the survivor.
            same_story_match = same_story_dedup.find_same_story_duplicate(
                existing_publisher_headline_time,
                headline=entry.title,
                published_at=entry.published_at,
            )
            if same_story_match is not None:
                # KEPT AND LINKED, not discarded ("one event = one
                # card", design/DECISIONS.md). A market reaction and a
                # political reaction to the same event are real
                # coverage; six separate cards was the only thing wrong
                # with them. The duplicate is persisted at BACKGROUND
                # with duplicate_of_story_id pointing at the survivor,
                # so display can show it under that card as related
                # coverage instead of losing it.
                #
                # No classification work is done on it: its tier is
                # decided by being a duplicate, not by its own text.
                items_duplicate += 1
                duplicate_stories.append(_linked_duplicate(
                    entry, story_id, source, same_story_match[0],
                    f"same_story_duplicate_of:{same_story_match[1]}",
                ))
                # Registered under the SURVIVOR's id, so a third copy
                # links to the survivor too and the chain stays one
                # deep.
                existing_urls.add(normalized_url)
                existing_title_publisher.add((normalized_title, source.attribution_label))
                existing_publisher_headline_time.append(
                    (same_story_match[0], source.attribution_label, entry.title, entry.published_at)
                )
                continue

            # Content-boundary fix (Signals precision follow-up, design/
            # SIGNALS_PRECISION_FOLLOWUP_RETAIL_BOILERPLATE_GUIDANCE_
            # 2026_09_16.md) — computed once, here, and reused for every
            # text-analysis call below (matching, materiality, the NIST
            # allow-list check, and assess_admission()); _extractive_
            # excerpt() below is a separate, display-only concern and
            # still receives the raw entry.summary unchanged.
            classification_summary = _classification_text(entry.summary)
            matched_companies, matched_themes = matched_companies_and_themes(entry.title, classification_summary)
            # Materiality classified here, once, right after matching —
            # needed by the admission gate below (a genuine material-
            # development signal can independently justify admission,
            # even for an ambiguous alias or a consumer-format-shaped
            # headline — see editorial_admission.py). Carried through to
            # construction below unchanged, never recomputed.
            materiality_tier, materiality_reasons = classify_editorial_story(
                entry.title, classification_summary, source.category,
            )
            # Government / Public Sector Daily News lane (design/DECISIONS.md):
            # a named, hardcoded source_id exception to the general
            # fail-closed gate below — see this module's own docstring
            # for why this is deliberately not a category-based or
            # generically-extensible mechanism. Every other source_id,
            # including any future one, falls through to the unchanged
            # company-or-theme check, followed by the precision-first
            # admission gate (design/DECISIONS.md, the Nintendo/Amazon
            # false-positive audit) — a company/theme keyword match is
            # necessary but no longer sufficient; see editorial_admission.
            # py's own docstring for the full rule. NIST keeps its own,
            # separate, unrelated allow-list mechanism (_matches_nist_
            # allow_list) untouched by this change.
            if source.source_id == _NIST_SOURCE_ID:
                if not _matches_nist_allow_list(entry.title, classification_summary):
                    items_no_match += 1
                    continue
                # NIST's own allow-list mechanism is a separate, unrelated
                # gate (never assess_admission()) — it was never company-
                # subject-attribution-based, so there is no admission-
                # vetted subset to narrow to here. Preserving the raw
                # match verbatim keeps this source's existing, unmodified
                # behavior exactly as-is (design/DAILY_NEWS_COMPANY_
                # ATTRIBUTION_IMPLEMENTATION_READINESS_2026_09_16.md's own
                # explicit non-goal: no admission-policy or source-
                # eligibility change).
                attributed_companies = matched_companies
            else:
                # Signals admission precision fix (P0.3, design/SIGNALS_
                # ADMISSION_MATERIALITY_CALIBRATION_2026_09_15.md / design/
                # CURRENT_SIGNALS_POLICY_AND_GAP_INVENTORY_2026_09_15.md)
                # — _SPACEFORCE_SOURCE_ID's own former unconditional
                # bypass ("if source.source_id == _SPACEFORCE_SOURCE_ID:
                # pass", which skipped assess_admission() entirely,
                # admitting every item regardless of content) is removed.
                # Space Force keeps its own narrow exemption from the
                # fail-closed company/theme PRECONDITION immediately
                # below (every item in that feed is still inherently
                # in-scope for CONSIDERATION — a routine personnel note
                # names no tracked company and rarely a theme phrase
                # either, so requiring one first would make the
                # precision-first admission check below unreachable for
                # exactly the content it needs to evaluate), but
                # eligibility itself is now always decided by the same
                # assess_admission() call every other source already
                # uses — its own theme-aware personnel-announcement
                # exception (editorial_admission.py, unmodified by this
                # change) is what actually admits or rejects a Space
                # Force item: a routine executive/leadership/portfolio
                # announcement with no disclosed contract, funded
                # program, procurement, mission milestone, regulatory
                # action, or measurable capacity change is rejected
                # exactly like it would be for any other source; a
                # concrete-agency item (named contract/award, funded
                # program/budget, procurement, launch/mission milestone,
                # regulatory action, measurable operating/capacity
                # change, or a personnel item directly coupled to one of
                # those) remains eligible.
                if (
                    source.source_id != _SPACEFORCE_SOURCE_ID
                    and not matched_companies and not matched_themes
                ):
                    items_no_match += 1
                    if dry_run and len(rejected_examples) < _DRY_RUN_SAMPLE_SIZE:
                        rejected_examples.append((entry.title, "no_qualifying_company_or_theme_match"))
                    continue
                admission = assess_admission(
                    entry.title, classification_summary, matched_companies, matched_themes, materiality_reasons,
                )
                if not admission.admitted:
                    items_not_subject_relevant += 1
                    if dry_run and len(rejected_examples) < _DRY_RUN_SAMPLE_SIZE:
                        rejected_examples.append((entry.title, admission.reason))
                    continue
                # The admission-vetted subset (design/DAILY_NEWS_
                # IDENTIFIED_VS_MATCHED_COMPANIES_DISCOVERY_2026_09_16.md)
                # — never the raw matched_companies above — is what
                # becomes EditorialStory.matched_companies below; the raw
                # tuple is preserved separately as identified_companies.
                attributed_companies = admission.identified_companies

            # Same-event duplicate (same_story_dedup Route 3) — checked
            # HERE rather than beside the headline routes above because
            # it compares the classification, not the words, and the
            # classification does not exist until this point. Same
            # first-seen-wins convention; nothing is merged onto the
            # survivor.
            same_event_match = same_story_dedup.find_same_event_duplicate(
                existing_same_event,
                headline=entry.title,
                published_at=entry.published_at,
                companies=attributed_companies,
                category=same_story_dedup.event_category(materiality_reasons),
            )
            if same_event_match is not None:
                # Same keep-and-link treatment as the headline routes
                # above — see that branch's own comment.
                items_duplicate += 1
                if dry_run and len(rejected_examples) < _DRY_RUN_SAMPLE_SIZE:
                    rejected_examples.append((entry.title, f"same_event:{same_event_match[3]}"))
                duplicate_stories.append(_linked_duplicate(
                    entry, story_id, source, same_event_match[0],
                    f"same_event_duplicate_of:{same_event_match[2]}",
                ))
                existing_urls.add(normalized_url)
                existing_title_publisher.add((normalized_title, source.attribution_label))
                existing_same_event.append((
                    same_event_match[0], source.attribution_label, entry.title,
                    entry.published_at, attributed_companies,
                    same_story_dedup.event_category(materiality_reasons),
                ))
                continue

            # Provisionally registered so a second duplicate of THIS SAME
            # entry later in this same source's own feed is still caught
            # — even though this entry might itself be dropped by the cap
            # below, the source's own feed practically never repeats an
            # already-capped item's exact URL/title, so this is a safe,
            # simple, single-pass dedup registration.
            existing_urls.add(normalized_url)
            existing_title_publisher.add((normalized_title, source.attribution_label))
            # Same registration for the near-duplicate corpus, so one
            # story carried twice within a SINGLE run dedupes against
            # itself and not only against an earlier run.
            existing_publisher_headline_time.append(
                (story_id, source.attribution_label, entry.title, entry.published_at)
            )
            existing_same_event.append((
                story_id, source.attribution_label, entry.title, entry.published_at,
                attributed_companies, same_story_dedup.event_category(materiality_reasons),
            ))
            qualifying.append((
                entry, story_id, matched_companies, attributed_companies,
                matched_themes, materiality_tier, materiality_reasons,
            ))

        qualifying.sort(key=lambda item: item[0].published_at, reverse=True)
        capped = qualifying[:_PER_SOURCE_CAP]
        items_capped += len(qualifying) - len(capped)

        for (
            entry, story_id, matched_companies, attributed_companies,
            matched_themes, materiality_tier, materiality_reasons,
        ) in capped:
            retrieved_at = datetime.now(timezone.utc).isoformat()
            # Signals materiality classification (design/DECISIONS.md) —
            # computed once, above, in the qualifying loop (also used by
            # the precision-first admission gate there — see
            # editorial_admission.py); carried through here unchanged,
            # never recomputed and never reclassifies an already-
            # persisted story (see NewsMaterialityTier's own docstring).
            # Applied HERE, after admission, deliberately. The gate
            # above consults materiality_tier to decide whether a
            # genuine material signal justifies admitting an ambiguous
            # alias, so capping before it would change what gets
            # admitted, not just how it is ranked. This only ranks.
            final_tier, final_reasons = cap_without_tracked_company(
                materiality_tier, materiality_reasons, attributed_companies,
            )
            final_reasons = flag_vague_headline(entry.title, final_reasons)

            story = EditorialStory(
                id=story_id, headline=entry.title, publisher=source.attribution_label, source_url=entry.link,
                published_at=entry.published_at, retrieved_at=retrieved_at,
                excerpt=_extractive_excerpt(entry.summary),
                # identified_companies vs. matched_companies (design/
                # DAILY_NEWS_IDENTIFIED_VS_MATCHED_COMPANIES_DISCOVERY_
                # 2026_09_16.md, design/DAILY_NEWS_COMPANY_ATTRIBUTION_
                # IMPLEMENTATION_READINESS_2026_09_16.md) — identified_
                # companies preserves the raw, pre-admission match
                # verbatim; matched_companies is now the admission-vetted
                # subset (attributed_companies), never the raw tuple.
                identified_companies=matched_companies, matched_companies=attributed_companies,
                matched_themes=matched_themes,
                source_feed_id=source.source_id,
                materiality_tier=final_tier, materiality_reasons=final_reasons,
            )
            newly_published.append(story)
            if dry_run and len(admitted_examples) < _DRY_RUN_SAMPLE_SIZE:
                admitted_examples.append(story.headline)

    # Duplicates are persisted alongside the survivors, in the same
    # call, so a crash between the two can never leave a survivor
    # without its related coverage or vice versa.
    to_persist = newly_published + duplicate_stories
    if to_persist and not dry_run:
        if editorial_repository is None:
            editorial_story_store.upsert_new_stories(cache_dir, to_persist)
        else:
            editorial_repository.upsert_new_stories(to_persist)

    completed_at = datetime.now(timezone.utc).isoformat()
    return EditorialScanReport(
        scan_id=scan_id, started_at=started_at, completed_at=completed_at, sources_polled=len(eligible_entries),
        sources_skipped_ineligible=sources_skipped_ineligible,
        items_fetched=items_fetched, items_no_valid_url=items_no_valid_url, items_stale=items_stale,
        items_no_match=items_no_match, items_not_subject_relevant=items_not_subject_relevant,
        items_duplicate=items_duplicate, items_already_seen=items_already_seen,
        items_capped=items_capped, stories_published=len(newly_published), source_failures=source_failures,
        admitted_examples=tuple(admitted_examples), rejected_examples=tuple(rejected_examples),
    )


def effective_editorial_tier(story: EditorialStory) -> NewsMaterialityTier:
    """The tier to DISPLAY for an editorial story (Signals quality pass,
    legacy-tier option (a)). A stored tier always wins. A story persisted
    before materiality_tier existed (None) is classified here, at read
    time, from its stored headline/excerpt and its source's registered
    category — never written back. A story whose source is no longer in
    the registry keeps the old Watchlist default."""
    if story.materiality_tier is not None:
        return story.materiality_tier
    source = next((e for e in EDITORIAL_SOURCE_REGISTRY if e.source_id == story.source_feed_id), None)
    if source is None:
        return NewsMaterialityTier.WATCHLIST
    tier, _ = classify_editorial_story(story.headline, story.excerpt, source.category)
    return tier


def _per_source_capped(stories: list[EditorialStory]) -> list[EditorialStory]:
    """Newest first, at most _PER_SOURCE_CAP per source feed."""
    stories = sorted(stories, key=lambda s: s.published_at, reverse=True)
    kept: list[EditorialStory] = []
    counts: dict[str, int] = {}
    for story in stories:
        count = counts.get(story.source_feed_id, 0)
        if count >= _PER_SOURCE_CAP:
            continue
        counts[story.source_feed_id] = count + 1
        kept.append(story)
    return kept


def _split_by_tier(
    stories: list[EditorialStory], now: datetime,
) -> tuple[list[EditorialStory], list[EditorialStory]]:
    """(High + Early within SIGNAL_WINDOW_DAYS, Background within the
    72-hour window), both uncapped. A story with no parseable time is
    in neither, as before."""
    signals: list[EditorialStory] = []
    background: list[EditorialStory] = []
    for story in stories:
        if effective_editorial_tier(story) == NewsMaterialityTier.BACKGROUND:
            if _is_fresh(story.published_at, now):
                background.append(story)
        elif _is_fresh(story.published_at, now, window_hours=SIGNAL_WINDOW_DAYS * 24):
            signals.append(story)
    return signals, background


def select_visible_editorial_stories(
    stories: dict[str, EditorialStory], now: datetime | None = None,
) -> tuple[EditorialStory, ...]:
    """Pure, display-time selection, no I/O (Signals selection fix,
    design/DECISIONS.md 2026-12-18).

    High and Early stories: every one published in the last
    SIGNAL_WINDOW_DAYS (7) days, with no per-source or total cap. The
    caps exist to stop a flood of routine coverage, and they used to be
    applied across all tiers BEFORE tiering: the 20 newest items of any
    tier won, so a morning of Background news pushed older High stories
    off Today and the Feed (production, 2026-12-18: 2 of 54 High
    editorial stories shown).

    Background stories keep the rules they always had: the 72-hour
    window, then at most _PER_SOURCE_CAP (5) per source and
    _TOTAL_DISPLAY_CAP (20) in all, newest first. The caps may only ever
    drop Background.

    Returned newest first."""
    now = now or datetime.now(timezone.utc)
    # A linked duplicate is never its own card ("one event = one
    # card"). It is not gone — editorial_story_repository.
    # load_related_coverage() returns it under the survivor it points
    # at, which is what the card's "+N related reports" reads.
    visible = [s for s in stories.values() if s.duplicate_of_story_id is None]
    signals, background = _split_by_tier(visible, now)
    background = _per_source_capped(background)[:_TOTAL_DISPLAY_CAP]
    combined = signals + background
    combined.sort(key=lambda s: s.published_at, reverse=True)
    return tuple(combined)


def select_visible_editorial_stories_for_company(
    stories: dict[str, EditorialStory], company_name: str, now: datetime | None = None,
) -> tuple[EditorialStory, ...]:
    """System-wide company-matched-news fix (design/DECISIONS.md) — the
    per-company counterpart to select_visible_editorial_stories() above.
    Same windows (High and Early: 7 days, uncapped; Background: 72 hours,
    re-checked here, not trusted from ingest time) and the same
    _PER_SOURCE_CAP-per-source cap on Background, applied against the
    FULL persisted story set — never against
    select_visible_editorial_stories()'s own already cross-company-
    capped output. Deliberately does NOT apply _TOTAL_DISPLAY_CAP: that
    cap exists only to bound the shared "All companies" list's length: a
    company already scoped to its own matched_companies membership has
    no cross-company list to bound, and applying that cap here would
    silently drop a company's own real, fresh, correctly-matched
    coverage whenever enough OTHER companies' stories happened to be
    newer — exactly the defect this function exists to fix. Generic:
    works identically for any company_name in the Daily News company
    universe (company_aliases.daily_news_company_names()) — tracked or
    Daily-News-only-stub — with no company-specific branch.

    Kept as its own separate, small function (rather than refactoring
    select_visible_editorial_stories() to take an optional company
    filter); both share _split_by_tier() and _per_source_capped()."""
    now = now or datetime.now(timezone.utc)
    # A linked duplicate is never its own card ("one event = one
    # card"). It is not gone — editorial_story_repository.
    # load_related_coverage() returns it under the survivor it points
    # at, which is what the card's "+N related reports" reads.
    matching = [
        s for s in stories.values()
        if company_name in s.matched_companies and s.duplicate_of_story_id is None
    ]
    # Signals selection fix (2026-12-18): High and Early for 7 days, no
    # cap; Background keeps the 72-hour window and the per-source cap.
    signals, background = _split_by_tier(matching, now)
    combined = signals + _per_source_capped(background)
    combined.sort(key=lambda s: s.published_at, reverse=True)
    return tuple(combined)
