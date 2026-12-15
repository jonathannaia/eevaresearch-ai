"""Durable-State Phase 4M-0 — scripts/resolve_tracked_identifiers.py:
argument validation, explicit-settings construction, and idempotent
persistence into the selected repository. No real network call anywhere
in this file — cik_resolver.resolve_and_cache/corp_code_resolver.resolve_and_cache
are always monkeypatched (both real functions make live HTTP calls);
EdgarClient/DartClient construction itself is real but network-free
(both are lazy — see their own __init__)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from scripts import resolve_tracked_identifiers as bootstrap
from src.data_access.dart import corp_code_resolver
from src.data_access.dart.corp_code_resolver import ResolutionResult, ResolvedCorpCode
from src.data_access.edgar import cik_resolver
from src.data_access.edgar.cik_resolver import CikResolutionResult, ResolvedCik
from src.data_access.state_db import connection as sqlite_connection
from src.data_access.state_db import identifier_repository as sqlite_identifiers
from src.data_access.state_db import schema as sqlite_schema

from tests._postgres_test_support import pg_isolated_dsn  # noqa: F401


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- Argument validation — no client constructed, no resolver called ---

def test_sqlite_backend_without_sqlite_path_fails_before_any_resolution(monkeypatch):
    called = []
    monkeypatch.setattr(cik_resolver, "resolve_and_cache", lambda *a, **kw: called.append(1))
    rc = bootstrap.main(["--source", "edgar", "--backend", "sqlite", "--edgar-user-agent", "Test test@example.com"])
    assert rc == 2
    assert called == []


def test_postgres_backend_without_dsn_env_var_fails_before_any_resolution(monkeypatch):
    called = []
    monkeypatch.setattr(cik_resolver, "resolve_and_cache", lambda *a, **kw: called.append(1))
    rc = bootstrap.main(["--source", "edgar", "--backend", "postgres", "--edgar-user-agent", "Test test@example.com"])
    assert rc == 2
    assert called == []


def test_postgres_backend_with_unset_dsn_env_var_fails_before_any_resolution(monkeypatch):
    monkeypatch.delenv("EEVA_TEST_UNSET_DSN_VAR", raising=False)
    called = []
    monkeypatch.setattr(cik_resolver, "resolve_and_cache", lambda *a, **kw: called.append(1))
    rc = bootstrap.main([
        "--source", "edgar", "--backend", "postgres", "--dsn-env-var", "EEVA_TEST_UNSET_DSN_VAR",
        "--edgar-user-agent", "Test test@example.com",
    ])
    assert rc == 2
    assert called == []


def test_edgar_source_without_user_agent_fails_before_any_resolution(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(cik_resolver, "resolve_and_cache", lambda *a, **kw: called.append(1))
    rc = bootstrap.main(["--source", "edgar", "--backend", "sqlite", "--sqlite-path", str(tmp_path / "state.db")])
    assert rc == 2
    assert called == []


def test_dart_source_without_api_key_fails_before_any_resolution(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(corp_code_resolver, "resolve_and_cache", lambda *a, **kw: called.append(1))
    rc = bootstrap.main(["--source", "dart", "--backend", "sqlite", "--sqlite-path", str(tmp_path / "state.db")])
    assert rc == 2
    assert called == []


# --- Successful SQLite resolution + persistence ---

def _sqlite_conn(path):
    conn = sqlite_connection.connect(path)
    sqlite_schema.migrate(conn)
    return conn


def test_edgar_sqlite_success_persists_resolved_identifier_and_returns_zero(tmp_path, monkeypatch):
    db_path = tmp_path / "state.db"
    now = _now()

    def fake_resolve(client, tickers, cache_dir):
        return CikResolutionResult(
            resolved={"NVDA": ResolvedCik(cik="0000045810", company_name="NVIDIA CORP", source="test-fixture", retrieved_at=now)},
            missing_tickers=(),
        )

    monkeypatch.setattr(cik_resolver, "resolve_and_cache", fake_resolve)
    rc = bootstrap.main([
        "--source", "edgar", "--backend", "sqlite", "--sqlite-path", str(db_path),
        "--edgar-user-agent", "Test test@example.com",
    ])
    assert rc == 0

    conn = _sqlite_conn(db_path)
    record = sqlite_identifiers.get_resolved_identifier(conn, "SEC EDGAR", "NVDA")
    assert record is not None
    assert record.identifier == "0000045810"
    assert record.display_name == "NVIDIA CORP"
    # No JSON cache written anywhere in the repo's own cache_dir (a
    # disposable tempdir, never the real local cache directory) —
    # confirms the sqlite path was actually used, not a silent JSON fallback.
    assert not (tmp_path / "edgar_ciks.json").exists()


def test_dart_sqlite_success_persists_resolved_identifier_and_returns_zero(tmp_path, monkeypatch):
    db_path = tmp_path / "state.db"
    now = _now()

    def fake_resolve(client, krx_codes, cache_dir):
        return ResolutionResult(
            resolved={"005930": ResolvedCorpCode(corp_code="00126380", corp_name="Samsung Electronics", source="test-fixture", retrieved_at=now)},
            missing_krx_codes=(),
        )

    monkeypatch.setattr(corp_code_resolver, "resolve_and_cache", fake_resolve)
    rc = bootstrap.main([
        "--source", "dart", "--backend", "sqlite", "--sqlite-path", str(db_path),
        "--dart-api-key", "test-key",
    ])
    assert rc == 0

    conn = _sqlite_conn(db_path)
    record = sqlite_identifiers.get_resolved_identifier(conn, "OpenDART / DART", "005930")
    assert record is not None
    assert record.identifier == "00126380"
    assert record.display_name == "Samsung Electronics"


def test_rerunning_the_same_resolution_is_idempotent_no_duplicate_or_error(tmp_path, monkeypatch):
    db_path = tmp_path / "state.db"
    now = _now()

    def fake_resolve(client, tickers, cache_dir):
        return CikResolutionResult(
            resolved={"NVDA": ResolvedCik(cik="0000045810", company_name="NVIDIA CORP", source="test-fixture", retrieved_at=now)},
            missing_tickers=(),
        )

    monkeypatch.setattr(cik_resolver, "resolve_and_cache", fake_resolve)
    args = [
        "--source", "edgar", "--backend", "sqlite", "--sqlite-path", str(db_path),
        "--edgar-user-agent", "Test test@example.com",
    ]
    assert bootstrap.main(args) == 0
    assert bootstrap.main(args) == 0

    conn = _sqlite_conn(db_path)
    all_records = sqlite_identifiers.load_resolved_identifiers(conn, "SEC EDGAR")
    assert len(all_records) == 1


def test_resolver_reported_error_returns_one_and_persists_nothing(tmp_path, monkeypatch):
    db_path = tmp_path / "state.db"

    def fake_resolve(client, tickers, cache_dir):
        return CikResolutionResult(resolved={}, missing_tickers=tuple(tickers), error="EdgarError")

    monkeypatch.setattr(cik_resolver, "resolve_and_cache", fake_resolve)
    rc = bootstrap.main([
        "--source", "edgar", "--backend", "sqlite", "--sqlite-path", str(db_path),
        "--edgar-user-agent", "Test test@example.com",
    ])
    assert rc == 1
    # No database file created — resolution failed before any persistence attempt.
    conn = _sqlite_conn(db_path)
    assert sqlite_identifiers.load_resolved_identifiers(conn, "SEC EDGAR") == {}


def test_resolver_exception_is_sanitized_never_leaks_raw_message(tmp_path, monkeypatch, capsys):
    def raising_resolve(client, tickers, cache_dir):
        raise RuntimeError("some raw internal detail that must never be printed")

    monkeypatch.setattr(cik_resolver, "resolve_and_cache", raising_resolve)
    rc = bootstrap.main([
        "--source", "edgar", "--backend", "sqlite", "--sqlite-path", str(tmp_path / "state.db"),
        "--edgar-user-agent", "Test test@example.com",
    ])
    assert rc == 1
    captured = capsys.readouterr()
    assert "some raw internal detail" not in captured.err
    assert "RuntimeError" in captured.err


# --- Real Postgres path (skips softly if the local disposable container isn't running) ---

def test_edgar_postgres_success_persists_resolved_identifier_and_returns_zero(pg_isolated_dsn, monkeypatch):
    now = _now()

    def fake_resolve(client, tickers, cache_dir):
        return CikResolutionResult(
            resolved={"NVDA": ResolvedCik(cik="0000045810", company_name="NVIDIA CORP", source="test-fixture", retrieved_at=now)},
            missing_tickers=(),
        )

    monkeypatch.setattr(cik_resolver, "resolve_and_cache", fake_resolve)
    monkeypatch.setenv("EEVA_TEST_PG_DSN", pg_isolated_dsn)
    rc = bootstrap.main([
        "--source", "edgar", "--backend", "postgres", "--dsn-env-var", "EEVA_TEST_PG_DSN",
        "--edgar-user-agent", "Test test@example.com",
    ])
    assert rc == 0

    from src.data_access.postgres_state_db import connection as postgres_connection
    from src.data_access.postgres_state_db import identifier_repository as postgres_identifiers
    from src.data_access.postgres_state_db import schema as postgres_schema

    conn = postgres_connection.connect(pg_isolated_dsn)
    postgres_schema.migrate(conn)
    record = postgres_identifiers.get_resolved_identifier(conn, "SEC EDGAR", "NVDA")
    assert record is not None
    assert record.identifier == "0000045810"


# --- --dry-run -----------------------------------------------------------------


class _Rec:
    def __init__(self, identifier): self.identifier = identifier


def test_the_plan_separates_additions_from_silent_overwrites():
    """The CHANGE group is the one worth seeing before a write: upsert
    is insert-or-replace, so an identifier moving under a ticker we had
    already resolved would be overwritten without a trace. It is either
    a real re-listing or a resolution gone wrong, and the operator has
    to be the one to tell which."""
    from scripts.resolve_tracked_identifiers import _plan

    existing = {"AAA": _Rec("0000000001"), "BBB": _Rec("0000000002")}
    resolved = {
        "AAA": ("0000000001", "Unchanged Co", "m", "t"),
        "BBB": ("0000000099", "Moved Co", "m", "t"),
        "CCC": ("0000000003", "New Co", "m", "t"),
    }
    added, changed, unchanged = _plan(existing, resolved)
    assert added == [("CCC", "0000000003", "New Co")]
    assert changed == [("BBB", "0000000002", "0000000099", "Moved Co")]
    assert unchanged == [("AAA", "0000000001", "Unchanged Co")]


def test_an_empty_repository_makes_everything_an_addition():
    from scripts.resolve_tracked_identifiers import _plan

    added, changed, unchanged = _plan({}, {"AAA": ("1", "A", "m", "t")})
    assert len(added) == 1 and changed == [] and unchanged == []


def test_the_plan_is_ordered_so_two_runs_are_comparable():
    from scripts.resolve_tracked_identifiers import _plan

    resolved = {t: (t, t, "m", "t") for t in ("ZZZ", "AAA", "MMM")}
    added, _, _ = _plan({}, resolved)
    assert [t for t, _, _ in added] == ["AAA", "MMM", "ZZZ"]


def test_dry_run_writes_nothing_and_a_real_run_reads_back(tmp_path, monkeypatch, capsys):
    """One test for both halves, because the guarantee is the pair: the
    dry run must not write, and the real run must not be believed
    without re-reading through a fresh handle."""
    import scripts.resolve_tracked_identifiers as R

    written: list[tuple] = []
    store: dict[str, _Rec] = {}

    class _Repo:
        conn = object()

        def load_identifiers(self):
            return dict(store)

    def _fake_upsert(conn, source, ticker, record):
        written.append((ticker, record.identifier))
        store[ticker] = _Rec(record.identifier)

    monkeypatch.setattr(R.backend_factory, "get_identifier_repository", lambda s, d: _Repo())
    monkeypatch.setattr(R, "sqlite_upsert_resolved_identifier", _fake_upsert)
    monkeypatch.setattr(R, "get_tracked_companies_for_source", lambda d: [])

    class _Result:
        resolved = {"AAA": type("R", (), {"corp_code": "0001", "corp_name": "A Co", "source": "m", "retrieved_at": "t"})()}
        missing_krx_codes = ()
        error = None

    monkeypatch.setattr(R.corp_code_resolver, "resolve_and_cache", lambda *a, **k: _Result())
    monkeypatch.setattr(R, "DartClient", lambda key: object())

    argv = ["--source", "dart", "--backend", "sqlite", "--sqlite-path", str(tmp_path / "s.db"),
            "--dart-api-key", "x"]

    assert R.main(argv + ["--dry-run"]) == 0
    assert written == [], "a dry run wrote to the repository"
    assert "DRY RUN" in capsys.readouterr().out

    assert R.main(argv) == 0
    assert written == [("AAA", "0001")]
    out = capsys.readouterr().out
    assert "read-back (fresh connection)" in out
    assert "not readable back as intended: 0" in out


def test_a_write_that_does_not_land_is_reported_as_incomplete(tmp_path, monkeypatch, capsys):
    """The failure this read-back exists for: a run that reports success
    while the repository holds nothing."""
    import scripts.resolve_tracked_identifiers as R

    class _Repo:
        conn = object()

        def load_identifiers(self):
            return {}  # nothing ever lands

    monkeypatch.setattr(R.backend_factory, "get_identifier_repository", lambda s, d: _Repo())
    monkeypatch.setattr(R, "sqlite_upsert_resolved_identifier", lambda *a, **k: None)
    monkeypatch.setattr(R, "get_tracked_companies_for_source", lambda d: [])

    class _Result:
        resolved = {"AAA": type("R", (), {"corp_code": "0001", "corp_name": "A", "source": "m", "retrieved_at": "t"})()}
        missing_krx_codes = ()
        error = None

    monkeypatch.setattr(R.corp_code_resolver, "resolve_and_cache", lambda *a, **k: _Result())
    monkeypatch.setattr(R, "DartClient", lambda key: object())

    code = R.main(["--source", "dart", "--backend", "sqlite", "--sqlite-path", str(tmp_path / "s.db"),
                   "--dart-api-key", "x"])
    assert code == 1, "a write that did not land must not report success"
    assert "WRITE INCOMPLETE" in capsys.readouterr().err


# --- --ticker: resolve a named subset of the tracked list ---------------------


class _Tracked:
    def __init__(self, key): self.krx_code = key


class _Cik:
    def __init__(self, cik): self.cik, self.company_name, self.source, self.retrieved_at = cik, cik, "m", "t"


def _edgar_harness(monkeypatch, *, tracked, resolver_returns, store):
    """Wires main() to a fake tracked list, a fake EDGAR resolver and an
    in-memory store. Returns (calls, written): the ticker lists the
    resolver was asked for, and every (ticker, cik) upserted."""
    import scripts.resolve_tracked_identifiers as R

    calls: list[list[str]] = []
    written: list[tuple[str, str]] = []

    class _Repo:
        conn = object()

        def load_identifiers(self):
            return dict(store)

    def _fake_upsert(conn, source, ticker, record):
        written.append((ticker, record.identifier))
        store[ticker] = _Rec(record.identifier)

    def _fake_resolve(client, tickers, cache_dir):
        calls.append(list(tickers))
        return CikResolutionResult(
            resolved={t: _Cik(c) for t, c in resolver_returns.items()}, missing_tickers=(),
        )

    monkeypatch.setattr(R, "get_tracked_companies_for_source", lambda d: [_Tracked(k) for k in tracked])
    monkeypatch.setattr(R.backend_factory, "get_identifier_repository", lambda s, d: _Repo())
    monkeypatch.setattr(R, "sqlite_upsert_resolved_identifier", _fake_upsert)
    monkeypatch.setattr(R.cik_resolver, "resolve_and_cache", _fake_resolve)
    return calls, written


def _edgar_argv(tmp_path, *extra):
    return ["--source", "edgar", "--backend", "sqlite", "--sqlite-path", str(tmp_path / "s.db"),
            "--edgar-user-agent", "Test test@example.com", *extra]


def test_ticker_resolves_only_the_named_keys_in_tracked_order(tmp_path, monkeypatch):
    """Case-insensitive on input, but the resolver is asked for the
    registry's own spelling, in registry order, each key once."""
    import scripts.resolve_tracked_identifiers as R

    calls, _ = _edgar_harness(monkeypatch, tracked=["NVDA", "ASML", "FN"],
                              resolver_returns={"FN": "0000000003", "NVDA": "0000000001"}, store={})
    assert R.main(_edgar_argv(tmp_path, "--ticker", "fn", "--ticker", "NVDA", "--ticker", "FN", "--dry-run")) == 0
    assert calls == [["NVDA", "FN"]]


