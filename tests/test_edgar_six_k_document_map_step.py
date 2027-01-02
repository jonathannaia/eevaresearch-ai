"""FPI F1 — the dormant 6-K document map step
(src/data_access/edgar/six_k_document_map_step.py) and its wiring through
settings, edgar_service.run_scan, edgar_pipeline.run_pipeline and the
Radar worker's log line.

The scan in these tests is the real scan_service.scan(). It runs over a
fake EdgarClient whose submissions list real sampled 6-Ks, and whose
documents are the stored fixtures in tests/fixtures/edgar_6k/. No
network."""
from __future__ import annotations

import gzip
import json
import types
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts import radar_worker
from src.config.settings import Settings
from src.config.tracked_companies import TrackedCompany
from src.data_access import backend_factory
from src.data_access.dart import candidate_store
from src.data_access.edgar import edgar_pipeline, edgar_service, scan_service, six_k_document_map_step as step
from src.data_access.edgar import six_k_document_map as document_map
from src.data_access.edgar.errors import EdgarApiError, EdgarForbiddenError, EdgarRateLimitError, EdgarTimeoutError

FIXTURES = Path(__file__).parent / "fixtures" / "edgar_6k"
MANIFEST = {e["accession"]: e for e in json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))}

ASML_RESULTS = "0001628280-26-065813"   # filename passes the 6-K gate: a Radar candidate
TSMC_RESULTS = "0001046179-26-000726"   # opaque filename: a filing event only
TSMC_REVENUE = "0001046179-26-000870"   # body-only 6-K; "revenue" passes the gate: a candidate
UMC_BUNDLE = "0001193125-26-487665"     # six announcements in one exhibit

_ASML = TrackedCompany(name="ASML Holding N.V.", exchange="NASDAQ", krx_code="ASML", source="SEC EDGAR",
                       themes=("semicap",), corp_code="0000937966")
_TSMC = TrackedCompany(name="Taiwan Semiconductor Manufacturing Co Ltd", exchange="NYSE", krx_code="TSM",
                       source="SEC EDGAR", themes=("foundry",), corp_code="0001046179")
_UMC = TrackedCompany(name="United Microelectronics Corp", exchange="NYSE", krx_code="UMC",
                      source="SEC EDGAR", themes=("foundry",), corp_code="0001033767")
_COMPANIES = [_ASML, _TSMC, _UMC]
_TODAY = datetime.now(timezone.utc).date().isoformat()


def _fixture_bytes(accession: str, filename: str) -> bytes | None:
    path = FIXTURES / accession / f"{filename}.gz"
    return gzip.decompress(path.read_bytes()) if path.exists() else None


def _submissions(accessions):
    entries = [MANIFEST[a] for a in accessions]
    return {"filings": {"recent": {
        "accessionNumber": [e["accession"] for e in entries],
        "filingDate": [_TODAY] * len(entries),
        "form": [e["form"] for e in entries],
        "primaryDocument": [e["primary_document"] for e in entries],
        "primaryDocDescription": ["6-K"] * len(entries),
    }}}


def _client(fail=None):
    """A fake EdgarClient. `fail` maps (accession, filename) to an
    exception to raise. A stored fixture is served when one exists;
    anything else (a 6-K wrapper page a candidate's processing asks for)
    gets a small generic page, as edgar_pipeline's own tests do."""
    fail = fail or {}
    by_cik = {
        "0000937966": _submissions([ASML_RESULTS]),
        "0001046179": _submissions([TSMC_RESULTS, TSMC_REVENUE]),
        "0001033767": _submissions([UMC_BUNDLE]),
    }
    client = MagicMock()
    client.get_submissions.side_effect = lambda cik: by_cik.get(cik, {"filings": {"recent": {}}})

    def _fetch(cik, accession_no, filename):
        if (accession_no, filename) in fail:
            raise fail[(accession_no, filename)]
        stored = _fixture_bytes(accession_no, filename)
        return stored if stored is not None else b"<html><body><p>generic filing content</p></body></html>"

    client.fetch_document.side_effect = _fetch
    return client


