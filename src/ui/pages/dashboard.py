"""Today — "what matters today" (UI redesign item 5,
design/ui-redesign/main-dashboard.html). Route key "dashboard".

Reader-facing data-integrity pass (design/DECISIONS.md): every block on
this page renders only from a real, source-backed read, or says plainly
that it is unavailable. Nothing is invented to fill a slot. Each block
and where it comes from:

  - Header: today_local() in the app's display timezone (Eastern), and
    the Radar worker's last completed scan via the sidebar's own
    _latest_filings_refresh_label(), omitted when unavailable.
  - High-signal list: daily_news.build_signals_feed() ("All companies",
    High Signal events) — the exact cards the Feed lists as High, filings
    included, newest first, one card per event (one issuer's batch of releases and
    reports of the same event grouped, src/logic/signal_events.py). The
    subtitle counts those same cards, as does the sidebar badge. If
    either lane's read fails, the subtitle names it and gives no count,
    and the list says it is incomplete.
  - Themes: how many High and Early Feed items each theme tag carries
    over the Feed's own 7-day window; each theme links to its page.
  - Active thesis: the most recently updated published research thesis
    through the published-only ThemeRepositoryProtocol (the exact read
    path the Theses page uses) and its real evidence-direction counts.
  - Coverage health: measured scan coverage per lane
    (src/ui/components/coverage_health.py) — healthy over tracked;
    "unavailable" rather than a guess when it cannot be read.

Company names follow the redesign's rule — the English name (or its
ticker) first, from the registry — which closes the README's finding
that theme activity led with Korean names.

Below that, under "More from tracked coverage", the sections the
previous Dashboard carried that the mockup has no slot for — Recent
theme activity, Regional Brief, Recently Updated, Radar Signals and
Policy Developments — render unchanged, from the same shared per-source
reads as before (_load_source_reads / _load_daily_news_snapshot), each
still governed by its own module's docstring. They were kept rather
than dropped because removing reader-facing features is a product
decision, not a layout one. The previous greeting, summary tiles,
"Latest signals" and "Research theses" list are replaced by the header,
the high-signal list and the Active thesis card above.

The page never surfaces a suppressed / NOT_MATERIAL filing: it reads
only what build_signals_feed() already admitted.
"""
from __future__ import annotations

import html
from collections import Counter
from urllib.parse import quote

import streamlit as st

from src.config.settings import get_settings
from src.data_access import backend_factory
from src.logic.formatting import today_local
from src.logic.theme_taxonomy import known_theme_slugs, theme_display_name
from src.models.daily_news_models import NewsMaterialityTier
from src.ui import data_version, render_timing, shared_reads
from src.ui.components import coverage_health
from src.ui.components.empty_state import empty_state
from src.ui.components.feed_rows import build_entry, entries_for_events, headline_list_html, theme_href
from src.ui.ui import _latest_filings_refresh_label, get_page
from dataclasses import dataclass

from src.data_access.container import get_repositories
from src.logic.unread import is_unread
from src.ui.components.cards import priority_signal_row
from src.ui.components.policy_developments import render_policy_developments
from src.ui.components.recent_theme_activity import MAX_ROWS as THEME_ACTIVITY_MAX_ROWS
from src.ui.components.recent_theme_activity import load_theme_activity_rows, render_recent_theme_activity
from src.ui.components.recently_updated import render_recently_updated
from src.ui.components.radar_status import RADAR_SIGNALS_UNAVAILABLE, SOURCE_READ_FAILED, unavailable_note_html
from src.ui.components.regional_brief import render_regional_brief
from src.ui.components.section import section_header
from src.ui.components.skeletons import loading_slot
from src.ui.ui import LAST_SEEN_KEY, READ_IDS_KEY

PRIORITY_SIGNAL_COUNT = 3

_PAGE_TITLE = "What matters today"
_HIGH_SIGNAL_LIMIT = 6
_EVIDENCE_ORDER = ("Supports", "Mixed", "Contradicts", "Context")
_BAR_CLASS = {"Supports": "er-bar-supports", "Mixed": "er-bar-mixed", "Contradicts": "er-bar-contradicts", "Context": "er-bar-context"}


def _esc(value: object) -> str:
    if value is None:
        return ""
    return html.escape(str(value))


