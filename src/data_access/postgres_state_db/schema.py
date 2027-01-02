"""Explicit, forward-only schema versioning + idempotent migration
runner — the isolated Postgres counterpart to
src/data_access/state_db/schema.py, mirroring its table design and
migration control flow exactly. Only genuine Postgres differences are
noted inline: `BIGINT GENERATED ALWAYS AS IDENTITY` in place of SQLite's
`INTEGER PRIMARY KEY AUTOINCREMENT`, and `to_regclass()`-based schema
detection in place of a `sqlite_master` query. No PostgreSQL extension
is used anywhere in this schema.

`migrate()` is safe to call on a brand-new (or brand-new-schema) database
or an already-migrated one — it only ever moves forward from the current
recorded version, never re-applies a step already recorded as done, and
never migrates backward. See state_db/schema.py's own docstring for the
full per-table design rationale (composite filing_events key matching
scan_service.dedup_key(), candidates.version as the optimistic-concurrency
column, state_transitions as an append-only audit trail, the shared
resolved_identifiers shape for EDGAR/DART) — reproduced identically here,
not redesigned."""
from __future__ import annotations

import psycopg

CURRENT_SCHEMA_VERSION = 36

_V1_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE filing_events (
        source_name TEXT NOT NULL DEFAULT 'OpenDART / DART',
        corp_code TEXT NOT NULL,
        rcept_no TEXT NOT NULL,
        corp_name TEXT NOT NULL,
        stock_code TEXT NOT NULL,
        report_nm TEXT NOT NULL,
        rcept_dt TEXT NOT NULL,
        flr_nm TEXT NOT NULL,
        pblntf_ty TEXT NOT NULL DEFAULT '',
        pblntf_detail_ty TEXT NOT NULL DEFAULT '',
        theme_slug TEXT NOT NULL DEFAULT '',
        subtheme_slug TEXT,
        source_url TEXT NOT NULL DEFAULT '',
        retrieved_at TEXT NOT NULL DEFAULT '',
        original_language TEXT NOT NULL DEFAULT 'Korean',
        is_demo INTEGER NOT NULL DEFAULT 0,
        primary_document TEXT NOT NULL DEFAULT '',
        ordinance_code TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (source_name, corp_code, rcept_no)
    )
    """,
    """
    CREATE TABLE candidates (
        id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        filing_corp_code TEXT NOT NULL,
        filing_rcept_no TEXT NOT NULL,
        matched_rules_json TEXT NOT NULL DEFAULT '[]',
        confidence TEXT NOT NULL,
        status TEXT NOT NULL,
        extraction_state TEXT NOT NULL,
        translation_state TEXT NOT NULL,
        excerpt_quality TEXT NOT NULL,
        excerpt_original TEXT,
        title_translation_json TEXT,
        excerpt_translation_json TEXT,
        reviewed_at TEXT,
        reviewed_note TEXT NOT NULL DEFAULT '',
        materiality_assessment TEXT NOT NULL DEFAULT 'Not assessed',
        version INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (source, filing_corp_code, filing_rcept_no)
            REFERENCES filing_events (source_name, corp_code, rcept_no)
    )
    """,
    "CREATE INDEX idx_candidates_source ON candidates (source)",
    "CREATE INDEX idx_candidates_status ON candidates (status)",
    """
    CREATE TABLE state_transitions (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        candidate_id TEXT NOT NULL REFERENCES candidates (id),
        status TEXT NOT NULL,
        at TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX idx_state_transitions_candidate ON state_transitions (candidate_id, id)",
    """
    CREATE TABLE resolved_identifiers (
        source TEXT NOT NULL,
        lookup_key TEXT NOT NULL,
        identifier TEXT NOT NULL,
        display_name TEXT NOT NULL,
        resolution_method TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        PRIMARY KEY (source, lookup_key)
    )
    """,
)