def _files(directory: Path) -> dict[str, bytes]:
    return {str(p.relative_to(directory)): p.read_bytes() for p in sorted(directory.rglob("*")) if p.is_file()}


_REPORT_FIELDS = (
    "companies", "source", "bgn_date", "end_date", "filings_discovered", "new_filing_events",
    "candidates_detected", "candidates_processed", "candidates_deferred", "documents_retrieved",
    "documents_extracted", "already_seen_count", "no_data_count", "errors_by_category", "cache_hits",
    "warnings", "filing_candidate_shadow_matches", "filing_candidate_shadow_diagnostics",
    "companies_with_new_items", "companies_with_new_material_items",
)


def _candidate_view(cache_dir: Path):
    stored = candidate_store.load_candidates(cache_dir, edgar_pipeline.CANDIDATE_STORE_FILENAME)
    return sorted(
        (c.id, c.filing.rcept_no, c.confidence, tuple(c.matched_rules), c.status.value)
        for c in stored.values()
    )


def _filing_events(cache_dir: Path):
    return sorted(json.loads((cache_dir / "edgar_filing_events.json").read_text(encoding="utf-8")))


# ---------------------------------------------------------------------------
# With the flag off, nothing changes in the Radar scan


def test_the_setting_is_off_by_default(monkeypatch):
    monkeypatch.delenv("EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED", raising=False)
    assert Settings().edgar_6k_document_map_enabled is False


@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), ("false", False), ("", False)])
def test_the_setting_reads_its_env_flag(monkeypatch, value, expected):
    monkeypatch.setenv("EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED", value)
    assert Settings().edgar_6k_document_map_enabled is expected


def test_flag_off_the_scan_makes_the_same_requests_writes_the_same_files_and_reports_the_same(tmp_path):
    omitted_dir, off_dir = tmp_path / "omitted", tmp_path / "off"
    client_omitted, client_off = _client(), _client()

    report_omitted = edgar_pipeline.run_pipeline(client_omitted, _COMPANIES, omitted_dir)
    report_off = edgar_pipeline.run_pipeline(client_off, _COMPANIES, off_dir, six_k_document_map_enabled=False)

    # The scan found the four 6-Ks, and two became Radar candidates:
    # this is a real scan, not an empty one.
    assert report_off.new_filing_events == 4
    assert report_off.candidates_detected == 2

    assert client_off.mock_calls == client_omitted.mock_calls
    # No index page was requested. Only the two candidates' processing
    # read documents (each its own primary document).
    requested = sorted(c.args[2] for c in client_off.fetch_document.call_args_list)
    assert requested == ["form6-kquarterlyfilings.htm", "tsm-revenue20261210.htm"]

    assert _files(off_dir).keys() == _files(omitted_dir).keys()
    assert not (off_dir / step.STORE_FILENAME).exists()
    assert _candidate_view(off_dir) == _candidate_view(omitted_dir)
    assert _filing_events(off_dir) == _filing_events(omitted_dir)
    for name in _REPORT_FIELDS:
        assert getattr(report_off, name) == getattr(report_omitted, name), name
    assert report_off.six_k_document_map is None and report_off.six_k_document_map_diagnostic is None


def test_flag_on_changes_no_candidate_no_filing_event_and_no_other_report_field(tmp_path):
    off_dir, on_dir = tmp_path / "off", tmp_path / "on"
    client_off, client_on = _client(), _client()

    report_off = edgar_pipeline.run_pipeline(client_off, _COMPANIES, off_dir)
    report_on = edgar_pipeline.run_pipeline(client_on, _COMPANIES, on_dir, six_k_document_map_enabled=True)

    assert _candidate_view(on_dir) == _candidate_view(off_dir)
    assert _filing_events(on_dir) == _filing_events(off_dir)
    for name in _REPORT_FIELDS:
        assert getattr(report_on, name) == getattr(report_off, name), name
    # The one new file is the map store.
    assert set(_files(on_dir)) - set(_files(off_dir)) == {step.STORE_FILENAME}

    assert report_on.six_k_document_map == step.MapStepReport(attempted=4, mapped=4)
    # The extra requests are each 6-K's index page and planned documents,
    # after every request the scan itself made.
    off_calls = client_off.fetch_document.call_args_list
    on_calls = client_on.fetch_document.call_args_list
    assert on_calls[:len(off_calls)] == off_calls
    extra = [(c.args[1], c.args[2]) for c in on_calls[len(off_calls):]]
    expected = []
    for accession in sorted(MANIFEST[a]["accession"] for a in (ASML_RESULTS, TSMC_RESULTS, TSMC_REVENUE, UMC_BUNDLE)):
        expected.append((accession, f"{accession}-index.htm"))
        expected.extend((accession, name) for name in MANIFEST[accession]["documents"])
    assert extra == expected


