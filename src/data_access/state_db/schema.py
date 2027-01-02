"""Explicit, forward-only schema versioning + idempotent migration
runner. `migrate()` is safe to call on a brand-new database or an
already-migrated one — it only ever moves a database forward from its
current recorded version, never re-applies a step already recorded as
done, and never migrates backward.

Table design notes:

- `filing_events`: composite primary key `(source_name, corp_code,
  rcept_no)` — `source_name` is the real `FilingEvent.source_name` field
  itself (not a separate denormalized copy), and the three-part shape
  matches `scan_service.dedup_key()` exactly per source (DART/EDGAR's
  `f"{source}:{cik}:{accession_no}"`, EDINET's analogous
  `(edinet_code, docID)` pair reusing the same corp_code/rcept_no column
  slots), so source isolation is structural: two sources can never
  collide on this key even if corp_code/rcept_no values coincidentally
  matched.
- `candidates`: primary key is the existing natural id
  (`cand-{rcept_no}` / `edgar-cand-{accession_no}` / EDINET's analogous
  id) — the same idempotency key `candidate_store.py` already uses.
  Its own `source` column is a deliberate denormalized copy of the
  parent filing's `source_name` (kept in sync only at insert time, never
  independently updated) so a source-scoped candidate query never needs
  a join — the same read-shape `candidate_store.load_candidates(...,
  filename)`'s per-source files already provide today. References its
  parent filing_events row via the composite key above. `matched_rules`
  is stored as a JSON-encoded text column (a variable-length list of
  strings) rather than a child table — this phase is a faithful
  round-trip of the existing dataclass shape, not a redesign of it.
  `version` is the optimistic-concurrency column used by
  candidate_repository.update_candidate().
- `state_transitions`: one row per StateTransition, in append order
  (ordered by the autoincrement `id`, which SQLite guarantees is
  monotonically increasing per insert) — replacing the JSON store's
  "rewrite the whole candidate to append one history entry" with a
  genuine append-only insert.
- `resolved_identifiers`: one shared table for both EDGAR's ResolvedCik
  and DART's ResolvedCorpCode caches, which already have an identical
  shape once you rename cik/corp_code -> identifier and company_name/
  corp_name -> display_name (verified by reading both dataclasses
  directly — see cik_resolver.py/corp_code_resolver.py). EDINET's own
  code-resolver cache is deliberately NOT included in this phase: it
  spans two separate cache files and a richer, EDINET-specific record
  shape (filer_name/filer_name_en/securities_code and more), and EDINET's
  five live tracked companies don't consult it at runtime anyway (their
  identifiers are hardcoded in tracked_companies.py, already
  live-verified — see that module's own docstring) — faithfully
  representing it was not achievable within this phase's scope, so it's
  left out rather than approximated.
"""
from __future__ import annotations

import sqlite3

CURRENT_SCHEMA_VERSION = 27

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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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

# Durable-State Phase 4M-0 — one row per provider (per-provider
# granularity, not per-issuer, by explicit decision). Combines the
# cursor (`cursor_value`) and the scan-status fields into a single table
# since a worker tick always reads/writes both together for one
# provider. `provider` is the same source-name string used everywhere
# else in this codebase ("SEC EDGAR" / "OpenDART / DART" / "EDINET").
# `failure_code` is a short, sanitized internal reason string — never a
# raw exception message, matching this codebase's existing
# BackendConfigurationError discipline (see backend_factory.py).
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

# Evidence-packet foundation, Phase 1 (design/DECISIONS.md) — additive
# columns only, every one nullable with no default required (a nullable
# TEXT column with no DEFAULT clause is NULL for every pre-existing row
# automatically), so this migration never touches existing data. See
# src/models/models.py for what each new field represents:
# FilingEvent.filed_at (full timestamp, only ever set for EDINET), and
# CandidateSignal.excerpt_supplemental/excerpt_retrieved_at/
# flag_reason (JSON-encoded FlagReason)/evidence_location (JSON-encoded
# EvidenceLocation) — the same JSON-text-column convention already used
# for title_translation_json/excerpt_translation_json above.
_V3_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE filing_events ADD COLUMN filed_at TEXT",
    "ALTER TABLE candidates ADD COLUMN excerpt_supplemental TEXT",
    "ALTER TABLE candidates ADD COLUMN excerpt_retrieved_at TEXT",
    "ALTER TABLE candidates ADD COLUMN flag_reason_json TEXT",
    "ALTER TABLE candidates ADD COLUMN evidence_location_json TEXT",
)

