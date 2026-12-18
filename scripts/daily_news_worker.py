"""Daily News autonomous worker (design/DECISIONS.md) — the standalone,
continuous counterpart to scripts/radar_worker.py for the Daily News
pipeline. Reuses daily_news_pipeline.run_discovery(), the registered
PILOT_FEEDS, the URL quality gate, canonicalization, deduplication, and
extractive-only grounding entirely unchanged — this file adds no new
fetch/parse/summarization logic of its own, only scheduling, per-feed
isolation, concurrency safety, and internal health/status persistence.

STANDALONE ENTRY POINT ONLY. Not imported by app.py, any UI page, or any
normal Daily News entry point. Run (once separately approved for a real
deployment) as:

    .venv/bin/python -m scripts.daily_news_worker

Master switch: EDGE_DAILY_NEWS_LIVE_SCAN_ENABLED
(Settings.daily_news_live_scan_enabled), default false. If unset/false,
main() prints a clear, safe message and exits 0 immediately — a no-op,
not an error — without scanning, writing status, or opening a live
database connection.

Backend: EDGE_DAILY_NEWS_WORKER_DB_BACKEND
(Settings.daily_news_worker_db_backend) must be exactly "postgres" for
live mode — "json"/"sqlite"/unset/blank/anything else is a hard,
sanitized startup failure (stricter than scripts/radar_worker.py, which
also permits "sqlite" for a deployed worker). SQLite
(EDGE_DAILY_NEWS_WORKER_STATE_DB_PATH /
Settings.daily_news_worker_state_db_path) exists only so a direct, local
unit/integration-style test can construct its own Settings and call the
tick logic (run_one_tick/_run_tick_body) without ever going through
main()'s live-mode gate — that gate itself never accepts it. A real
deployed worker must use Postgres
(EDGE_DAILY_NEWS_WORKER_STATE_DB_URL) — see design/RADAR_WORKER_DEPLOYMENT.md
for the analogous Radar deployment discussion; the same "SQLite is
local/test-only, a separate dashboard+worker pair needs a real shared
database" reasoning applies here. These are deliberately separate
settings from the ordinary EDGE_DB_BACKEND/EDGE_STATE_DB_URL pair the
dashboard may also have configured, so a dashboard secrets
misconfiguration can never make this worker (or vice versa) silently
point at the wrong database.

Per-feed isolation: each registered feed in feed_registry.PILOT_FEEDS is
discovered inside its own try/except per tick, by calling
daily_news_pipeline.run_discovery() once per feed (feed_sources=(source,))
rather than once for the whole batch — this gives per-feed status
granularity without needing any change to run_discovery() itself, whose
own DailyNewsScanReport only aggregates totals across whatever
feed_sources tuple it's given. One feed's exception is caught, recorded
in that feed's own DailyNewsFeedScanStatus.last_failure_code (only
`type(exc).__name__` — never a raw exception message, matching this
codebase's existing BackendConfigurationError/ProviderScanStatus
discipline), and never prevents the other feeds from being attempted in
the same tick. A tick-level failure (e.g. the shared repository/
scan-status connection itself failing) is caught one level up, in
main()'s own loop, so it can never kill future ticks either.

Concurrency safety: a single, worker-level, non-blocking, session-level
Postgres advisory lock (pg_try_advisory_lock/pg_advisory_unlock) —
acquired immediately before a tick's work and released in a finally
block at the end of that same tick. If another instance already holds
it, this tick is skipped entirely (no repository or status mutation) and
the loop proceeds straight to its next sleep. A crashed or disconnected
holder's session-level lock is released automatically by Postgres, so a
failed run self-heals on the very next tick with no separate
staleness-timeout logic needed — the same self-healing property
scripts/radar_worker.py's own fcntl file lock already has. Advisory lock
IDs are reserved per worker role in this codebase; any future worker
must choose its own distinct constant.

Reliability: the normal 30-minute (EDGE_DAILY_NEWS_SCAN_INTERVAL_MINUTES)
tick simply re-runs the same idempotent discovery pass. Once every
EDGE_DAILY_NEWS_RECONCILIATION_INTERVAL_HOURS (default 24), a separate
reconciliation health pass runs: it does NOT re-query feeds for older
history (RSS/Atom exposes no lookback/date-range query — a feed only
ever returns its own most-recent items, so there is no way to "search
back" further), it only checks each feed's own
`last_fetch_success_at` against
EDGE_DAILY_NEWS_RECONCILIATION_STALENESS_HOURS (default 72) and prints a
warning for any feed that has not had a successful fetch/parse in that
window. A healthy feed that simply has published no new story is never
flagged — that check deliberately uses `last_fetch_success_at`, never
`last_story_published_at`.

Graceful shutdown: SIGTERM/SIGINT set a flag checked between ticks (the
same _sleep_in_chunks() responsive-sleep pattern as
scripts/radar_worker.py) — an in-progress tick is never interrupted
mid-call, but no new tick starts once the flag is set.

No worker status or controls are exposed anywhere in the public UI,
sidebar, or the hidden daily_news_admin.py page in this workstream —
every status field this file writes is read back only by tests and any
future, separately-approved internal tooling.

Editorial Daily News autonomy (design/DECISIONS.md) — inside the same
acquired-lock tick, after every issuer feed above has already been
attempted, this worker now also runs editorial_pipeline.
run_editorial_discovery() exactly once, second, via the new
_run_editorial_tick() (see that function's own docstring). Uses the
pipeline's own unmodified default source registry (CNBC, Korea Herald,
Space Force, NIST — whatever EDITORIAL_SOURCE_REGISTRY currently
contains) and the pipeline's own unmodified eligibility/URL/freshness/
dedup/per-source-cap rules; this file adds no new fetch/parse/matching
logic of its own, only the correctly worker-scoped repository wiring,
call ordering, and log lines. No new schema, table, or column: this
addition deliberately does NOT write to daily_news_source_status —
that table's own company_name NOT NULL column and issuer-shaped
counters cannot truthfully represent an issuer-agnostic editorial
source without either a false value or dropped data, so observability
here is log-only (see _log_editorial_completion()). An unexpected
exception from the whole editorial-discovery call (never a per-source
fetch failure, which run_editorial_discovery() already isolates
internally) is caught in _run_tick_body() itself, logged as an explicit
FAILED line, and never prevents issuer work already completed above,
the reconciliation pass below, or the worker-status/tick-completion
write at the end of this same tick. The existing manual
`python -m scripts.run_daily_news_discovery --editorial-only` command
is completely untouched by this addition and remains available for
admin/debug use.
"""
from __future__ import annotations