def test_run_scan_passes_the_setting_through(tmp_path, monkeypatch):
    captured = {}

    def _fake_run_pipeline(client, companies, cache_dir, **kwargs):
        captured.update(kwargs)
        return "sentinel-report"

    monkeypatch.setattr(edgar_service.edgar_pipeline, "run_pipeline", _fake_run_pipeline)
    settings = Settings(edgar_user_agent="EevaResearch test@example.com", cache_dir=tmp_path)
    edgar_service.run_scan(settings)
    assert captured["six_k_document_map_enabled"] is False

    edgar_service.run_scan(Settings(edgar_user_agent="EevaResearch test@example.com", cache_dir=tmp_path,
                                    edgar_6k_document_map_enabled=True))
    assert captured["six_k_document_map_enabled"] is True


def test_a_failing_map_step_never_fails_the_scan(tmp_path, monkeypatch):
    def _broken(*args, **kwargs):
        raise RuntimeError("secret detail that must not be reported")

    monkeypatch.setattr(step, "run_step", _broken)
    report = edgar_pipeline.run_pipeline(_client(), _COMPANIES, tmp_path, six_k_document_map_enabled=True)
    assert report.new_filing_events == 4 and report.candidates_detected == 2
    assert report.six_k_document_map is None
    assert report.six_k_document_map_diagnostic == "RuntimeError"


# ---------------------------------------------------------------------------
# The step


def _event(accession: str, form: str | None = None, source: str = "SEC EDGAR", filing_date: str = _TODAY):
    entry = MANIFEST[accession]
    return scan_service.FilingEvent(
        rcept_no=accession, corp_code=entry["cik"], corp_name=entry["ticker"], stock_code=entry["ticker"],
        report_nm=entry["form"], rcept_dt=filing_date, flr_nm=entry["ticker"], pblntf_ty=form or entry["form"],
        source_name=source, retrieved_at=_TODAY, primary_document=entry["primary_document"],
    )


def test_the_step_stores_each_map_keyed_by_accession(tmp_path):
    report = step.run_step(_client(), [_event(TSMC_REVENUE), _event(UMC_BUNDLE)], tmp_path)
    assert report == step.MapStepReport(attempted=2, mapped=2)
    store = step.load_store(tmp_path)
    assert set(store) == {TSMC_REVENUE, UMC_BUNDLE}
    umc = store[UMC_BUNDLE]
    assert (umc["status"], umc["attempts"], umc["cik"], umc["form"]) == ("mapped", 1, "0001033767", "6-K")
    assert [b["ordinal"] for b in umc["map"]["blocks"]] == [1, 2, 3, 4, 5, 6]
    tsmc = store[TSMC_REVENUE]["map"]
    assert [(b["role"], b["lines"][0]) for b in tsmc["blocks"]] == [("body", "TSMC November 2026 Revenue Report")]


def test_the_step_is_idempotent(tmp_path):
    client = _client()
    step.run_step(client, [_event(TSMC_REVENUE)], tmp_path)
    first = (tmp_path / step.STORE_FILENAME).read_bytes()
    calls = client.fetch_document.call_count
    report = step.run_step(client, [_event(TSMC_REVENUE)], tmp_path)
    assert report == step.MapStepReport()
    assert client.fetch_document.call_count == calls
    assert (tmp_path / step.STORE_FILENAME).read_bytes() == first


def test_only_edgar_6k_filings_are_mapped(tmp_path):
    client = _client()
    events = [_event(TSMC_REVENUE, form="8-K"), _event(TSMC_REVENUE, form="20-F"),
              _event(TSMC_REVENUE, source="OpenDART"), _event(UMC_BUNDLE, form="6-K/A")]
    report = step.run_step(client, events, tmp_path)
    assert report.attempted == 1
    assert set(step.load_store(tmp_path)) == {UMC_BUNDLE}