# Evidence-packet foundation, Phase 2, Step 2 (design/DECISIONS.md) — one
# additive, nullable column: CandidateSignal.evidence_source_member, the
# safe archive-relative ZIP-member path/name EDINET's bounded ZIP
# extraction (Phase 2, Step 1) selected, when it selected one. NULL for
# every pre-existing row and for every non-EDINET-ZIP candidate.
_V4_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE candidates ADD COLUMN evidence_source_member TEXT",
)

# Radar evidence-packet foundation, Phase 3, Step 2 (design/DECISIONS.md)
# — one new, wholly additive, append-only table for persisted prior-
# disclosure comparison results (see
# src.data_access.comparison_store.ComparisonRecord). No column here is
# ever updated after insert — there is deliberately no
# update_comparison_record function anywhere in this codebase, only
# append/load — so no CHECK/trigger is needed to enforce immutability;
# it is enforced by which functions exist, exactly like
# state_transitions' own "insert-only" convention above. `id` is a
# deterministic, content-addressed stable id (see
# comparison_store.build_comparison_record_id) — a duplicate INSERT is
# rejected by this PRIMARY KEY constraint rather than silently
# overwriting anything. Categories/limitations are stored as JSON-text
# columns, the same convention `candidates.matched_rules_json` already
# uses for a variable-length list of strings.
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

# EevaResearch Phase 4, Step 1 (design/DECISIONS.md) — three new, wholly
# additive, append-only tables for the immutable Research Case model
# family (see src.models.research_case / src.data_access.research_store).
# No update/replace/upsert/delete function exists anywhere in this
# codebase for any of these three tables — insert and read only, exactly
# the same discipline comparison_results (V5, above) already established.
# No hard foreign key to any existing Radar/Daily News table, or between
# these three tables themselves — same "plain indexed column, no FK"
# choice comparison_results.current_candidate_id already made, avoiding
# any insert-ordering assumption across a multi-record case bundle.
# evidence_ids/limitations/transmission_path are stored as JSON-text
# columns, the same convention comparison_results' own *_json columns
# already use for a variable-length list of strings.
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

# EevaResearch — Evidence-First Themes MVP (design/DECISIONS.md). Three
# new tables for the public, curated ResearchTheme model family (see
# src.models.theme_research / src.data_access.theme_store) — wholly
# separate from the internal research_cases/research_evidence_items/
# research_assertions family above, and from the legacy demo Theme/
# Subtheme model (which has no table of its own; it's seed-data only).
# Unlike the Research Case family, theme_evidence_items/
# theme_company_map_entries DO carry a real foreign key to
# research_themes (id) — themes are manually curated, low-volume
# records where referential integrity is cheap and worth having; this
# is a deliberate difference from the Research Case family's own
# no-hard-FK choice, not an oversight. research_themes.visibility is
# the one field ever updated after insert (a publish/archive
# transition) — see theme_repository.py's own set_theme_visibility()
# docstring.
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

# EevaResearch — Phase A1 (design/DECISIONS.md). Three new, wholly
# internal tables backing deterministic, rule-based Research-Case-to-
# Theme matching (see src.models.theme_matching /
# src.logic.research_case_theme_matching) — never read by the public
# Themes UI or ThemeRepositoryProtocol. Unlike the Research Case family
# (V6, deliberately no hard FK), these DO carry real foreign keys —
# matching a manually-curated, low-volume record set where referential
# integrity is cheap, the same choice already made for the Themes MVP's
# own V7 tables. `theme_matching_scopes` is keyed by theme_id itself
# (one scope per theme, no separate id) and is insert-only in this
# phase — no update/replace path exists; a curator wanting to revise a
# scope is out of scope until a later, separately approved model change
# adds real revisioning. `research_case_theme_matches` and
# `theme_match_review_decisions` are both insert-only and immutable —
# "pending review" is derived purely from a match having no decision
# row, never a mutable status column.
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
    # Belt-and-suspenders: `id` is already sha256(case_id|theme_id), so
    # this unique index is mathematically implied by the primary key
    # today — kept explicit so the invariant survives even if the ID
    # algorithm in research_case_theme_matching.py ever changes.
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
    # Serves both "decision history for one match" and the pending-
    # queue anti-join (WHERE NOT EXISTS (... WHERE match_id = ...)).
    "CREATE INDEX idx_theme_match_review_decisions_match_id ON theme_match_review_decisions (match_id)",
)

