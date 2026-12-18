"""Today speed pass (design/DECISIONS.md 2026-12-18): data-version keyed
shared caches, the shared read connection, and proof that Today renders
exactly what it rendered before.

Offline: SQLite and JSON stores in tmp_path, fakes for the Postgres
connection. The version read is replaced by a controllable fake where a
test needs the Postgres path; the real statement is tested against a
fake connection.
"""
from __future__ import annotations

import ast
import dataclasses
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.config.settings import Settings
from src.data_access import backend_factory
from src.data_access.daily_news import daily_news_backend, daily_news_pipeline, localization_dedup
from src.data_access.postgres_state_db import data_version as pg_data_version
from src.data_access.translation import translation_service
from src.models.daily_news_models import (
    EditorialStory, NewsMaterialityTier, NewsSourceReference, NewsStateTransition, NewsStory, NewsStoryStatus,
    SourceClass,
)
from src.models.models import CandidateSignal, CandidateStatus, FilingEvent, StateTransition
from src.ui import data_version, shared_reads, story_reads

REPO_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _clean_caches():
    story_reads.clear_cache()
    shared_reads.clear_cache()
    data_version.reset()
    yield
    story_reads.clear_cache()
    shared_reads.clear_cache()
    data_version.reset()


# --- 1. the version statement ---------------------------------------------

_GROUP_MODULES = {
    "issuer_stories": ["daily_news_repository"],
    "editorial_stories": ["editorial_story_repository"],
    "radar": ["candidate_repository", "filing_event_repository"],
    "coverage": ["coverage_status_repository"],
    "scan_status": ["scan_status_repository"],
    "themes": ["theme_repository"],
}


@pytest.mark.parametrize("group, modules", sorted(_GROUP_MODULES.items()))
def test_every_table_a_cached_read_selects_from_is_in_its_group(group, modules):
    """A table missing from its group would let a write to it go unseen
    for a whole TTL. Every FROM/JOIN target of the repository modules a
    group's cached reads use must be listed."""
    selected: set[str] = set()
    for module in modules:
        source = (REPO_ROOT / "src/data_access/postgres_state_db" / f"{module}.py").read_text()
        selected |= set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", source))
    assert selected, group
    assert selected <= set(pg_data_version.VERSION_GROUPS[group])


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeVersionConnection:
    def __init__(self, rows):
        self.rows = rows
        self.statements: list[str] = []

    def execute(self, sql, params=None):
        self.statements.append(sql)
        return _FakeCursor(self.rows)


def _version_rows(overrides=None):
    tables = dict.fromkeys(t for ts in pg_data_version.VERSION_GROUPS.values() for t in ts)
    rows = [{"table_name": t, "row_count": 10, "xmin_sum": 1000} for t in tables]
    for row in rows:
        row.update((overrides or {}).get(row["table_name"], {}))
    return rows


def test_one_statement_gives_one_token_per_group():
    conn = _FakeVersionConnection(_version_rows())
    tokens = pg_data_version.read_versions(conn)

    assert len(conn.statements) == 1
    assert set(tokens) == set(pg_data_version.VERSION_GROUPS)
    assert tokens["scan_status"] == "10:1000"


@pytest.mark.parametrize("change", [{"row_count": 11}, {"xmin_sum": 1001}])
def test_an_insert_delete_or_update_changes_only_its_own_groups_token(change):
    """count(*) moves on an insert/delete; the xmin sum moves on an
    update (a new transaction id), even when the count does not."""
    before = pg_data_version.read_versions(_FakeVersionConnection(_version_rows()))
    after = pg_data_version.read_versions(_FakeVersionConnection(_version_rows({"editorial_stories": change})))

    changed = {group for group in before if before[group] != after[group]}
    assert changed == {"editorial_stories"}


def test_a_missing_table_row_is_an_error_not_a_version():
    rows = [r for r in _version_rows() if r["table_name"] != "provider_scan_status"]
    with pytest.raises(LookupError):
        pg_data_version.read_versions(_FakeVersionConnection(rows))


def test_the_statement_only_reads():
    sql = pg_data_version._VERSION_SQL.upper()
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)\b", sql)
    assert "XMIN" in sql and "COUNT(*)" in sql