def _eyebrow_text() -> str:
    today = today_local()
    parts = [today.strftime("%A"), f"{today:%b} {today.day}, {today.year}"]
    refresh = _latest_filings_refresh_label()
    if refresh:
        parts.append(refresh.replace("Filings refreshed", "Updated"))
    return " · ".join(parts)


def _header_subtitle(high_signal_total: int | None, unavailable_lanes: tuple[str, ...] = ()) -> str:
    if unavailable_lanes:
        names = " and ".join(unavailable_lanes)
        return f"High-signal count unavailable: {names} could not be read."
    if high_signal_total is None:
        return "High-signal events are temporarily unavailable."
    noun = "event" if high_signal_total == 1 else "events"
    return f"{high_signal_total} high-signal {noun} across tracked coverage in the last 7 days"


def _render_header_frame():
    """The header without its one data-backed line (paint first): the
    eyebrow, the title and the feed link draw at once; the subtitle's
    place is returned as an empty slot for _fill_header_subtitle()."""
    left, right = st.columns([4, 1], vertical_alignment="bottom")
    with left:
        st.markdown(f'<div class="er-eyebrow-mono">{_esc(_eyebrow_text())}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="er-page-title">{_esc(_PAGE_TITLE)}</div>', unsafe_allow_html=True)
        subtitle_slot = st.empty()
    with right:
        feed_page = get_page("daily_news")
        if feed_page is not None:
            with st.container(key="cta-tertiary-dashboard-open-feed"):
                st.page_link(feed_page, label="Open full feed →")
    return subtitle_slot


def _fill_header_subtitle(slot, high_signal_total: int | None, unavailable_lanes: tuple[str, ...] = ()) -> None:
    text = _header_subtitle(high_signal_total, unavailable_lanes)
    slot.markdown(
        f'<div class="er-page-subtitle" style="margin-bottom:0;">{_esc(text)}</div>',
        unsafe_allow_html=True,
    )


def _render_high_signals(feed) -> None:
    if feed is None:
        empty_state("High-signal events are temporarily unavailable.")
        return
    if len(feed.unavailable_lanes) == 2:
        empty_state("High-signal events are temporarily unavailable.")
        return
    if not feed.is_complete:
        from src.ui.pages.daily_news import unavailable_lanes_notice

        st.markdown(f'<div class="er-muted">{_esc(unavailable_lanes_notice(feed.unavailable_lanes))}</div>', unsafe_allow_html=True)
    entries = entries_for_events(feed.high_events)[:_HIGH_SIGNAL_LIMIT]
    if not entries and not feed.is_complete:
        return
    if not entries:
        empty_state(
            "No high-signal events in the last 7 days",
            "Early and Background items are still in the Feed.",
        )
        return
    st.markdown(headline_list_html(entries), unsafe_allow_html=True)


def _theme_counts(feed) -> Counter:
    """Per-theme High + Early counts. Callers handle a failed feed read
    (feed is None) themselves: it is never counted as zero."""
    counts: Counter = Counter()
    for tier, items in ((NewsMaterialityTier.HIGH_SIGNAL, feed.high_signal), (NewsMaterialityTier.WATCHLIST, feed.watchlist)):
        for kind, item in items:
            for slug in set(build_entry(kind, item, tier).themes):
                counts[slug] += 1
    return counts


def _themes_card_html(feed) -> str:
    if feed is None:
        # The feed read failed: say so, never a column of zeros (R9, G-H6).
        return (
            '<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Themes</span>'
            '<span class="er-panel-meta">High + Early · 7d</span></div>'
            '<div class="er-panel-note">Theme counts are temporarily unavailable.</div></div>'
        )
    counts = _theme_counts(feed)
    slugs = sorted(known_theme_slugs(), key=lambda slug: (-counts.get(slug, 0), theme_display_name(slug)))
    rows = "".join(
        f'<div class="er-panel-row"><a href="{_esc(theme_href(slug))}" target="_self">{_esc(theme_display_name(slug))}</a>'
        f'<span class="er-panel-value">{counts.get(slug, 0)}</span></div>'
        for slug in slugs
    )
    return (
        '<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Themes</span>'
        '<span class="er-panel-meta">High + Early · 7d</span></div>'
        f"{rows}</div>"
    )