# Durable-State Phase 4M-0 — isolated Postgres counterpart to
# state_db/schema.py's own provider_scan_status table, identical shape
# (no Postgres-specific column types are needed here). See that
# module's own comment for the full per-column design rationale.
_V2_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE provider_scan_status (
        provider TEXT PRIMARY KEY,
        cursor_value TEXT,
        started_at TEXT,
        completed_at TEXT,
        last_successful_at TEXT,
        items_discovered INTEGER NOT NULL DEFAULT 0,
        candidates_created INTEGER NOT NULL DEFAULT 0,
        skipped_unresolved_count INTEGER NOT NULL DEFAULT 0,
        failure_code TEXT,
        updated_at TEXT NOT NULL
    )
    """,
)

# Evidence-packet foundation, Phase 1 (design/DECISIONS.md) — isolated
# Postgres counterpart to state_db/schema.py's own _V3_STATEMENTS,
# identical column set (see that module's comment for the full
# rationale). Additive, nullable columns only — never touches existing
# rows.
_V3_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE filing_events ADD COLUMN filed_at TEXT",
    "ALTER TABLE candidates ADD COLUMN excerpt_supplemental TEXT",
    "ALTER TABLE candidates ADD COLUMN excerpt_retrieved_at TEXT",
    "ALTER TABLE candidates ADD COLUMN flag_reason_json TEXT",
    "ALTER TABLE candidates ADD COLUMN evidence_location_json TEXT",
)

# Evidence-packet foundation, Phase 2, Step 2 (design/DECISIONS.md) —
# isolated Postgres counterpart to state_db/schema.py's own
# _V4_STATEMENTS. One additive, nullable column.
_V4_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE candidates ADD COLUMN evidence_source_member TEXT",
)

# Radar evidence-packet foundation, Phase 3, Step 2 (design/DECISIONS.md)
# — isolated Postgres counterpart to state_db/schema.py's own
# _V5_STATEMENTS (see that module's comment for the full immutability/
# stable-id rationale). One new, wholly additive, append-only table —
# no update path exists anywhere in this codebase for it.
_V5_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE comparison_results (
        id TEXT PRIMARY KEY,
        current_candidate_id TEXT NOT NULL,
        current_source_name TEXT NOT NULL,
        current_corp_code TEXT NOT NULL,
        current_document_id TEXT NOT NULL,
        prior_candidate_id TEXT,
        prior_document_id TEXT,
        prior_filed_at TEXT,
        comparison_status TEXT NOT NULL,
        comparison_basis TEXT NOT NULL,
        added_categories_json TEXT NOT NULL,
        removed_categories_json TEXT NOT NULL,
        prior_excerpt TEXT,
        current_excerpt TEXT,
        limitations_json TEXT NOT NULL,
        computed_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_comparison_results_current_candidate_id ON comparison_results (current_candidate_id)",
)

# EevaResearch Phase 4, Step 1 (design/DECISIONS.md) — isolated Postgres
# counterpart to state_db/schema.py's own _V6_STATEMENTS (see that
# module's comment for the full immutability/no-hard-FK rationale).
# Three new, wholly additive, append-only tables — no update path exists
# anywhere in this codebase for any of them.
_V6_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE research_cases (
        id TEXT PRIMARY KEY,
        trigger_source_type TEXT NOT NULL,
        trigger_source_id TEXT NOT NULL,
        trigger_source_name TEXT NOT NULL,
        trigger_summary TEXT NOT NULL,
        title TEXT NOT NULL,
        research_question TEXT NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        version INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE research_evidence_items (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL,
        source_type TEXT NOT NULL,
        source_id TEXT NOT NULL,
        source_url TEXT NOT NULL,
        source_publisher_or_system TEXT NOT NULL,
        source_date TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        excerpt_original TEXT NOT NULL,
        original_language TEXT NOT NULL,
        added_at TEXT NOT NULL,
        excerpt_translated TEXT,
        translation_provider TEXT
    )
    """,
    "CREATE INDEX idx_research_evidence_items_case_id ON research_evidence_items (case_id)",
    """
    CREATE TABLE research_assertions (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        subject_entity TEXT,
        object_entity TEXT,
        role TEXT,
        affected_entity TEXT,
        bottleneck_type TEXT,
        supply_chain_layer TEXT,
        transmission_path_json TEXT,
        assertion_status TEXT NOT NULL,
        evidence_ids_json TEXT NOT NULL,
        confidence TEXT NOT NULL,
        created_at TEXT NOT NULL,
        reasoning TEXT,
        limitations_json TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_research_assertions_case_id ON research_assertions (case_id)",
)

# EevaResearch — Evidence-First Themes MVP (design/DECISIONS.md).
# Isolated Postgres counterpart to state_db/schema.py's own
# _V7_STATEMENTS (see that module's comment for the full FK/visibility-
# update rationale — themes deliberately DO carry a real foreign key to
# research_themes(id), unlike the Research Case family above).
_V7_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE research_themes (
        id TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        status TEXT NOT NULL,
        visibility TEXT NOT NULL,
        title TEXT NOT NULL,
        key_question TEXT NOT NULL,
        hypothesis TEXT NOT NULL,
        working_thesis TEXT NOT NULL,
        why_it_matters TEXT NOT NULL,
        what_could_change_the_view TEXT NOT NULL,
        what_to_watch_next TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_research_themes_visibility_updated_at ON research_themes (visibility, updated_at)",
    """
    CREATE TABLE theme_evidence_items (
        id TEXT PRIMARY KEY,
        theme_id TEXT NOT NULL REFERENCES research_themes (id),
        date TEXT NOT NULL,
        company TEXT NOT NULL,
        source_name TEXT NOT NULL,
        source_url TEXT NOT NULL,
        fact TEXT NOT NULL,
        relevance TEXT NOT NULL,
        direction TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_theme_evidence_items_theme_id_date ON theme_evidence_items (theme_id, date)",
    """
    CREATE TABLE theme_company_map_entries (
        id TEXT PRIMARY KEY,
        theme_id TEXT NOT NULL REFERENCES research_themes (id),
        company_name TEXT NOT NULL,
        role TEXT NOT NULL,
        note TEXT
    )
    """,
    "CREATE INDEX idx_theme_company_map_entries_theme_id_role ON theme_company_map_entries (theme_id, role)",
)