# EevaResearch — Citrini-style Theme research workspace vertical slice
# (design/DECISIONS.md). One new table backing ThemeResearchNote — a
# single, unified, insert-only research log covering hypotheses (with
# their own confidence and disconfirming condition), curator decisions,
# and watch items. Carries a real FK to research_themes, matching the
# same choice already made for the Themes MVP's own V7 tables.
# confidence/disconfirming_condition are nullable — only ever populated
# for note_type == 'Hypothesis'.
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

# Translation reliability workstream (design/DECISIONS.md; see
# src/models/models.py's CandidateSignal docstring for the full field
# rationale) — five additive, nullable columns persisting the translation
# retry state introduced in commit a13ddd0 (previously JSON-backend-only).
# translation_retry_count gets an explicit NOT NULL DEFAULT 0 to match
# CandidateSignal.translation_retry_count's own dataclass default exactly
# — every pre-existing row reads back as 0, not None. The four TEXT
# columns are left with no DEFAULT clause, so a pre-existing row reads
# back as NULL/None, matching CandidateSignal's own None defaults for
# translation_failure_category/_reason/_at/translation_next_retry_at.
_V10_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE candidates ADD COLUMN translation_failure_category TEXT",
    "ALTER TABLE candidates ADD COLUMN translation_failure_reason TEXT",
    "ALTER TABLE candidates ADD COLUMN translation_failure_at TEXT",
    "ALTER TABLE candidates ADD COLUMN translation_retry_count INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE candidates ADD COLUMN translation_next_retry_at TEXT",
)

# Daily News durability workstream (design/DECISIONS.md) — three new,
# wholly additive tables giving Daily News's own NewsStory/
# NewsSourceReference/NewsStateTransition model (src/models/
# daily_news_models.py) the same durable SQLite/Postgres persistence
# Radar already has, entirely separate from `candidates`/`filing_events`
# and every other table above (no shared columns, no cross-references).
#
# - `daily_news_stories`: primary key is the existing deterministic id
#   (`newsitem-{company-slug}-{hash(company|canonical_url)}` — see
#   daily_news_pipeline._story_id()) — the same idempotency key
#   daily_news_store.py's JSON store already uses. `version` is the
#   optimistic-concurrency column, same convention as `candidates.version`.
# - `daily_news_sources`: one row per NewsSourceReference (NewsStory.sources
#   is a tuple, not a single value — today's pipeline only ever produces
#   exactly one per story, but the model itself doesn't bound it), in
#   append order, mirroring `state_transitions`'s own shape. `url` carries
#   a UNIQUE index — the same canonical link can never be stored twice
#   across any story, a stronger, DB-enforced guarantee than the id hash
#   alone provides (that hash could theoretically differ across two rows
#   referencing the identical URL only if `company_name` text differed).
# - `daily_news_state_transitions`: one row per NewsStateTransition, in
#   append order — identical shape/purpose to `state_transitions` above,
#   just keyed to `daily_news_stories` instead of `candidates`.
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        story_id TEXT NOT NULL REFERENCES daily_news_stories (id),
        status TEXT NOT NULL,
        at TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX idx_daily_news_state_transitions_story ON daily_news_state_transitions (story_id, id)",
)