import dataclasses
import signal
import sys
import time
from contextlib import contextmanager
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Iterator

import psycopg

from src.config.settings import Settings, get_settings
from src.data_access import backend_factory
from src.data_access.daily_news import (
    daily_news_backend,
    daily_news_pipeline,
    editorial_pipeline,
    filing_signal_bridge,
    jp_kr_sources,
    market_news_sources,
)
from src.data_access.daily_news.daily_news_backend import (
    DailyNewsScanStatusRepositoryProtocol,
    PostgresDailyNewsScanStatusRepository,
)
from src.data_access.daily_news import dart_structured_fields
from src.data_access.daily_news import issuer_news_page
from src.data_access.daily_news.feed_registry import DailyNewsFeedSource, PILOT_FEEDS
from src.data_access.state_db.daily_news_scan_status_repository import (
    WORKER_STATUS_KEY,
    DailyNewsFeedScanStatus,
    DailyNewsSourceScanStatus,
    DailyNewsWorkerStatus,
)

_MIN_INTERVAL_SECONDS = 60  # defense-in-depth floor, regardless of a misconfigured tiny interval value

# Advisory lock IDs are reserved per worker role in this codebase — this
# constant is reserved for the Daily News worker only; any future worker
# sharing the same Postgres instance must choose its own distinct value.
_DAILY_NEWS_WORKER_ADVISORY_LOCK_KEY = 0x454556414E455753


class WorkerConfigurationError(Exception):
    """Raised at startup for a sanitized, fatal configuration problem —
    never a raw exception, DSN, or credential."""


_shutdown_requested = False


def _handle_shutdown_signal(signum: int, frame: object) -> None:
    global _shutdown_requested
    _shutdown_requested = True


def _install_signal_handlers() -> None:
    signal.signal(signal.SIGTERM, _handle_shutdown_signal)
    signal.signal(signal.SIGINT, _handle_shutdown_signal)