# EevaResearch — Phase A1 (design/DECISIONS.md). Isolated Postgres
# counterpart to state_db/schema.py's own _V8_STATEMENTS (see that
# module's comment for the full FK/insert-only/immutability rationale).
_V8_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE theme_matching_scopes (
        theme_id TEXT PRIMARY KEY REFERENCES research_themes (id),
        sector_tags_json TEXT NOT NULL,
        sector_subtags_json TEXT NOT NULL,
        allowed_matched_rule_categories_json TEXT NOT NULL,
        required_keywords_json TEXT NOT NULL,
        excluded_keywords_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE research_case_theme_matches (
        id TEXT PRIMARY KEY,
        case_id TEXT NOT NULL REFERENCES research_cases (id),
        theme_id TEXT NOT NULL REFERENCES research_themes (id),
        confidence TEXT NOT NULL,
        direction TEXT NOT NULL,
        matched_sector_tag TEXT,
        matched_rule_categories_json TEXT NOT NULL,
        matched_keywords_json TEXT NOT NULL,
        rationale TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE UNIQUE INDEX idx_research_case_theme_matches_case_theme ON research_case_theme_matches (case_id, theme_id)",
    "CREATE INDEX idx_research_case_theme_matches_theme_id ON research_case_theme_matches (theme_id)",
    """
    CREATE TABLE theme_match_review_decisions (
        id TEXT PRIMARY KEY,
        match_id TEXT NOT NULL REFERENCES research_case_theme_matches (id),
        decision TEXT NOT NULL,
        reviewer_note TEXT,
        reviewed_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_theme_match_review_decisions_match_id ON theme_match_review_decisions (match_id)",
)

# EevaResearch — Citrini-style Theme research workspace vertical slice
# (design/DECISIONS.md). See state_db/schema.py's own V9 comment for
# the full rationale — identical shape here.
_V9_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE theme_research_notes (
        id TEXT PRIMARY KEY,
        theme_id TEXT NOT NULL REFERENCES research_themes (id),
        note_type TEXT NOT NULL,
        content TEXT NOT NULL,
        confidence TEXT,
        disconfirming_condition TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_theme_research_notes_theme_id_created_at ON theme_research_notes (theme_id, created_at)",
)

# Translation reliability workstream — isolated Postgres counterpart to
# state_db/schema.py's own _V10_STATEMENTS (see that module's comment for
# the full field/default rationale). Identical DDL text — no
# Postgres-specific column type is needed for these five columns.
_V10_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE candidates ADD COLUMN translation_failure_category TEXT",
    "ALTER TABLE candidates ADD COLUMN translation_failure_reason TEXT",
    "ALTER TABLE candidates ADD COLUMN translation_failure_at TEXT",
    "ALTER TABLE candidates ADD COLUMN translation_retry_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE candidates ADD COLUMN translation_next_retry_at TEXT",
)

# Daily News durability workstream — isolated Postgres counterpart to
# state_db/schema.py's own _V11_STATEMENTS (see that module's comment for
# the full per-table design rationale). Only genuine Postgres difference:
# `BIGINT GENERATED ALWAYS AS IDENTITY` in place of SQLite's `INTEGER
# PRIMARY KEY AUTOINCREMENT` for the two child tables' own surrogate keys.
_V11_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE daily_news_stories (
        id TEXT PRIMARY KEY,
        company_name TEXT NOT NULL,
        ticker TEXT,
        theme_slug TEXT NOT NULL DEFAULT '',
        headline TEXT NOT NULL,
        eeva_summary TEXT,
        is_fallback_summary INTEGER NOT NULL DEFAULT 0,
        translation_unavailable INTEGER NOT NULL DEFAULT 0,
        original_title TEXT,
        status TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_daily_news_stories_company ON daily_news_stories (company_name)",
    "CREATE INDEX idx_daily_news_stories_status ON daily_news_stories (status)",
    """
    CREATE TABLE daily_news_sources (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        story_id TEXT NOT NULL REFERENCES daily_news_stories (id),
        publisher TEXT NOT NULL,
        source_class TEXT NOT NULL,
        url TEXT NOT NULL,
        title TEXT NOT NULL,
        published_at TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        original_language TEXT NOT NULL,
        excerpt_original TEXT,
        image_url TEXT,
        image_alt TEXT
    )
    """,
    "CREATE UNIQUE INDEX idx_daily_news_sources_url ON daily_news_sources (url)",
    "CREATE INDEX idx_daily_news_sources_story ON daily_news_sources (story_id, id)",
    """
    CREATE TABLE daily_news_state_transitions (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        story_id TEXT NOT NULL REFERENCES daily_news_stories (id),
        status TEXT NOT NULL,
        at TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX idx_daily_news_state_transitions_story ON daily_news_state_transitions (story_id, id)",
)

# Daily News autonomous worker — isolated Postgres counterpart to
# state_db/schema.py's own _V12_STATEMENTS (see that module's comment for
# the full per-table design rationale, including the
# last_fetch_success_at vs. last_story_published_at distinction). No
# Postgres-specific column type is needed for either table.
_V12_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE daily_news_scan_status (
        company_name TEXT PRIMARY KEY,
        last_attempt_at TEXT,
        last_fetch_success_at TEXT,
        last_story_published_at TEXT,
        last_failure_code TEXT,
        items_discovered_last_run INTEGER NOT NULL DEFAULT 0,
        stories_published_last_run INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE daily_news_worker_status (
        worker_key TEXT PRIMARY KEY,
        last_tick_started_at TEXT,
        last_tick_completed_at TEXT,
        last_reconciliation_at TEXT,
        last_failure_code TEXT,
        updated_at TEXT NOT NULL
    )
    """,
)

# Company Discovery — Phase 2, isolated Postgres counterpart to
# state_db/schema.py's own _V13_STATEMENTS (see that module's comment
# for the full per-table design rationale). `BIGINT GENERATED ALWAYS AS
# IDENTITY PRIMARY KEY` in place of SQLite's `INTEGER PRIMARY KEY
# AUTOINCREMENT` for the four surrogate-keyed tables; every CHECK/
# UNIQUE/FOREIGN KEY constraint is otherwise identical.
_V13_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE candidate_issuers (
        issuer_id TEXT PRIMARY KEY,
        legal_name TEXT NOT NULL,
        native_name TEXT NOT NULL DEFAULT '',
        country_or_jurisdiction TEXT NOT NULL DEFAULT 'Unconfirmed',
        entity_kind TEXT NOT NULL DEFAULT 'unknown'
            CHECK (entity_kind IN ('corporate','subsidiary','fund','agency','government','unknown')),
        parent_issuer_id TEXT REFERENCES candidate_issuers (issuer_id),
        coverage_state TEXT NOT NULL
            CHECK (coverage_state IN ('Discovered','Rejected','Archived','Quarantined')),
        resolution_confidence TEXT NOT NULL DEFAULT 'Low'
            CHECK (resolution_confidence IN ('High','Medium','Low')),
        composite_score REAL NOT NULL DEFAULT 0.0,
        discovered_via TEXT NOT NULL,
        first_evidence_at TEXT NOT NULL,
        last_evidence_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_candidate_issuers_state ON candidate_issuers (coverage_state)",
    "CREATE INDEX idx_candidate_issuers_last_evidence ON candidate_issuers (last_evidence_at)",
    """
    CREATE TABLE candidate_issuer_identifiers (
        issuer_id TEXT NOT NULL REFERENCES candidate_issuers (issuer_id),
        source TEXT NOT NULL,
        native_id TEXT NOT NULL,
        confirmed_via TEXT NOT NULL,
        confirmed_at TEXT NOT NULL,
        PRIMARY KEY (issuer_id, source)
    )
    """,
    "CREATE UNIQUE INDEX idx_candidate_issuer_identifiers_native ON candidate_issuer_identifiers (source, native_id)",
    """
    CREATE TABLE candidate_aliases (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        issuer_id TEXT NOT NULL REFERENCES candidate_issuers (issuer_id),
        alias_text TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE UNIQUE INDEX idx_candidate_aliases_issuer_alias ON candidate_aliases (issuer_id, alias_text)",
    "CREATE INDEX idx_candidate_aliases_text ON candidate_aliases (alias_text)",
    """
    CREATE TABLE candidate_evidence (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        issuer_id TEXT NOT NULL REFERENCES candidate_issuers (issuer_id),
        source_type TEXT NOT NULL CHECK (source_type IN ('Filing','DailyNews')),
        source_name TEXT NOT NULL,
        source_record_id TEXT NOT NULL,
        source_url TEXT NOT NULL,
        source_snippet TEXT NOT NULL,
        relationship_type TEXT NOT NULL
            CHECK (relationship_type IN ('supplier','customer','partner','competitor','thematic_mention')),
        matched_pattern_category TEXT NOT NULL,
        related_core_issuer_id TEXT,
        theme_slug TEXT,
        supply_chain_layer TEXT,
        extraction_timestamp TEXT NOT NULL,
        source_published_at TEXT,
        dedup_key TEXT NOT NULL
    )
    """,
    "CREATE UNIQUE INDEX idx_candidate_evidence_dedup ON candidate_evidence (dedup_key)",
    "CREATE INDEX idx_candidate_evidence_issuer ON candidate_evidence (issuer_id)",
    "CREATE INDEX idx_candidate_evidence_source_record ON candidate_evidence (source_record_id)",
    """
    CREATE TABLE candidate_score_history (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        issuer_id TEXT NOT NULL REFERENCES candidate_issuers (issuer_id),
        computed_at TEXT NOT NULL,
        composite_score REAL NOT NULL,
        evidence_count INTEGER NOT NULL,
        independent_source_count INTEGER NOT NULL,
        score_breakdown TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_candidate_score_history_issuer ON candidate_score_history (issuer_id, computed_at)",
    """
    CREATE TABLE candidate_worker_status (
        worker_key TEXT PRIMARY KEY,
        last_tick_started_at TEXT,
        last_tick_completed_at TEXT,
        last_failure_code TEXT,
        evidence_created_last_run INTEGER NOT NULL DEFAULT 0,
        candidates_created_last_run INTEGER NOT NULL DEFAULT 0,
        candidates_quarantined_last_run INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE candidate_state_transitions (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        issuer_id TEXT NOT NULL REFERENCES candidate_issuers (issuer_id),
        from_state TEXT,
        to_state TEXT NOT NULL,
        at TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        triggered_by TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_candidate_state_transitions_issuer ON candidate_state_transitions (issuer_id, at)",
)

# Daily News worker observability workstream — isolated Postgres
# counterpart to state_db/schema.py's own _V14_STATEMENTS (see that
# module's comment for the full rationale). Same three additive columns,
# same NOT NULL DEFAULT 0 backfill semantics — Postgres's own ALTER TABLE
# ... ADD COLUMN ... NOT NULL DEFAULT 0 is likewise a fast, additive,
# metadata-only change on modern Postgres versions (a constant default is
# stored once, not rewritten per row), and requires no data migration
# script.
_V14_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE daily_news_scan_status ADD COLUMN items_already_seen_last_run INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE daily_news_scan_status ADD COLUMN items_deduplicated_last_run INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE daily_news_scan_status ADD COLUMN items_suppressed_no_url_last_run INTEGER NOT NULL DEFAULT 0",
)

# Admin Users v1 (design/DECISIONS.md) — isolated Postgres counterpart to
# state_db/schema.py's own _V15_STATEMENTS (see that module's comment for
# the full rationale). One new, wholly additive table.
_V15_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE user_accounts (
        email TEXT PRIMARY KEY,
        display_name TEXT,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        sign_in_count INTEGER NOT NULL DEFAULT 0
    )
    """,
)

# Editorial Daily News production-readiness fix (design/DECISIONS.md) —
# isolated Postgres counterpart to state_db/schema.py's own
# _V16_STATEMENTS (see that module's comment for the full rationale). One
# new, wholly additive table. EditorialStory has no nested 1-to-many
# collections (unlike NewsStory's sources/state_history), so a single flat
# table is sufficient — matched_companies/matched_themes are flat string
# tuples stored as JSON-TEXT columns, the same convention already used by
# candidates.matched_rules_json above.
_V16_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE editorial_stories (
        id TEXT PRIMARY KEY,
        headline TEXT NOT NULL,
        publisher TEXT NOT NULL,
        source_url TEXT NOT NULL,
        published_at TEXT NOT NULL,
        retrieved_at TEXT NOT NULL,
        excerpt TEXT,
        matched_companies_json TEXT NOT NULL DEFAULT '[]',
        matched_themes_json TEXT NOT NULL DEFAULT '[]',
        source_feed_id TEXT NOT NULL
    )
    """,
    "CREATE UNIQUE INDEX idx_editorial_stories_url ON editorial_stories (source_url)",
    "CREATE INDEX idx_editorial_stories_source_feed ON editorial_stories (source_feed_id)",
)

# Daily News worker observability, Part A (design/DECISIONS.md) —
# isolated Postgres counterpart to state_db/schema.py's own
# _V16_STATEMENTS (see that module's comment for the full rationale,
# including the last_result_at vs. updated_at distinction and why the
# existing company_name-keyed daily_news_scan_status table is left
# untouched and becomes the legacy/aggregate view for a multi-source
# company). Two wholly additive changes: a nullable column on
# daily_news_sources, and one new, source_id-keyed table.
_V17_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE daily_news_sources ADD COLUMN first_discovered_at TEXT",
    """
    CREATE TABLE daily_news_source_status (
        source_id TEXT PRIMARY KEY,
        company_name TEXT NOT NULL,
        last_attempt_at TEXT,
        last_result_at TEXT,
        last_fetch_success_at TEXT,
        last_story_published_at TEXT,
        last_failure_code TEXT,
        last_http_status INTEGER,
        last_request_duration_ms REAL,
        items_discovered_last_run INTEGER NOT NULL DEFAULT 0,
        stories_published_last_run INTEGER NOT NULL DEFAULT 0,
        items_already_seen_last_run INTEGER NOT NULL DEFAULT 0,
        items_deduplicated_last_run INTEGER NOT NULL DEFAULT 0,
        items_suppressed_no_url_last_run INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_daily_news_source_status_company ON daily_news_source_status (company_name)",
)

# Open-beta feedback (design/DECISIONS.md) — isolated Postgres
# counterpart to state_db/schema.py's own _V17_STATEMENTS (see that
# module's comment for the full rationale). One new, wholly additive
# table.
_V18_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE feedback_submissions (
        email TEXT PRIMARY KEY,
        display_name TEXT,
        submitted_at TEXT NOT NULL,
        role TEXT NOT NULL,
        tracking_workflow TEXT NOT NULL,
        tracking_workflow_other TEXT,
        primary_interest TEXT NOT NULL,
        weekly_value_feedback TEXT
    )
    """,
)

# "What Eeva tested" optional Theme field (design/DECISIONS.md) —
# isolated Postgres counterpart to state_db/schema.py's own
# _V18_STATEMENTS (see that module's comment for the full rationale).
# One wholly additive, nullable column; no backfill, no index.
_V19_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE research_themes ADD COLUMN what_eeva_tested TEXT",
)

# Signals materiality classification (design/DECISIONS.md) — isolated
# Postgres counterpart to state_db/schema.py's own _V19_STATEMENTS (see
# that module's comment for the full rationale). Postgres's own
# editorial_stories table (V16 above, no SQLite equivalent) also gets
# the same two wholly additive, nullable columns, since Postgres is the
# only backend where editorial materiality can be persisted at all.
_V20_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE daily_news_stories ADD COLUMN materiality_tier TEXT",
    "ALTER TABLE daily_news_stories ADD COLUMN materiality_reasons TEXT",
    "ALTER TABLE editorial_stories ADD COLUMN materiality_tier TEXT",
    "ALTER TABLE editorial_stories ADD COLUMN materiality_reasons TEXT",
)