def _published_theme_stats(settings) -> tuple[list | None, dict[str, tuple[tuple, tuple] | None]]:
    """Published themes plus each one's real evidence/company-map, read
    through the published-only protocol.

    Fails closed (R9, G-H6): (None, {}) when the theme list cannot be
    read, which the card shows as "unavailable", never as "no thesis
    yet"; a theme whose evidence read fails maps to None, shown as
    "counts unavailable", never as zeros.

    On Postgres the same reads go through src/ui/shared_reads.py, cached
    under the themes tables' data version (Today speed pass); a result
    with a failed theme is returned but never cached."""
    if data_version.supported(settings):
        try:
            return shared_reads.published_themes(settings)
        except Exception:  # noqa: BLE001 — same fail-closed answer as below
            return None, {}
    try:
        repository = backend_factory.get_theme_repository(settings)
        themes = repository.list_published_themes()
    except Exception:  # noqa: BLE001 — best-effort supplementary module; never show a raw error on the dashboard
        return None, {}
    details: dict[str, tuple[tuple, tuple] | None] = {}
    for theme in themes:
        try:
            details[theme.id] = (tuple(repository.evidence_for_theme(theme.id)), tuple(repository.company_map_for_theme(theme.id)))
        except Exception:  # noqa: BLE001 — one theme's count lookup failing must not take down the row
            details[theme.id] = None
    return list(themes), details


def _thesis_card_html(themes, theme_details) -> str:
    head = '<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Active thesis</span>'
    if themes is None:
        # The read failed: that is not "no thesis yet" (G-H6).
        return head + '</div><div class="er-panel-note">Theses are temporarily unavailable.</div></div>'
    if not themes:
        return head + '</div><div class="er-panel-note">No published research thesis yet.</div></div>'
    theme = max(themes, key=lambda t: t.updated_at or "")
    category = _esc(getattr(theme.category, "value", theme.category) or "")
    title = (
        f'<div class="er-thesis-title"><a href="theses?theme_id={_esc(quote(theme.id, safe=""))}" target="_self">'
        f"{_esc(theme.title)}</a></div>"
    )
    more = f'<div class="er-panel-note">{len(themes) - 1} more on the Theses page.</div>' if len(themes) > 1 else ""
    details = theme_details.get(theme.id)
    if details is None:
        return (
            head + f'<span class="er-panel-meta">{category}</span></div>' + title
            + '<div class="er-panel-note">Evidence counts are temporarily unavailable.</div>' + more + "</div>"
        )
    evidence, _ = details
    counts = Counter(getattr(item.direction, "value", item.direction) for item in evidence)
    total = sum(counts.get(label, 0) for label in _EVIDENCE_ORDER)
    bar = "".join(
        f'<span class="{_BAR_CLASS[label]}" style="width:{(100 * counts.get(label, 0) / total) if total else 0:.1f}%"></span>'
        for label in _EVIDENCE_ORDER
    )
    count_line = " · ".join(f"{counts.get(label, 0)} {label.lower()}" for label in _EVIDENCE_ORDER)
    return (
        head + f'<span class="er-panel-meta">{category}</span></div>' + title
        + f'<div class="er-thesis-bar">{bar}</div>'
        f'<div class="er-thesis-counts">{_esc(count_line)}</div>'
        + more + "</div>"
    )


def _coverage_card_html(settings) -> str:
    head = (
        '<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Coverage health</span>'
        '<span class="er-panel-meta">Healthy / tracked</span></div>'
    )
    # The same read; on Postgres cached under the coverage table's data
    # version (None, shown as "not available", is never cached).
    rows = shared_reads.coverage_rows(settings) if data_version.supported(settings) else coverage_health.load_rows(settings)
    if not rows:
        body = '<div class="er-panel-note">Measured scan coverage is not available right now. The Coverage page has the full picture.</div>'
    else:
        body = "".join(
            f'<div class="er-panel-row"><span>{_esc(lane.label)}</span>'
            f'<span class="er-panel-value {"er-panel-value-good" if lane.healthy == lane.tracked else "er-panel-value-warn"}">'
            f"{lane.healthy} / {lane.tracked}</span></div>"
            for lane in coverage_health.lane_health(rows, settings)
        )
    note = '<div class="er-panel-note">Gaps are shown, never hidden. Taiwan and China are not connected yet.</div>'
    return head + body + note + "</div>"


# --- below the mockup: the existing sections, unchanged --------------------