def test_a_failed_read_is_read_failed_with_the_class_name_only_and_is_retried(tmp_path):
    index = f"{TSMC_REVENUE}-index.htm"
    failing = _client(fail={(TSMC_REVENUE, index): EdgarTimeoutError("timed out reading a secret URL")})
    report = step.run_step(failing, [_event(TSMC_REVENUE)], tmp_path)
    assert report == step.MapStepReport(attempted=1, read_failed=1, still_pending=1)
    entry = step.load_store(tmp_path)[TSMC_REVENUE]
    assert (entry["status"], entry["problem"], entry["attempts"]) == ("read_failed", "index:EdgarTimeoutError", 1)
    assert "secret" not in (tmp_path / step.STORE_FILENAME).read_text(encoding="utf-8")

    report = step.run_step(_client(), [], tmp_path)
    assert report == step.MapStepReport(attempted=1, mapped=1)
    assert step.load_store(tmp_path)[TSMC_REVENUE]["attempts"] == 2


def test_a_failed_document_fails_the_whole_map(tmp_path):
    name = MANIFEST[UMC_BUNDLE]["documents"][0]
    failing = _client(fail={(UMC_BUNDLE, name): EdgarApiError(500, "server error")})
    step.run_step(failing, [_event(UMC_BUNDLE)], tmp_path)
    entry = step.load_store(tmp_path)[UMC_BUNDLE]
    assert (entry["status"], entry["problem"]) == ("read_failed", "document:EdgarApiError")
    assert entry["map"]["blocks"] == []


def test_read_failures_stop_after_the_attempt_cap(tmp_path):
    index = f"{TSMC_REVENUE}-index.htm"
    failing = _client(fail={(TSMC_REVENUE, index): EdgarApiError(500, "server error")})
    step.run_step(failing, [_event(TSMC_REVENUE)], tmp_path)
    for _ in range(step.MAX_ATTEMPTS + 2):
        step.run_step(failing, [], tmp_path)
    assert step.load_store(tmp_path)[TSMC_REVENUE]["attempts"] == step.MAX_ATTEMPTS
    assert step.run_step(failing, [], tmp_path) == step.MapStepReport()


@pytest.mark.parametrize("error", [EdgarRateLimitError(429, "rate limited"), EdgarForbiddenError(403, "forbidden")])
def test_a_rate_limit_or_forbidden_answer_stops_the_step_and_keeps_the_rest_pending(tmp_path, error):
    index = f"{UMC_BUNDLE}-index.htm"
    client = _client(fail={(UMC_BUNDLE, index): error})
    # TSMC's filing date is earlier, so it goes first and maps; UMC then
    # stops the run, and the one after it is never tried.
    events = [_event(TSMC_REVENUE, filing_date="2026-12-10"), _event(UMC_BUNDLE, filing_date="2026-12-11"),
              _event(TSMC_RESULTS, filing_date="2026-12-12")]
    report = step.run_step(client, events, tmp_path)
    assert report == step.MapStepReport(attempted=1, mapped=1, still_pending=2, stopped_by=type(error).__name__)
    store = step.load_store(tmp_path)
    assert store[UMC_BUNDLE]["status"] == step.STATUS_PENDING and store[UMC_BUNDLE]["attempts"] == 0
    assert store[TSMC_RESULTS]["status"] == step.STATUS_PENDING
    assert not any(c.args[1] == TSMC_RESULTS for c in client.fetch_document.call_args_list)


def test_each_run_maps_at_most_the_per_run_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(step, "MAX_FILINGS_PER_RUN", 2)
    events = [_event(a) for a in (ASML_RESULTS, TSMC_RESULTS, TSMC_REVENUE, UMC_BUNDLE)]
    assert step.run_step(_client(), events, tmp_path) == step.MapStepReport(attempted=2, mapped=2, still_pending=2)
    assert step.run_step(_client(), [], tmp_path) == step.MapStepReport(attempted=2, mapped=2)