# Daily News autonomous worker (design/DECISIONS.md) — two new, wholly
# additive tables giving scripts/daily_news_worker.py somewhere to
# persist its own internal health/status bookkeeping, entirely separate
# from daily_news_stories/daily_news_sources/daily_news_state_transitions
# (V11) — those hold the durable NewsStory data the pipeline itself
# produces; these hold the worker process's own operational state, read
# and written only by the worker (never by any pipeline call, page, or
# component), mirroring provider_scan_status's (V2) own
# worker-only-table convention exactly.
#
# - `daily_news_scan_status`: one row per registered feed, keyed by
#   `company_name` (the same string feed_registry.DailyNewsFeedSource.
#   company_name / DailyNewsScanReport.source_failures already key by).
#   `last_fetch_success_at` updates on every tick where that feed's own
#   fetch+parse succeeded, regardless of whether a new story resulted;
#   `last_story_published_at` only updates when a new story was actually
#   persisted that tick. This distinction is deliberate: the daily
#   reconciliation health check flags staleness using
#   `last_fetch_success_at` only, so a feed that is fetching successfully
#   but simply has nothing new to report is never mistaken for a broken
#   one.
# - `daily_news_worker_status`: a single row (keyed by a fixed
#   `worker_key` constant, since there is exactly one Daily News
#   pipeline, unlike Radar's per-provider granularity) tracking the
#   worker process's own tick/reconciliation bookkeeping.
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