def _build_worker_settings(ambient: Settings) -> Settings:
    """Constructs the one explicit Settings object every tick this worker
    performs actually uses — never the ambient `ambient` object directly.
    Live mode requires db_backend == "postgres" exactly; "json" and
    "sqlite" are both rejected here with a sanitized error (SQLite is
    still usable for direct, local tick-level tests that call
    run_one_tick()/run_discovery() without ever going through this
    function — see module docstring)."""
    backend = ambient.daily_news_worker_db_backend
    if backend != "postgres":
        raise WorkerConfigurationError(
            'EDGE_DAILY_NEWS_WORKER_DB_BACKEND must be exactly "postgres" for live Daily News '
            f"worker mode (got {backend!r}). JSON and SQLite are not supported for a live, "
            "continuously-scheduled deployment of this worker."
        )
    if not ambient.daily_news_worker_state_db_url:
        raise WorkerConfigurationError(
            "EDGE_DAILY_NEWS_WORKER_STATE_DB_URL is required when EDGE_DAILY_NEWS_WORKER_DB_BACKEND=postgres."
        )
    return dataclasses.replace(
        ambient,
        db_backend=backend,
        state_db_url=ambient.daily_news_worker_state_db_url,
    )


@contextmanager
def _advisory_lock(conn: psycopg.Connection) -> Iterator[bool]:
    """Yields True if the worker-level advisory lock was acquired (caller
    should proceed), False if another process already holds it (caller
    should skip this tick entirely) — never blocks waiting for it.
    Released explicitly in a finally block; a crashed or disconnected
    holder's session-level lock is released automatically by Postgres, so
    no stale-lock cleanup is ever needed."""
    row = conn.execute(
        "SELECT pg_try_advisory_lock(%s) AS acquired", (_DAILY_NEWS_WORKER_ADVISORY_LOCK_KEY,),
    ).fetchone()
    conn.commit()
    if not row["acquired"]:
        yield False
        return
    try:
        yield True
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (_DAILY_NEWS_WORKER_ADVISORY_LOCK_KEY,))
        conn.commit()


def _lock_connection(scan_status_repository: DailyNewsScanStatusRepositoryProtocol) -> psycopg.Connection | None:
    """Returns the underlying psycopg connection when the scan-status
    repository is Postgres-backed, else None. SQLite-backed repositories
    (direct tick-level tests only — never a live worker) skip advisory
    locking entirely: pg_try_advisory_lock has no SQLite equivalent, and
    a single-process, single-connection test needs no concurrency
    guard."""
    if isinstance(scan_status_repository, PostgresDailyNewsScanStatusRepository):
        return scan_status_repository.conn
    return None


