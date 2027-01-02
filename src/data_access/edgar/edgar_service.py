"""SEC EDGAR pilot's wiring layer — mirrors
src/data_access/dart/radar_service.py's shape and reasoning exactly
(kept as a separate module from the DART one, not merged, so each
source has its own independent readiness check and client/provider
construction — see that module's own docstring for why).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.config.settings import Settings
from src.config.tracked_companies import TrackedCompany, get_tracked_companies_for_source, with_resolved_ciks
from src.data_access import backend_factory
from src.data_access.dart.candidate_store import CandidatePersistence
from src.data_access.edgar import cik_resolver, edgar_pipeline, scan_service
from src.data_access.edgar.client import EdgarClient
from src.models.models import CandidateSignal

_EDGAR_SOURCE = "SEC EDGAR"


@dataclass(frozen=True)
class EdgarReadiness:
    user_agent_configured: bool
    unresolved_companies: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return self.user_agent_configured and not self.unresolved_companies


def get_edgar_companies(cache_dir: Path, settings: Settings | None = None) -> tuple[TrackedCompany, ...]:
    """`settings` is additive and optional (Durable-State Phase 2B;
    extended to Postgres in Phase 4M-0) — see backend_factory.py's
    module docstring. Omitted, behavior is unchanged (reads the on-disk
    edgar_ciks.json cache via cik_resolver directly). Supplied with
    `settings.db_backend` of `"sqlite"` or `"postgres"`, reads the
    matching backend-specific identifier repository instead — a
    read-only lookup either way, never a live resolution; this function
    itself never calls cik_resolver.resolve_and_cache()."""
    backend = (settings.db_backend or "json").strip().lower() if settings is not None else "json"
    use_repository_backend = backend in ("sqlite", "postgres")
    if use_repository_backend:
        records = backend_factory.get_identifier_repository(settings, _EDGAR_SOURCE).load_identifiers()
        resolved = {ticker: record.identifier for ticker, record in records.items()}
    else:
        resolved = {ticker: record.cik for ticker, record in cik_resolver.load_cached_ciks(cache_dir).items()}
    return with_resolved_ciks(get_tracked_companies_for_source(_EDGAR_SOURCE), resolved)


def edgar_readiness(settings: Settings) -> EdgarReadiness:
    """Never raises and never makes a network call — a page-load-time
    check only, so a missing User-Agent or an unresolved company shows a
    clear empty state instead of a crash or a silent demo fallback."""
    companies = get_edgar_companies(settings.cache_dir, settings)
    unresolved = tuple(c.name for c in companies if not c.corp_code)
    return EdgarReadiness(
        user_agent_configured=bool(settings.edgar_user_agent),
        unresolved_companies=unresolved,
    )


def _client(settings: Settings) -> EdgarClient:
    return EdgarClient(settings.edgar_user_agent)



def _effective_publication_control(settings: Settings, supplied: bool | None) -> bool:
    """The control value a publishing-capable pipeline should receive.

    Ordered so the cheapest and most restrictive check comes first: when
    the deployment setting is off, publication is impossible whatever the
    control says, so there is no reason to open a connection to ask.
    That keeps a disabled feature from paying a per-tick database cost --
    and from widening the blast radius of a database problem into a code
    path that cannot publish anyway.

    A supplied value is honoured only when the setting is on, and only
    exists so tests can inject a control state without a database. It can
    never widen permission past the setting."""
    if not settings.edgar_auto_publish_enabled:
        return False
    if supplied is not None:
        return bool(supplied)
    return resolve_publication_control_enabled(settings)


def resolve_publication_control_enabled(settings: Settings) -> bool:
    """The database-backed EDGAR publication control, read fresh.

    Every EDGAR entry point that can reach a publishing-capable pipeline
    resolves the control through here, so there is exactly ONE place a
    database problem could be mistaken for permission -- and here it
    cannot be. A missing table, absent row, malformed value, unsupported
    backend, unreachable database or repository error all return False.

    Called per invocation, never cached. The Radar worker calls run_scan
    once per tick, so `python -m scripts.edgar_publication_control --off`
    takes effect on the very next tick with no restart or redeploy."""
    from src.data_access import backend_factory

    repository = None
    try:
        repository = backend_factory.get_edgar_publication_control_repository(settings)
        return bool(repository.is_publication_enabled())
    except Exception:  # noqa: BLE001 - a control that cannot be read is a control that is off
        return False
    finally:
        # The factory opened this connection, so this function owns it.
        # Closing in `finally` covers every outcome -- enabled, absent
        # row, missing table, malformed value, unsupported backend, a
        # factory that raised before returning (repository stays None),
        # and any unexpected error. Without this the worker would leak
        # one connection per tick, idle-in-transaction on Postgres.
        if repository is not None:
            try:
                repository.close()
            except Exception:  # noqa: BLE001 - cleanup never changes the answer
                pass


def run_scan(
    settings: Settings,
    lookback_days: int = scan_service.DEFAULT_LOOKBACK_DAYS,
    max_candidates: int = edgar_pipeline.DEFAULT_MAX_CANDIDATES_PER_SCAN,
    candidate_repository: CandidatePersistence | None = None,
    # None means "resolve the database control here". A caller may pass
    # an explicit bool ONLY to narrow it further in a test; there is no
    # value a caller can pass that publishes without the real control
    # having been read, because False is the fallback everywhere below.
    publication_control_enabled: bool | None = None,
) -> edgar_pipeline.ScanReport:
    """`candidate_repository` (Durable-State Phase 4A) is additive and
    optional, threaded straight through to edgar_pipeline.run_pipeline's
    own parameter of the same name. Omitted — every real caller this
    phase, including scripts/run_scan.py's default invocation — behavior
    is byte-for-byte identical to before: today's JSON candidate_store.py
    path. Supplied — synthetic/local tests only, never a real service
    entry point in production this phase — every candidate-store touch
    inside this one call routes through the given collaborator instead.
    See edgar_pipeline.run_pipeline's own docstring for the full
    single-backend-atomicity contract this inherits unchanged.

    Durable-State Phase 4M-0: `settings` is now passed through to
    get_edgar_companies() (previously omitted here), so a `"sqlite"`/
    `"postgres"` `db_backend` resolves identifiers from that backend's
    own identifier repository instead of always the on-disk JSON cache.
    This is a no-op for every existing caller: `(settings.db_backend or
    "json")` already defaults to `"json"`, the exact branch this
    function always took before. `auto_publish_enabled` is unchanged and
    still reads `settings.edgar_auto_publish_enabled` directly — a
    separate, pre-existing feature this phase does not alter. Any
    caller that must guarantee this scan can never autonomously publish
    (scripts/radar_worker.py does) is responsible for passing a
    `settings` object with `edgar_auto_publish_enabled=False` forced —
    see that script's own docstring for why.

    `filing_candidate_shadow_enabled` (Daily News Filing-Event Shadow
    Adapter, Batch 2b) is read straight from `settings.
    edgar_filing_candidate_shadow_enabled` and threaded through
    unchanged, same convention as `auto_publish_enabled` above — never a
    separate parameter of this function, always the ambient settings
    value, disabled by default. `six_k_document_map_enabled` (FPI F1)
    follows the same convention from `settings.
    edgar_6k_document_map_enabled`, and so does FPI F2's classifier from
    `settings.edgar_6k_classifier_shadow_enabled`; only with both on is
    the classifier's database repository opened, here, and closed when
    the scan returns."""
    companies = get_edgar_companies(settings.cache_dir, settings)
    classifier_enabled = bool(getattr(settings, "edgar_6k_classifier_shadow_enabled", False))
    classification_repository, classification_problem = (
        _open_six_k_classification_repository(settings)
        if classifier_enabled and settings.edgar_6k_document_map_enabled
        else (None, None)
    )
    try:
        return edgar_pipeline.run_pipeline(
            _client(settings), list(companies), settings.cache_dir,
            lookback_days=lookback_days, max_candidates_to_process=max_candidates,
            candidate_repository=candidate_repository,
            auto_publish_enabled=settings.edgar_auto_publish_enabled,
            publication_control_enabled=_effective_publication_control(
                settings, publication_control_enabled,
            ),
            filing_candidate_shadow_enabled=settings.edgar_filing_candidate_shadow_enabled,
            six_k_document_map_enabled=settings.edgar_6k_document_map_enabled,
            six_k_classifier_shadow_enabled=classifier_enabled,
            six_k_classification_repository=classification_repository,
            six_k_classification_repository_problem=classification_problem,
        )
    finally:
        if classification_repository is not None:
            try:
                classification_repository.close()
            except Exception:  # noqa: BLE001 - cleanup never changes the scan's outcome
                pass


def _open_six_k_classification_repository(settings: Settings):
    """FPI F2: (repository, None), or (None, the class name of the reason
    it could not be opened) — e.g. BackendConfigurationError on the JSON
    backend. Opened only when the classifier shadow flag is on, so with
    the flag off the scan opens no database connection for it."""
    from src.data_access import backend_factory

    try:
        return backend_factory.get_six_k_classification_repository(settings), None
    except Exception as exc:  # noqa: BLE001 - reported by class name; the scan goes on
        return None, type(exc).__name__


def process_candidate_now(
    settings: Settings, candidate_id: str, candidate_repository: CandidatePersistence | None = None,
    publication_control_enabled: bool | None = None,
) -> CandidateSignal | None:
    """`candidate_repository` (Durable-State Phase 4A) — same additive,
    optional, synthetic/local-test-only seam as run_scan above."""
    return edgar_pipeline.process_single_candidate(
        _client(settings), candidate_id, settings.cache_dir,
        candidate_repository=candidate_repository,
        auto_publish_enabled=settings.edgar_auto_publish_enabled,
        publication_control_enabled=_effective_publication_control(
            settings, publication_control_enabled,
        ),
    )