# Raw company recognition (design/DAILY_NEWS_IDENTIFIED_VS_MATCHED_
# COMPANIES_DISCOVERY_2026_09_16.md, design/DAILY_NEWS_COMPANY_
# ATTRIBUTION_IMPLEMENTATION_READINESS_2026_09_16.md) — one wholly
# additive column on editorial_stories, same JSON-TEXT-with-empty-array-
# default convention as matched_companies_json/matched_themes_json
# above (V16), not the nullable-no-default convention V20 used for
# materiality — identified_companies is always a valid (possibly empty)
# list, never "not yet classified."
_V21_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE editorial_stories ADD COLUMN identified_companies_json TEXT NOT NULL DEFAULT '[]'",
)

# Autonomous Research Agent (design/AUTONOMOUS_EVIDENCE_FIRST_RESEARCH_
# AGENT_DESIGN_2026_09_17.md, §5.1) — one additive, provenance-only
# column, mirroring the SQLite backend's own V20 exactly: nullable, no
# default. Every pre-existing row reads back NULL ("provenance not
# recorded"), matching CandidateSignal.published_by's own None default —
# no historical publication is ever inferred to be human-reviewed. A
# nullable column with no default is a metadata-only ALTER on Postgres.
# Amended before first application anywhere (see design/AUTONOMOUS_
# RESEARCH_AGENT_PRODUCTION_READINESS_2026_09_17.md §1.4).
_V22_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE candidates ADD COLUMN published_by TEXT",
)