def _run_feed_tick(
    feed_source: DailyNewsFeedSource,
    worker_settings: Settings,
    repository,
    scan_status_repository: DailyNewsScanStatusRepositoryProtocol,
) -> None:
    """One feed's own discovery attempt this tick, fully isolated: an
    exception here is caught and recorded only in that feed's own status
    row, never raised to the caller. Calls run_discovery() scoped to
    exactly this one feed (feed_sources=(feed_source,)) so this file
    never needs to change run_discovery()'s own aggregate-only
    DailyNewsScanReport shape to get per-feed granularity."""
    company_name = feed_source.company_name
    # Worker observability (design/DECISIONS.md) — log-line label only;
    # DailyNewsFeedScanStatus stays keyed by company_name exactly as
    # before (see get_feed_status/upsert_feed_status below), so this adds
    # no new persistence key and changes no stored row's identity. Two
    # real sources can share one company_name today (e.g. Meta's IR and
    # newsroom feeds) — source_id is what actually disambiguates them in
    # the printed log.
    source_id = feed_source.source_id or "(no source_id)"
    started_at = datetime.now(timezone.utc).isoformat()
    previous = scan_status_repository.get_feed_status(company_name)

    previous_source = scan_status_repository.get_source_status(source_id) if source_id != "(no source_id)" else None

    try:
        report = daily_news_pipeline.run_discovery(
            worker_settings.cache_dir, feed_sources=(feed_source,), daily_news_repository=repository,
        )
    except Exception as exc:  # noqa: BLE001 — one feed's failure must never stop the others
        now = datetime.now(timezone.utc).isoformat()
        scan_status_repository.upsert_feed_status(DailyNewsFeedScanStatus(
            company_name=company_name,
            last_attempt_at=started_at,
            last_fetch_success_at=previous.last_fetch_success_at if previous else None,
            last_story_published_at=previous.last_story_published_at if previous else None,
            last_failure_code=type(exc).__name__,
            items_discovered_last_run=0,
            stories_published_last_run=0,
            updated_at=now,
            # This tick produced no DailyNewsScanReport at all — reset to
            # 0, same convention as items_discovered_last_run/
            # stories_published_last_run above (these are "_last_run"
            # counts, not "last known good" markers like the timestamps).
            items_already_seen_last_run=0,
            items_deduplicated_last_run=0,
            items_suppressed_no_url_last_run=0,
        ))
        # Daily News worker observability, Part A (design/DECISIONS.md) —
        # additive, source_id-keyed row alongside the unchanged
        # company_name-keyed write above. No FeedFetchResult exists for
        # this tick (the whole run_discovery() call itself raised), so
        # last_http_status/last_request_duration_ms stay None — never
        # guessed.
        if source_id != "(no source_id)":
            scan_status_repository.upsert_source_status(DailyNewsSourceScanStatus(
                source_id=source_id, company_name=company_name,
                last_attempt_at=started_at, last_result_at=now,
                last_fetch_success_at=previous_source.last_fetch_success_at if previous_source else None,
                last_story_published_at=previous_source.last_story_published_at if previous_source else None,
                last_failure_code=type(exc).__name__, last_http_status=None, last_request_duration_ms=None,
                items_discovered_last_run=0, stories_published_last_run=0,
                items_already_seen_last_run=0, items_deduplicated_last_run=0, items_suppressed_no_url_last_run=0,
                updated_at=now,
            ))
        print(f"{source_id} ({company_name}): tick failed ({type(exc).__name__}) — skipped.")
        return

    # A news-page source polled again inside its hourly limit made no
    # request at all (issuer_news_page): nothing to record, no status row
    # touched, so "last fetch success" never claims a fetch that did not
    # happen.
    tick_fetch = report.fetch_results.get(source_id)
    if tick_fetch is not None and tick_fetch.note == issuer_news_page.NOT_DUE:
        print(f"{source_id} ({company_name}): not due — news pages are read at most hourly.")
        return

    now = datetime.now(timezone.utc).isoformat()
    failure_code = report.source_failures.get(company_name)
    fetch_succeeded = failure_code is None
    last_story_published_at = (
        now if report.stories_published > 0 else (previous.last_story_published_at if previous else None)
    )

    scan_status_repository.upsert_feed_status(DailyNewsFeedScanStatus(
        company_name=company_name,
        last_attempt_at=started_at,
        last_fetch_success_at=now if fetch_succeeded else (previous.last_fetch_success_at if previous else None),
        last_story_published_at=last_story_published_at,
        last_failure_code=failure_code,
        items_discovered_last_run=report.items_discovered,
        stories_published_last_run=report.stories_published,
        updated_at=now,
        # Observability fix (design/DECISIONS.md, Daily News worker
        # observability workstream): these three were already computed by
        # run_discovery() into DailyNewsScanReport every tick but
        # previously discarded here — persisting them closes the gap
        # where items_discovered>0, stories_published=0 was
        # indistinguishable between "healthy idempotent rerun" and
        # "silent suppression."
        items_already_seen_last_run=report.items_already_seen,
        items_deduplicated_last_run=report.items_deduplicated,
        items_suppressed_no_url_last_run=report.items_suppressed_no_url,
    ))

    # Daily News worker observability, Part A (design/DECISIONS.md) —
    # additive, source_id-keyed row alongside the unchanged
    # company_name-keyed write above. fetch_result is this exact source's
    # own FeedFetchResult from this tick's report — already computed by
    # run_discovery(), never a second request.
    if source_id != "(no source_id)":
        fetch_result = report.fetch_results.get(source_id)
        scan_status_repository.upsert_source_status(DailyNewsSourceScanStatus(
            source_id=source_id, company_name=company_name,
            last_attempt_at=started_at, last_result_at=now,
            last_fetch_success_at=now if fetch_succeeded else (previous_source.last_fetch_success_at if previous_source else None),
            last_story_published_at=(
                now if report.stories_published > 0 else (previous_source.last_story_published_at if previous_source else None)
            ),
            last_failure_code=failure_code,
            last_http_status=fetch_result.http_status if fetch_result else None,
            last_request_duration_ms=fetch_result.duration_ms if fetch_result else None,
            items_discovered_last_run=report.items_discovered,
            stories_published_last_run=report.stories_published,
            items_already_seen_last_run=report.items_already_seen,
            items_deduplicated_last_run=report.items_deduplicated,
            items_suppressed_no_url_last_run=report.items_suppressed_no_url,
            updated_at=now,
        ))

    if fetch_succeeded:
        print(
            f"{source_id} ({company_name}): ok — items_discovered={report.items_discovered} "
            f"stories_published={report.stories_published} items_already_seen={report.items_already_seen} "
            f"items_deduplicated={report.items_deduplicated} items_suppressed_no_url={report.items_suppressed_no_url}"
        )
    else:
        print(f"{source_id} ({company_name}): fetch failed ({failure_code}).")