# Company Discovery — Phase 2, passive Candidate Ledger only (design/
# DECISIONS.md). Seven wholly additive tables — no existing table is
# touched, no existing pipeline reads or writes any of them.
# `candidate_issuers.coverage_state` deliberately excludes 'Seed': a row
# in this table can never represent a Core company — Core stays
# exclusively in TrackedCompany/SEED_ISSUERS, untouched by this
# workstream. No promotion path exists in Phase 2; there is no write
# path from these tables into any live-monitoring configuration.
#
# - `candidate_issuers`: one row per Candidate entity. `issuer_id` is
#   `candidate:{sha256(normalized_legal_name|country_or_jurisdiction)[:16]}`
#   — deterministic, stable even once a real ticker/exchange is later
#   confirmed (see candidate_issuer_identifiers, which never changes
#   issuer_id). `composite_score` is a cache, recomputed from
#   candidate_evidence every worker tick — never hand-edited.
# - `candidate_issuer_identifiers`: confirmed source identifiers only,
#   normalized child table (never a JSON blob) — a public-company
#   identifier is never guessed; this table only ever holds one already
#   independently confirmed from source text.
# - `candidate_aliases`: mention-text -> known-Candidate lookup,
#   accumulated as more evidence names the same entity differently.
# - `candidate_evidence`: append-only, one row per extracted mention. A
#   `candidate_issuers` row is only ever created together with its first
#   evidence row, in the same repository call — see
#   candidate_issuer_repository.py's create_candidate_with_evidence(),
#   the only function that can insert a new candidate_issuers row.
#   `UNIQUE(dedup_key)` is the idempotency guarantee that makes the
#   worker's rolling ingestion-overlap window (candidate_pipeline.py)
#   safe to reprocess every tick.
# - `candidate_score_history`: one row per rescore, audit trail only.
# - `candidate_worker_status` / `candidate_state_transitions`: mirror
#   daily_news_worker_status / daily_news_state_transitions exactly.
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        issuer_id TEXT NOT NULL REFERENCES candidate_issuers (issuer_id),
        alias_text TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE UNIQUE INDEX idx_candidate_aliases_issuer_alias ON candidate_aliases (issuer_id, alias_text)",
    "CREATE INDEX idx_candidate_aliases_text ON candidate_aliases (alias_text)",
    """
    CREATE TABLE candidate_evidence (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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

# Daily News worker observability workstream (design/DECISIONS.md) —
# three wholly additive columns on the existing `daily_news_scan_status`
# table (v12), giving scripts/daily_news_worker.py somewhere to persist,
# per feed and per tick, the three counts that DailyNewsScanReport
# (daily_news_pipeline.py) already computes every run but previously
# discarded: items already seen (expected idempotent skips), title-
# deduplicated items, and items suppressed for lacking a valid canonical
# URL. Purely additive — `ALTER TABLE ... ADD COLUMN ... NOT NULL DEFAULT
# 0` backfills every pre-existing row with 0 automatically, no data
# migration/backfill script needed, and every existing SELECT * / named-
# column read elsewhere in this codebase is unaffected (they simply never
# referenced these three column names before). No existing table,
# column, or row is altered or removed.
_V14_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE daily_news_scan_status ADD COLUMN items_already_seen_last_run INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE daily_news_scan_status ADD COLUMN items_deduplicated_last_run INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE daily_news_scan_status ADD COLUMN items_suppressed_no_url_last_run INTEGER NOT NULL DEFAULT 0",
)

# Admin Users v1 (design/DECISIONS.md) — one new, wholly additive table
# durably recording the minimal per-account bookkeeping app.py's own
# mandatory sign-in gate now writes on each authenticated visitor's
# first rerun of a browser session: normalized email (unique, the
# natural primary key), an optional display name sourced only from
# st.user's own "name" claim, first/last-seen timestamps, and a
# sign-in count. Deliberately no IP, device, page-view, event, token,
# or role/status column — see src/ui/pages/admin_users.py and
# src/config/settings.py's admin_emails for the read/authorization side.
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

# Daily News worker observability, Part A (design/DECISIONS.md) — two
# wholly additive changes:
#   1. daily_news_sources.first_discovered_at (nullable) — the UTC time
#      EevaResearch first persisted this deterministic story ID. NULL
#      for every pre-migration row; never backfilled.
#   2. daily_news_source_status — a new, source_id-keyed table so a
#      company with more than one registered feed (e.g. meta-ir-rss and
#      meta-newsroom-rss) can be monitored independently. The existing
#      daily_news_scan_status table (company_name-keyed, from V12) is
#      left completely unchanged and continues to back the worker's own
#      reconciliation-staleness check exactly as before — it is now the
#      legacy/aggregate view for any company with multiple sources; new
#      per-source monitoring should read daily_news_source_status
#      instead. last_result_at is distinct from updated_at: the former
#      is when this tick's fetch attempt for this source concluded (a
#      fact about the external source), the latter is when this row was
#      last written (a fact about our own persistence operation) — they
#      are set from two separate timestamps, not aliases of each other.
_V16_STATEMENTS: tuple[str, ...] = (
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

# Open-beta feedback (design/DECISIONS.md) — one new, wholly additive
# table, same minimalism convention as V15's user_accounts: normalized
# email (unique, the natural primary key), an optional display name
# sourced only from st.user's own "name" claim, one submitted_at
# timestamp, three closed-choice answers, one conditional free-text
# detail, and one optional free-text field. Deliberately no IP, device,
# page-view, event, token, or role/status-beyond-the-feedback-itself
# column — see src/ui/pages/feedback.py and src/models/
# feedback_submission.py. Upsert-on-email (see the repository module):
# a signed-in user has at most one row, always their latest answer.
_V17_STATEMENTS: tuple[str, ...] = (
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

# "What Eeva tested" optional Theme field (design/DECISIONS.md) — one
# wholly additive, nullable column on the existing research_themes
# table. No backfill: every row from before this migration gets NULL,
# which src.data_access.theme_store/theme_repository.py's own
# `what_eeva_tested=row["what_eeva_tested"]` reads as None — identical
# to how a pre-migration JSON theme (missing the key entirely) is
# already handled via `.get("what_eeva_tested")`. No index: this field
# is never filtered or sorted on, only displayed.
_V18_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE research_themes ADD COLUMN what_eeva_tested TEXT",
)

# Signals materiality classification (design/DECISIONS.md) — two wholly
# additive, nullable columns on the existing daily_news_stories table.
# No backfill: every row from before this migration gets NULL for
# materiality_tier (src.data_access.daily_news.daily_news_store's own
# JSON store already established this exact "None means not yet
# classified, never backfilled" contract for the same field — see
# NewsMaterialityTier's own docstring) and NULL for materiality_reasons
# (read back as an empty tuple, same convention as matched_companies_json/
# matched_themes_json elsewhere in this codebase). No index: neither
# column is filtered or sorted on at the database layer — tier-based
# feed sectioning happens in Python at render time, over an already-
# loaded story list, matching how every other Daily News display rule
# (freshness, per-source cap) already works.
_V19_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE daily_news_stories ADD COLUMN materiality_tier TEXT",
    "ALTER TABLE daily_news_stories ADD COLUMN materiality_reasons TEXT",
)

# Autonomous Research Agent (design/AUTONOMOUS_EVIDENCE_FIRST_RESEARCH_
# AGENT_DESIGN_2026_09_17.md, §5.1) — one additive, provenance-only
# column: nullable, no default. Every pre-existing row reads back NULL
# ("provenance not recorded"), matching CandidateSignal.published_by's
# own None default — no historical publication is ever inferred to be
# human-reviewed. Amended before first application anywhere (see
# design/AUTONOMOUS_RESEARCH_AGENT_PRODUCTION_READINESS_2026_09_17.md §1.4).
_V20_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE candidates ADD COLUMN published_by TEXT",
)

# Theming + Typography release — the signed-in account's saved theme
# (System / Dark / Light). A new table, keyed by the same normalized
# email as user_accounts (V15) but with no foreign key and no change to
# that table: creating it touches no existing table. The CHECK constraint
# is the database's own guard against any value outside the three
# choices. Mirrors the Postgres backend's V23 exactly (the two backends
# version independently).
_V21_STATEMENTS: tuple[str, ...] = (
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
_V22_STATEMENTS: tuple[str, ...] = (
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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
_V23_STATEMENTS: tuple[str, ...] = (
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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


# Scan-status truthfulness (V24) -- additive coverage fields on
# provider_scan_status so a tick's outcome is derived from recorded facts
# instead of a writer's label.
#
# All three are NULLABLE with no default, deliberately. NULL means NOT
# RECORDED, which is what every row written before this change carries,
# and it is distinct from 0: an existing row reads as `unknown`
# coverage, never as a proven `no_work` and never as a success. Nothing
# re-interprets historical rows, and the next real tick fills them in.
#   issuers_eligible: tracked issuers this attempt should cover
#   issuers_observed: tracked issuers it actually observed
#   coverage_validation_code: why coverage could not be described for
#       this attempt -- a fixed code from the repository module, never
#       provider-supplied text
_V24_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE provider_scan_status ADD COLUMN issuers_eligible INTEGER",
    "ALTER TABLE provider_scan_status ADD COLUMN issuers_observed INTEGER",
    "ALTER TABLE provider_scan_status ADD COLUMN coverage_validation_code TEXT",
)


_V25_STATEMENTS: tuple[str, ...] = (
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
        enabled BOOLEAN NOT NULL DEFAULT 0,
        reason TEXT,
        updated_by TEXT,
        updated_at TEXT NOT NULL
    )
    """,
)