def _render_priority_signals(ctx, signals=None) -> None:
    """Real signals only (ctx.signal_repository is backend_factory.
    get_signal_repository()'s RadarSignalRepository — see module
    docstring). Renders nothing at all — no header, no anchor — if zero
    real signals qualify, rather than a placeholder caption.

    `signals`, when given, is what ctx.signal_repository.get_all_signals()
    would return (see _signals_from_source_reads)."""
    if signals is None:
        try:
            signals = ctx.signal_repository.get_all_signals()
        except Exception:  # noqa: BLE001 — fail closed: unavailable, never "no signals" or the error
            section_header("Radar Signals", "Highest-conviction real signals by direction, strength, and evidence.")
            st.markdown(unavailable_note_html(RADAR_SIGNALS_UNAVAILABLE), unsafe_allow_html=True)
            return
    from src.ui.session_bookkeeping import ensure_last_seen_seeded

    ensure_last_seen_seeded(signals)
    if not signals:
        return

    st.markdown('<div id="priority-signals"></div>', unsafe_allow_html=True)
    section_header("Radar Signals", "Highest-conviction real signals by direction, strength, and evidence.")

    prev_last_seen = st.session_state.get(LAST_SEEN_KEY)
    read_ids = st.session_state.setdefault(READ_IDS_KEY, set())
    strength_rank = {"Strong": 2, "Moderate": 1, "Weak": 0}

    unread_signals = [s for s in signals if is_unread(s, prev_last_seen, read_ids)]
    ranked_rest = sorted(
        (s for s in signals if s not in unread_signals),
        key=lambda s: strength_rank.get(s.strength.value, 0), reverse=True,
    )
    priority = (unread_signals + ranked_rest)[:PRIORITY_SIGNAL_COUNT]

    for i, s in enumerate(priority, start=1):
        priority_signal_row(s, order=i)

    signals_page = get_page("signals")
    if signals_page is not None:
        with st.container(key="cta-tertiary-dashboard-signals"):
            st.page_link(signals_page, label="View all signals →")


def _render_regional_brief(settings, preloaded_by_source=None) -> None:
    render_regional_brief(settings, preloaded_by_source)


@dataclass(frozen=True)
class SourceRead:
    """One source's whole Dashboard-relevant read, performed once.

    `filings_read` / `candidates_read` say whether that read succeeded:
    a failed one is the empty collection shown as before, and a result
    holding one is never cached (Today speed pass)."""

    filings: list
    candidates: list
    not_material_ids: frozenset
    filings_read: bool = True
    candidates_read: bool = True


def _source_reads_complete(reads: "dict[str, SourceRead]") -> bool:
    return all(read.filings_read and read.candidates_read for read in reads.values())


class _IncompleteSourceReads(Exception):
    """Returns a fail-closed result out of the cached function uncached."""

    def __init__(self, reads) -> None:
        super().__init__("incomplete source reads")
        self.reads = reads


@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _source_reads_versioned(identity: tuple, version: str, _settings) -> "dict[str, SourceRead]":
    """_load_source_reads() on the shared connection, cached under the
    radar tables' data version. If a source fails there, the whole read
    is made again through its own connection, as before; a result that
    is still incomplete is returned but not cached."""
    data_version.note_miss()
    reads = None
    try:
        with data_version.borrowed_connection(_settings) as conn:
            if conn is not None:
                reads = _load_source_reads(_settings, backend_factory.BorrowedPostgresSourceReads(conn=conn))
                if not _source_reads_complete(reads):
                    raise _IncompleteSourceReads(reads)  # drops the shared connection
    except Exception:  # noqa: BLE001 — retried below through the factories
        reads = None
    if reads is None:
        reads = _load_source_reads(_settings)
    if not _source_reads_complete(reads):
        raise _IncompleteSourceReads(reads)
    return reads


def _dashboard_source_reads(settings) -> "dict[str, SourceRead]":
    """_load_source_reads(), cached on Postgres under the radar tables'
    data version (src/ui/data_version.py). With any other backend, or
    when the version read fails, it reads exactly as before. The warm
    generation (src/ui/today_warmup.py) comes first when there is one."""
    from src.ui import today_warmup

    warm = today_warmup.served(settings, "source_reads")
    if warm is not today_warmup.MISSING:
        return warm
    version = data_version.version_of(settings, "radar")
    if not isinstance(version, str):
        return _load_source_reads(settings)
    try:
        return _source_reads_versioned(data_version.identity(settings), version, settings)
    except _IncompleteSourceReads as incomplete:
        return incomplete.reads


