"""Taiwan T1: the read-only TWSE/TPEx OpenAPI client, dormant
(design/research/taiwan-coverage.md, section 9).

Every test here uses the responses recorded on 2027-01-02
(tests/fixtures/taiwan/openapi_responses_20270102.json) through a fake
session. Real sockets are blocked for the whole module, so a test that
reached the network would fail, not pass quietly.
"""
from __future__ import annotations

import ast
import copy
import io
import json
import os
import socket
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from scripts import twse_tpex_openapi_dry_run as dry_run
from src.data_access.taiwan.amounts import FiledAmount
from src.data_access.taiwan.monthly_revenue import MonthlyRevenueRow
from src.data_access.taiwan.times import TAIPEI
from src.data_access.taiwan_openapi import client as client_module
from src.data_access.taiwan_openapi.client import (
    USER_AGENT,
    LastModified,
    TaiwanOpenApiClient,
    client_from_settings,
)
from src.data_access.taiwan_openapi.endpoints import (
    ENDPOINTS,
    ENDPOINTS_BY_KEY,
    TPEX_COMPANY_BASICS,
    TPEX_MATERIAL_INFORMATION,
    TWSE_COMPANY_BASICS,
    TWSE_MATERIAL_INFORMATION,
    TWSE_MONTHLY_REVENUE,
    EndpointKind,
    Market,
)
from src.data_access.taiwan_openapi.schema import (
    CompanyBasics,
    MaterialInformationItem,
    ReadStatus,
    Reason,
    check_payload,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/taiwan/openapi_responses_20270102.json").read_text(encoding="utf-8"))
RECORDED = FIXTURE["endpoints"]


@pytest.fixture(autouse=True)
def no_sockets(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


# -- a fake session built from the recorded responses ----------------------


class FakeResponse:
    def __init__(self, status: int = 200, headers: dict | None = None, content: bytes = b"[]") -> None:
        self.status_code = status
        self.headers = CaseInsensitiveDict(headers or {})
        self.content = content


def recorded(key: str, rows=None, **header_changes) -> FakeResponse:
    entry = RECORDED[key]
    headers = dict(entry["headers"])
    for name, value in header_changes.items():
        name = name.replace("_", "-")
        for existing in [h for h in headers if h.lower() == name.lower()]:
            del headers[existing]
        if value is not None:
            headers[name] = value
    body = entry["sample_rows"] if rows is None else rows
    return FakeResponse(entry["status"], headers, json.dumps(body, ensure_ascii=False).encode("utf-8"))


class FakeSession:
    """`get()` answers from a per-URL script: a response, or an exception
    to raise, taken in order. Every call is recorded."""

    def __init__(self, script: dict[str, list] | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.script = {url: list(steps) for url, steps in (script or {}).items()}

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        steps = self.script.get(url)
        if steps is None:
            entry = next(k for k, v in RECORDED.items() if v["url"] == url)
            return recorded(entry)
        step = steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step

    def close(self):
        pass


class RefusingSession:
    def get(self, *_args, **_kwargs):
        raise AssertionError("the client made a request with the flag off")

    def close(self):
        pass


def rows(key: str) -> list[dict]:
    return copy.deepcopy(RECORDED[key]["sample_rows"])


def read_one(endpoint, response_or_error, *, then=None):
    steps = [response_or_error] + ([then] if then is not None else [])
    session = FakeSession({endpoint.url: steps})
    return TaiwanOpenApiClient(enabled=True, session=session).read(endpoint), session


# -- the six endpoints -------------------------------------------------------


def test_six_endpoints_two_markets_three_kinds():
    assert len(ENDPOINTS) == 6
    assert {(e.market, e.kind) for e in ENDPOINTS} == {(m, k) for m in Market for k in EndpointKind}
    assert set(ENDPOINTS_BY_KEY) == set(RECORDED)
    for endpoint in ENDPOINTS:
        assert endpoint.url == RECORDED[endpoint.key]["url"]
        host = "https://openapi.twse.com.tw/v1/opendata/" if endpoint.market is Market.TWSE \
            else "https://www.tpex.org.tw/openapi/v1/"
        assert endpoint.url.startswith(host)


def test_each_market_keeps_its_own_subject_key():
    assert TWSE_MATERIAL_INFORMATION.keys.subject == "主旨 "  # trailing space, as TWSE sends it
    assert TPEX_MATERIAL_INFORMATION.keys.subject == "主旨"


def test_every_required_key_is_in_the_recorded_rows():
    for endpoint in ENDPOINTS:
        for row in RECORDED[endpoint.key]["sample_rows"]:
            assert set(endpoint.required) <= set(row), endpoint.key


# -- a good payload ------------------------------------------------------------


def test_a_good_read_of_all_six_endpoints():
    session = FakeSession()
    reads = TaiwanOpenApiClient(enabled=True, session=session).read_all()
    assert [r.endpoint for r in reads] == list(ENDPOINTS)
    for read in reads:
        sample = RECORDED[read.endpoint.key]
        assert read.status is ReadStatus.OK, (read.endpoint.key, read.detail)
        assert read.item_count == len(sample["sample_rows"])
        assert read.schema_status == "ok"
        assert read.attempts == 1 and read.http_status == 200 and read.reason is None
        assert read.read_at_utc is not None and read.read_at_utc.tzinfo is not None
        assert read.duration_ms is not None and read.duration_ms >= 0
    # One GET per endpoint, nothing else.
    assert [url for url, _ in session.calls] == [e.url for e in ENDPOINTS]


def test_the_request_is_a_plain_get_with_our_user_agent_a_timeout_and_no_redirects():
    session = FakeSession()
    TaiwanOpenApiClient(enabled=True, session=session, timeout=12.5).read(TWSE_MONTHLY_REVENUE)
    (url, kwargs), = session.calls
    assert url == TWSE_MONTHLY_REVENUE.url
    assert set(kwargs) == {"headers", "timeout", "allow_redirects"}  # no params, no body, no auth
    assert kwargs["timeout"] == 12.5
    assert kwargs["allow_redirects"] is False
    assert kwargs["headers"] == {"User-Agent": USER_AGENT, "Accept": "application/json"}
    assert "EevaResearch" in USER_AGENT and "eevaresearch@gmail.com" in USER_AGENT
    assert not hasattr(client_module.TaiwanOpenApiClient, "post")


def test_last_modified_is_recorded_as_received_and_in_utc():
    reads = {r.endpoint.key: r for r in TaiwanOpenApiClient(enabled=True, session=FakeSession()).read_all()}
    twse = reads["twse_material_information"].last_modified
    assert twse.as_received == "Fri, 01 Jan 2027 21:24:31 GMT"
    assert twse.at_utc == datetime(2027, 1, 1, 21, 24, 31, tzinfo=timezone.utc)
    # TPEx answers over HTTP/2 with lower-case header names.
    assert "last-modified" in RECORDED["tpex_material_information"]["headers"]
    assert reads["tpex_material_information"].last_modified.at_utc == datetime(2027, 1, 1, 15, 30, 27,
                                                                                 tzinfo=timezone.utc)
    for read in reads.values():
        assert read.last_modified.at_utc is not None


@pytest.mark.parametrize("header, expected", [
    (None, LastModified(None, None)),
    ("not a date", LastModified("not a date", None)),
    ("Fri, 01 Jan 2027 21:24:31", LastModified("Fri, 01 Jan 2027 21:24:31", None)),  # no zone: not guessed
])
def test_an_absent_or_unreadable_last_modified_is_not_guessed(header, expected):
    read, _ = read_one(TWSE_MATERIAL_INFORMATION, recorded("twse_material_information", last_modified=header))
    assert read.status is ReadStatus.OK  # the header is metadata, not the data
    assert read.last_modified == expected


def test_material_information_is_mapped_with_the_t2_parsers():
    read, _ = read_one(TWSE_MATERIAL_INFORMATION, recorded("twse_material_information"))
    first = read.records[0]
    assert isinstance(first, MaterialInformationItem)
    assert first.stock_code == "6933"
    assert first.table_date == date(2027, 1, 2)  # ROC 1160102
    assert first.filed_at == datetime(2027, 1, 1, 9, 21, 25, tzinfo=TAIPEI)  # "92125", zero dropped
    assert first.fact_date == date(2026, 12, 31)
    assert first.clause == "第51款"
    assert first.subject == RECORDED["twse_material_information"]["sample_rows"][0]["主旨 "]

    tpex, _ = read_one(TPEX_MATERIAL_INFORMATION, recorded("tpex_material_information"))
    raw = {r["SecuritiesCompanyCode"] + r["發言時間"]: r for r in RECORDED["tpex_material_information"]["sample_rows"]}
    for item in tpex.records:
        assert "&#" not in item.subject + item.description  # character references decoded, as T2 does
    assert any("&#" in r["說明"] for r in raw.values())


def test_revenue_is_t2s_row_in_thousand_nt_dollars():
    read, _ = read_one(TWSE_MONTHLY_REVENUE, recorded("twse_monthly_revenue"))
    tsmc = next(r for r in read.records if r.company_code == "2330")
    assert isinstance(tsmc, MonthlyRevenueRow)
    assert isinstance(tsmc.current_month, FiledAmount)
    assert tsmc.current_month.number == "561906541" and tsmc.current_month.unit == "仟元"
    assert tsmc.current_month.unit_source == "dataset_convention"  # the table prints no unit (T2)
    assert tsmc.period.iso() == "2026-11"
    # A zero base: the exchange prints an empty percentage. Read, not failed.
    no_base = next(r for r in read.records if r.company_code == "6838")
    assert no_base.year_on_year_percent is None


def test_company_basics_keep_identity_and_dates_only():
    read, _ = read_one(TPEX_COMPANY_BASICS, recorded("tpex_company_basics"))
    win = next(r for r in read.records if r.stock_code == "3105")
    assert isinstance(win, CompanyBasics)
    assert win.english_short_name == "WIN\u3000\u3000"  # as filed; trim only to compare
    assert win.listed_on == date(2011, 12, 13)
    fields = set(CompanyBasics.__dataclass_fields__)
    assert not fields & {"chairman", "general_manager", "spokesman", "address", "telephone", "email"}


def test_keys_we_do_not_read_are_ignored():
    """The live company-basics payload carries people and contact fields
    the fixture leaves out: they are neither required nor kept."""
    padded = [dict(row, 董事長="(name)", 電子郵件信箱="(mail)") for row in rows("twse_company_basics")]
    read, _ = read_one(TWSE_COMPANY_BASICS, recorded("twse_company_basics", padded))
    assert read.status is ReadStatus.OK
    assert read.unexpected_keys == ()


# -- a renamed or missing key ------------------------------------------------


def test_twse_subject_key_without_its_trailing_space_fails_closed():
    renamed = rows("twse_material_information")
    renamed[-1]["主旨"] = renamed[-1].pop("主旨 ")
    read, session = read_one(TWSE_MATERIAL_INFORMATION, recorded("twse_material_information", renamed))
    assert read.status is ReadStatus.UNAVAILABLE
    assert read.reason is Reason.SCHEMA_MISMATCH
    assert read.records == () and read.item_count is None  # never a partial result
    assert read.missing_keys == ("主旨 ",)
    assert read.unexpected_keys == ("主旨",)
    assert read.schema_status.startswith("failed: row 3 has no '主旨 '")
    assert len(session.calls) == 1  # not retried


def test_tpex_subject_key_gaining_a_trailing_space_fails_closed():
    renamed = rows("tpex_material_information")
    renamed[0]["主旨 "] = renamed[0].pop("主旨")
    read, _ = read_one(TPEX_MATERIAL_INFORMATION, recorded("tpex_material_information", renamed))
    assert read.reason is Reason.SCHEMA_MISMATCH and read.missing_keys == ("主旨",)


@pytest.mark.parametrize("endpoint", ENDPOINTS, ids=lambda e: e.key)
def test_every_required_key_fails_closed_when_missing(endpoint):
    for key in endpoint.required:
        payload = rows(endpoint.key)
        del payload[-1][key]
        result = check_payload(endpoint, payload)
        assert result.status is ReadStatus.UNAVAILABLE, (endpoint.key, key)
        assert result.reason is Reason.SCHEMA_MISMATCH and result.missing_keys == (key,)
        assert result.records == ()


def test_a_value_that_is_not_a_string_fails_closed():
    payload = rows("twse_monthly_revenue")
    payload[0]["營業收入-當月營收"] = 561906541
    result = check_payload(TWSE_MONTHLY_REVENUE, payload)
    assert result.reason is Reason.SCHEMA_MISMATCH and result.records == ()


@pytest.mark.parametrize("endpoint, key, value", [
    (TWSE_MATERIAL_INFORMATION, "事實發生日", "115/12/31"),     # not the compact ROC form
    (TWSE_MATERIAL_INFORMATION, "發言時間", "252125"),          # no such time
    (TWSE_MATERIAL_INFORMATION, "主旨 ", "  "),
    (TPEX_MATERIAL_INFORMATION, "SecuritiesCompanyCode", "3105.TWO"),
    (TWSE_MONTHLY_REVENUE, "營業收入-當月營收", ""),
    (TWSE_MONTHLY_REVENUE, "資料年月", "11513"),
    (TWSE_COMPANY_BASICS, "上市日期", "0830905"),               # ROC where Gregorian is filed
], ids=lambda v: v if isinstance(v, str) else getattr(v, "key", ""))
def test_a_value_we_key_or_time_on_that_does_not_read_fails_closed(endpoint, key, value):
    payload = rows(endpoint.key)
    payload[-1][key] = value
    result = check_payload(endpoint, payload)
    assert result.status is ReadStatus.UNAVAILABLE
    assert result.reason is Reason.VALUE_UNREADABLE and result.records == ()
    assert value not in result.detail or not value.strip()  # key names only, never the value


# -- empty, not JSON, not an array ----------------------------------------------


def test_an_empty_array_is_a_good_read_with_zero_items_not_a_failure():
    read, _ = read_one(TWSE_MATERIAL_INFORMATION, recorded("twse_material_information", []))
    assert read.status is ReadStatus.EMPTY
    assert read.item_count == 0 and read.reason is None
    assert read.schema_status == "ok (no rows to check)"
    failed, _ = read_one(TWSE_MATERIAL_INFORMATION, requests.Timeout(), then=requests.Timeout())
    assert failed.item_count is None  # a failure never reads as zero


@pytest.mark.parametrize("response, reason", [
    (FakeResponse(200, {"Content-Type": "text/html"}, b"<html>maintenance</html>"), Reason.NOT_JSON),
    (FakeResponse(200, {"Content-Type": "application/json"}, b"<html>maintenance</html>"), Reason.NOT_JSON),
    (FakeResponse(200, {"Content-Type": "application/json"}, "[]".encode("utf-16")), Reason.NOT_JSON),
    (FakeResponse(200, {}, b"[]"), Reason.NOT_JSON),  # no Content-Type: not assumed to be JSON
    (FakeResponse(200, {"Content-Type": "application/json"}, b'{"error": "x"}'), Reason.NOT_AN_ARRAY),
    (FakeResponse(200, {"Content-Type": "application/json"}, b"[1, 2]"), Reason.SCHEMA_MISMATCH),
], ids=["html", "html-labelled-json", "not-utf8", "no-content-type", "object", "rows-not-objects"])
def test_a_body_that_is_not_a_json_array_of_objects_fails_closed_and_is_not_retried(response, reason):
    read, session = read_one(TWSE_MATERIAL_INFORMATION, response)
    assert read.status is ReadStatus.UNAVAILABLE and read.reason is reason
    assert read.records == () and read.item_count is None
    assert len(session.calls) == 1
    assert "maintenance" not in read.detail  # never the body


def test_a_content_type_with_a_charset_is_json():
    read, _ = read_one(TWSE_MATERIAL_INFORMATION,
                       recorded("twse_material_information", content_type="application/json; charset=utf-8"))
    assert read.status is ReadStatus.OK


@pytest.mark.parametrize("status", [301, 403, 404, 429, 500, 503])
def test_an_http_error_or_redirect_fails_closed_without_a_retry(status):
    read, session = read_one(TWSE_MATERIAL_INFORMATION,
                             FakeResponse(status, {"Content-Type": "application/json"}, b"[]"))
    assert read.status is ReadStatus.UNAVAILABLE and read.reason is Reason.HTTP_STATUS
    assert read.http_status == status and read.detail == f"HTTP {status}"
    assert len(session.calls) == 1


# -- timeouts and network errors: one retry at most -----------------------------


def test_a_timeout_then_a_second_timeout_is_unavailable_after_exactly_two_requests():
    read, session = read_one(TWSE_MATERIAL_INFORMATION, requests.Timeout("slow"), then=requests.Timeout("slow"))
    assert read.status is ReadStatus.UNAVAILABLE and read.reason is Reason.TIMEOUT
    assert read.attempts == 2 and len(session.calls) == 2
    assert read.http_status is None and read.last_modified == LastModified(None, None)
    assert read.schema_status == "not checked (the read failed)"
    assert "slow" not in read.detail  # never exception text


def test_a_timeout_then_a_good_response_is_a_good_read_after_one_retry():
    read, session = read_one(TWSE_MATERIAL_INFORMATION, requests.Timeout(),
                             then=recorded("twse_material_information"))
    assert read.status is ReadStatus.OK and read.attempts == 2 and len(session.calls) == 2


def test_a_connection_error_twice_is_a_network_error():
    read, session = read_one(TPEX_MATERIAL_INFORMATION, requests.ConnectionError(),
                             then=requests.ConnectionError())
    assert read.reason is Reason.NETWORK_ERROR and len(session.calls) == 2


def test_a_request_that_cannot_be_sent_is_not_retried():
    read, session = read_one(TPEX_MATERIAL_INFORMATION, requests.exceptions.InvalidURL())
    assert read.reason is Reason.REQUEST_ERROR and len(session.calls) == 1


# -- one read per endpoint per run ----------------------------------------------


def test_a_second_read_of_an_endpoint_in_the_same_run_makes_no_request():
    session = FakeSession()
    client = TaiwanOpenApiClient(enabled=True, session=session)
    assert client.read(TWSE_MONTHLY_REVENUE).status is ReadStatus.OK
    again = client.read(TWSE_MONTHLY_REVENUE)
    assert again.status is ReadStatus.UNAVAILABLE and again.reason is Reason.ALREADY_READ
    assert again.attempts == 0 and len(session.calls) == 1


def test_a_failed_read_is_not_tried_again_in_the_same_run():
    session = FakeSession({TWSE_MONTHLY_REVENUE.url: [requests.Timeout(), requests.Timeout()]})
    client = TaiwanOpenApiClient(enabled=True, session=session)
    assert client.read(TWSE_MONTHLY_REVENUE).reason is Reason.TIMEOUT
    assert client.read(TWSE_MONTHLY_REVENUE).reason is Reason.ALREADY_READ
    assert len(session.calls) == 2  # the request and its one retry; nothing more


# -- the flag -----------------------------------------------------------------------


def test_with_the_flag_off_no_request_is_made_and_no_session_is_created(monkeypatch):
    def no_session():
        raise AssertionError("an HTTP session was created with the flag off")

    monkeypatch.setattr(client_module.requests, "Session", no_session)
    for session in (RefusingSession(), None):
        client = TaiwanOpenApiClient(enabled=False, session=session)
        reads = client.read_all()
        assert len(reads) == 6
        for read in reads:
            assert read.status is ReadStatus.UNAVAILABLE and read.reason is Reason.DISABLED
            assert read.attempts == 0 and read.read_at_utc is None and read.item_count is None
        client.close()


@pytest.mark.parametrize("value, enabled", [(None, False), ("", False), ("0", False), ("false", False),
                                            ("1", True), ("true", True), ("on", True)])
def test_the_flag_is_off_by_default(monkeypatch, value, enabled):
    from src.config.settings import Settings

    if value is None:
        monkeypatch.delenv("EDGE_TWSE_TPEX_OPENAPI_ENABLED", raising=False)
    else:
        monkeypatch.setenv("EDGE_TWSE_TPEX_OPENAPI_ENABLED", value)
    settings = Settings()
    assert settings.twse_tpex_openapi_enabled is enabled
    assert client_from_settings(settings, session=RefusingSession()).enabled is enabled


def test_only_a_real_true_enables_the_client():
    assert TaiwanOpenApiClient(enabled="yes", session=RefusingSession()).enabled is False  # type: ignore[arg-type]
    assert client_from_settings(SimpleNamespace(twse_tpex_openapi_enabled="1")).enabled is False


# -- the dry-run script ---------------------------------------------------------------


def test_the_dry_run_with_the_flag_off_makes_no_request(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = io.StringIO()
    code = dry_run.main(settings=SimpleNamespace(twse_tpex_openapi_enabled=False), session=RefusingSession(), out=out)
    assert code == dry_run.EXIT_DISABLED
    assert out.getvalue() == "EDGE_TWSE_TPEX_OPENAPI_ENABLED is off: no request was made.\n"
    assert list(tmp_path.iterdir()) == []


def test_the_dry_run_prints_count_last_modified_schema_and_read_time_per_endpoint(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = io.StringIO()
    code = dry_run.main(settings=SimpleNamespace(twse_tpex_openapi_enabled=True), session=FakeSession(), out=out)
    text = out.getvalue()
    assert code == dry_run.EXIT_OK
    assert "nothing is written" in text
    blocks = text.split("\n\n")[1:]
    assert len(blocks) == 6
    for endpoint, block in zip(ENDPOINTS, blocks):
        assert block.startswith(f"{endpoint.key} ({endpoint.market.value})  {endpoint.url}")
        assert f"items          {len(RECORDED[endpoint.key]['sample_rows'])}\n" in block
        assert "schema         ok\n" in block
        assert "read at (UTC)  20" in block and " ms" in block
    assert "Last-Modified  2027-01-01T21:24:31Z" in blocks[0]
    assert "Last-Modified  2027-01-01T15:30:27Z" in blocks[3]
    assert list(tmp_path.iterdir()) == []  # wrote nothing


def test_the_dry_run_shows_a_failed_and_an_empty_endpoint_apart():
    renamed = rows("twse_material_information")
    renamed[0]["主旨"] = renamed[0].pop("主旨 ")
    session = FakeSession({
        TWSE_MATERIAL_INFORMATION.url: [recorded("twse_material_information", renamed)],
        TPEX_MATERIAL_INFORMATION.url: [recorded("tpex_material_information", [])],
        TWSE_MONTHLY_REVENUE.url: [requests.Timeout(), requests.Timeout()],
    })
    out = io.StringIO()
    code = dry_run.main(settings=SimpleNamespace(twse_tpex_openapi_enabled=True), session=session, out=out)
    blocks = dict(zip((e.key for e in ENDPOINTS), out.getvalue().split("\n\n")[1:]))
    assert code == dry_run.EXIT_UNAVAILABLE
    assert "items          unavailable (schema_mismatch)" in blocks["twse_material_information"]
    assert "schema         failed: row 1 has no '主旨 '; keys not seen before: '主旨'" in blocks["twse_material_information"]
    assert "items          0 (read fine, empty)" in blocks["tpex_material_information"]
    assert "schema         ok (no rows to check)" in blocks["tpex_material_information"]
    assert "items          unavailable (timeout)" in blocks["twse_monthly_revenue"]
    assert "Last-Modified  -" in blocks["twse_monthly_revenue"]
    assert "after one retry" in blocks["twse_monthly_revenue"]


def test_the_real_command_with_the_flag_off_exits_without_opening_a_socket():
    """The script as run from the shell, with every socket blocked in the
    child process before the module is imported."""
    code = (
        "import socket, runpy\n"
        "def refuse(*a, **k):\n"
        "    raise SystemExit(99)\n"
        "socket.socket.connect = refuse\n"
        "socket.create_connection = refuse\n"
        "socket.getaddrinfo = refuse\n"
        "runpy.run_module('scripts.twse_tpex_openapi_dry_run', run_name='__main__')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "EDGE_TWSE_TPEX_OPENAPI_ENABLED"}
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == dry_run.EXIT_DISABLED, result.stderr[-2000:]
    assert result.stdout.strip() == "EDGE_TWSE_TPEX_OPENAPI_ENABLED is off: no request was made."


# -- T2 reuse, no I/O beyond the client, not wired ---------------------------------

PACKAGE = ROOT / "src/data_access/taiwan_openapi"
SCRIPT = ROOT / "scripts/twse_tpex_openapi_dry_run.py"


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_no_parsing_is_duplicated_outside_t2():
    """Dates, times, codes and amounts are read only by
    src/data_access/taiwan/. The client package does no parsing of its own."""
    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "re" not in {n.split(".")[0] for n in _imports(path)}, path.name
        assert "strptime" not in text and "zfill" not in text and "1911" not in text, path.name
    assert "src.data_access.taiwan.dates" in _imports(PACKAGE / "schema.py")
    assert "src.data_access.taiwan.times" in _imports(PACKAGE / "schema.py")
    assert "src.data_access.taiwan.monthly_revenue" in _imports(PACKAGE / "schema.py")


def test_only_the_client_module_does_network_io_and_nothing_stores():
    forbidden_everywhere = {"sqlite3", "psycopg", "psycopg2", "sqlalchemy", "streamlit", "boto3"}
    for path in [*PACKAGE.glob("*.py"), SCRIPT]:
        roots = {n.split(".")[0] for n in _imports(path)}
        assert not roots & forbidden_everywhere, path.name
        assert not any(n.startswith(("src.data_access.state_db", "src.data_access.postgres_state_db",
                                     "src.data_access.daily_news", "src.ui")) for n in _imports(path)), path.name
        network = roots & {"requests", "httpx", "urllib", "http", "socket", "aiohttp"}
        assert network == ({"requests"} if path.name == "client.py" else set()), path.name
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"
                       for n in ast.walk(tree)), path.name


def test_nothing_but_the_dry_run_script_uses_the_client():
    users = set()
    for folder in ("src", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            if PACKAGE in path.parents:
                continue
            if any(n.startswith("src.data_access.taiwan_openapi") for n in _imports(path)):
                users.add(str(path.relative_to(ROOT)))
    if any(n.startswith("src.data_access.taiwan_openapi") for n in _imports(ROOT / "app.py")):
        users.add("app.py")
    assert users == {"scripts/twse_tpex_openapi_dry_run.py"}


def test_importing_makes_no_request():
    """Module import is side-effect free: the autouse socket block would
    fail this, and no client exists at module level."""
    import importlib

    for module in (client_module, dry_run):
        importlib.reload(module)
        assert not any(isinstance(v, TaiwanOpenApiClient) for v in vars(module).values())