# Theming + Typography release — isolated Postgres counterpart to
# state_db/schema.py's own V21 (see that module's comment). A new table
# with no foreign key: CREATE TABLE takes no lock on any existing table,
# so no application session reading candidates or user_accounts can
# block it or be blocked by it. Like every step, it must still be applied
# schema-first, before any service runs code at this version.
_V23_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE user_preferences (
        email TEXT PRIMARY KEY,
        theme_preference TEXT NOT NULL CHECK (theme_preference IN ('system', 'dark', 'light')),
        updated_at TEXT NOT NULL
    )
    """,
)

# Agent Observability and Shadow Mode — the seven durable agent tables
# (design: the approved Agent Observability & Shadow Mode plan). Additive
# only: nothing here alters an existing table, so CREATE TABLE takes no
# lock on candidates, user_accounts or any other live relation. Every
# agent record the worker writes lands here instead of the ephemeral local
# JSON files the agent used to write (blocker E5), which are from now on a
# local/dev convenience only.
#
# Conventions follow the rest of this file: ISO-8601 TEXT timestamps,
# INTEGER 0/1 booleans, *_json TEXT payloads, CHECK constraints for the
# small closed vocabularies. agent_decisions keeps the policy decision
# (evaluated with the publication hold excluded) separate from the
# effective decision, and records the complete blocking context: which
# hold applied first (blocked_by), the resolved mode, and whether the
# kill switch was on.
_V24_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE agent_runs (
        run_id TEXT PRIMARY KEY,
        worker_instance TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('off', 'shadow', 'publish')),
        started_at TEXT NOT NULL,
        completed_at TEXT,
        status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
        considered INTEGER NOT NULL DEFAULT 0,
        sessions INTEGER NOT NULL DEFAULT 0,
        decisions INTEGER NOT NULL DEFAULT 0,
        errors INTEGER NOT NULL DEFAULT 0,
        model TEXT,
        policy_version TEXT NOT NULL,
        cost_usd TEXT
    )
    """,
    """
    CREATE TABLE agent_jobs (
        job_id TEXT PRIMARY KEY,
        candidate_id TEXT NOT NULL,
        source TEXT NOT NULL,
        candidate_version INTEGER NOT NULL,
        policy_version TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('off', 'shadow', 'publish')),
        state TEXT NOT NULL CHECK (state IN ('pending', 'leased', 'done', 'failed', 'dead')),
        attempts INTEGER NOT NULL DEFAULT 0,
        lease_expires_at TEXT,
        worker_instance TEXT,
        last_error_code TEXT,
        next_attempt_at TEXT,
        enqueue_reason TEXT NOT NULL CHECK (enqueue_reason IN ('backlog', 'new')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (candidate_id, candidate_version, policy_version, mode)
    )
    """,
    """
    CREATE TABLE agent_packets (
        packet_id TEXT PRIMARY KEY,
        job_id TEXT,
        run_id TEXT,
        session_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL,
        source TEXT NOT NULL,
        issuer_id TEXT,
        issuer_resolution_json TEXT,
        seed_document_id TEXT NOT NULL,
        proposal_json TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE agent_evidence (
        packet_id TEXT NOT NULL,
        evidence_id TEXT NOT NULL,
        source_tier TEXT NOT NULL,
        source_name TEXT NOT NULL,
        source_url TEXT,
        source_document_id TEXT,
        source_date TEXT,
        excerpt_or_locator TEXT,
        excerpt_sha256 TEXT,
        PRIMARY KEY (packet_id, evidence_id)
    )
    """,
    """
    CREATE TABLE agent_decisions (
        packet_id TEXT PRIMARY KEY,
        policy_decision TEXT NOT NULL,
        effective_decision TEXT NOT NULL,
        blocked_by TEXT CHECK (blocked_by IN ('kill_switch', 'shadow_mode')),
        mode TEXT NOT NULL CHECK (mode IN ('off', 'shadow', 'publish')),
        kill_switch_on INTEGER NOT NULL DEFAULT 0,
        quote_verified INTEGER NOT NULL DEFAULT 0,
        reasons_json TEXT NOT NULL,
        row_results_json TEXT NOT NULL,
        policy_version TEXT NOT NULL,
        decided_at TEXT NOT NULL,
        candidate_status_written INTEGER NOT NULL DEFAULT 0,
        published INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE agent_audit_events (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        run_id TEXT,
        session_id TEXT NOT NULL,
        packet_id TEXT,
        candidate_id TEXT,
        event_type TEXT NOT NULL,
        tool_name TEXT,
        inputs_json TEXT,
        outcome TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE agent_control (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        mode_override TEXT CHECK (mode_override IN ('off', 'shadow', 'publish')),
        reason TEXT,
        updated_by TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_agent_jobs_state ON agent_jobs (state, lease_expires_at)",
    "CREATE INDEX idx_agent_jobs_candidate ON agent_jobs (candidate_id)",
    "CREATE INDEX idx_agent_packets_candidate ON agent_packets (candidate_id)",
    "CREATE INDEX idx_agent_packets_issuer ON agent_packets (issuer_id)",
    "CREATE INDEX idx_agent_decisions_decided_at ON agent_decisions (decided_at)",
    "CREATE INDEX idx_agent_decisions_effective ON agent_decisions (effective_decision)",
    "CREATE INDEX idx_agent_decisions_blocked_by ON agent_decisions (blocked_by)",
    "CREATE INDEX idx_agent_audit_events_packet ON agent_audit_events (packet_id, created_at)",
    "CREATE INDEX idx_agent_audit_events_session ON agent_audit_events (session_id)",
)

# Forward-only migration steps, keyed by the version they move TO.
# Adding a new schema version later means appending a new
# (N, (...statements...)) entry here — existing entries are never edited
# or removed.
_V25_STATEMENTS: tuple[str, ...] = (
    # Coverage Control Plane, Milestone 1 — measured Radar coverage.
    #
    # Before this, coverage was ASSERTED from configuration: the Coverage
    # page read the static issuer registry, and each scan's own
    # `no_data_companies` set was reduced to a count in the pipelines and
    # thrown away. Which specific instruments a lane failed to cover was
    # unrecoverable after the tick that observed it.
    #
    # Current state is one row per (issuer_id, lane), updated in place and
    # bounded by the curated universe. History is deliberately separate and
    # compact: an event is written only when something genuinely changes,
    # never once per scan per instrument.
    """
    CREATE TABLE instrument_lane_coverage (
        issuer_id TEXT NOT NULL,
        lane TEXT NOT NULL,
        expected BOOLEAN NOT NULL,
        coverage_state TEXT NOT NULL,
        last_attempt_at TEXT,
        last_success_at TEXT,
        last_no_data_at TEXT,
        last_item_at TEXT,
        last_material_item_at TEXT,
        consecutive_empty_runs INTEGER NOT NULL DEFAULT 0,
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        failure_class TEXT,
        blocking_reason TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        PRIMARY KEY (issuer_id, lane)
    )
    """,
    # `issuer_id` is NULL for a lane-scoped incident: a provider-wide
    # failure or an untrusted EDINET tick is ONE fact about the lane, not
    # 27 facts about instruments, and fanning it out per instrument is what
    # would make this table unbounded under a flapping lane.
    """
    CREATE TABLE instrument_lane_coverage_events (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        scope TEXT NOT NULL,
        issuer_id TEXT,
        lane TEXT NOT NULL,
        from_state TEXT,
        to_state TEXT NOT NULL,
        failure_class TEXT,
        blocking_reason TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '',
        at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_instrument_lane_coverage_lane ON instrument_lane_coverage (lane, coverage_state)",
    "CREATE INDEX idx_instrument_lane_coverage_events_lane_at ON instrument_lane_coverage_events (lane, at)",
)