def _signals_from_source_reads(settings, reads: "dict[str, SourceRead]"):
    """What PostgresSignalRepository.get_all_signals() returns, built from
    the candidates this render already read instead of reading every
    candidate a second time on another connection: the same filter
    (is_eligible_for_signal) and mapping (candidate_to_signal), over the
    same sources in the same order. None when that is not possible (not
    Postgres, or a candidate read failed): the caller then asks the
    repository, as before."""
    from src.data_access.postgres_state_db.signal_repository import _SOURCES
    from src.logic.signal_promotion import candidate_to_signal, is_eligible_for_signal

    if not data_version.supported(settings):
        return None
    if any(source not in reads or not reads[source].candidates_read for source in _SOURCES):
        return None
    return [
        candidate_to_signal(candidate)
        for source in _SOURCES
        for candidate in reads[source].candidates
        if is_eligible_for_signal(candidate)
    ]


def _load_source_reads(settings, repositories=None) -> "dict[str, SourceRead]":
    """Phase 2B — read each source's filing events and candidates ONCE
    per Dashboard render, and derive every exclusion set from that one
    read.

    Before this, the page loaded filing events 6 times and candidates 9
    times across the same three sources: Regional Brief and Theme
    Activity each loaded filings per source and each called
    not_material_rcept_nos() (which loads candidates again), while
    Recently Updated loaded candidates per source for itself. Every one
    of those opened its own repository connection, and none of it was
    declared as data loading, so it was all attributed to ui_build_ms.

    Returns, per source name, a SourceRead carrying everything this
    page's sections need: the filings, the candidates themselves
    (Recently Updated renders from candidate objects, not just ids), and
    the derived NOT_MATERIAL id set. Fail-closed per source exactly as
    each call site already was: a source whose read fails yields empty
    collections, and one source's failure never affects another.
    Filtering results are unchanged — the exclusion set is the same
    expression over the same candidates, only computed once."""
    from src.data_access import backend_factory
    from src.logic.filing_visibility import not_material_rcept_nos_from_candidates
    from src.logic.market_map import REGION_SOURCE

    # Phase 2H: one owned connection for the whole call, instead of one
    # per repository. Phase 2G's timers proved the cost was connection
    # construction and not query work — 996.3ms of 1,113.2ms — so the
    # six constructions become one acquisition, timed on its own as
    # source_connection_acquire. The per-source `_repo` steps stay, now
    # measuring only the repository object construction they name; on
    # Postgres that is a dataclass around an already-open connection,
    # and on SQLite it is still that backend's own factory call, which
    # is deliberately left alone.
    #
    # Six sequential sibling steps, never nested: step() attributes a
    # nested step entirely to its enclosing one and contributes no
    # separate key. Each name accumulates across all three sources into
    # one key, so the record stays a fixed six keys however many sources
    # or rows exist, and no source name ever reaches a log.
    #
    # Call order, the per-source try blocks, and the fail-closed empty
    # collections are unchanged. What sharing one connection adds is
    # rollback(): see the handlers below.
    #
    # `repositories`, when given, is a bundle the caller owns (the Today
    # speed pass passes one around the borrowed shared connection, whose
    # close() is a no-op); otherwise one is opened here as before.
    reads: dict[str, SourceRead] = {}
    if repositories is None:
        with render_timing.step("data_load.source_connection_acquire"):
            repositories = backend_factory.open_source_read_repositories(settings)
    try:
        for source in REGION_SOURCE.values():
            filings_read = candidates_read = True
            try:
                with render_timing.step("data_load.source_filing_repo"):
                    filing_repository = repositories.filing_repository(source)
                with render_timing.step("data_load.source_filing_query"):
                    filings = list(filing_repository.load_filing_events())
            except Exception:  # noqa: BLE001 — fail closed per source, as every call site already did
                filings = []
                filings_read = False
                # A database error leaves the shared connection's
                # transaction aborted, so without this the NEXT source
                # would fail too and per-source isolation would be lost.
                # rollback() is itself guarded and never raises.
                repositories.rollback()
            try:
                with render_timing.step("data_load.source_candidate_repo"):
                    candidate_repository = repositories.candidate_repository(source)
                with render_timing.step("data_load.source_candidate_query"):
                    candidates = list(candidate_repository.load_candidates().values())
            except Exception:  # noqa: BLE001 — a read failure never hides or promotes anything
                candidates = []
                candidates_read = False
                repositories.rollback()
            # Deliberately outside both try blocks, exactly where this
            # derivation already sat: it is pure and cannot raise on a
            # candidate list either branch above can produce.
            with render_timing.step("data_load.source_exclusions"):
                not_material_ids = not_material_rcept_nos_from_candidates(candidates)
            reads[source] = SourceRead(
                filings=filings,
                candidates=candidates,
                not_material_ids=not_material_ids,
                filings_read=filings_read,
                candidates_read=candidates_read,
            )
    finally:
        # Reached on success, on any per-source failure, and on an
        # unexpected exception propagating out of the loop. close() is
        # guarded and idempotent, so it can neither raise here nor mask
        # the fail-closed collections already built. Everything returned
        # is fully materialized (list/frozenset), so nothing the caller
        # holds depends on this connection afterwards.
        repositories.close()
    return reads