# --- 2. the shared connection and the three answers -----------------------

_PG = Settings(db_backend="postgres", state_db_url="postgresql://fake-host/fake-db")


class _FakeConn:
    def __init__(self, fail_reads=False):
        self.closed = False
        self.autocommit = False
        self.fail_reads = fail_reads
        self.rollbacks = 0

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True

    def execute(self, sql, params=None):
        if sql.startswith("SET statement_timeout"):
            self.timeout_set = sql
            return _FakeCursor([])
        if self.fail_reads:
            raise RuntimeError("server closed the connection")
        return _FakeCursor(_version_rows())


def test_json_and_sqlite_have_no_version_and_keep_their_old_path():
    assert data_version.versions(Settings(db_backend="json")) is data_version.UNSUPPORTED
    assert data_version.versions(Settings(db_backend="sqlite")) is data_version.UNSUPPORTED
    # Outside a running page script nothing is ever version-keyed.
    assert data_version.versions(_PG) is data_version.UNSUPPORTED


def test_the_shared_connection_is_autocommit_and_reused(monkeypatch):
    opened = []
    monkeypatch.setattr(backend_factory, "_require_postgres_connection", lambda s: opened.append(_FakeConn()) or opened[-1])

    first = data_version._read_all(_PG)
    second = data_version._read_all(_PG)

    assert first == second and set(first) == set(pg_data_version.VERSION_GROUPS)
    assert len(opened) == 1
    assert opened[0].autocommit is True and opened[0].rollbacks == 1  # migration's transaction ended first
    assert opened[0].timeout_set == f"SET statement_timeout = {data_version.STATEMENT_TIMEOUT_MS}"