# Scan-status truthfulness (V26) -- the Postgres counterpart of
# state_db/schema.py's V24. Same three additive coverage fields, all
# NULLABLE with no default, so an existing row reads as `unknown`
# coverage rather than as a proven `no_work` or a success.
_V26_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE provider_scan_status ADD COLUMN issuers_eligible INTEGER",
    "ALTER TABLE provider_scan_status ADD COLUMN issuers_observed INTEGER",
    "ALTER TABLE provider_scan_status ADD COLUMN coverage_validation_code TEXT",
)


_V27_STATEMENTS: tuple[str, ...] = (
    # Autonomous EDGAR 424B5 publication control (one row, id = 1),
    # modelled on agent_control: restrict-only, read every tick, and
    # changeable without a redeploy.
    #
    # `enabled` is deliberately NOT a permission by itself. The gate in
    # src/logic/edgar_publication_gate.py also requires the deployment
    # setting and the cohort match, so this row can only ever take
    # publication AWAY. An absent row, an unreadable row or a malformed
    # value all resolve to off in the repository — the deny direction is
    # the one a failure must fall into.
    """
    CREATE TABLE edgar_publication_control (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        enabled BOOLEAN NOT NULL DEFAULT FALSE,
        reason TEXT,
        updated_by TEXT,
        updated_at TEXT NOT NULL
    )
    """,
)


