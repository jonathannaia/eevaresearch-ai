"""App-wide configuration for the foundation build.

Phase 1 needs no environment variables to run — everything is demo data
read from data/seed/. The settings that exist are here so Phase 2 has a
single, already-wired place to add real configuration (data mode, provider
keys) without touching UI code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

APP_VERSION = "0.1.0-foundation"
APP_NAME = "EevaResearch AI"

# Private-beta access foundation, Phase 1 (configuration + gating only — see
# design/DECISIONS.md; no Google/OIDC login is implemented yet). Defaults
# preserve today's fully-open local-dev behavior: absent, blank, or an
# unrecognized value always resolves to disabled/empty, never enabled.
_PRIVATE_BETA_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def _parse_beta_auth_enabled(var_name: str) -> bool:
    return (os.getenv(var_name) or "").strip().lower() in _PRIVATE_BETA_TRUE_VALUES


def _parse_positive_int(var_name: str, *, default: int) -> int:
    """A strictly positive integer, or `default`. Unset, blank,
    non-numeric, zero and negative all resolve to the default rather
    than raising at import time — a malformed deployment variable must
    not stop the app from starting, and must not silently become a
    value that changes behaviour (a 0- or negative-day trial would be a
    denial wearing a grant's clothes)."""
    raw = (os.getenv(var_name) or "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def _parse_beta_allowed_emails(var_name: str) -> frozenset[str]:
    raw = os.getenv(var_name) or ""
    return frozenset(email for email in (part.strip().lower() for part in raw.split(",")) if email)


def _parse_source_id_allowlist(var_name: str) -> frozenset[str]:
    """Same shape as _parse_beta_allowed_emails above (comma-separated,
    stripped, lowercased, empty/blank entries dropped) — reused for a
    different allow-list: Daily News gated market-news source_ids (see
    source_registry.GATED_MARKET_NEWS_SOURCE_REGISTRY). Absent/blank env
    var -> empty frozenset -> every gated source stays dormant, matching
    every other allow-list on this class."""
    raw = os.getenv(var_name) or ""
    return frozenset(source_id for source_id in (part.strip().lower() for part in raw.split(",")) if source_id)


@dataclass(frozen=True)
class Settings:
    app_version: str = APP_VERSION
    app_name: str = APP_NAME
    # Always "demo" in this phase — no live data mode exists yet. Kept as a
    # field (not a hardcoded string in the UI) so Phase 2 can introduce a
    # real "live" mode without a UI rewrite.
    data_mode: str = field(default_factory=lambda: os.getenv("EDGE_DATA_MODE", "demo"))
    seed_data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data" / "seed")
    # Korea DART radar pilot — narrowly scoped, not a general "live mode"
    # switch (see design/DECISIONS.md). None means unconfigured; callers
    # must show a clear missing-key state rather than guessing or crashing.
    dart_api_key: str | None = field(default_factory=lambda: os.getenv("EDGE_DART_API_KEY") or None)
    translation_api_key: str | None = field(default_factory=lambda: os.getenv("EDGE_TRANSLATION_API_KEY") or None)
    # SEC EDGAR radar pilot — not a secret (EDGAR needs no API key at all),
    # but still a required, non-empty identifying contact string per SEC's
    # own access policy. None means unconfigured; callers must fail closed
    # with a typed config error rather than sending an unidentified request
    # EDGAR would reject anyway. Never logged/printed/exposed — only ever
    # checked for presence (see edgar_service.edgar_readiness).
    edgar_user_agent: str | None = field(default_factory=lambda: os.getenv("EDGE_EDGAR_USER_AGENT") or None)
    # EDINET (Japan) radar pilot — planning Gate 1, fixture-only. This
    # gate never reads/validates the real value beyond presence-checking
    # (see edinet_service.edinet_readiness); no live request uses it yet.
    # Exactly one env var, no competing aliases, per the Gate 1 brief.
    edinet_subscription_key: str | None = field(default_factory=lambda: os.getenv("EDGE_EDINET_SUBSCRIPTION_KEY") or None)
    # Dead man's switch ping URLs, one per filing source (Healthchecks.io
    # or any service with the same shape). The radar worker pings a
    # source's URL after each scan that genuinely advanced
    # last_successful_at, and POSTs <url>/fail when that source rejects
    # our credential.
    #
    # These are SECRETS in the sense that matters: anyone holding one can
    # ping the check and keep it green, which is precisely the failure
    # this is meant to catch. They are never logged, printed or included
    # in an error message — see src/data_access/healthcheck_ping.py.
    #
    # Unset means "no check configured for this source", which is a
    # normal state (local runs, the web service, a source being
    # onboarded) and never an error.
    healthcheck_url_edgar: str | None = field(default_factory=lambda: os.getenv("EDGE_HEALTHCHECK_URL_EDGAR") or None)
    healthcheck_url_dart: str | None = field(default_factory=lambda: os.getenv("EDGE_HEALTHCHECK_URL_DART") or None)
    healthcheck_url_edinet: str | None = field(default_factory=lambda: os.getenv("EDGE_HEALTHCHECK_URL_EDINET") or None)
    # EDINET Extraordinary Report shadow-observation workstream (design/
    # DECISIONS.md) — the master switch for src/data_access/edinet/
    # material_event_shadow.py's own evaluator, threaded through
    # edinet_service.run_scan()/edinet_pipeline.run_pipeline(). Disabled
    # by default, same "unset/blank/unrecognized -> disabled" parsing as
    # every other flag on this class. Even when enabled, this flag can
    # never create, persist, or display a CandidateSignal — the shadow
    # evaluator it gates is structurally read-only (see that module's own
    # docstring); it only adds a bounded, capped log line to the Radar
    # worker's own stdout.
    edinet_material_event_lexicon_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDINET_MATERIAL_EVENT_LEXICON_ENABLED")
    )
    # EDGAR issuer-discovery preview harness (Phase B — dormant, design/
    # DECISIONS.md). Disabled by default, same "unset/blank/unrecognized ->
    # disabled" parsing as private_beta_auth_enabled/remote_cache_enabled
    # below. Nothing in the app reads this yet — src/data_access/edgar/
    # discovery_service.py takes `discovery_enabled` as a plain bool
    # argument rather than importing Settings itself (keeping that module
    # dependency-free), so this flag has no call site in this phase; it
    # exists so a future, separately-approved wiring step has a ready,
    # already-fail-closed-by-default gate to read.
    edgar_discovery_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDGAR_DISCOVERY_ENABLED"))
    # Citrini-style Theme research workspace vertical slice (design/
    # DECISIONS.md) — a dedicated off switch for the hidden, internal-
    # only src/ui/pages/theme_workspace.py page, on top of that page
    # already being absent from every nav list/command palette and
    # behind the existing app-wide private-beta login gate. Disabled by
    # default, same "unset/blank/unrecognized -> disabled" parsing as
    # every other flag on this class.
    theme_workspace_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_THEME_WORKSPACE_ENABLED"))
    # Reader-facing data-integrity pass (design/DECISIONS.md) — same
    # hidden-but-reachable-by-URL exposure theme_workspace_enabled above
    # already closes for the Constraint Research Workspace: Research
    # Cases and Daily News Admin are real-data operator/invited-tester
    # tooling, not a general reader surface, but previously had no gate
    # beyond "absent from nav." Disabled by default, same parsing as
    # every other flag on this class.
    research_cases_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_RESEARCH_CASES_ENABLED"))
    daily_news_admin_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_DAILY_NEWS_ADMIN_ENABLED"))
    # Autonomous Theme candidate detection (design/DECISIONS.md) — the
    # master switch for scripts/radar_worker.py's own
    # _run_theme_candidate_detection_step. Disabled by default, same
    # "unset/blank/unrecognized -> disabled" parsing as every other flag
    # on this class. Read only by the worker (via worker_settings, which
    # carries this field through unchanged from the ambient Settings —
    # see _build_worker_settings's own dataclasses.replace call), never
    # by the Streamlit dashboard.
    theme_candidate_detection_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_THEME_CANDIDATE_DETECTION_ENABLED")
    )
    # Autonomous Theme candidate detection, Phase 2 (design/DECISIONS.md)
    # — the master switch for scripts/radar_worker.py's own
    # _run_theme_auto_publish_step. Disabled by default, same "unset/
    # blank/unrecognized -> disabled" parsing as every other flag on
    # this class. Read only by the worker (via worker_settings, which
    # carries this field through unchanged), never by the Streamlit
    # dashboard. Even when enabled, a theme only ever auto-publishes
    # once every deterministic gate in src.logic.theme_auto_publish
    # passes — this flag alone never publishes anything by itself.
    theme_auto_publish_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_THEME_AUTO_PUBLISH_ENABLED")
    )
    # Durable-State Phase 4M-0 (design/DECISIONS.md) — the master switch
    # for the standalone continuous worker (scripts/radar_worker.py)
    # only. Disabled by default, same "unset/blank/unrecognized ->
    # disabled" parsing as every other flag on this class. The Streamlit
    # dashboard never reads this to decide whether to scan — it never
    # scans on page render regardless of this value; only the worker
    # process's own startup checks it.
    radar_live_scan_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_RADAR_LIVE_SCAN_ENABLED"))
    # Provider-scoping safety control for scripts/radar_worker.py (design/
    # DECISIONS.md) — a comma-separated subset of "edgar", "dart", "edinet"
    # letting an operator narrow one worker tick to fewer than all three
    # providers, without touching radar_live_scan_enabled above or any
    # provider's own scan/pipeline code. Deliberately NOT the usual
    # `os.getenv(name) or None` pattern every other optional string field
    # on this class uses — that idiom would silently collapse an
    # explicitly-set-but-blank value ("") into the same None this field
    # returns for a genuinely absent variable, and the two must stay
    # distinguishable: absent means "scan all three" (radar_worker.py's
    # own _resolve_active_providers()), while an explicit blank/
    # whitespace-only value is a real, fail-closed configuration error —
    # an operator who explicitly set this variable to nothing almost
    # certainly meant to restrict scanning, not run it unrestricted.
    # This field itself performs no validation at all — it only
    # preserves the raw presence/value distinction; every parsing and
    # validation rule lives in radar_worker.py's own
    # _resolve_active_providers(), the same separation of concerns
    # db_backend/_build_worker_settings() already established.
    radar_live_scan_providers: str | None = field(
        default_factory=lambda: os.environ.get("EDGE_RADAR_LIVE_SCAN_PROVIDERS")
    )
    # Conservative default (hourly) — this pilot's tracked-issuer universe
    # (25 EDGAR + 2 DART + 5 EDINET) does not need sub-hourly polling, and
    # EDGAR's own existing client-side throttle (0.5s/request minimum
    # interval, src/data_access/edgar/client.py) already bounds per-scan
    # request volume independently of this setting.
    radar_scan_interval_minutes: int = field(
        default_factory=lambda: int(os.getenv("EDGE_RADAR_SCAN_INTERVAL_MINUTES") or "60")
    )
    # Conservative autonomous-publication gate for the narrow, evidence-complete
    # EDGAR policy path. Disabled unless explicitly enabled in the deployment
    # environment; this field only parses the flag and never performs I/O.
    edgar_auto_publish_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDGAR_AUTO_PUBLISH_ENABLED")
    )
    # Daily News Filing-Event Shadow Adapter, Batch 2b — three separate,
    # per-source master switches, one per filing pipeline, reusing the
    # exact same wiring shape edinet_material_event_lexicon_enabled above
    # already established (settings flag -> service optional kwarg ->
    # pipeline optional kwarg -> in-memory evaluation right after
    # scan_result = scan_service.scan(...) -> additive, defaulted
    # ScanReport fields). Disabled by default, same "unset/blank/
    # unrecognized -> disabled" parsing as every other flag on this
    # class. Even when enabled, the shadow step each flag gates is
    # structurally read-only: it evaluates
    # src.data_access.daily_news.{edgar,dart,edinet}_filing_candidate_
    # adapter's own pure mapping functions against scan_result.
    # new_filing_events (already in memory from the scan_service.scan()
    # call above — no new fetch) and returns the result only on that
    # pipeline's own ScanReport, in memory — it never creates, persists,
    # or displays anything, and never touches Radar's own candidate
    # detection/persistence/eligibility/processing/translation. This is
    # a genuinely separate, independent feature from
    # edinet_material_event_lexicon_enabled above (EDINET's own
    # Extraordinary Report shadow observation) — edinet_filing_candidate_
    # shadow_enabled below controls a second, distinct EDINET shadow
    # block, not a replacement for the first.
    edgar_filing_candidate_shadow_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDGAR_FILING_CANDIDATE_SHADOW_ENABLED")
    )
    dart_filing_candidate_shadow_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_DART_FILING_CANDIDATE_SHADOW_ENABLED")
    )
    edinet_filing_candidate_shadow_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDINET_FILING_CANDIDATE_SHADOW_ENABLED")
    )
    # FPI F1 (design/research/fpi-coverage.md, section 8): the Form 6-K
    # document map. Off by default; with it off, the EDGAR scan makes no
    # extra request and writes no extra file. On, edgar_pipeline maps each
    # new 6-K's content documents after the scan and stores the map only
    # (src/data_access/edgar/six_k_document_map_step.py).
    edgar_6k_document_map_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED")
    )
    # FPI F2 (fpi-coverage.md, section 8): the 6-K content classifier in
    # shadow mode. Off by default. On, and only with the document map flag
    # above also on, edgar_pipeline classifies each announcement of the
    # maps F1 stored and writes the classes to the database
    # (edgar_6k_filings / edgar_6k_announcements). It makes no SEC request
    # of its own and publishes nothing.
    edgar_6k_classifier_shadow_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED")
    )
    # Taiwan T1 (design/research/taiwan-coverage.md, section 9): the
    # read-only TWSE/TPEx OpenAPI client in src/data_access/taiwan_openapi/.
    # Off by default, and with it off the client makes no request at all.
    # Its only caller is scripts/twse_tpex_openapi_dry_run.py; nothing in a
    # worker or a page reads it, and nothing is stored.
    twse_tpex_openapi_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_TWSE_TPEX_OPENAPI_ENABLED")
    )
    # Gated market-news source expansion (design/DECISIONS.md) — the
    # single allow-list gate for src.data_access.daily_news.
    # source_registry.GATED_MARKET_NEWS_SOURCE_REGISTRY (currently:
    # Light Reading, source_id "light-reading-rss"). Comma-separated
    # source_ids; absent/blank -> empty frozenset -> every gated source
    # stays completely dormant (see market_news_sources.
    # enabled_gated_sources() — zero entries means the real worker never
    # fetches, matches, classifies, or persists anything for that
    # source). This is also, deliberately, the one and only "production-
    # ready switch" for turning a specific gated source's real
    # persistence on — there is no separate master boolean, since a
    # per-source allow-list already satisfies "off by default, on only
    # for exactly the source(s) named." Does not affect any of the 36
    # sources in EDITORIAL_SOURCE_REGISTRY, which remain unconditionally
    # polled exactly as before this flag existed.
    daily_news_enabled_market_news_sources: frozenset[str] = field(
        default_factory=lambda: _parse_source_id_allowlist("EDGE_DAILY_NEWS_ENABLED_SOURCES")
    )
    # Gated Japan/Korea source expansion (design/DECISIONS.md) — the
    # allow-list gate for src.data_access.daily_news.source_registry.
    # GATED_JP_KR_SOURCE_REGISTRY (currently: japan-times-business-rss,
    # businesskorea-industries-rss, businesskorea-science-tech-rss).
    # Deliberately a SEPARATE env var/field from daily_news_enabled_
    # market_news_sources above — same shape and parser, but its own
    # allow-list, so this expansion and the market-news one can each be
    # reverted or extended independently. Comma-separated source_ids;
    # absent/blank -> empty frozenset -> every gated JP/KR source stays
    # completely dormant. Does not affect any of the 36 sources in
    # EDITORIAL_SOURCE_REGISTRY (including the 8 JP/KR sources already
    # there), which remain unconditionally polled exactly as before.
    daily_news_enabled_jp_kr_sources: frozenset[str] = field(
        default_factory=lambda: _parse_source_id_allowlist("EDGE_DAILY_NEWS_ENABLED_SOURCES_JP_KR")
    )
    cache_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data" / "cache")
    # Durable-State Phase 1 (dormant — see src/data_access/state_db/).
    # "json" (the default, used whenever this var is unset/blank/
    # unrecognized) keeps every existing JSON-cache-backed code path
    # exactly as-is; "sqlite" is a local-development/test-only opt-in —
    # nothing in the app actually branches on this value yet, since no
    # pipeline/container wiring is part of this phase. A SQLite file is
    # NOT a hosted-durable-storage answer on its own — treat it as
    # ephemeral on Streamlit Community Cloud unless a persistent volume
    # is separately verified and explicitly approved (see
    # design/DECISIONS.md).
    db_backend: str = field(default_factory=lambda: (os.getenv("EDGE_DB_BACKEND") or "json").strip().lower())
    # Local filesystem path to the SQLite database file. Deliberately a
    # dedicated EDGE_STATE_DB_* name, not EDGE_DB_PATH — this repo's real
    # local .env already defines an unrelated, pre-"foundation rebuild"
    # EDGE_DB_PATH (see design/DECISIONS.md); this field never reads that
    # name and never will (no backward-compatible alias). None (the
    # default) means unconfigured; a caller choosing db_backend="sqlite"
    # is responsible for providing one — this field never invents a
    # default path itself, the same "None means not configured, never
    # guessed" convention every other optional Settings field follows.
    state_db_path: Path | None = field(
        default_factory=lambda: Path(os.getenv("EDGE_STATE_DB_PATH")) if os.getenv("EDGE_STATE_DB_PATH") else None
    )
    # Durable-State Phase 4B (dormant in production — see
    # src/data_access/postgres_state_db/). Same dedicated EDGE_STATE_DB_*
    # naming as state_db_path above, for the same reason. This field
    # itself still only reads the env var for presence — no parsing or
    # validation happens here, exactly like state_db_path. Real use is
    # confined to backend_factory.py's db_backend="postgres" branch,
    # which requires this to be an explicit, non-empty DSN before
    # connecting (see that module's own docstring) — and, this phase,
    # that branch is reachable only via direct backend_factory calls in
    # local, synthetic tests against a disposable local Postgres target,
    # never from get_settings()/any real service entry point, never a
    # hosted database, never a secret.
    state_db_url: str | None = field(default_factory=lambda: os.getenv("EDGE_STATE_DB_URL") or None)
    # Durable-State Phase 4M-0 — deliberately separate from db_backend/
    # state_db_url above, and read only by scripts/radar_worker.py, never
    # by get_settings()'s own ambient use in app.py/container.py. This
    # keeps a Streamlit Secrets misconfiguration from ever making the
    # *dashboard* silently start writing to a worker's database — the
    # worker's own backend/DSN pair lives in its own, separate deployment
    # environment only (see design/DECISIONS.md and
    # design/RADAR_WORKER_DEPLOYMENT.md). None means unconfigured; the
    # worker fails closed rather than guessing json/sqlite/postgres.
    radar_worker_db_backend: str | None = field(
        default_factory=lambda: (os.getenv("EDGE_RADAR_WORKER_DB_BACKEND") or "").strip().lower() or None
    )
    radar_worker_state_db_url: str | None = field(
        default_factory=lambda: os.getenv("EDGE_RADAR_WORKER_STATE_DB_URL") or None
    )
    # SQLite counterpart to radar_worker_state_db_url above — local/test
    # only (design/RADAR_WORKER_DEPLOYMENT.md): a single-host, single-
    # process worker may use this to validate the continuous-loop
    # behavior without Postgres, but it is never the recommended
    # deployed configuration for a separate dashboard+worker pair.
    radar_worker_state_db_path: Path | None = field(
        default_factory=lambda: (
            Path(os.getenv("EDGE_RADAR_WORKER_STATE_DB_PATH")) if os.getenv("EDGE_RADAR_WORKER_STATE_DB_PATH") else None
        )
    )
    # Daily News autonomous worker (design/DECISIONS.md) — the master
    # switch for the standalone continuous worker (scripts/
    # daily_news_worker.py) only, mirroring radar_live_scan_enabled's own
    # convention exactly. Disabled by default; the Streamlit dashboard
    # never reads this to decide anything.
    daily_news_live_scan_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_DAILY_NEWS_LIVE_SCAN_ENABLED")
    )
    # Deliberately separate from db_backend/state_db_url above, and read
    # only by scripts/daily_news_worker.py, never by get_settings()'s own
    # ambient use elsewhere — same isolation rationale as
    # radar_worker_db_backend/radar_worker_state_db_url. None means
    # unconfigured; the worker fails closed. Live-mode startup validation
    # (daily_news_worker._build_worker_settings) accepts "postgres" only —
    # stricter than the Radar worker, which also permits "sqlite" for a
    # deployed worker. daily_news_worker_state_db_path below exists only
    # for direct, local unit/integration-style tick tests that construct
    # their own Settings and call the tick logic without going through
    # main()'s live-mode gate at all; it is never accepted by that gate.
    daily_news_worker_db_backend: str | None = field(
        default_factory=lambda: (os.getenv("EDGE_DAILY_NEWS_WORKER_DB_BACKEND") or "").strip().lower() or None
    )
    daily_news_worker_state_db_url: str | None = field(
        default_factory=lambda: os.getenv("EDGE_DAILY_NEWS_WORKER_STATE_DB_URL") or None
    )
    daily_news_worker_state_db_path: Path | None = field(
        default_factory=lambda: (
            Path(os.getenv("EDGE_DAILY_NEWS_WORKER_STATE_DB_PATH"))
            if os.getenv("EDGE_DAILY_NEWS_WORKER_STATE_DB_PATH") else None
        )
    )
    daily_news_scan_interval_minutes: int = field(
        default_factory=lambda: int(os.getenv("EDGE_DAILY_NEWS_SCAN_INTERVAL_MINUTES") or "30")
    )
    daily_news_reconciliation_interval_hours: int = field(
        default_factory=lambda: int(os.getenv("EDGE_DAILY_NEWS_RECONCILIATION_INTERVAL_HOURS") or "24")
    )
    daily_news_reconciliation_staleness_hours: int = field(
        default_factory=lambda: int(os.getenv("EDGE_DAILY_NEWS_RECONCILIATION_STALENESS_HOURS") or "72")
    )
    # Company Discovery Phase 2 (design/DECISIONS.md) — the master switch
    # for the standalone worker (scripts/company_discovery_worker.py)
    # only, mirroring daily_news_live_scan_enabled's own convention
    # exactly. Disabled by default; no dashboard page reads this to
    # decide anything — Phase 2 has no promotion path and no live-
    # monitoring write path of any kind.
    company_discovery_live_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_COMPANY_DISCOVERY_LIVE_ENABLED")
    )
    # Deliberately separate from db_backend/state_db_url above, and read
    # only by scripts/company_discovery_worker.py and scripts/backfill_
    # company_discovery.py — never by get_settings()'s own ambient use
    # elsewhere. None means unconfigured; the worker fails closed. Live-
    # mode startup validation accepts "postgres" only, same stricter-
    # than-Radar posture as the Daily News worker.
    company_discovery_worker_db_backend: str | None = field(
        default_factory=lambda: (os.getenv("EDGE_COMPANY_DISCOVERY_WORKER_DB_BACKEND") or "").strip().lower() or None
    )
    company_discovery_worker_state_db_url: str | None = field(
        default_factory=lambda: os.getenv("EDGE_COMPANY_DISCOVERY_WORKER_STATE_DB_URL") or None
    )
    # SQLite counterpart, local/test-only — same convention as
    # daily_news_worker_state_db_path: never accepted by the worker's own
    # live-mode gate (_build_worker_settings requires "postgres" exactly),
    # exists only so a direct, local test or the admin page's own SQLite-
    # backed read path can construct Settings without a real Postgres DSN.
    company_discovery_worker_state_db_path: Path | None = field(
        default_factory=lambda: (
            Path(os.getenv("EDGE_COMPANY_DISCOVERY_WORKER_STATE_DB_PATH"))
            if os.getenv("EDGE_COMPANY_DISCOVERY_WORKER_STATE_DB_PATH") else None
        )
    )
    company_discovery_scan_interval_minutes: int = field(
        default_factory=lambda: int(os.getenv("EDGE_COMPANY_DISCOVERY_SCAN_INTERVAL_MINUTES") or "240")
    )
    company_discovery_stale_days: int = field(
        default_factory=lambda: int(os.getenv("EDGE_COMPANY_DISCOVERY_STALE_DAYS") or "180")
    )
    # Gates the hidden, read-only company_discovery_admin.py page —
    # separate from company_discovery_live_enabled (the worker's own
    # switch), same "admin visibility is its own flag" convention as
    # daily_news_admin_enabled above.
    company_discovery_admin_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_COMPANY_DISCOVERY_ADMIN_ENABLED")
    )
    # Private-beta access foundation, Phase 1 — disabled by default so every
    # existing page keeps working with no configuration at all. The
    # allowlist alone is authorization, not authentication (see
    # src/ui/beta_gate.py); no identity/sign-in exists yet this phase.
    private_beta_auth_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_PRIVATE_BETA_AUTH_ENABLED"))
    private_beta_allowed_emails: frozenset[str] = field(default_factory=lambda: _parse_beta_allowed_emails("EDGE_PRIVATE_BETA_ALLOWED_EMAILS"))
    # Admin Users v1 (design/DECISIONS.md) — owner-only access to the hidden
    # Admin -> Users page. Deliberately its own variable, not folded into
    # private_beta_allowed_emails above: being on the beta allowlist and
    # being an administrator are different authorizations. Reuses
    # _parse_beta_allowed_emails's exact comma-separated/case-insensitive/
    # fail-closed-on-empty parsing — an absent or blank EEVA_ADMIN_EMAILS
    # resolves to an empty frozenset, which is what makes admin access
    # fail closed by construction (see src/ui/ui.py's is_admin()). Named
    # EEVA_, not EDGE_, per explicit product decision — every other
    # variable in this file uses EDGE_; this one deliberately doesn't.
    admin_emails: frozenset[str] = field(default_factory=lambda: _parse_beta_allowed_emails("EEVA_ADMIN_EMAILS"))
    # Paid professional access, phase 1 — entitlement enforcement
    # (src/logic/account_access.py). OFF by default, and the default is
    # the important part: EevaResearch runs as an open beta where an
    # empty allowlist means "allow", and entitlements invert that to
    # "no row means no access". Enabling this while the entitlements
    # table is empty would lock out every existing user on the deploy
    # that applied the migration. So the order is migrate, backfill,
    # verify, then enable — and this flag is what makes those four
    # separate, reversible steps instead of one irreversible one.
    #
    # Same "unset/blank/unrecognized -> disabled" parsing as
    # private_beta_auth_enabled above. Administrators (admin_emails)
    # are allowed in regardless of this flag and regardless of the
    # entitlement store, so turning it on can never lock the operator
    # out of the page that turns it off again.
    # Filings -> Signals bridge (2026-11-24). OFF by default. With this
    # unset, filing-derived stories are never projected and the Signals
    # feed is news-only, exactly as today — so the deploy that adds the
    # bridge changes nothing and the flag can be switched off again
    # instantly if the feed looks wrong. Same "unset/blank/unrecognized
    # -> disabled" parsing as every flag above.
    filing_signals_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_FILING_SIGNALS_ENABLED")
    )
    # How far back the bridge looks on each tick. Bounded so a restart
    # cannot replay the entire filing history into the feed in one go.
    filing_signals_lookback_days: int = field(
        default_factory=lambda: _parse_positive_int("EDGE_FILING_SIGNALS_LOOKBACK_DAYS", default=7)
    )
    access_enforcement_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_ACCESS_ENFORCEMENT_ENABLED")
    )
    # Trial length an admin approval grants by default, in days. Only a
    # default for the approval UI — the stored expires_at is what the
    # decision actually reads, so changing this never alters an
    # entitlement already granted. Unset, blank or unparseable resolves
    # to 14; zero and negatives are rejected the same way, because a
    # "0-day trial" is an access denial dressed as a grant.
    access_trial_days: int = field(
        default_factory=lambda: _parse_positive_int("EDGE_ACCESS_TRIAL_DAYS", default=14)
    )
    # R2 remote-cache sync (dormant infrastructure — see
    # src/data_access/remote_cache/ — nothing in the app reads/writes
    # through these yet). Disabled by default so every existing page and
    # pipeline keeps working with no configuration at all. None means
    # unconfigured for each individual field; remote_cache_available()
    # requires r2_endpoint/r2_access_key_id/r2_secret_access_key/r2_bucket
    # to all be present (r2_account_id is optional metadata only — see
    # r2_client.py's r2_settings_complete()), never a partial config of
    # the four required fields. Never logged/printed/exposed — only ever
    # checked for presence, same discipline as dart_api_key/edgar_user_agent above.
    remote_cache_enabled: bool = field(default_factory=lambda: _parse_beta_auth_enabled("EDGE_REMOTE_CACHE_ENABLED"))
    r2_account_id: str | None = field(default_factory=lambda: os.getenv("EDGE_R2_ACCOUNT_ID") or None)
    r2_access_key_id: str | None = field(default_factory=lambda: os.getenv("EDGE_R2_ACCESS_KEY_ID") or None)
    r2_secret_access_key: str | None = field(default_factory=lambda: os.getenv("EDGE_R2_SECRET_ACCESS_KEY") or None)
    r2_bucket: str | None = field(default_factory=lambda: os.getenv("EDGE_R2_BUCKET") or None)
    r2_endpoint: str | None = field(default_factory=lambda: os.getenv("EDGE_R2_ENDPOINT") or None)
    # Autonomous Research Agent (design/AUTONOMOUS_EVIDENCE_FIRST_RESEARCH_
    # AGENT_DESIGN_2026_09_17.md, §8.3/§11/§12) — three settings, all fail
    # closed. research_agent_live_enabled is the master switch for the
    # standalone worker (scripts/research_agent_worker.py) only, mirroring
    # radar_live_scan_enabled's convention exactly: disabled by default,
    # never read by the Streamlit dashboard. research_agent_service_token
    # is the agent's own narrow inbound MCP-server credential (§8.3
    # identity 1) — the first machine-to-machine inbound credential in
    # this codebase, scoped to the ten tools in src/mcp_agent and nothing
    # else; None means unconfigured and the server refuses to start. Never
    # logged/printed — presence-checked only, same discipline as
    # dart_api_key above. research_agent_publication_kill_switch_enabled
    # (§11) forces every publication decision to REVIEW_REQUIRED regardless
    # of policy outcome — the no-deploy mitigation if a validator bug is
    # found post-launch.
    research_agent_live_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_RESEARCH_AGENT_LIVE_ENABLED")
    )
    research_agent_service_token: str | None = field(
        default_factory=lambda: os.getenv("EDGE_RESEARCH_AGENT_SERVICE_TOKEN") or None
    )
    research_agent_publication_kill_switch_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_RESEARCH_AGENT_PUBLICATION_KILL_SWITCH_ENABLED")
    )
    # What the agent may do when it does run: off / shadow / publish.
    # Stored raw and resolved by src/logic/agent_mode.py, which fails
    # closed on anything unrecognized, lets the agent_control row narrow
    # it but never widen it, and caps it at `shadow` for this release —
    # publishing ships with E6/E7/E8 and the V25 migration. Read as a
    # string rather than a bool because "off" and "shadow" are both
    # not-publishing but differ in whether the agent runs at all.
    research_agent_mode: str = field(
        default_factory=lambda: os.getenv("EDGE_RESEARCH_AGENT_MODE") or "off"
    )
    # Gates the hidden, read-only src/ui/pages/agent_review.py page. Same
    # "a new surface is its own flag" convention as the admin pages above,
    # and disabled by default. It is only the first of two gates: the page
    # also requires is_admin(), and checks both before it constructs any
    # repository or reads any row, so a non-admin who reaches it by a
    # direct URL triggers no query at all.
    agent_review_page_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_AGENT_REVIEW_PAGE_ENABLED")
    )
    # Gates the hidden, read-only src/ui/pages/verified_updates.py page —
    # the public surface for the agent's AUTO_PUBLISHED records (design
    # §9.2). Separate from research_agent_live_enabled (the worker's own
    # switch), same "a new surface is its own flag" convention as
    # research_cases_enabled/company_discovery_admin_enabled above.
    # Disabled by default; even when enabled the page only ever reads
    # verified_update_store and never imports the agent package.
    verified_updates_page_enabled: bool = field(
        default_factory=lambda: _parse_beta_auth_enabled("EDGE_VERIFIED_UPDATES_PAGE_ENABLED")
    )


def get_settings() -> Settings:
    return Settings()


def demo_last_updated_label() -> str:
    """A clearly-labeled mock 'last updated' value for the global status
    banner — never a real data-refresh timestamp in this phase."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d (demo session)")