def test_an_untracked_ticker_stops_the_run_before_any_resolution(tmp_path, monkeypatch, capsys):
    """--ticker narrows the tracked list; it can never widen it. A typo
    or an issuer nobody added to the registry must not reach SEC."""
    import scripts.resolve_tracked_identifiers as R

    calls, written = _edgar_harness(monkeypatch, tracked=["NVDA", "FN"],
                                    resolver_returns={}, store={})
    assert R.main(_edgar_argv(tmp_path, "--ticker", "FN", "--ticker", "ZZZZ")) == 2
    assert calls == [] and written == []
    assert "ZZZZ" in capsys.readouterr().err


def test_a_ticker_run_never_writes_a_key_it_was_not_given(tmp_path, monkeypatch, capsys):
    """The resolver hands back its whole cache, so it can return keys
    this run did not ask for. Those must not be written: leaving an
    issuer alone means not touching its row, not merely not asking."""
    import scripts.resolve_tracked_identifiers as R

    store = {"ASML": _Rec("0000000002")}
    _, written = _edgar_harness(
        monkeypatch, tracked=["ASML", "FN"],
        resolver_returns={"FN": "0000000003", "ASML": "0000000099"}, store=store,
    )
    assert R.main(_edgar_argv(tmp_path, "--ticker", "FN")) == 0
    assert written == [("FN", "0000000003")]
    assert store["ASML"].identifier == "0000000002"
    out = capsys.readouterr().out
    assert "scope: 1 of 2 tracked SEC EDGAR keys: FN" in out
    assert "ASML" not in out.split("scope:")[1]


def test_a_ticker_dry_run_plans_only_the_named_keys_and_writes_nothing(tmp_path, monkeypatch, capsys):
    import scripts.resolve_tracked_identifiers as R

    _, written = _edgar_harness(
        monkeypatch, tracked=["ASML", "FN", "GEV"],
        resolver_returns={"FN": "0000000003", "GEV": "0000000004", "ASML": "0000000002"}, store={},
    )
    assert R.main(_edgar_argv(tmp_path, "--ticker", "FN", "--ticker", "GEV", "--dry-run")) == 0
    assert written == []
    out = capsys.readouterr().out
    assert "would add 2   would change 0" in out
    assert "ADD     FN" in out and "ADD     GEV" in out and "ASML" not in out.split("scope:")[1]


def test_without_ticker_the_whole_tracked_list_is_resolved(tmp_path, monkeypatch):
    import scripts.resolve_tracked_identifiers as R

    calls, _ = _edgar_harness(monkeypatch, tracked=["NVDA", "ASML", "FN"], resolver_returns={}, store={})
    assert R.main(_edgar_argv(tmp_path, "--dry-run")) == 0
    assert calls == [["NVDA", "ASML", "FN"]]