_V28_STATEMENTS: tuple[str, ...] = (
    # Paid professional access, phase 1 — entitlements (design/
    # DECISIONS.md). Two tables, deliberately separate from
    # user_accounts: that table records who signed in and its own
    # docstring promises no role or status, which is what lets the admin
    # page claim it cannot render what the table does not hold. Access
    # is a different concern with a different lifecycle, so it lives
    # apart.
    #
    # ABSENCE MEANS NO ACCESS. There is no default row and no default
    # entitlement. An account with no row is not entitled, and a read
    # failure is treated the same way. Access is affirmative here, not
    # inferred from an empty allowlist the way the open beta does it.
    #
    # NOTHING ENFORCES THIS YET. The gate is behind
    # EDGE_ACCESS_ENFORCEMENT_ENABLED, off by default, so this migration
    # changes no behaviour on the deploy that applies it. Turning it on
    # before existing users have rows would lock them all out, so the
    # order is: migrate, backfill, verify, then enable.
    #
    # NO PAYMENT DATA. No card details, no Stripe identifiers, no
    # amounts. Billing is a later phase and brings its own schema;
    # guessing its shape now would mean migrating a live table twice.
    # Request fields hold only what somebody voluntarily typed.
    """
    CREATE TABLE account_entitlements (
        email TEXT PRIMARY KEY,
        status TEXT NOT NULL,
        tier TEXT,
        requested_at TEXT,
        decided_at TEXT,
        decided_by TEXT,
        expires_at TEXT,
        request_reason TEXT,
        request_organisation TEXT,
        request_role TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_account_entitlements_status ON account_entitlements (status)",
    # Append-only: written on every status change, never updated or
    # deleted, so "why does this account have access" is answerable from
    # the record instead of reconstructed. Same shape and discipline as
    # state_transitions.
    """
    CREATE TABLE account_access_events (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        email TEXT NOT NULL,
        from_status TEXT,
        to_status TEXT NOT NULL,
        tier TEXT,
        at TEXT NOT NULL,
        actor TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX idx_account_access_events_email ON account_access_events (email, at)",
)


_V29_STATEMENTS: tuple[str, ...] = (
    # Append-only revision log for re-classified editorial stories
    # (editorial_reclassification.py).
    #
    # POSTGRES ONLY, with no SQLite counterpart — deliberately. The
    # SQLite schema has no editorial_stories table at all: the
    # editorial lane persists to Postgres in production and to
    # editorial_story_store.py's JSON cache locally, and never to
    # SQLite. A mirrored migration here would ALTER a table that does
    # not exist and fail every SQLite migration from this version on. Written on every correction,
    # never updated or deleted — same discipline as
    # account_access_events and state_transitions.
    #
    # WHY IT EXISTS. editorial_stories holds one row per story and the
    # re-classification pass overwrites that row's tier and companies.
    # Without this table a correction would be indistinguishable from
    # the story having always been classified that way, and the signal
    # track record could not answer "what did we publish, and when did
    # we correct it" — which is the whole point of keeping a record.
    #
    # old_tier is nullable because rows persisted before the
    # materiality column existed have no tier at all.
    """
    CREATE TABLE editorial_story_revisions (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        story_id TEXT NOT NULL,
        revised_at TEXT NOT NULL,
        old_tier TEXT,
        new_tier TEXT NOT NULL,
        old_companies_json TEXT NOT NULL,
        new_companies_json TEXT NOT NULL,
        reason TEXT NOT NULL,
        revision_source TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_editorial_story_revisions_story ON editorial_story_revisions (story_id, revised_at)",
)


_V30_STATEMENTS: tuple[str, ...] = (
    # Related coverage (daily_news_models.EditorialStory.
    # duplicate_of_story_id) — "one event = one card", with the other
    # reports kept and linked rather than discarded. NULL for a
    # survivor, which is almost every row; set to the survivor's id for
    # a suppressed duplicate. Nullable with no default, so every row
    # persisted before this column existed reads as a survivor, which
    # is what it was.
    "ALTER TABLE editorial_stories ADD COLUMN duplicate_of_story_id TEXT",
    "CREATE INDEX idx_editorial_stories_duplicate_of ON editorial_stories (duplicate_of_story_id)",
)


_V31_STATEMENTS: tuple[str, ...] = (
    # The reasons a story carried BEFORE a revision. V29 recorded the
    # old tier and old companies but not the old reasons, which made
    # the 2026-11-25 repair harder than it should have been: the
    # original filing_event/filing_rules reasons had to be re-derived
    # from the filing store because the log could not give them back.
    #
    # Nullable: every revision row written before this column existed
    # genuinely has no recorded prior reasons, and claiming otherwise
    # would be worse than admitting the gap.
    "ALTER TABLE editorial_story_revisions ADD COLUMN old_reasons_json TEXT",
)


_V32_STATEMENTS: tuple[str, ...] = (
    # The themes a story carried BEFORE a revision, for the same reason
    # V31 added old_reasons_json: a revision row that records THAT a
    # value changed without recording what it was is the gap the
    # 2026-11-25 repair ran into.
    #
    # Added for scripts/backfill_filing_story_themes.py, which fills in
    # matched_themes on filing-derived stories projected before the
    # bridge started tagging them. That backfill changes neither tier
    # nor companies, so without this column its revision rows would say
    # old_tier == new_tier, old_companies == new_companies and nothing
    # else — a log entry that proves only that something happened.
    #
    # Nullable: every revision row written before this column existed
    # genuinely has no recorded prior themes, and claiming otherwise
    # would be worse than admitting the gap.
    "ALTER TABLE editorial_story_revisions ADD COLUMN old_themes_json TEXT",
)


_V33_STATEMENTS: tuple[str, ...] = (
    # The headline and excerpt a story carried BEFORE a revision, for the
    # same reason V31 and V32 added old reasons and old themes.
    #
    # Added for scripts/repair_dart_document_stories.py: on 2026-12-15
    # the bridge published DART filings before their documents were read,
    # with the generic fallback headline and no excerpt, and the repair
    # rebuilds them from the documents. Without these columns its
    # revision rows could not say what was replaced.
    #
    # Nullable: no revision row before this column existed recorded them.
    "ALTER TABLE editorial_story_revisions ADD COLUMN old_headline TEXT",
    "ALTER TABLE editorial_story_revisions ADD COLUMN old_excerpt TEXT",
)


_V34_STATEMENTS: tuple[str, ...] = (
    # Where a filing story's excerpt came from, and the field-table note
    # kept out of it (design/EVIDENCE_RULES.md, gap G-C1). Before this,
    # a DART or EDINET card's quote was a DeepL translation with Eeva's
    # own "Value as filed: ₩…" sentence put in front, all under "Fact ·
    # verbatim from … filing". The bridge now stores the translation's
    # origin and the note separately, so the UI can label each for what
    # it is.
    #
    # Nullable with no default: a row stored before this column existed
    # has no recorded origin, and the UI treats a non-EDGAR filing with
    # no origin as a machine translation, never as verbatim.
    # scripts/repair_translated_filing_quotes.py fills in the live rows.
    "ALTER TABLE editorial_stories ADD COLUMN excerpt_origin TEXT",
    "ALTER TABLE editorial_stories ADD COLUMN field_note TEXT",
    # The note a story carried BEFORE a revision, for the same reason
    # V31-V33 record the old reasons, themes, headline and excerpt.
    "ALTER TABLE editorial_story_revisions ADD COLUMN old_field_note TEXT",
)


_V35_STATEMENTS: tuple[str, ...] = (
    # A status for editorial stories, so a stored story can be taken out
    # of every view without deleting it — the same "Suppressed, never
    # deleted" discipline daily_news_stories has always had (2026-12-18).
    # Added for scripts/repair_suppress_law_firm_solicitations.py: law-firm
    # class-action adverts ("INVESTOR ALERT: ... Robbins Geller ...
    # Announces") had been stored as news, and until this column an
    # editorial row could only be shown or deleted.
    #
    # 'published' (the default, so every existing row keeps showing) or
    # 'suppressed'. editorial_story_repository.load_stories() and
    # load_related_coverage() never return a suppressed row, so no page,
    # count or company filter sees it; the row and its revisions stay.
    #
    # POSTGRES ONLY, like V29-V34: SQLite has no editorial_stories table.
    # The JSON cache (editorial_story_store.py) carries the same "status"
    # key and the same filter.
    "ALTER TABLE editorial_stories ADD COLUMN status TEXT NOT NULL DEFAULT 'published'",
    # The status a story had before and after a revision, for the same
    # reason V31-V34 record the old reasons, themes, headline and note.
    # Nullable: no revision before this column existed changed a status.
    "ALTER TABLE editorial_story_revisions ADD COLUMN old_status TEXT",
    "ALTER TABLE editorial_story_revisions ADD COLUMN new_status TEXT",
)


_V36_STATEMENTS: tuple[str, ...] = (
    # FPI F2 (design/research/fpi-coverage.md §8): the 6-K content
    # classifier's results, one row per 6-K and one per announcement in
    # it. Written only by the shadow step behind
    # EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED (off by default), and read
    # by nothing that publishes: no story, tier or card comes from these
    # rows until F4.
    #
    # A filing row is written for every 6-K whose map has settled,
    # including one whose read failed or that had no content, so "we read
    # it and found nothing" (map_status 'no_content', no announcements)
    # stays apart from "the read failed" ('read_failed', with
    # map_problem holding a class name, never exception text).
    #
    # Both backends, unlike V29-V35: SQLite has the same tables (its V27).
    #
    # No text is stored beyond each announcement's title: the rest can be
    # read again from SEC with source_document and block_ordinal, and what
    # F3's headline needs is F3's decision.
    """
    CREATE TABLE edgar_6k_filings (
        accession_no TEXT PRIMARY KEY,
        cik TEXT NOT NULL,
        form TEXT NOT NULL,
        filing_date TEXT,
        primary_document TEXT NOT NULL,
        map_status TEXT NOT NULL,
        map_problem TEXT,
        mapped_at TEXT,
        announcement_count INTEGER NOT NULL,
        classifier_version TEXT NOT NULL,
        classified_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_edgar_6k_filings_cik_date ON edgar_6k_filings (cik, filing_date)",
    # Keyed by accession + announcement index (1-based, the map's block
    # order). attached_to names another announcement of the same 6-K
    # that this one supports (an ASML results exhibit, an Arm proxy card).
    """
    CREATE TABLE edgar_6k_announcements (
        accession_no TEXT NOT NULL REFERENCES edgar_6k_filings (accession_no) ON DELETE CASCADE,
        announcement_index INTEGER NOT NULL,
        source_document TEXT NOT NULL,
        document_type TEXT NOT NULL,
        document_role TEXT NOT NULL,
        block_kind TEXT NOT NULL,
        block_ordinal INTEGER NOT NULL,
        split_marker TEXT,
        title TEXT NOT NULL,
        class_key TEXT NOT NULL,
        category TEXT,
        matched_term TEXT,
        matched_in TEXT,
        attached_to INTEGER,
        -- The content's own class; differs from class_key only for a
        -- 6-K/A, whose class_key is 'amendment'.
        content_class TEXT NOT NULL,
        PRIMARY KEY (accession_no, announcement_index)
    )
    """,
    "CREATE INDEX idx_edgar_6k_announcements_class ON edgar_6k_announcements (class_key)",
)


_MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, _V1_STATEMENTS),
    (2, _V2_STATEMENTS),
    (3, _V3_STATEMENTS),
    (4, _V4_STATEMENTS),
    (5, _V5_STATEMENTS),
    (6, _V6_STATEMENTS),
    (7, _V7_STATEMENTS),
    (8, _V8_STATEMENTS),
    (9, _V9_STATEMENTS),
    (10, _V10_STATEMENTS),
    (11, _V11_STATEMENTS),
    (12, _V12_STATEMENTS),
    (13, _V13_STATEMENTS),
    (14, _V14_STATEMENTS),
    (15, _V15_STATEMENTS),
    (16, _V16_STATEMENTS),
    (17, _V17_STATEMENTS),
    (18, _V18_STATEMENTS),
    (19, _V19_STATEMENTS),
    (20, _V20_STATEMENTS),
    (21, _V21_STATEMENTS),
    (22, _V22_STATEMENTS),
    (23, _V23_STATEMENTS),
    (24, _V24_STATEMENTS),
    (25, _V25_STATEMENTS),
    (26, _V26_STATEMENTS),
    (27, _V27_STATEMENTS),
    (28, _V28_STATEMENTS),
    (29, _V29_STATEMENTS),
    (30, _V30_STATEMENTS),
    (31, _V31_STATEMENTS),
    (32, _V32_STATEMENTS),
    (33, _V33_STATEMENTS),
    (34, _V34_STATEMENTS),
    (35, _V35_STATEMENTS),
    (36, _V36_STATEMENTS),
)