def test_entries_past_the_retention_window_are_dropped(tmp_path):
    step.run_step(_client(), [_event(UMC_BUNDLE, filing_date="2026-08-15")], tmp_path,
                  now=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert set(step.load_store(tmp_path)) == {UMC_BUNDLE}  # 108 days old: kept
    step.run_step(_client(), [_event(TSMC_REVENUE, filing_date="2026-12-10")], tmp_path,
                  now=datetime(2027, 1, 2, tzinfo=timezone.utc))
    assert set(step.load_store(tmp_path)) == {TSMC_REVENUE}  # UMC now 140 days old: dropped


def test_an_unreadable_store_is_never_replaced(tmp_path):
    (tmp_path / step.STORE_FILENAME).write_text("[not a map store", encoding="utf-8")
    with pytest.raises(ValueError):
        step.run_step(_client(), [_event(TSMC_REVENUE)], tmp_path)
    assert (tmp_path / step.STORE_FILENAME).read_text(encoding="utf-8") == "[not a map store"


def test_a_stored_map_matches_the_pure_map():
    entry = MANIFEST[UMC_BUNDLE]
    stored = step.fetch_and_map(_client(), entry["cik"], UMC_BUNDLE, entry["primary_document"])
    index = _fixture_bytes(UMC_BUNDLE, f"{UMC_BUNDLE}-index.htm").decode("utf-8")
    documents = {n: _fixture_bytes(UMC_BUNDLE, n) for n in entry["documents"]}
    assert stored == document_map.map_filing(index, UMC_BUNDLE, entry["primary_document"], documents)


# ---------------------------------------------------------------------------
# The Radar worker's line


def _worker_settings(tmp_path, **overrides) -> Settings:
    ambient = Settings(
        radar_live_scan_enabled=True, radar_worker_db_backend="sqlite",
        radar_worker_state_db_path=tmp_path / "state.db", radar_worker_state_db_url=None,
        edgar_auto_publish_enabled=False, **overrides,
    )
    return radar_worker._build_worker_settings(ambient)


def _run_worker_tick(tmp_path, monkeypatch, report, **settings):
    worker_settings = _worker_settings(tmp_path, **settings)
    monkeypatch.setitem(radar_worker._SERVICE_MODULES, "edgar",
                        types.SimpleNamespace(run_scan=lambda s, candidate_repository=None: report))
    monkeypatch.setattr(radar_worker, "_run_edgar_research_case_step", lambda *a, **k: ("", [], []))
    radar_worker._run_provider_tick("edgar", worker_settings, backend_factory.get_scan_status_repository(worker_settings))


def _fake_report(**fields):
    return types.SimpleNamespace(
        filings_discovered=0, new_filing_events=0, already_seen_count=0, candidates_detected=0,
        candidates_processed=0, warnings=(), end_date=_TODAY, **fields,
    )


def test_worker_prints_nothing_about_the_map_with_the_flag_off(tmp_path, monkeypatch, capsys):
    report = _fake_report(six_k_document_map=step.MapStepReport(attempted=1, mapped=1))
    _run_worker_tick(tmp_path, monkeypatch, report, edgar_6k_document_map_enabled=False)
    assert "6-K document map" not in capsys.readouterr().out


def test_worker_prints_the_map_counts_with_the_flag_on(tmp_path, monkeypatch, capsys):
    report = _fake_report(six_k_document_map=step.MapStepReport(attempted=3, mapped=2, read_failed=1, still_pending=1))
    _run_worker_tick(tmp_path, monkeypatch, report, edgar_6k_document_map_enabled=True)
    assert ("EDGAR: 6-K document map — attempted=3 mapped=2 no_content=0 read_failed=1 pending=1"
            in capsys.readouterr().out)


def test_worker_says_unavailable_when_the_step_failed(tmp_path, monkeypatch, capsys):
    report = _fake_report(six_k_document_map=None, six_k_document_map_diagnostic="ValueError")
    _run_worker_tick(tmp_path, monkeypatch, report, edgar_6k_document_map_enabled=True)
    assert "EDGAR: 6-K document map — unavailable (ValueError)." in capsys.readouterr().out