def _regional_inputs(reads: "dict[str, SourceRead]") -> dict:
    """(filings, excluded ids) per source — what Regional Brief and
    Theme Activity consume. A source whose filings or candidates (the
    exclusion set's input) could not be read is SOURCE_READ_FAILED, so
    those sections show it as unavailable, never as empty."""
    return {
        source: (read.filings, read.not_material_ids)
        if read.filings_read and read.candidates_read else SOURCE_READ_FAILED
        for source, read in reads.items()
    }


def _candidate_inputs(reads: "dict[str, SourceRead]") -> dict:
    """Candidate objects per source — what Recently Updated consumes;
    SOURCE_READ_FAILED for a source whose candidates could not be read."""
    return {
        source: read.candidates if read.candidates_read else SOURCE_READ_FAILED
        for source, read in reads.items()
    }


@dataclass(frozen=True)
class DailyNewsSnapshot:
    """One per-render, in-memory read of the Daily News and editorial
    stores (Phase 2D).

    Before this, Recently Updated and Theme Activity each loaded the
    Daily News store for themselves: two repository constructions, two
    Postgres connections and two full 1+2N load sequences per render for
    identical data. Production stage timing put those sections at 4,382ms
    and 2,445ms respectively.

    The two representations are deliberately kept APART, never collapsed
    into one another:

      raw_stories        exactly what the repository returned. Theme
                         Activity aggregates 14-day per-theme counts from
                         this, so a reconciled (collapsed) set would
                         silently change those counts.
      canonical_stories  the same stories after read-time cross-language
                         reconciliation. Recently Updated renders from
                         this, so the raw set would reintroduce the
                         localized duplicates that reconciliation exists
                         to hide.
      editorial_stories  the already-decided visible editorial display
                         list — the exact value get_visible_editorial_
                         stories() returns, with its freshness and
                         per-source/total caps already applied, so no
                         consumer re-applies them.

    This is a per-render value passed down as an argument, exactly like
    _load_source_reads above. It is NOT a module-level or global cache:
    nothing survives the render that built it."""

    raw_stories: dict
    canonical_stories: dict
    editorial_stories: tuple


def _load_daily_news_snapshot(settings) -> DailyNewsSnapshot:
    """Reads each store once. Fail-closed per store exactly as each
    call site already was: an unreachable store yields empty collections
    for that store only, and one store's failure never affects the
    other. No filter, ordering, limit or selection rule moves here — the
    canonicalization and editorial-visibility calls are the same ones
    the consuming sections already made, performed once instead of
    once each."""
    from src.ui import story_reads
    from src.ui.components.editorial_coverage import get_visible_editorial_stories

    # Phase 2F: timers only. Each step() wraps a call this function
    # already made, in the order it already made it; no call was added,
    # moved, merged or reordered to create a measurable region, and the
    # three regions do not overlap, so their sum cannot double count.
    with render_timing.step("data_load.daily_news_raw"):
        try:
            raw_stories = story_reads.issuer_stories(settings)
            raw_read_ok = True
        except Exception:  # noqa: BLE001 — fail closed, as both call sites already did
            raw_stories = {}
            raw_read_ok = False
    with render_timing.step("data_load.daily_news_canonical"):
        try:
            # Only a successful read is reconciled (and remembered for the
            # rest of the rerun); a failed one stays an empty set here.
            canonical_stories = story_reads.canonical_issuer_stories(settings, raw_stories) if raw_read_ok else {}
        except Exception:  # noqa: BLE001 — reconciliation failure never hides the section
            canonical_stories = {}
    with render_timing.step("data_load.editorial_stories"):
        try:
            editorial_stories = get_visible_editorial_stories(settings)
        except Exception:  # noqa: BLE001 — fail closed, as _load_editorial_rows already did
            editorial_stories = ()
    return DailyNewsSnapshot(
        raw_stories=raw_stories,
        canonical_stories=canonical_stories,
        editorial_stories=editorial_stories,
    )