def get_schema_version(conn: psycopg.Connection) -> int:
    """0 if the schema_version table doesn't exist yet in the current
    schema (a brand-new database or a freshly created isolation schema)
    — never raises for that case, since "not yet migrated" is an
    expected, normal state, not a failure. Uses to_regclass() — the
    Postgres-native "does this relation exist, resolved against the
    current search_path" check — rather than SQLite's sqlite_master
    query."""
    row = conn.execute("SELECT to_regclass('schema_version') AS reg").fetchone()
    if row["reg"] is None:
        return 0
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    return row["version"] if row is not None else 0


def migrate(conn: psycopg.Connection) -> int:
    """Applies every migration step after the database's (or isolation
    schema's) current recorded version, in order, each inside its own
    transaction. Safe to call repeatedly: a schema already at
    CURRENT_SCHEMA_VERSION is a no-op. Returns the resulting schema
    version. Control flow copied unchanged from state_db/schema.py's
    migrate() — only the DDL text and version-detection query differ."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT COUNT(*) AS n FROM schema_version").fetchone()
    if row["n"] == 0:
        conn.execute("INSERT INTO schema_version (version) VALUES (0)")
        conn.commit()

    current = get_schema_version(conn)
    for target_version, statements in _MIGRATIONS:
        if target_version <= current:
            continue
        try:
            for statement in statements:
                conn.execute(statement)
            conn.execute("UPDATE schema_version SET version = %s", (target_version,))
        except Exception:
            conn.rollback()
            raise
        else:
            conn.commit()
            current = target_version
    return current
