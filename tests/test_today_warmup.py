"""Launch speed pass (design/DECISIONS.md 2026-12-19): Today's warm
generation (src/ui/today_warmup.py), the /healthz readiness it backs, and
the per-session work moved off the first page's critical path.

Offline: fake version reads, fake stores and fake connections; no thread
is started except where a test starts one on purpose, and it is stopped.

The two properties the request named are sections 3 and 4:
  * a failed warm-up caches nothing and the page reads normally;
  * nothing older than the current data version is shown as current:
    a generation is used for a render only when its keys equal the
    versions that render read ("hit"), or, briefly, WHOLE (with its own
    scan time behind "Updated") while the next one builds ("previous").
"""
from __future__ import annotations

import asyncio
import dataclasses
import pickle
import subprocess
import threading
import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.config.settings import Settings
from src.data_access import backend_factory
from src.data_access.daily_news import daily_news_backend
from src.data_access.postgres_state_db import data_version as pg_data_version
from src.ui import data_version, render_timing, shared_reads, story_reads, today_warmup

REPO_ROOT = Path(__file__).resolve().parents[1]
_PG = Settings(db_backend="postgres", state_db_url="postgresql://fake-host/fake-db")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    story_reads.clear_cache()
    shared_reads.clear_cache()
    data_version.reset()
    monkeypatch.delenv("EDGE_TODAY_WARMUP_ENABLED", raising=False)
    yield
    story_reads.clear_cache()
    shared_reads.clear_cache()
    data_version.reset()


def _tokens(value="v1"):
    return {group: value for group in pg_data_version.VERSION_GROUPS}


def _generation(keys, values, built_at=None):
    payloads = {kind: pickle.dumps(values.get(kind)) for kind in today_warmup.KIND_GROUPS}
    return today_warmup.Generation(keys=keys, payloads=payloads, built_at=time.monotonic() if built_at is None else built_at)


def _keys(tokens, settings=_PG):
    return today_warmup.keys_from_versions(tokens, today_warmup._translation_token(settings))


# --- 1. keys -----------------------------------------------------------------

def test_keys_name_each_kinds_own_group_and_the_translation_file():
    tokens = _tokens()
    tokens["radar"] = "r7"
    keys = today_warmup.keys_from_versions(tokens, "123:456")
    assert set(keys) == set(today_warmup.KIND_GROUPS)
    assert keys["source_reads"] == "r7"
    assert keys["scan_statuses"] == "v1"
    # Reconciliation reads the translation cache file, as the issuer
    # loader's own key does (story_reads._issuer_version).
    assert keys["issuer_bundle"] == "v1#123:456"


@pytest.mark.parametrize("versions", [None, {}, {"scan_status": "v1"}])
def test_a_missing_group_gives_no_keys_at_all(versions):
    assert today_warmup.keys_from_versions(versions, "absent") is None


def test_every_kind_maps_to_a_real_version_group():
    assert set(today_warmup.KIND_GROUPS.values()) <= set(pg_data_version.VERSION_GROUPS)


def test_each_value_is_a_fresh_copy():
    """Like an st.cache_data hit: two sessions never share an object."""
    generation = _generation(_keys(_tokens()), {"scan_statuses": {"edgar": ["x"]}})
    first = generation.value("scan_statuses")
    first["edgar"].append("mutated")
    assert generation.value("scan_statuses") == {"edgar": ["x"]}


# --- 2. choose(): when a render may use a generation -------------------------

def _warmer_with(generation=None):
    warmer = today_warmup.Warmer()
    warmer.current = generation
    return warmer


def test_no_generation_reads_normally_and_asks_for_one():
    warmer = _warmer_with(None)
    assert warmer.choose(_PG, _tokens()) is None
    assert warmer.requested_at is not None