def test_a_render_never_queues_behind_a_stuck_shared_connection(monkeypatch):
    """Another session holding the connection past LOCK_WAIT_SECONDS: the
    version is unknown (read normally, nothing cached) and a miss reads
    through the factories, instead of waiting."""
    import threading

    monkeypatch.setattr(data_version, "LOCK_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(backend_factory, "_require_postgres_connection", lambda s: pytest.fail("must not wait for it"))
    slot = data_version._slot(_PG)
    held, release = threading.Event(), threading.Event()

    def _hold():
        with slot.lock:
            held.set()
            release.wait(5)

    holder = threading.Thread(target=_hold)
    holder.start()
    held.wait(5)
    try:
        assert data_version._read_all(_PG) is None
        assert data_version.read_shared(_PG, lambda conn: "shared", lambda: "factories") == "factories"
    finally:
        release.set()
        holder.join(5)


def test_a_dead_connection_is_replaced_once_then_the_version_is_unknown(monkeypatch):
    opened = []

    def _open(settings):
        opened.append(_FakeConn(fail_reads=True))
        return opened[-1]

    monkeypatch.setattr(backend_factory, "_require_postgres_connection", _open)

    assert data_version._read_all(_PG) is None  # unknown, never a guess
    assert len(opened) == 2 and all(c.closed for c in opened)


def test_an_unreachable_database_is_an_unknown_version(monkeypatch):
    def _boom(settings):
        raise backend_factory.BackendConfigurationError("connection attempt failed (OperationalError).")

    monkeypatch.setattr(backend_factory, "_require_postgres_connection", _boom)
    assert data_version._read_all(_PG) is None


def test_a_read_that_fails_on_the_shared_connection_is_retried_through_the_factories(monkeypatch):
    conn = _FakeConn()
    monkeypatch.setattr(backend_factory, "_require_postgres_connection", lambda s: conn)

    def _on_shared(shared):
        raise RuntimeError("dropped")

    assert data_version.read_shared(_PG, _on_shared, lambda: "factory read") == "factory read"
    assert conn.closed  # dropped; the next use opens a new one


def test_a_borrowed_connection_is_never_closed_by_the_reads(monkeypatch):
    conn = _FakeConn()
    monkeypatch.setattr(backend_factory, "_require_postgres_connection", lambda s: conn)

    bundle = backend_factory.BorrowedPostgresSourceReads(conn=conn)
    bundle.close()
    assert data_version.read_shared(_PG, lambda shared: shared is conn, lambda: False) is True
    assert not conn.closed


def test_the_cache_key_never_holds_a_url_or_the_settings_object():
    for module in (story_reads, shared_reads):
        tree = ast.parse(Path(module.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.endswith("_versioned"):
                names = [a.arg for a in node.args.args]
                assert names[:2] == ["identity", "version"]
                assert all(n.startswith("_") for n in names[2:])
    assert data_version.identity(_PG) == ("postgres", str(_PG.cache_dir), True)


# --- 3. cache behaviour inside a running script ---------------------------

_PROBE = '''
import streamlit as st
from src.config.settings import Settings
from src.ui import rerun_memo, shared_reads, story_reads

settings = Settings(db_backend="postgres", state_db_url="postgresql://fake-host/fake-db", cache_dir=st.session_state["cache_dir"])
with rerun_memo.scope():
    try:
        stories = story_reads.issuer_stories(settings)
    except Exception:
        st.markdown("stories unavailable")
    else:
        st.markdown(f"stories={len(stories)}")
    try:
        statuses = shared_reads.scan_statuses(settings)
    except Exception:
        st.markdown("status unavailable")
    else:
        st.markdown("status=" + ",".join(sorted(s.last_successful_at for s in statuses.values())))
'''


@dataclasses.dataclass(frozen=True)
class _Stamp:
    """Module level so st.cache_data can pickle it."""

    last_successful_at: str


class _Versions:
    """Stands in for the version statement: the test moves the tokens."""

    def __init__(self):
        self.tokens = {group: "v1" for group in pg_data_version.VERSION_GROUPS}
        self.fail = False
        self.reads = 0

    def __call__(self, settings):
        self.reads += 1
        return None if self.fail else dict(self.tokens)


@pytest.fixture
def pg_probe(monkeypatch, tmp_path):
    versions = _Versions()
    store = {"stories": {"s1": object()}, "fail": False, "story_loads": 0, "status_loads": 0, "stamp": "2026-12-18T10:00:00+00:00"}

    class _StoryRepo:
        def load_stories(self):
            store["story_loads"] += 1
            if store["fail"]:
                raise RuntimeError("store unreachable")
            return dict(store["stories"])

    class _StatusRepo:
        def get_all_scan_statuses(self):
            store["status_loads"] += 1
            if store["fail"]:
                raise RuntimeError("store unreachable")
            return {"edgar": _Stamp(store["stamp"])}

    monkeypatch.setattr(data_version, "_read_all", versions)
    # No shared connection: every miss goes through the factories.
    monkeypatch.setattr(data_version._SharedConnection, "_open", lambda self, s: (_ for _ in ()).throw(RuntimeError("no db")))
    monkeypatch.setattr(daily_news_backend, "get_daily_news_repository", lambda settings: _StoryRepo())
    monkeypatch.setattr(backend_factory, "get_scan_status_repository", lambda settings: _StatusRepo())

    def _session():
        at = AppTest.from_string(_PROBE, default_timeout=15)
        at.session_state["cache_dir"] = str(tmp_path)
        return at

    return versions, store, _session


def _lines(at):
    assert not at.exception, at.exception
    return [m.value for m in at.markdown]


def test_an_unchanged_version_serves_every_rerun_and_session_from_one_read(pg_probe):
    versions, store, session = pg_probe
    at = session()
    at.run()
    at.run()
    session().run()

    assert _lines(at) == ["stories=1", "status=2026-12-18T10:00:00+00:00"]
    assert store["story_loads"] == 1 and store["status_loads"] == 1
    assert versions.reads == 3  # one cheap version read per rerun, nothing else


def test_a_write_shows_on_the_very_next_render(pg_probe):
    """Never stale: the worker's new scan time ("Filings refreshed",
    "Updated") and a new story appear as soon as their version moves,
    not after the TTL."""
    versions, store, session = pg_probe
    at = session()
    at.run()

    store["stamp"] = "2026-12-18T11:30:00+00:00"
    store["stories"] = {
        sid: _issuer(sid, "NVIDIA", "English", "2026-12-18T11:00:00+00:00", f"Headline {sid}") for sid in ("s1", "s2")
    }
    versions.tokens["scan_status"] = "v2"
    at.run()
    assert _lines(at) == ["stories=1", "status=2026-12-18T11:30:00+00:00"]  # only the moved group re-read

    versions.tokens["issuer_stories"] = "v2"
    at.run()
    assert _lines(at) == ["stories=2", "status=2026-12-18T11:30:00+00:00"]
    assert store["story_loads"] == 2 and store["status_loads"] == 2


def test_a_failed_read_is_never_cached(pg_probe):
    versions, store, session = pg_probe
    store["fail"] = True
    at = session()
    at.run()
    assert _lines(at) == ["stories unavailable", "status unavailable"]

    store["fail"] = False
    at.run()  # same version, within the TTL
    assert _lines(at) == ["stories=1", "status=2026-12-18T10:00:00+00:00"]


def test_an_unknown_version_reads_every_time_and_caches_nothing(pg_probe):
    versions, store, session = pg_probe
    versions.fail = True
    at = session()
    at.run()
    at.run()
    assert _lines(at) == ["stories=1", "status=2026-12-18T10:00:00+00:00"]
    assert store["story_loads"] == 2 and store["status_loads"] == 2

    versions.fail = False
    at.run()
    at.run()
    assert store["story_loads"] == 3 and store["status_loads"] == 3  # nothing was cached while unknown


def test_the_translation_cache_file_is_part_of_the_issuer_key(pg_probe, tmp_path):
    """A newly cached translation can hide a localized duplicate, so it
    must refresh the reconciled set even with no database write."""
    versions, store, session = pg_probe
    at = session()
    at.run()
    translation_service._save_cache(tmp_path, {"k": {"translated_text": "x"}})
    at.run()
    assert store["story_loads"] == 2


# --- 4. incomplete results are returned, never cached ---------------------

def test_incomplete_source_reads_are_returned_but_not_cached(monkeypatch):
    from src.ui.pages import dashboard

    calls = {"n": 0}

    def _read(settings, repositories=None):
        calls["n"] += 1
        complete = calls["n"] > 1
        return {"SEC EDGAR": dashboard.SourceRead(filings=[], candidates=[], not_material_ids=frozenset(), candidates_read=complete)}

    monkeypatch.setattr(dashboard, "_load_source_reads", _read)
    monkeypatch.setattr(data_version._SharedConnection, "_open", lambda self, s: (_ for _ in ()).throw(RuntimeError("no db")))
    with pytest.raises(dashboard._IncompleteSourceReads) as raised:
        dashboard._source_reads_versioned.__wrapped__(("postgres", "x", True), "v1", _PG)
    assert raised.value.reads["SEC EDGAR"].candidates_read is False
    assert dashboard._source_reads_complete(dashboard._source_reads_versioned.__wrapped__(("postgres", "x", True), "v1", _PG))


def test_a_theme_whose_evidence_failed_is_shown_unavailable_and_not_cached(monkeypatch):
    class _Repo:
        def __init__(self, fail):
            self.fail = fail

        def list_published_themes(self):
            return [dataclasses.make_dataclass("T", ["id"])("t1")]

        def evidence_for_theme(self, theme_id):
            if self.fail:
                raise RuntimeError("down")
            return ()

        def company_map_for_theme(self, theme_id):
            return ()

    repos = iter([_Repo(True), _Repo(False)])
    monkeypatch.setattr(backend_factory, "get_theme_repository", lambda s: next(repos))

    themes, details = shared_reads.published_themes(_PG)  # outside a script: read directly
    assert details == {"t1": None}
    themes, details = shared_reads.published_themes(_PG)
    assert details == {"t1": ((), ())}


# --- 5. same answers as main -----------------------------------------------

def _main_select_canonical_stories(stories, cache_dir):
    """main's select_canonical_stories (cbc51fc), verbatim but for the
    docstring: the reference the fast path must match exactly."""
    if len(stories) < 2:
        return stories
    superseded_ids: set[str] = set()
    story_list = list(stories.values())
    for i, candidate in enumerate(story_list):
        if candidate.id in superseded_ids or not candidate.sources:
            continue
        candidate_ref = candidate.sources[0]
        candidate_dt = daily_news_pipeline._parse_utc_datetime(candidate_ref.published_at)
        if candidate_dt is None:
            continue
        for other in story_list[i + 1:]:
            if other.id in superseded_ids or not other.sources:
                continue
            match = daily_news_pipeline._compare_using_cached_translation_only(
                cache_dir, candidate.company_name, candidate_ref.original_language,
                candidate.headline, candidate_dt, other,
            )
            if match is None:
                continue
            other_ref = other.sources[0]
            if candidate_ref.original_language == "English" and other_ref.original_language != "English":
                superseded_ids.add(other.id)
            elif other_ref.original_language == "English" and candidate_ref.original_language != "English":
                superseded_ids.add(candidate.id)
                break
            else:
                other_dt = daily_news_pipeline._parse_utc_datetime(other_ref.published_at)
                if other_dt is not None and candidate_dt <= other_dt:
                    superseded_ids.add(other.id)
                else:
                    superseded_ids.add(candidate.id)
                    break
    if not superseded_ids:
        return stories
    return {story_id: story for story_id, story in stories.items() if story_id not in superseded_ids}


_COMPANIES = ("SK hynix", "Samsung Electronics", "Tokyo Electron", "Advantest", "NVIDIA")
_LANGUAGES = ("English", "Korean", "Japanese", "French", "German")
_WORDS = "memory packaging capacity plant order wafer supply contract expansion new line".split()


def _issuer(story_id, company, language, published_at, headline, source_class=SourceClass.OFFICIAL_COMPANY):
    source = NewsSourceReference(
        publisher=f"{company} IR", source_class=source_class, url=f"https://example.test/{story_id}",
        title=headline, published_at=published_at, retrieved_at=published_at,
        original_language=language, excerpt_original="Capacity order.",
    )
    return NewsStory(
        id=story_id, company_name=company, ticker=None, theme_slug="ai-buildout", headline=headline,
        eeva_summary="Capacity order.", is_fallback_summary=False, translation_unavailable=False,
        original_title=None, sources=(source,), status=NewsStoryStatus.PUBLISHED,
        state_history=[NewsStateTransition(status=NewsStoryStatus.PUBLISHED, at=published_at)],
        materiality_tier=NewsMaterialityTier.HIGH_SIGNAL,
    )


@pytest.mark.parametrize("seed", range(12))
def test_the_reconciliation_fast_path_matches_main_exactly(seed, tmp_path):
    rng = random.Random(seed)
    stories, cache = {}, {}
    base = datetime(2026, 12, 10, tzinfo=timezone.utc)
    for i in range(rng.randint(40, 120)):
        company = rng.choice(_COMPANIES)
        language = rng.choice(_LANGUAGES)
        published = (base + timedelta(hours=rng.randint(0, 120))).isoformat() if rng.random() > 0.05 else "not a date"
        headline = " ".join(rng.choice(_WORDS) for _ in range(rng.randint(2, 7)))
        cls = SourceClass.OFFICIAL_COMPANY if rng.random() > 0.1 else SourceClass.INDEPENDENT_JOURNALISM
        stories[f"s{i}"] = _issuer(f"s{i}", company, language, published, headline, cls)
        if language != "English" and rng.random() > 0.3:
            translated = " ".join(rng.choice(_WORDS) for _ in range(rng.randint(2, 7)))
            key = translation_service._cache_key(f"localization-dedup:{company}:{language}", headline)
            cache[key] = {"translated_text": translated, "provider": "DeepL", "source_lang": "xx",
                          "target_lang": "en", "translated_at": published}
    translation_service._save_cache(tmp_path, cache)

    expected = _main_select_canonical_stories(stories, tmp_path)
    actual = daily_news_pipeline.select_canonical_stories(stories, tmp_path)
    assert list(actual) == list(expected)
    # The fixtures must actually exercise collapsing, not only "keep all".
    if seed == 0:
        assert len(expected) < len(stories)


def test_the_fast_path_skips_only_pairs_the_gates_reject():
    """The two skipped comparisons are structural gates of
    localization_dedup: a different company or the same language never
    passes, whatever the titles."""
    common = dict(candidate_source_class=SourceClass.OFFICIAL_COMPANY, existing_source_class=SourceClass.OFFICIAL_COMPANY,
                  candidate_published_at_epoch=0.0, existing_published_at_epoch=0.0)
    assert not localization_dedup._structural_gates_pass(
        candidate_company="A", existing_company="B", candidate_language="English", existing_language="Korean", **common)
    assert not localization_dedup._structural_gates_pass(
        candidate_company="A", existing_company="A", candidate_language="Korean", existing_language="Korean", **common)


def _status(provider, last_successful_at):
    from src.data_access.state_db.scan_status_repository import ProviderScanStatus

    return ProviderScanStatus(
        provider=provider, cursor_value=None, started_at=last_successful_at, completed_at=last_successful_at,
        last_successful_at=last_successful_at, items_discovered=1, candidates_created=0, skipped_unresolved_count=0,
        failure_code=None, updated_at=last_successful_at or "2026-12-18T00:00:00+00:00",
    )


def _main_refresh_label(snapshot_state, statuses):
    """main's _latest_filings_refresh_label() after its snapshot read."""
    from src.logic.formatting import fmt_time_local

    if snapshot_state != "ok" or not statuses:
        return None
    stamps = [s.last_successful_at for s in statuses.values() if s and s.last_successful_at]
    if not stamps:
        return None
    clock, zone = fmt_time_local(max(stamps))
    return f"Filings refreshed {clock} {zone}" if clock else None


@pytest.mark.parametrize("statuses", [
    {"edgar": _status("edgar", "2026-12-18T19:31:00+00:00"), "dart": _status("dart", "2026-12-18T18:02:00+00:00")},
    {"edgar": _status("edgar", None)},
    {},
])
def test_the_refresh_label_reads_the_same_rows_without_the_radar_snapshot(monkeypatch, statuses):
    from src.ui import ui
    from src.ui.pages import radar_inbox

    monkeypatch.setattr(ui, "get_settings", lambda: Settings(db_backend="sqlite", state_db_path=Path("/nonexistent.db")))
    monkeypatch.setattr(shared_reads, "scan_statuses", lambda settings: statuses)
    monkeypatch.setattr(radar_inbox, "_load_dashboard_snapshot", lambda *a, **k: pytest.fail("snapshot built"))

    assert ui._latest_filings_refresh_label() == _main_refresh_label("ok", statuses)


def test_an_unreadable_scan_status_shows_no_refresh_time(monkeypatch):
    from src.ui import ui

    def _boom(settings):
        raise RuntimeError("down")

    monkeypatch.setattr(ui, "get_settings", lambda: Settings(db_backend="sqlite", state_db_path=Path("/nonexistent.db")))
    monkeypatch.setattr(shared_reads, "scan_statuses", _boom)
    assert ui._latest_filings_refresh_label() is None


def _filing(rcept_no, source, hours_ago):
    at = (NOW - timedelta(hours=hours_ago, minutes=30)).isoformat()
    return FilingEvent(
        rcept_no=rcept_no, corp_code="C1", corp_name="NVIDIA", stock_code="NVDA", report_nm=f"Filing {rcept_no}",
        rcept_dt=at[:10], flr_nm="NVIDIA", theme_slug="ai-buildout", source_url=f"https://example.test/{rcept_no}",
        retrieved_at=at, source_name=source, original_language="English",
    )


def _candidate(rcept_no, source, status, hours_ago, confidence="Moderate"):
    at = (NOW - timedelta(hours=hours_ago, minutes=30)).isoformat()
    return CandidateSignal(
        id=f"cand-{rcept_no}", filing=_filing(rcept_no, source, hours_ago),
        matched_rules=["material_agreement:8-K item 1.01"], confidence=confidence, status=status,
        state_history=[StateTransition(status=status, at=at)],
    )


def test_signals_from_this_renders_candidates_match_the_signal_repository(monkeypatch):
    from src.data_access.postgres_state_db import candidate_repository
    from src.data_access.postgres_state_db.signal_repository import PostgresSignalRepository
    from src.ui.pages import dashboard

    by_source = {
        "OpenDART / DART": [_candidate("d1", "OpenDART / DART", CandidateStatus.PUBLISHED, 3)],
        "SEC EDGAR": [_candidate("e1", "SEC EDGAR", CandidateStatus.NEEDS_REVIEW, 2),
                      _candidate("e2", "SEC EDGAR", CandidateStatus.PUBLISHED, 5, "High")],
        "EDINET": [_candidate("j1", "EDINET", CandidateStatus.PUBLISHED, 1, "Low")],
    }
    monkeypatch.setattr(candidate_repository, "load_candidates", lambda conn, source: {c.id: c for c in by_source[source]})
    reads = {source: dashboard.SourceRead(filings=[], candidates=list(cands), not_material_ids=frozenset())
             for source, cands in by_source.items()}

    assert dashboard._signals_from_source_reads(_PG, reads) == PostgresSignalRepository(conn=None).get_all_signals()
    # A failed candidate read falls back to the repository, never a partial list.
    reads["EDINET"] = dataclasses.replace(reads["EDINET"], candidates=[], candidates_read=False)
    assert dashboard._signals_from_source_reads(_PG, reads) is None
    assert dashboard._signals_from_source_reads(Settings(db_backend="sqlite"), reads) is None


# --- 6. the whole Today page: main's path and the new one, same output ----

def _seed_today(tmp_path):
    settings = Settings(db_backend="sqlite", state_db_path=tmp_path / "state.db", cache_dir=tmp_path / "data" / "cache")
    for source, key in (("OpenDART / DART", "d"), ("SEC EDGAR", "e"), ("EDINET", "j")):
        backend_factory.get_candidate_repository(settings, source).upsert_new_candidates([
            _candidate(f"{key}1", source, CandidateStatus.PUBLISHED, 2),
            _candidate(f"{key}2", source, CandidateStatus.NEEDS_REVIEW, 6),
            _candidate(f"{key}3", source, CandidateStatus.NOT_MATERIAL, 30),
        ])
    hours = lambda h: (NOW - timedelta(hours=h, minutes=30)).isoformat()  # noqa: E731
    daily_news_backend.get_daily_news_repository(settings).upsert_new_stories([
        _issuer("pair-en", "SK hynix", "English", hours(5), "SK hynix expands memory packaging capacity with new plant"),
        _issuer("pair-ko", "SK hynix", "Korean", hours(5), "SK hynix native title"),
        _issuer("solo", "NVIDIA", "English", hours(9), "NVIDIA signs supply contract for new line"),
    ])
    translation_service._save_cache(settings.cache_dir, {
        translation_service._cache_key("localization-dedup:SK hynix:Korean", "SK hynix native title"): {
            "translated_text": "SK hynix expands memory packaging capacity with new plant", "provider": "DeepL",
            "source_lang": "ko", "target_lang": "en", "translated_at": hours(5)},
    })
    daily_news_backend.get_editorial_story_repository(settings).upsert_new_stories([
        EditorialStory(id=f"ed-{i}", headline=f"Chipmaker {i} signs $2 billion packaging contract", publisher="Fictional Wire",
                       source_url=f"https://example.test/news/{i}", published_at=hours(3 + i), retrieved_at=hours(3 + i),
                       excerpt="The company signed a $2 billion packaging contract.", matched_companies=("NVIDIA",),
                       matched_themes=("ai-buildout",), source_feed_id="fictional", materiality_tier=tier)
        for i, tier in enumerate((NewsMaterialityTier.HIGH_SIGNAL, NewsMaterialityTier.WATCHLIST, NewsMaterialityTier.BACKGROUND))
    ])
    backend_factory.get_scan_status_repository(settings).upsert_scan_status(_status("edgar", hours(1)))
    from src.data_access.state_db.coverage_status_repository import InstrumentLaneCoverage

    backend_factory.get_coverage_status_repository(settings).upsert_coverage_status(InstrumentLaneCoverage(
        issuer_id="nvidia", lane="edgar", expected=True, coverage_state="Covered", last_attempt_at=hours(1),
        last_success_at=hours(1), last_no_data_at=None, last_item_at=hours(1), last_material_item_at=hours(1),
        consecutive_empty_runs=0, consecutive_failures=0, failure_class=None, blocking_reason="", updated_at=hours(1)))


def _render_today(monkeypatch, tmp_path):
    import streamlit.user_info as user_info_module

    import src.config.settings as settings_module

    monkeypatch.setattr(user_info_module, "_get_user_info", lambda: {"is_logged_in": True, "email": "reader@example.test"})
    monkeypatch.delenv("EDGE_PRIVATE_BETA_ALLOWED_EMAILS", raising=False)
    monkeypatch.setenv("EDGE_DB_BACKEND", "sqlite")
    monkeypatch.setenv("EDGE_STATE_DB_PATH", str(tmp_path / "state.db"))
    monkeypatch.setattr(settings_module, "PROJECT_ROOT", tmp_path)  # cache_dir = tmp_path/data/cache
    at = AppTest.from_file(str(REPO_ROOT / "app.py"), default_timeout=60)
    at.run()  # Home
    return at


def _page_markdown(at):
    assert not at.exception, at.exception
    return [m.value for m in at.markdown] + [m.value for m in at.sidebar.markdown]


def test_today_renders_the_same_cards_counts_and_order_as_main(monkeypatch, tmp_path):
    """The same fixture rendered (a) through main's path — no version
    cache, main's reconciliation and refresh-label code — and (b) through
    the version-keyed path, first on a miss and then on a hit."""
    from src.data_access import container
    from src.ui import ui
    from src.ui.pages import dashboard

    _seed_today(tmp_path)
    at = _render_today(monkeypatch, tmp_path)

    # (a) main's path.
    with monkeypatch.context() as main_path:
        main_path.setattr(daily_news_pipeline, "select_canonical_stories", _main_select_canonical_stories)

        def _main_label():
            statuses = backend_factory.get_scan_status_repository(ui.get_settings()).get_all_scan_statuses()
            return _main_refresh_label("ok", statuses)

        main_path.setattr(ui, "_latest_filings_refresh_label", _main_label)
        main_path.setattr(dashboard, "_latest_filings_refresh_label", _main_label)
        at.run()
        expected = _page_markdown(at)

    # (b) the version-keyed path: Postgres's routing over the same stores
    # (no shared connection, so every miss reads through the factories).
    versions = _Versions()
    monkeypatch.setattr(data_version, "supported", lambda settings: True)
    monkeypatch.setattr(data_version, "_read_all", versions)
    monkeypatch.setattr(data_version._SharedConnection, "_open", lambda self, s: (_ for _ in ()).throw(RuntimeError("no db")))
    signal_repositories = []
    real_factory = backend_factory.get_signal_repository
    monkeypatch.setattr(backend_factory, "get_signal_repository", lambda s: signal_repositories.append(1) or real_factory(s))
    story_reads.clear_cache()
    shared_reads.clear_cache()
    dashboard._source_reads_versioned.clear()

    at.run()
    miss = _page_markdown(at)
    reads_on_hit = []
    for name in ("get_candidate_repository", "get_filing_event_repository", "get_scan_status_repository",
                 "get_coverage_status_repository", "get_theme_repository"):
        real = getattr(backend_factory, name)
        monkeypatch.setattr(backend_factory, name, lambda *a, _n=name, _r=real: reads_on_hit.append(_n) or _r(*a))
    real_stories = daily_news_backend.get_daily_news_repository
    monkeypatch.setattr(daily_news_backend, "get_daily_news_repository", lambda s: reads_on_hit.append("stories") or real_stories(s))
    at.run()
    hit = _page_markdown(at)

    assert miss == expected
    assert hit == expected
    assert signal_repositories == []  # signals came from this render's own candidates
    assert reads_on_hit == []  # the hit served every section from the cache
    assert versions.reads == 2  # one version read per rerun
    joined = "\n".join(expected)
    assert "Radar Signals" in joined  # the fixture exercises every section
    assert "SK hynix native title" not in joined and "expands memory packaging capacity" in joined
    assert "Filings refreshed" in joined and "Updated" in joined
    assert container is not None