_V26_STATEMENTS: tuple[str, ...] = (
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
        id INTEGER PRIMARY KEY AUTOINCREMENT,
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


_V27_STATEMENTS: tuple[str, ...] = (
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
)


def get_schema_version(conn: sqlite3.Connection) -> int:
    """0 if the schema_version table doesn't exist yet (a brand-new
    database) — never raises for that case, since "not yet migrated" is
    an expected, normal state, not a failure."""
    exists = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if exists is None:
        return 0
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    return row["version"] if row is not None else 0


def migrate(conn: sqlite3.Connection) -> int:
    """Applies every migration step after the database's current
    recorded version, in order, each inside its own transaction. Safe to
    call repeatedly: a database already at CURRENT_SCHEMA_VERSION is a
    no-op. Returns the resulting schema version."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    if conn.execute("SELECT COUNT(*) AS n FROM schema_version").fetchone()["n"] == 0:
        conn.execute("INSERT INTO schema_version (version) VALUES (0)")
        conn.commit()

    current = get_schema_version(conn)
    for target_version, statements in _MIGRATIONS:
        if target_version <= current:
            continue
        try:
            for statement in statements:
                conn.execute(statement)
            conn.execute("UPDATE schema_version SET version = ?", (target_version,))
        except Exception:
            conn.rollback()
            raise
        else:
            conn.commit()
            current = target_version
    return current
