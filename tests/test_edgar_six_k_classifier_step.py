"""FPI F2: the 6-K classifier's shadow step, its wiring into the EDGAR
scan behind EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED, and the worker's
line. Every filing is a stored fixture in tests/fixtures/edgar_6k/;
the database is a temporary SQLite file (the Postgres repository has its
own parity tests)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.config.settings import Settings
from src.data_access import backend_factory
from src.data_access.edgar import edgar_pipeline, edgar_service
from src.data_access.edgar import six_k_classifier as classifier
from src.data_access.edgar import six_k_classifier_step as step
from src.data_access.edgar import six_k_document_map as document_map
from src.data_access.edgar import six_k_document_map_step as map_step
from tests import test_edgar_six_k_document_map_step as f1

_NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
ASML, TSMC_REVENUE, UMC_BUNDLE, UMC_AMENDMENT = (
    "0001628280-26-065813", "0001046179-26-000870", "0001193125-26-487665", "0001193125-26-413417",
)


def _settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(db_backend="sqlite", state_db_path=tmp_path / "state.db", cache_dir=tmp_path, **overrides)


def _repository(tmp_path: Path):
    return backend_factory.get_six_k_classification_repository(_settings(tmp_path))


def _entry(accession: str, *, mapped_at: str = "2027-01-02T00:00:00+00:00", status: str | None = None,
           problem: str | None = None) -> dict:
    manifest = f1.MANIFEST[accession]
    six_k_map = document_map.read_failed(problem) if status == document_map.STATUS_READ_FAILED else (
        document_map.SixKDocumentMap(status=status) if status else f1.step.fetch_and_map(
            f1._client(), manifest["cik"], accession, manifest["primary_document"],
        )
    )
    return {
        "accession": accession, "cik": manifest["cik"], "company": manifest["ticker"], "form": manifest["form"],
        "filing_date": manifest["filing_date"], "primary_document": manifest["primary_document"],
        "status": six_k_map.status, "problem": six_k_map.problem, "attempts": 1,
        "mapped_at": mapped_at, "map": six_k_map.to_dict(),
    }


def _write_store(cache_dir: Path, *entries: dict) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / map_step.STORE_FILENAME).write_text(
        json.dumps({e["accession"]: e for e in entries}), encoding="utf-8",
    )


def _rows(tmp_path: Path, table: str) -> list[tuple]:
    conn = sqlite3.connect(tmp_path / "state.db")
    try:
        return conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# The setting


def test_the_setting_is_off_by_default(monkeypatch):
    monkeypatch.delenv("EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED", raising=False)
    assert Settings().edgar_6k_classifier_shadow_enabled is False


@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), ("false", False), ("", False)])
def test_the_setting_reads_its_env_flag(monkeypatch, value, expected):
    monkeypatch.setenv("EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED", value)
    assert Settings().edgar_6k_classifier_shadow_enabled is expected


# ---------------------------------------------------------------------------
# The step


def test_the_step_writes_one_row_per_6k_and_one_per_announcement(tmp_path):
    _write_store(tmp_path, _entry(ASML), _entry(UMC_BUNDLE), _entry(TSMC_REVENUE))
    repository = _repository(tmp_path)
    try:
        report = step.run_step(tmp_path, repository, now=_NOW)
        assert report.filings_classified == 3 and report.announcements == 3 + 6 + 1
        assert dict(report.by_class) == {
            "results_release": 2, "interim_report": 1, "routine_purchase": 4, "insider_report": 1,
            "monthly_revenue": 2,
        }
        filing = repository.get_filing(UMC_BUNDLE)
        assert filing.map_status == "mapped" and filing.announcement_count == 6
        assert filing.classifier_version == classifier.CLASSIFIER_VERSION
        assert filing.classified_at == _NOW.isoformat()
        stored = repository.get_announcements(UMC_BUNDLE)
        assert stored == classifier.classify_map(document_map.map_from_dict(_entry(UMC_BUNDLE)["map"]), "6-K")
        assert [a.source_document for a in repository.get_announcements(ASML)] == f1.MANIFEST[ASML]["documents"]
    finally:
        repository.close()


def test_the_step_is_idempotent(tmp_path):
    _write_store(tmp_path, _entry(ASML), _entry(UMC_BUNDLE))
    repository = _repository(tmp_path)
    try:
        step.run_step(tmp_path, repository, now=_NOW)
        before = (_rows(tmp_path, "edgar_6k_filings"), _rows(tmp_path, "edgar_6k_announcements"))
        again = step.run_step(tmp_path, repository, now=_NOW.replace(hour=13))
        assert again == step.ClassifierStepReport()
        assert (_rows(tmp_path, "edgar_6k_filings"), _rows(tmp_path, "edgar_6k_announcements")) == before
    finally:
        repository.close()


def test_a_new_map_replaces_every_old_announcement(tmp_path):
    _write_store(tmp_path, _entry(UMC_BUNDLE))
    repository = _repository(tmp_path)
    try:
        step.run_step(tmp_path, repository, now=_NOW)
        # F1 re-mapped the filing (a later run), and this time the map has
        # one block: the five other rows must not survive.
        remapped = _entry(UMC_BUNDLE, mapped_at="2027-01-03T00:00:00+00:00")
        remapped["map"]["blocks"] = remapped["map"]["blocks"][-1:]
        _write_store(tmp_path, remapped)
        report = step.run_step(tmp_path, repository, now=_NOW)
        assert report.filings_classified == 1
        assert [a.class_key for a in repository.get_announcements(UMC_BUNDLE)] == ["monthly_revenue"]
        assert repository.get_filing(UMC_BUNDLE).announcement_count == 1
    finally:
        repository.close()


def test_an_older_classifier_version_is_classified_again(tmp_path, monkeypatch):
    _write_store(tmp_path, _entry(TSMC_REVENUE))
    repository = _repository(tmp_path)
    try:
        monkeypatch.setattr(classifier, "CLASSIFIER_VERSION", "f2.0")
        step.run_step(tmp_path, repository, now=_NOW)
        monkeypatch.undo()
        report = step.run_step(tmp_path, repository, now=_NOW)
        assert report.filings_classified == 1
        assert repository.get_filing(TSMC_REVENUE).classifier_version == classifier.CLASSIFIER_VERSION
    finally:
        repository.close()


def test_found_nothing_and_read_failed_stay_apart(tmp_path):
    _write_store(
        tmp_path,
        _entry(ASML, status=document_map.STATUS_NO_CONTENT),
        _entry(UMC_BUNDLE, status=document_map.STATUS_READ_FAILED, problem="index:EdgarTimeoutError"),
    )
    repository = _repository(tmp_path)
    try:
        report = step.run_step(tmp_path, repository, now=_NOW)
        assert (report.no_content, report.read_failed, report.announcements) == (1, 1, 0)
        nothing, failed = repository.get_filing(ASML), repository.get_filing(UMC_BUNDLE)
        assert (nothing.map_status, nothing.map_problem, nothing.announcement_count) == ("no_content", None, 0)
        assert (failed.map_status, failed.map_problem) == ("read_failed", "index:EdgarTimeoutError")
        assert repository.get_announcements(ASML) == () and repository.get_announcements(UMC_BUNDLE) == ()
    finally:
        repository.close()


def test_a_pending_entry_is_not_classified(tmp_path):
    pending = _entry(ASML)
    pending.update(status=map_step.STATUS_PENDING, map=None, mapped_at=None)
    _write_store(tmp_path, pending)
    repository = _repository(tmp_path)
    try:
        assert step.run_step(tmp_path, repository, now=_NOW) == step.ClassifierStepReport()
        assert repository.get_filing(ASML) is None
    finally:
        repository.close()


def test_a_6k_amendment_is_stored_as_an_amendment(tmp_path):
    _write_store(tmp_path, _entry(UMC_AMENDMENT))
    repository = _repository(tmp_path)
    try:
        step.run_step(tmp_path, repository, now=_NOW)
        (announcement,) = repository.get_announcements(UMC_AMENDMENT)
        assert (announcement.class_key, announcement.content_class, announcement.category) == (
            "amendment", "financing", "amended_financing_or_debt",
        )
        assert repository.get_filing(UMC_AMENDMENT).form == "6-K/A"
    finally:
        repository.close()


def test_each_run_classifies_at_most_the_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(step, "MAX_FILINGS_PER_RUN", 2)
    _write_store(tmp_path, _entry(ASML), _entry(UMC_BUNDLE), _entry(TSMC_REVENUE))
    repository = _repository(tmp_path)
    try:
        first = step.run_step(tmp_path, repository, now=_NOW)
        assert (first.filings_classified, first.still_due) == (2, 1)
        second = step.run_step(tmp_path, repository, now=_NOW)
        assert (second.filings_classified, second.still_due) == (1, 0)
    finally:
        repository.close()


def test_a_write_failure_stops_the_run_by_class_name_and_keeps_earlier_rows(tmp_path):
    _write_store(tmp_path, _entry(ASML), _entry(UMC_BUNDLE))
    repository = _repository(tmp_path)

    class _Failing:
        calls = 0

        def load_filing_states(self, accessions):
            return repository.load_filing_states(accessions)

        def save_classification(self, filing, announcements):
            _Failing.calls += 1
            if _Failing.calls == 2:
                raise sqlite3.OperationalError("disk I/O error at /secret/path")
            repository.save_classification(filing, announcements)

    try:
        report = step.run_step(tmp_path, _Failing(), now=_NOW)
        assert report.stopped_by == "OperationalError"
        assert report.filings_classified == 1 and report.still_due == 1
        assert "secret" not in report.summary_line()
        # Oldest first: the first 6-K's rows landed, the second's did not.
        stored = [a for a in (ASML, UMC_BUNDLE) if repository.get_filing(a) is not None]
        assert len(stored) == 1 and len(_rows(tmp_path, "edgar_6k_filings")) == 1
    finally:
        repository.close()


def test_the_summary_line():
    report = step.ClassifierStepReport(
        filings_classified=2, announcements=3, by_class=(("results_release", 2), ("unknown", 1)),
        no_content=1, read_failed=0, still_due=4,
    )
    assert report.summary_line() == (
        "EDGAR: 6-K classifier (shadow) — filings=2 announcements=3 [results_release=2 unknown=1] "
        "no_content=1 read_failed=0 still_due=4"
    )


# ---------------------------------------------------------------------------
# The scan, with the flag off and on


def test_flag_off_the_scan_is_unchanged_and_nothing_is_written_to_the_database(tmp_path):
    omitted_dir, off_dir = tmp_path / "omitted", tmp_path / "off"
    client_omitted, client_off = f1._client(), f1._client()
    # The repository is there, but with the flag off the step never uses it.
    repository = _repository(tmp_path)
    try:
        report_omitted = edgar_pipeline.run_pipeline(
            client_omitted, f1._COMPANIES, omitted_dir, six_k_document_map_enabled=True,
        )
        report_off = edgar_pipeline.run_pipeline(
            client_off, f1._COMPANIES, off_dir, six_k_document_map_enabled=True,
            six_k_classifier_shadow_enabled=False, six_k_classification_repository=repository,
        )
    finally:
        repository.close()

    assert report_off.new_filing_events == 4 and report_off.candidates_detected == 2
    assert client_off.mock_calls == client_omitted.mock_calls
    assert f1._files(off_dir).keys() == f1._files(omitted_dir).keys()
    assert f1._candidate_view(off_dir) == f1._candidate_view(omitted_dir)
    assert f1._filing_events(off_dir) == f1._filing_events(omitted_dir)
    for name in f1._REPORT_FIELDS + ("six_k_document_map",):
        assert getattr(report_off, name) == getattr(report_omitted, name), name
    assert report_off.six_k_classifier is None and report_off.six_k_classifier_diagnostic is None
    assert _rows(tmp_path, "edgar_6k_filings") == [] and _rows(tmp_path, "edgar_6k_announcements") == []


def test_flag_on_classifies_the_maps_and_changes_nothing_else(tmp_path):
    off_dir, on_dir = tmp_path / "off", tmp_path / "on"
    client_off, client_on = f1._client(), f1._client()
    repository = _repository(tmp_path)
    try:
        report_off = edgar_pipeline.run_pipeline(client_off, f1._COMPANIES, off_dir, six_k_document_map_enabled=True)
        report_on = edgar_pipeline.run_pipeline(
            client_on, f1._COMPANIES, on_dir, six_k_document_map_enabled=True,
            six_k_classifier_shadow_enabled=True, six_k_classification_repository=repository,
        )
        # No SEC request of its own.
        assert client_on.mock_calls == client_off.mock_calls
        assert f1._files(on_dir).keys() == f1._files(off_dir).keys()
        assert f1._candidate_view(on_dir) == f1._candidate_view(off_dir)
        for name in f1._REPORT_FIELDS + ("six_k_document_map",):
            assert getattr(report_on, name) == getattr(report_off, name), name
        assert report_on.six_k_classifier.filings_classified == 4
        # ASML 3, TSMC's results 2 (release and presentation), TSMC revenue 1, UMC 6.
        assert report_on.six_k_classifier.announcements == 3 + 2 + 1 + 6
        assert [a.class_key for a in repository.get_announcements(f1.TSMC_RESULTS)] == [
            "results_release", "results_release",
        ]
    finally:
        repository.close()


def test_flag_on_without_the_map_flag_does_nothing_and_says_why(tmp_path):
    repository = _repository(tmp_path)
    try:
        report = edgar_pipeline.run_pipeline(
            f1._client(), f1._COMPANIES, tmp_path / "scan", six_k_classifier_shadow_enabled=True,
            six_k_classification_repository=repository,
        )
    finally:
        repository.close()
    assert report.six_k_classifier is None
    assert report.six_k_classifier_diagnostic == "needs EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED"
    assert _rows(tmp_path, "edgar_6k_filings") == []


def test_a_failing_classifier_step_never_fails_the_scan(tmp_path, monkeypatch):
    def _broken(*args, **kwargs):
        raise RuntimeError("secret detail that must not be reported")

    monkeypatch.setattr(step, "run_step", _broken)
    report = edgar_pipeline.run_pipeline(
        f1._client(), f1._COMPANIES, tmp_path, six_k_document_map_enabled=True,
        six_k_classifier_shadow_enabled=True, six_k_classification_repository=object(),
    )
    assert report.new_filing_events == 4 and report.candidates_detected == 2
    assert report.six_k_document_map is not None
    assert report.six_k_classifier is None and report.six_k_classifier_diagnostic == "RuntimeError"


def _capture_pipeline(monkeypatch) -> dict:
    captured = {}

    def _fake_run_pipeline(client, companies, cache_dir, **kwargs):
        captured.update(kwargs)
        repository = kwargs.get("six_k_classification_repository")
        captured["repository_type"] = type(repository).__name__ if repository is not None else None
        return "sentinel-report"

    monkeypatch.setattr(edgar_service.edgar_pipeline, "run_pipeline", _fake_run_pipeline)
    return captured


def test_run_scan_opens_no_database_connection_with_the_flag_off(tmp_path, monkeypatch):
    captured = _capture_pipeline(monkeypatch)
    opened = []
    monkeypatch.setattr(backend_factory, "get_six_k_classification_repository",
                        lambda settings: opened.append(settings) or None)
    edgar_service.run_scan(_settings(tmp_path, edgar_user_agent="EevaResearch test@example.com",
                                     edgar_6k_document_map_enabled=True))
    assert opened == []
    assert captured["six_k_classifier_shadow_enabled"] is False
    assert captured["six_k_classification_repository"] is None


def test_run_scan_opens_and_closes_the_repository_with_both_flags_on(tmp_path, monkeypatch):
    captured = _capture_pipeline(monkeypatch)
    closed = []
    real_factory = backend_factory.get_six_k_classification_repository

    def _tracking(settings):
        repository = real_factory(settings)
        real_close = repository.close
        object.__setattr__(repository, "close", lambda: (closed.append(True), real_close()))
        return repository

    monkeypatch.setattr(backend_factory, "get_six_k_classification_repository", _tracking)
    edgar_service.run_scan(_settings(tmp_path, edgar_user_agent="EevaResearch test@example.com",
                                     edgar_6k_document_map_enabled=True, edgar_6k_classifier_shadow_enabled=True))
    assert captured["six_k_classifier_shadow_enabled"] is True
    assert captured["repository_type"] == "SqliteSixKClassificationRepository"
    assert captured["six_k_classification_repository_problem"] is None
    assert closed == [True]


def test_run_scan_on_the_json_backend_reports_the_class_name(tmp_path, monkeypatch):
    captured = _capture_pipeline(monkeypatch)
    edgar_service.run_scan(Settings(edgar_user_agent="EevaResearch test@example.com", cache_dir=tmp_path,
                                    db_backend="json", edgar_6k_document_map_enabled=True,
                                    edgar_6k_classifier_shadow_enabled=True))
    assert captured["six_k_classification_repository"] is None
    assert captured["six_k_classification_repository_problem"] == "BackendConfigurationError"


def test_the_json_backend_has_no_classification_repository(tmp_path):
    with pytest.raises(backend_factory.BackendConfigurationError):
        backend_factory.get_six_k_classification_repository(Settings(db_backend="json", cache_dir=tmp_path))


# ---------------------------------------------------------------------------
# The Radar worker's line


def test_worker_prints_nothing_about_the_classifier_with_the_flag_off(tmp_path, monkeypatch, capsys):
    report = f1._fake_report(six_k_classifier=step.ClassifierStepReport(filings_classified=1))
    f1._run_worker_tick(tmp_path, monkeypatch, report, edgar_6k_document_map_enabled=True,
                        edgar_6k_classifier_shadow_enabled=False)
    assert "6-K classifier" not in capsys.readouterr().out


def test_worker_prints_the_classifier_counts_with_the_flag_on(tmp_path, monkeypatch, capsys):
    classified = step.ClassifierStepReport(filings_classified=1, announcements=2, by_class=(("notice", 2),))
    report = f1._fake_report(six_k_classifier=classified)
    f1._run_worker_tick(tmp_path, monkeypatch, report, edgar_6k_document_map_enabled=True,
                        edgar_6k_classifier_shadow_enabled=True)
    assert classified.summary_line() in capsys.readouterr().out


def test_worker_says_unavailable_with_only_a_name(tmp_path, monkeypatch, capsys):
    report = f1._fake_report(six_k_classifier=None, six_k_classifier_diagnostic="BackendConfigurationError")
    f1._run_worker_tick(tmp_path, monkeypatch, report, edgar_6k_classifier_shadow_enabled=True)
    assert "EDGAR: 6-K classifier (shadow) — unavailable (BackendConfigurationError)." in capsys.readouterr().out