def test_matching_keys_are_a_hit():
    generation = _generation(_keys(_tokens()), {})
    warmer = _warmer_with(generation)
    assert warmer.choose(_PG, _tokens()) == (generation, "hit")
    assert warmer.requested_at is None


def test_moved_versions_serve_the_previous_generation_only_while_its_rebuild_is_young(monkeypatch):
    generation = _generation(_keys(_tokens("v1")), {})
    warmer = _warmer_with(generation)
    clock = {"now": generation.built_at + 5}
    monkeypatch.setattr(today_warmup.time, "monotonic", lambda: clock["now"])

    assert warmer.choose(_PG, _tokens("v2")) == (generation, "previous")
    requested = warmer.requested_at

    clock["now"] = requested + today_warmup.PREVIOUS_MAX_SECONDS - 1
    assert warmer.choose(_PG, _tokens("v2")) == (generation, "previous")
    assert warmer.requested_at == requested  # the open request is not reset

    clock["now"] = requested + today_warmup.PREVIOUS_MAX_SECONDS + 1
    assert warmer.choose(_PG, _tokens("v2")) is None


def test_a_build_that_failed_after_the_request_ends_previous_at_once(monkeypatch):
    generation = _generation(_keys(_tokens("v1")), {})
    warmer = _warmer_with(generation)
    assert warmer.choose(_PG, _tokens("v2"))[1] == "previous"
    warmer.failed_at = time.monotonic()
    assert warmer.choose(_PG, _tokens("v2")) is None


def test_a_generation_past_the_cache_ttl_is_never_used_even_if_keys_match(monkeypatch):
    generation = _generation(_keys(_tokens()), {}, built_at=1000.0)
    warmer = _warmer_with(generation)
    monkeypatch.setattr(today_warmup.time, "monotonic", lambda: 1000.0 + today_warmup.MAX_AGE_SECONDS + 1)
    assert warmer.choose(_PG, _tokens()) is None
    assert warmer.requested_at is not None


def test_unknown_versions_are_never_matched(monkeypatch):
    warmer = _warmer_with(_generation(_keys(_tokens()), {}))
    assert warmer.choose(_PG, {"scan_status": "v1"}) is None


# --- 3. tick(): a failed build caches nothing --------------------------------

class _Holder:
    def __init__(self):
        self.lock = threading.RLock()
        self.discarded = 0

    def acquire(self, settings):
        return object()

    def discard(self):
        self.discarded += 1


def test_a_failed_build_stores_nothing_and_logs_one_sanitized_line(monkeypatch, capsys):
    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: _tokens())

    def _boom(settings, conn):
        raise RuntimeError("password=hunter2 host=db.internal")

    monkeypatch.setattr(today_warmup, "build_generation", _boom)
    warmer, holder = _warmer_with(None), _Holder()
    warmer.tick(_PG, holder)

    assert warmer.current is None
    assert warmer.failures == 1 and warmer.failed_at is not None
    assert holder.discarded == 1  # a suspect connection is dropped
    out = capsys.readouterr().out
    assert out.strip() == "[warmup] Today warm-up build failed; pages read the stores directly."
    assert "hunter2" not in out and "db.internal" not in out


def test_a_failed_rebuild_keeps_the_last_good_generation_but_never_as_current(monkeypatch):
    """The old generation stays only for renders whose versions still
    equal its keys; once the versions moved and a build failed, renders
    read the stores."""
    old = _generation(_keys(_tokens("v1")), {})
    warmer = _warmer_with(old)
    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: _tokens("v2"))
    monkeypatch.setattr(today_warmup, "build_generation", lambda s, c: (_ for _ in ()).throw(RuntimeError("x")))
    warmer.request()
    warmer.tick(_PG, _Holder())

    assert warmer.current is old
    assert warmer.choose(_PG, _tokens("v1")) == (old, "hit")
    assert warmer.choose(_PG, _tokens("v2")) is None