def _reconciliation_due(worker_status: DailyNewsWorkerStatus | None, worker_settings: Settings) -> bool:
    if worker_status is None or not worker_status.last_reconciliation_at:
        return True
    last = datetime.fromisoformat(worker_status.last_reconciliation_at)
    return datetime.now(timezone.utc) - last >= timedelta(hours=worker_settings.daily_news_reconciliation_interval_hours)


def _run_reconciliation_pass(
    worker_settings: Settings, scan_status_repository: DailyNewsScanStatusRepositoryProtocol,
) -> None:
    """Feed-health reconciliation, not a backfill: RSS/Atom feeds expose
    no lookback/date-range query, so this never re-fetches further back
    in time than the normal tick already does. It only flags a feed
    whose own `last_fetch_success_at` is older than the configured
    staleness threshold — a healthy feed that has simply published no
    new story is never flagged, since that check deliberately never
    reads `last_story_published_at`."""
    staleness_threshold = timedelta(hours=worker_settings.daily_news_reconciliation_staleness_hours)
    now = datetime.now(timezone.utc)
    for feed_source in PILOT_FEEDS:
        status = scan_status_repository.get_feed_status(feed_source.company_name)
        if status is None or not status.last_fetch_success_at:
            print(f"{feed_source.company_name}: reconciliation — no successful fetch recorded yet.")
            continue
        last_success = datetime.fromisoformat(status.last_fetch_success_at)
        if now - last_success >= staleness_threshold:
            print(
                f"{feed_source.company_name}: RECONCILIATION WARNING — no successful fetch/parse in "
                f"{worker_settings.daily_news_reconciliation_staleness_hours}+ hours "
                f"(last success: {status.last_fetch_success_at})."
            )


def _log_editorial_completion(report) -> None:
    """Editorial Daily News autonomy (design/DECISIONS.md) — one
    aggregate line, every counter read directly from `report` (never
    hardcoded), plus one sanitized line per entry in
    `report.source_failures`. `"completed with source failures"` vs.
    plain `"completed"` distinguishes a normal run that had some
    per-source trouble from one with none, without treating either as a
    whole-pipeline failure — that separate, louder case is
    `_run_editorial_tick()`'s own FAILED line below."""
    status_word = "completed with source failures" if report.source_failures else "completed"
    print(
        f"Daily News worker: editorial discovery {status_word} — "
        f"sources_polled={report.sources_polled} items_fetched={report.items_fetched} "
        f"stories_published={report.stories_published} items_stale={report.items_stale} "
        f"items_no_match={report.items_no_match} items_duplicate={report.items_duplicate} "
        f"items_already_seen={report.items_already_seen} items_capped={report.items_capped} "
        f"items_no_valid_url={report.items_no_valid_url} source_failures={len(report.source_failures)} "
        f"sources_skipped_ineligible={report.sources_skipped_ineligible}"
    )
    if report.source_failures:
        # Reuses editorial_pipeline's own already-imported registry
        # reference (editorial_pipeline.EDITORIAL_SOURCE_REGISTRY) rather
        # than importing source_registry directly in this file — this
        # worker, like daily_news_pipeline.py and the UI pages, must
        # never import source_registry.py directly (see
        # tests/test_daily_news_source_registry.py's own scope-guard
        # test for that pre-existing, unrelated architectural boundary).
        attribution_by_source_id = {
            entry.source_id: entry.attribution_label for entry in editorial_pipeline.EDITORIAL_SOURCE_REGISTRY
        }
        for source_id, failure_code in report.source_failures.items():
            attribution_label = attribution_by_source_id.get(source_id, "unknown")
            print(f"Daily News worker: editorial source failed — {source_id} ({attribution_label}): {failure_code}")