def render() -> None:
    from src.ui.pages.daily_news import _ALL_COMPANIES_OPTION, build_signals_feed

    settings = get_settings()

    # Paint first (dashboard speed pass, design/DECISIONS.md 2026-12-18):
    # the header and a quiet placeholder for the latest signals draw
    # before any store is read, then the slots are filled.
    with render_timing.stage("dashboard.header"):
        subtitle_slot = _render_header_frame()
    signals_slot = loading_slot(lines=4)

    try:
        with render_timing.data_load(), render_timing.step("data_load.signals_feed"):
            feed = build_signals_feed(settings, _ALL_COMPANIES_OPTION, allow_partial=True)
    except Exception:  # noqa: BLE001 — a Signals-backend problem must never take down Today
        feed = None

    with render_timing.stage("dashboard.latest_signals"):
        # The header's count subtitle comes from the same feed; one
        # markdown call, timed with the section that reads it.
        if feed is None:
            _fill_header_subtitle(subtitle_slot, None)
        else:
            _fill_header_subtitle(subtitle_slot, len(feed.high_events), feed.unavailable_lanes)
        with signals_slot.container():
            _render_high_signals(feed)

    with render_timing.stage("dashboard.published_theme_stats"):
        themes, theme_details = _published_theme_stats(settings)

    with render_timing.stage("dashboard.summary_cards"):
        theme_col, thesis_col, coverage_col = st.columns(3, gap="medium")
        with theme_col:
            # A partial feed has no true per-theme counts (fail closed).
            st.markdown(_themes_card_html(feed if feed is not None and feed.is_complete else None), unsafe_allow_html=True)
        with thesis_col:
            st.markdown(_thesis_card_html(themes, theme_details), unsafe_allow_html=True)
        with coverage_col:
            st.markdown(_coverage_card_html(settings), unsafe_allow_html=True)

    # Below the mockup's content: the sections the previous Today carried,
    # unchanged and in their previous order, under one plain heading. The
    # mockup has no slot for them; whether they stay is a product call,
    # not something a layout pass should decide by deleting them.
    st.markdown('<div class="er-more-heading">More from tracked coverage</div>', unsafe_allow_html=True)
    more_slot = loading_slot(lines=5)
    # The signal repository is opened only if Radar Signals needs it
    # (it no longer does on Postgres: see _signals_from_source_reads).
    ctx = get_repositories(lazy_signal_repository=True)
    with render_timing.data_load():
        source_reads = _dashboard_source_reads(settings)
        daily_news_snapshot = _load_daily_news_snapshot(settings)
    more_slot.empty()
    with render_timing.stage("dashboard.theme_activity_rows"):
        theme_rows = load_theme_activity_rows(
            ctx, settings, max_rows=THEME_ACTIVITY_MAX_ROWS,
            preloaded_by_source=_regional_inputs(source_reads),
            preloaded_daily_news_stories=daily_news_snapshot.raw_stories,
        )
    with render_timing.stage("dashboard.recent_theme_activity"):
        render_recent_theme_activity(ctx, settings, rows=theme_rows)
    with render_timing.stage("dashboard.regional_brief.total"):
        _render_regional_brief(settings, _regional_inputs(source_reads))
    with render_timing.stage("dashboard.recently_updated"):
        render_recently_updated(
            settings,
            preloaded_by_source=_candidate_inputs(source_reads),
            preloaded_daily_news_stories=daily_news_snapshot.canonical_stories,
            preloaded_editorial_stories=daily_news_snapshot.editorial_stories,
        )
    with render_timing.stage("dashboard.priority_signals"):
        _render_priority_signals(ctx, _signals_from_source_reads(settings, source_reads))
    with render_timing.stage("dashboard.policy_developments"):
        render_policy_developments()

    with render_timing.stage("dashboard.footer"):
        feedback_page = get_page("feedback")
        if feedback_page is not None:
            with st.container(key="cta-tertiary-dashboard-feedback"):
                st.page_link(feedback_page, label="Share feedback")