def test_a_version_read_that_fails_is_a_failed_tick(monkeypatch):
    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: (_ for _ in ()).throw(OSError("down")))
    warmer = _warmer_with(None)
    warmer.tick(_PG, _Holder())
    assert warmer.current is None and warmer.failures == 1


def test_an_unchanged_version_does_not_rebuild_until_due(monkeypatch):
    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: _tokens())
    builds = []

    def _build(settings, conn):
        builds.append(1)
        return _generation(_keys(_tokens()), {})

    monkeypatch.setattr(today_warmup, "build_generation", _build)
    warmer = _warmer_with(None)
    warmer.tick(_PG, _Holder())
    warmer.tick(_PG, _Holder())
    assert len(builds) == 1 and warmer.builds == 1

    warmer.current = dataclasses.replace(warmer.current, built_at=time.monotonic() - today_warmup.REBUILD_AFTER_SECONDS - 1)
    warmer.tick(_PG, _Holder())
    assert len(builds) == 2


def test_a_moved_version_rebuilds_and_answers_the_open_request(monkeypatch):
    tokens = {"now": _tokens("v1")}
    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: dict(tokens["now"]))
    monkeypatch.setattr(today_warmup, "build_generation", lambda s, c: _generation(_keys(tokens["now"]), {}))
    warmer = _warmer_with(None)
    warmer.tick(_PG, _Holder())

    tokens["now"] = _tokens("v2")
    assert warmer.choose(_PG, _tokens("v2"))[1] == "previous"
    warmer.tick(_PG, _Holder())
    assert warmer.requested_at is None
    assert warmer.choose(_PG, _tokens("v2"))[1] == "hit"


# --- 4. build_generation(): complete or nothing ------------------------------

def _fake_readers(monkeypatch, order):
    from src.ui.pages import dashboard

    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: (order.append("versions"), _tokens())[1])
    monkeypatch.setattr(shared_reads, "_read_scan_statuses", lambda s, c: (order.append("scan"), {"edgar": "S"})[1])
    monkeypatch.setattr(shared_reads, "_read_coverage_rows", lambda s, c: (order.append("coverage"), ("row",))[1])
    monkeypatch.setattr(shared_reads, "_read_published_themes", lambda s, c: (order.append("themes"), ["theme"])[1])
    monkeypatch.setattr(story_reads, "_read_issuer_stories", lambda s, c: (order.append("issuer"), {"s1": "story"})[1])
    monkeypatch.setattr(story_reads, "_reconcile", lambda s, raw: dict(raw))
    monkeypatch.setattr(story_reads, "_read_editorial_stories", lambda s, since, c: (order.append("editorial"), {"e1": "ed"})[1])
    monkeypatch.setattr(dashboard, "_load_source_reads", lambda s, r: (order.append("sources"), {"complete": True})[1])
    monkeypatch.setattr(dashboard, "_source_reads_complete", lambda reads: reads.get("complete", False))
    return dashboard


def test_a_build_holds_exactly_what_the_loaders_read_under_versions_read_first(monkeypatch):
    order: list[str] = []
    _fake_readers(monkeypatch, order)
    generation = today_warmup.build_generation(_PG, object())

    assert order[0] == "versions"  # every value is the same as or newer than its key
    assert generation.keys == _keys(_tokens())
    assert generation.value("scan_statuses") == {"edgar": "S"}
    assert generation.value("issuer_bundle") == ({"s1": "story"}, {"s1": "story"})
    assert generation.value("recent_editorial_stories") == {"e1": "ed"}
    assert generation.value("source_reads") == {"complete": True}
    assert set(generation.payloads) == set(today_warmup.KIND_GROUPS)


def test_incomplete_theme_details_fail_the_whole_build(monkeypatch):
    _fake_readers(monkeypatch, [])

    def _partial(settings, conn):
        raise shared_reads._Incomplete(["partial"])

    monkeypatch.setattr(shared_reads, "_read_published_themes", _partial)
    with pytest.raises(today_warmup.IncompleteBuild):
        today_warmup.build_generation(_PG, object())