def _run_editorial_tick(worker_settings: Settings) -> None:
    """Editorial Daily News autonomy (design/DECISIONS.md) — runs
    editorial_pipeline.run_editorial_discovery() exactly once, against
    EDITORIAL_SOURCE_REGISTRY's own always-on 36 sources PLUS any gated
    market-news source explicitly present in worker_settings.daily_news_
    enabled_market_news_sources (EDGE_DAILY_NEWS_ENABLED_SOURCES — see
    market_news_sources.enabled_gated_sources()'s own docstring) PLUS
    any gated Japan/Korea source explicitly present in worker_settings.
    daily_news_enabled_jp_kr_sources (EDGE_DAILY_NEWS_ENABLED_SOURCES_JP_KR
    — a SEPARATE allow-list from the market-news one, see jp_kr_sources.
    enabled_gated_sources()'s own docstring). With both allow-lists
    empty (the default), both enabled_gated_sources() calls return an
    empty tuple and this call is byte-identical to the pre-existing
    "pass no source_entries override" behavior — zero change for every
    one of the 36 always-on sources, zero fetch/match/persist for any
    gated source in either expansion. The editorial repository is
    constructed explicitly from `worker_settings` — the same worker-
    scoped Settings object (db_backend="postgres" in live mode, forced
    by _build_worker_settings()) already used for the issuer repository
    two lines above this function's own call site — never the
    function's own optional default, which would silently fall back to
    a local JSON cache file instead of the shared production database.
    Per-source fetch/parse failures are already isolated inside
    run_editorial_discovery() itself (recorded in its own
    source_failures dict, never raised); this function adds no
    additional isolation of its own, only the correctly-scoped
    repository wiring and the log line. An unexpected exception here
    (anything other than an already-isolated per-source failure) is
    caught one level up, by this function's own caller in
    _run_tick_body(), never here — see that call site's own comment for
    why."""
    editorial_repository = daily_news_backend.get_editorial_story_repository(worker_settings)
    source_entries = (
        editorial_pipeline.EDITORIAL_SOURCE_REGISTRY
        + market_news_sources.enabled_gated_sources(worker_settings)
        + jp_kr_sources.enabled_gated_sources(worker_settings)
    )
    report = editorial_pipeline.run_editorial_discovery(
        worker_settings.cache_dir, source_entries=source_entries, editorial_repository=editorial_repository,
    )
    _log_editorial_completion(report)
    # After editorial discovery, so a filing projected this tick is
    # deduped against the news already persisted in it.
    _run_filing_signal_projection(worker_settings)


#: Filing venues the bridge projects from, in the order their stories
#: should appear when timestamps tie.
_FILING_SIGNAL_SOURCES: tuple[str, ...] = ("SEC EDGAR", "OpenDART / DART", "EDINET")

_DART_SOURCE_NAME = "OpenDART / DART"


def _run_filing_signal_projection(worker_settings, *, now: datetime | None = None) -> None:
    """Projects recent filings into the Signals feed, behind
    EDGE_FILING_SIGNALS_ENABLED.

    OFF BY DEFAULT, and when off this function opens no connection,
    reads nothing and returns immediately — a disabled feature should
    cost nothing, not merely do nothing.

    Reads filing events and their candidates, hands them to the pure
    projection in filing_signal_bridge, and upserts the result into the
    same editorial store the news feed uses. Story ids are
    deterministic, so re-running a tick upserts rather than duplicates.

    Isolated like every other tick stage: an unexpected failure here is
    logged as one sanitized line and never allowed to take down the
    news discovery that already ran.

    `now` is the tick's clock, read once (the current UTC time when
    omitted). It sets both the lookback cutoff and the projection's
    retrieved_at, which the document hold measures its 48 hours
    against; tests pass a fixed one so they do not depend on the date
    they run."""
    if not worker_settings.filing_signals_enabled:
        return
    now = now or datetime.now(timezone.utc)

    try:
        editorial_repository = daily_news_backend.get_editorial_story_repository(worker_settings)

        cutoff = (
            now - timedelta(days=worker_settings.filing_signals_lookback_days)
        ).date().isoformat()

        filings_with_rules: list[tuple[object, tuple[str, ...]]] = []
        documents: dict[str, filing_signal_bridge.FilingDocumentContext] = {}
        # Built from EVERY dividend filing in the store, deliberately
        # outside the lookback window below: a dividend is compared
        # against the issuer's PREVIOUS one, and that is precisely the
        # filing a recent-window filter removes.
        dividend_entries: list[tuple[str, str, int]] = []
        for source in _FILING_SIGNAL_SOURCES:
            filing_repository = backend_factory.get_filing_event_repository(worker_settings, source)
            candidate_repository = backend_factory.get_candidate_repository(worker_settings, source)
            candidates_by_key = {
                (c.filing.corp_code, c.filing.rcept_no): c
                for c in candidate_repository.load_candidates().values()
            }
            for filing in filing_repository.load_filing_events():
                candidate = candidates_by_key.get((filing.corp_code, filing.rcept_no))
                if source == _DART_SOURCE_NAME and candidate is not None:
                    entry = filing_signal_bridge.dividend_entry_for(filing, candidate)
                    if entry is not None:
                        dividend_entries.append(entry)
                if (filing.filed_at or filing.rcept_dt or "") < cutoff:
                    continue
                matched_rules = tuple(candidate.matched_rules) if candidate else ()
                filings_with_rules.append((filing, matched_rules))
                if candidate is not None:
                    documents[filing_signal_bridge.story_id_for(filing)] = (
                        filing_signal_bridge.document_context_for(filing, candidate)
                    )

        projection = filing_signal_bridge.project_filing_signals_with_report(
            tuple(filings_with_rules),
            retrieved_at=now.isoformat(),
            documents_by_story_id=documents,
            dividend_history=dart_structured_fields.build_dividend_history(dividend_entries),
        )
        stories = projection.stories
        # Which stories are new this tick, read before the insert: a
        # filing published without its document is logged once, when it
        # is published, not on every later tick that re-projects it.
        existing_ids = set(editorial_repository.load_stories()) if projection.published_without_document else set()
        if stories:
            editorial_repository.upsert_new_stories(list(stories))
        held = Counter(projection.withheld.values())
        if held:
            print(
                f"Daily News worker: filing signals held={sum(held.values())} — "
                + "; ".join(f"{n} {reason}" for reason, n in sorted(held.items()))
            )
        for story_id, reason in sorted(projection.published_without_document.items()):
            if story_id not in existing_ids:
                print(f"Daily News worker: filing published with fallback headline — {story_id} ({reason})")
        tiers = Counter(s.materiality_tier.value for s in stories if s.materiality_tier)
        print(
            f"Daily News worker: filing signals projected — considered={len(filings_with_rules)} "
            f"projected={len(stories)} "
            + " ".join(f"{tier.replace(' ', '_').lower()}={n}" for tier, n in sorted(tiers.items()))
        )
    except Exception:  # noqa: BLE001 — never let the bridge take down a tick
        print("Daily News worker: filing-signal projection failed.")