def test_incomplete_source_reads_fail_the_whole_build(monkeypatch):
    dashboard = _fake_readers(monkeypatch, [])
    monkeypatch.setattr(dashboard, "_load_source_reads", lambda s, r: {"complete": False})
    with pytest.raises(today_warmup.IncompleteBuild):
        today_warmup.build_generation(_PG, object())


def test_a_read_error_in_any_kind_fails_the_whole_build(monkeypatch):
    _fake_readers(monkeypatch, [])
    monkeypatch.setattr(story_reads, "_read_issuer_stories", lambda s, c: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        today_warmup.build_generation(_PG, object())


# --- 5. through the real loaders, inside a running page script ---------------

_PROBE = '''
import streamlit as st
from src.config.settings import Settings
from src.ui import rerun_memo, render_timing, shared_reads, story_reads

settings = Settings(db_backend="postgres", state_db_url="postgresql://fake-host/fake-db", cache_dir=st.session_state["cache_dir"])
with rerun_memo.scope():
    try:
        stories = story_reads.issuer_stories(settings)
    except Exception:
        st.markdown("stories unavailable")
    else:
        st.markdown("stories=" + ",".join(sorted(stories)))
    try:
        statuses = shared_reads.scan_statuses(settings)
    except Exception:
        st.markdown("status unavailable")
    else:
        st.markdown("status=" + ",".join(sorted(s.last_successful_at for s in statuses.values())))
'''


@dataclasses.dataclass(frozen=True)
class _Stamp:
    last_successful_at: str


class _Versions:
    def __init__(self):
        self.tokens = _tokens("v1")
        self.fail = False

    def __call__(self, settings):
        return None if self.fail else dict(self.tokens)


@pytest.fixture
def probe(monkeypatch, tmp_path):
    """The store holds stories s1,s2 and the 11:30 scan; a generation, when
    a test installs one, holds s1 and the 10:00 scan."""
    settings = Settings(db_backend="postgres", state_db_url="postgresql://fake-host/fake-db", cache_dir=str(tmp_path))
    versions = _Versions()
    store = {"loads": 0, "fail": False}

    class _StoryRepo:
        def load_stories(self):
            store["loads"] += 1
            if store["fail"]:
                raise RuntimeError("store unreachable")
            return {"s1": object(), "s2": object()}

    class _StatusRepo:
        def get_all_scan_statuses(self):
            store["loads"] += 1
            if store["fail"]:
                raise RuntimeError("store unreachable")
            return {"edgar": _Stamp("2026-12-18T11:30:00+00:00")}

    monkeypatch.setattr(data_version, "_read_all", versions)
    monkeypatch.setattr(data_version._SharedConnection, "_open", lambda self, s: (_ for _ in ()).throw(RuntimeError("no db")))
    monkeypatch.setattr(daily_news_backend, "get_daily_news_repository", lambda s: _StoryRepo())
    monkeypatch.setattr(backend_factory, "get_scan_status_repository", lambda s: _StatusRepo())
    # Reconciliation is not under test here (tests/test_today_data_version.py
    # covers it); bare stand-in stories cannot be compared pairwise.
    monkeypatch.setattr(story_reads, "_reconcile", lambda s, raw: dict(raw))

    warmer = today_warmup.Warmer()
    warmer._thread = threading.Thread()  # "started", never run: the test drives it
    warmer._identity = data_version.identity(settings)
    monkeypatch.setattr(today_warmup, "_WARMER", warmer)

    statuses = []
    monkeypatch.setattr(render_timing, "set_cache_status", lambda status: statuses.append(status))

    def install(tokens):
        warmer.current = _generation(_keys(tokens, settings), {
            "scan_statuses": {"edgar": _Stamp("2026-12-18T10:00:00+00:00")},
            "issuer_bundle": ({"s1": "warm"}, {"s1": "warm"}),
        })

    def run():
        at = AppTest.from_string(_PROBE, default_timeout=15)
        at.session_state["cache_dir"] = str(tmp_path)
        at.run()
        assert not at.exception, at.exception
        return [m.value for m in at.markdown]

    return versions, store, warmer, install, run, statuses


_NORMAL = ["stories=s1,s2", "status=2026-12-18T11:30:00+00:00"]
_WARM = ["stories=s1", "status=2026-12-18T10:00:00+00:00"]


def test_a_hit_serves_the_generation_without_reading_the_stores(probe):
    versions, store, warmer, install, run, statuses = probe
    install(versions.tokens)
    assert run() == _WARM
    assert store["loads"] == 0
    assert statuses[-1] == "hit"


def test_a_failed_warm_up_is_a_normal_read(probe, monkeypatch):
    """The build failed: nothing is cached, and the page reads the
    stores exactly as it does with no warm-up at all."""
    versions, store, warmer, install, run, statuses = probe
    monkeypatch.setattr(pg_data_version, "read_versions", lambda conn: _tokens("v1"))
    monkeypatch.setattr(today_warmup, "build_generation", lambda s, c: (_ for _ in ()).throw(RuntimeError("x")))
    warmer.tick(Settings(db_backend="postgres", state_db_url="postgresql://fake-host/fake-db"), _Holder())
    assert warmer.current is None

    assert run() == _NORMAL
    assert store["loads"] == 2 and "previous" not in statuses
    warmer._thread = None  # the same page as with no warm-up at all
    assert run() == _NORMAL


def test_moved_versions_never_show_the_old_generation_as_current(probe):
    """A worker wrote (the scan-status version moved) and the rebuild
    request is stale: the render reads the stores and shows the new scan
    time; the old generation is not used."""
    versions, store, warmer, install, run, statuses = probe
    install(versions.tokens)
    versions.tokens["scan_status"] = "v2"
    warmer.requested_at = time.monotonic() - today_warmup.PREVIOUS_MAX_SECONDS - 1
    assert run() == _NORMAL
    assert "previous" not in statuses


def test_previous_is_shown_whole_with_its_own_updated_time(probe):
    """While the rebuild runs, the render shows the last complete
    generation entirely: its stories AND its 10:00 scan time, never the
    store's 11:30 time next to the older stories. "Updated" stays true
    of what is on the page."""
    versions, store, warmer, install, run, statuses = probe
    install(versions.tokens)
    versions.tokens["issuer_stories"] = "v2"
    assert run() == _WARM
    assert store["loads"] == 0
    assert statuses[-1] == "previous"


def test_after_a_failed_rebuild_moved_versions_read_the_stores(probe):
    versions, store, warmer, install, run, statuses = probe
    install(versions.tokens)
    versions.tokens["issuer_stories"] = "v2"
    warmer.request()
    warmer.failed_at = time.monotonic()
    assert run() == _NORMAL


def test_an_unreadable_version_never_uses_a_generation(probe):
    versions, store, warmer, install, run, statuses = probe
    install(versions.tokens)
    versions.fail = True
    assert run() == _NORMAL


def test_a_failed_store_read_with_no_generation_is_unavailable_not_warm(probe):
    versions, store, warmer, install, run, statuses = probe
    store["fail"] = True
    assert run() == ["stories unavailable", "status unavailable"]


# --- 6. start, switch-off, readiness -----------------------------------------

@pytest.mark.parametrize("value", ["0", "false", "OFF", "no"])
def test_the_switch_turns_the_warm_up_off(monkeypatch, value):
    monkeypatch.setenv("EDGE_TODAY_WARMUP_ENABLED", value)
    warmer = today_warmup.Warmer()
    assert warmer.start(_PG) is False
    assert warmer._thread is None


def test_it_is_on_by_default(monkeypatch):
    assert today_warmup.enabled() is True


@pytest.mark.parametrize("settings", [Settings(db_backend="json"), Settings(db_backend="sqlite"), Settings(db_backend="postgres")])
def test_no_thread_without_a_postgres_version_read(settings):
    warmer = today_warmup.Warmer()
    assert warmer.start(settings) is False
    assert warmer._thread is None


def test_start_from_a_page_run_does_nothing_outside_a_server(monkeypatch):
    """AppTest and bare runs have no server mode: no background thread."""
    from streamlit import config

    monkeypatch.setattr(config, "_server_mode", None, raising=False)
    warmer = today_warmup.Warmer()
    monkeypatch.setattr(today_warmup, "_WARMER", warmer)
    assert today_warmup.start_from_page_run(_PG) is False
    assert warmer._thread is None


def test_a_started_warmer_stops_and_reports_readiness(monkeypatch):
    """The real thread, against stand-ins: it attempts a build, sets
    first_attempt_done (whatever the outcome), and stops when asked."""
    monkeypatch.setattr(today_warmup, "preload_pages", lambda: None)
    monkeypatch.setattr(today_warmup, "open_render_connection", lambda s: None)
    monkeypatch.setattr(data_version._SharedConnection, "_open", lambda self, s: (_ for _ in ()).throw(RuntimeError("no db")))
    monkeypatch.setattr(today_warmup.Warmer, "refresh_side_caches", lambda self: None)
    warmer = today_warmup.Warmer()
    monkeypatch.setattr(today_warmup, "_WARMER", warmer)
    booted = time.monotonic()
    assert warmer.start(_PG) is True
    try:
        assert warmer.first_attempt_done.wait(5)
        assert warmer.current is None and warmer.failures == 1  # no db: failed, cached nothing
        assert today_warmup.ready(booted) is True
    finally:
        warmer.stop()
        warmer._thread.join(5)
    assert not warmer._thread.is_alive()


def test_readiness_waits_for_the_first_attempt_at_most_a_minute(monkeypatch):
    warmer = today_warmup.Warmer()
    monkeypatch.setattr(today_warmup, "_WARMER", warmer)
    assert today_warmup.ready(0.0, now=1.0) is True  # no thread: nothing to wait for

    warmer._thread = threading.Thread()
    assert today_warmup.ready(100.0, now=101.0) is False
    assert today_warmup.ready(100.0, now=100.0 + today_warmup.READY_AFTER_SECONDS) is True
    warmer.first_attempt_done.set()
    assert today_warmup.ready(100.0, now=101.0) is True


def test_healthz_answers_503_while_warming_then_200(monkeypatch):
    import serve

    monkeypatch.setattr(today_warmup, "ready", lambda started_at: False)
    response = asyncio.run(serve._healthz(None))
    assert response.status_code == 503 and response.body == b"warming"

    monkeypatch.setattr(today_warmup, "ready", lambda started_at: True)
    response = asyncio.run(serve._healthz(None))
    assert response.status_code == 200 and response.body == b"ok"


def test_serve_wraps_app_py_and_adds_only_the_health_route():
    source = (REPO_ROOT / "serve.py").read_text(encoding="utf-8")
    assert 'st.App("app.py", lifespan=_lifespan, routes=[Route("/healthz", _healthz)])' in source


def test_the_lifespan_starts_and_stops_the_warm_up(monkeypatch):
    import serve

    calls = []
    fake = type("W", (), {"stop": lambda self: calls.append("stop")})()
    monkeypatch.setattr(today_warmup, "start", lambda settings: calls.append("start") or True)
    monkeypatch.setattr(today_warmup, "warmer", lambda: fake)

    async def _cycle():
        async with serve._lifespan(None):
            calls.append("serving")

    asyncio.run(_cycle())
    assert calls == ["start", "serving", "stop"]


def test_a_lifespan_whose_warm_up_cannot_start_still_serves(monkeypatch, capsys):
    import serve

    monkeypatch.setattr(today_warmup, "start", lambda settings: (_ for _ in ()).throw(RuntimeError("secret-dsn")))
    served = []

    async def _cycle():
        async with serve._lifespan(None):
            served.append(True)

    asyncio.run(_cycle())
    assert served == [True]
    out = capsys.readouterr().out
    assert "did not start" in out and "secret-dsn" not in out


def test_the_start_script_runs_serve_py_with_an_exact_way_back(tmp_path):
    script = (REPO_ROOT / "scripts" / "render_start.sh").read_text(encoding="utf-8")
    assert 'entrypoint="serve.py"' in script
    assert '[ "${EDGE_STREAMLIT_ENTRYPOINT:-}" = "app.py" ]' in script
    assert 'exec streamlit run "${entrypoint}" --server.address 0.0.0.0 --server.port "${PORT:-8501}"' in script
    subprocess.run(["bash", "-n", str(REPO_ROOT / "scripts" / "render_start.sh")], check=True)


# --- 7. side caches -----------------------------------------------------------

def test_side_cache_refresh_renews_the_federal_register_entry_before_it_expires(monkeypatch):
    from src.data_access.policy_monitor import federal_register_client as client
    from src.ui.components import policy_developments

    seen = {}
    monkeypatch.setattr(client, "fetch_candidate_documents", lambda per_page, max_age_seconds=None: seen.update(per_page=per_page, max_age=max_age_seconds))
    today_warmup.Warmer().refresh_side_caches()
    assert seen["per_page"] == policy_developments._CANDIDATE_FETCH_COUNT  # the render's own cache entry
    assert seen["max_age"] == client.FEDERAL_REGISTER_CACHE_TTL_SECONDS - 2 * today_warmup.POLL_SECONDS


def test_side_cache_refresh_never_raises(monkeypatch):
    from src.data_access.policy_monitor import federal_register_client as client

    monkeypatch.setattr(client, "fetch_candidate_documents", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    today_warmup.Warmer().refresh_side_caches()


# --- 8. per-session work off the critical path --------------------------------

def test_the_sign_in_record_runs_in_the_background_with_the_callers_values(monkeypatch):
    from src.ui import session_bookkeeping

    recorded = []
    gate = threading.Event()

    class _Repo:
        def record_sign_in(self, **kwargs):
            gate.wait(5)
            recorded.append(kwargs)

    monkeypatch.setattr(backend_factory, "get_user_account_repository", lambda settings: _Repo())
    started = time.monotonic()
    thread = session_bookkeeping.record_sign_in_in_background(_PG, email="a@example.test", display_name="A", now="2026-12-19T00:00:00+00:00")
    assert time.monotonic() - started < 1.0  # returned without waiting for the write
    gate.set()
    thread.join(5)
    assert recorded == [{"email": "a@example.test", "display_name": "A", "now": "2026-12-19T00:00:00+00:00"}]


def test_a_failed_background_sign_in_record_prints_one_sanitized_line(monkeypatch, capsys):
    from src.ui import session_bookkeeping

    class _Repo:
        def record_sign_in(self, **kwargs):
            raise RuntimeError("a@example.test dsn")

    monkeypatch.setattr(backend_factory, "get_user_account_repository", lambda settings: _Repo())
    session_bookkeeping.record_sign_in_in_background(_PG, email="a@example.test", display_name=None, now="x").join(5)
    out = capsys.readouterr().out
    assert out.strip() == "[app] User-account session recording failed."


def test_app_py_no_longer_reads_signals_or_writes_before_the_first_page():
    source = (REPO_ROOT / "app.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    assert "get_all_signals" not in code
    assert ".record_sign_in(" not in code
    assert "record_sign_in_in_background(" in code


_SEED_PROBE = '''
import streamlit as st
from src.ui.session_bookkeeping import ensure_last_seen_seeded
from src.ui.ui import LAST_SEEN_KEY

ensure_last_seen_seeded(st.session_state["signals"])
st.markdown(str(st.session_state.get(LAST_SEEN_KEY)))
'''


@dataclasses.dataclass(frozen=True)
class _Signal:
    last_updated: str


def test_the_last_seen_seed_is_the_same_value_and_set_once():
    from src.logic.unread import seed_initial_last_seen

    signals = [_Signal(f"2026-12-1{day}T00:00:00+00:00") for day in range(5)]
    at = AppTest.from_string(_SEED_PROBE, default_timeout=10)
    at.session_state["signals"] = signals
    at.run()
    assert at.markdown[0].value == seed_initial_last_seen(signals)

    at.session_state["signals"] = [_Signal("2027-01-01T00:00:00+00:00")] * 5
    at.run()
    assert at.markdown[0].value == seed_initial_last_seen(signals)  # unchanged once set


def test_both_unread_pages_seed_before_reading_last_seen():
    for name in ("dashboard.py", "signals.py"):
        source = (REPO_ROOT / "src" / "ui" / "pages" / name).read_text(encoding="utf-8")
        assert source.index("ensure_last_seen_seeded(signals)") < source.index("prev_last_seen = st.session_state.get(LAST_SEEN_KEY)"), name


def test_the_theme_preference_is_read_on_the_shared_connection(monkeypatch):
    from src.ui import theme

    used = []

    class _Saved:
        theme_preference = None

    class _Repo:
        def __init__(self, conn):
            used.append(conn)

        def get_preferences(self, email):
            return _Saved()

    shared_conn = object()
    monkeypatch.setattr("src.config.settings.get_settings", lambda: _PG)
    monkeypatch.setattr(backend_factory, "PostgresUserPreferencesRepository", _Repo)
    monkeypatch.setattr(data_version, "read_shared", lambda settings, on_conn, fallback: on_conn(shared_conn))
    monkeypatch.setattr(theme, "_preferences_repository", lambda: pytest.fail("opened a new connection"))
    assert isinstance(theme._read_saved_preferences("a@example.test"), _Saved)
    assert used == [shared_conn]


def test_the_theme_preference_falls_back_to_its_own_connection(monkeypatch):
    from src.ui import theme

    closed = []

    class _Repo:
        def get_preferences(self, email):
            return "saved"

        def close(self):
            closed.append(True)

    monkeypatch.setattr("src.config.settings.get_settings", lambda: _PG)
    monkeypatch.setattr(data_version, "read_shared", lambda settings, on_conn, fallback: fallback())
    monkeypatch.setattr(theme, "_preferences_repository", lambda: _Repo())
    assert theme._read_saved_preferences("a@example.test") == "saved"
    assert closed == [True]


# --- 9. client-side: the style block ------------------------------------------

def test_the_stylesheet_is_sent_as_html_not_parsed_as_markdown():
    source = (REPO_ROOT / "src" / "ui" / "ui.py").read_text(encoding="utf-8")
    body = source[source.index("def load_css("):]
    body = body[: body.index("\ndef ", 1)]
    assert "st.html(" in body
    assert "st.markdown(" not in body


def test_the_warm_up_connection_runs_the_migration_before_any_read(monkeypatch):
    """"After migrations": the warmer's connection comes from the same
    factory every repository uses, which migrates once per process."""
    order = []

    class _Conn:
        closed = False
        autocommit = False

        def rollback(self):
            order.append("rollback")

        def execute(self, sql, params=None):
            order.append("set")

    def _factory(settings):
        order.append("migrated connection")
        return _Conn()

    monkeypatch.setattr(backend_factory, "_require_postgres_connection", _factory)
    holder = data_version._SharedConnection()
    with holder.lock:
        holder.acquire(_PG)
    assert order[0] == "migrated connection"