def _run_tick_body(
    worker_settings: Settings, scan_status_repository: DailyNewsScanStatusRepositoryProtocol,
) -> None:
    started_at = datetime.now(timezone.utc).isoformat()
    worker_status = scan_status_repository.get_worker_status()
    repository = daily_news_backend.get_daily_news_repository(worker_settings)

    for feed_source in PILOT_FEEDS:
        _run_feed_tick(feed_source, worker_settings, repository, scan_status_repository)

    # Editorial Daily News autonomy (design/DECISIONS.md) — runs once,
    # second, after every issuer feed has already been attempted above,
    # inside this same acquired-lock tick. This try/except is the one
    # place an unexpected editorial-pipeline exception (as opposed to an
    # already-isolated per-source fetch failure, handled inside
    # run_editorial_discovery() itself) is caught — issuer work above is
    # already complete and persisted regardless, and reconciliation plus
    # the worker-status/tick-completion write below must still run
    # whether or not this succeeds. Never a healthy-looking silent
    # no-op: an explicit FAILED line names the exception type and states
    # plainly that only editorial coverage degraded this tick, not the
    # whole tick.
    try:
        _run_editorial_tick(worker_settings)
    except Exception as exc:  # noqa: BLE001 — editorial discovery must never abort issuer/reconciliation/tick completion
        print(
            f"Daily News worker: editorial discovery FAILED unexpectedly — {type(exc).__name__}; "
            "issuer coverage completed, editorial coverage degraded for this tick."
        )

    last_reconciliation_at = worker_status.last_reconciliation_at if worker_status else None
    if _reconciliation_due(worker_status, worker_settings):
        _run_reconciliation_pass(worker_settings, scan_status_repository)
        last_reconciliation_at = datetime.now(timezone.utc).isoformat()

    completed_at = datetime.now(timezone.utc).isoformat()
    scan_status_repository.upsert_worker_status(DailyNewsWorkerStatus(
        worker_key=WORKER_STATUS_KEY,
        last_tick_started_at=started_at,
        last_tick_completed_at=completed_at,
        last_reconciliation_at=last_reconciliation_at,
        last_failure_code=None,
        updated_at=completed_at,
    ))
    # Daily News worker observability, Part A (design/DECISIONS.md) — a
    # plain log line computed from the two timestamps just persisted
    # above; no new persisted field, no change to scheduling/sleep.
    duration_seconds = (datetime.fromisoformat(completed_at) - datetime.fromisoformat(started_at)).total_seconds()
    print(f"Daily News worker: tick completed in {duration_seconds:.1f}s (started {started_at}, completed {completed_at}).")


def run_one_tick(worker_settings: Settings, scan_status_repository: DailyNewsScanStatusRepositoryProtocol) -> None:
    """Runs exactly one tick: acquires the worker-level advisory lock when
    the scan-status repository is Postgres-backed (skip entirely, no
    mutation, if another instance already holds it), then discovers
    across every registered feed and runs the reconciliation pass if due.
    Never loops, never sleeps, never checks the shutdown flag itself —
    the only function tests should call directly; main()'s own
    while-loop is not meant to be unit-tested as a whole."""
    conn = _lock_connection(scan_status_repository)
    if conn is None:
        _run_tick_body(worker_settings, scan_status_repository)
        return

    with _advisory_lock(conn) as acquired:
        if not acquired:
            print("Daily News worker: skipped this tick — lock held by another instance.")
            return
        _run_tick_body(worker_settings, scan_status_repository)


def _sleep_in_chunks(total_seconds: int, chunk_seconds: int = 5) -> None:
    """Sleeps in small increments so a shutdown signal is noticed
    promptly rather than only after the full interval elapses."""
    elapsed = 0
    while elapsed < total_seconds and not _shutdown_requested:
        time.sleep(min(chunk_seconds, total_seconds - elapsed))
        elapsed += chunk_seconds


def main(argv: list[str] | None = None) -> int:
    _install_signal_handlers()
    ambient = get_settings()

    if not ambient.daily_news_live_scan_enabled:
        print("EDGE_DAILY_NEWS_LIVE_SCAN_ENABLED is not enabled — nothing to do. Exiting.")
        return 0

    try:
        worker_settings = _build_worker_settings(ambient)
    except WorkerConfigurationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    try:
        scan_status_repository = daily_news_backend.get_daily_news_scan_status_repository(worker_settings)
    except Exception as exc:  # noqa: BLE001 — never leak a raw connection/config error
        print(f"ERROR: could not construct the Daily News scan-status repository ({type(exc).__name__}).", file=sys.stderr)
        return 1

    interval_seconds = max(_MIN_INTERVAL_SECONDS, ambient.daily_news_scan_interval_minutes * 60)
    print(
        f"Daily News worker starting — backend={worker_settings.db_backend} "
        f"interval_minutes={ambient.daily_news_scan_interval_minutes}"
    )

    while not _shutdown_requested:
        try:
            run_one_tick(worker_settings, scan_status_repository)
        except Exception as exc:  # noqa: BLE001 — a tick failure must never kill future ticks
            print(f"Daily News worker: tick failed unexpectedly ({type(exc).__name__}) — will retry next interval.")
        if _shutdown_requested:
            break
        _sleep_in_chunks(interval_seconds)

    print("Daily News worker shutting down (signal received).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
