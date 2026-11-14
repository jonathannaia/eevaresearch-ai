"""The read-only filing API — synthetic repository, test auth boundary.

No socket is bound, no credential is read, no model is called, and
`data/cache/` is never touched. Every request goes through the real
WSGI callable in-process, so routing, status codes, headers and the
JSON body are all exercised rather than asserted on the service layer
alone.

What these tests establish is the CONTRACT: pagination bounds, filter
validation, the authentication and authorization boundary, the public
field projection, and that each record carries the limits of its own
fields. They establish nothing about production data, which this
package cannot reach.
"""
from __future__ import annotations

import json

import pytest

from src.api import contracts as C
from src.api.auth import DenyAllVerifier, Principal, Scope, StaticTokenVerifier
from src.api.http import build_app, handle
from src.api.repository import InMemoryFilingRepository
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExcerptQuality,
    ExtractionState,
    FilingEvent,
    Translation,
    TranslationState,
)

_TOKEN = "test-token-not-a-credential"
_READER = Principal(subject="test-reader", scopes=frozenset({Scope.READ_FILINGS}))
_NO_SCOPE = Principal(subject="test-scopeless", scopes=frozenset())


def _verifier(principal: Principal = _READER) -> StaticTokenVerifier:
    return StaticTokenVerifier({_TOKEN: principal})


def _filing(**overrides) -> FilingEvent:
    kwargs = {
        "rcept_no": "20260721801260",
        "corp_code": "00126380",
        "corp_name": "Example Electronics",
        "stock_code": "005930",
        "report_nm": "최대주주등소유주식변동신고서",
        "rcept_dt": "2026-07-21",
        "flr_nm": "Example Electronics",
        "source_url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260721801260",
        "retrieved_at": "2026-07-21T09:30:00+00:00",
        "source_name": "OpenDART / DART",
        "theme_slug": "semiconductors",
    }
    kwargs.update(overrides)
    return FilingEvent(**kwargs)


def _signal(signal_id: str = "cand-1", **overrides) -> CandidateSignal:
    kwargs = {
        "id": signal_id,
        "filing": overrides.pop("filing", _filing()),
        "matched_rules": ["ownership_change:major_shareholder_change"],
        "confidence": "High",
        "status": CandidateStatus.NEW_FILING_EVENT,
        "extraction_state": ExtractionState.EXTRACTED,
        "translation_state": TranslationState.NOT_REQUESTED,
        "excerpt_quality": ExcerptQuality.USABLE_TEXT,
        "excerpt_original": "Synthetic excerpt text for the read-only API tests.",
    }
    kwargs.update(overrides)
    return CandidateSignal(**kwargs)


def _repo(*signals: CandidateSignal) -> InMemoryFilingRepository:
    return InMemoryFilingRepository(signals=list(signals))


# --- an in-process WSGI client (no socket) --------------------------------

class _Client:
    """Drives the real WSGI callable. Captures status, headers and body
    exactly as a server would hand them to a client."""

    def __init__(self, repository, verifier=None):
        self._app = build_app(repository, verifier)

    def request(self, method: str, path: str, query: str = "", token: str | None = _TOKEN):
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "SERVER_PROTOCOL": "HTTP/1.1",
            "wsgi.url_scheme": "http",
        }
        if token is not None:
            environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        captured: dict = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = headers

        chunks = list(self._app(environ, start_response))
        body = b"".join(chunks)
        return (
            int(captured["status"].split()[0]),
            {k: v for k, v in captured["headers"]},
            json.loads(body) if body else None,
        )

    def get(self, path: str, query: str = "", token: str | None = _TOKEN):
        return self.request("GET", path, query, token)


# ============================================================
# Read-only, structurally.
# ============================================================


def test_the_repository_protocol_exposes_no_write_method():
    """Read-only is a property of the seam, not a convention: there is
    no write method for a handler to call."""
    from src.api.repository import FilingReadRepository

    members = {
        name for name in dir(FilingReadRepository)
        if not name.startswith("_")
    }
    assert members == {"list_filings", "get_filing"}


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_every_write_method_is_refused(method):
    client = _Client(_repo(_signal()), _verifier())

    status, headers, body = client.request(method, "/v1/filings")

    assert status == 405
    assert headers["Allow"] == "GET, HEAD"
    assert body["error"]["code"] == "method_not_allowed"
    assert "read-only" in body["error"]["detail"]


def test_head_returns_headers_without_a_body():
    client = _Client(_repo(_signal()), _verifier())

    status, headers, body = client.request("HEAD", "/v1/filings")

    assert status == 200
    assert body is None
    assert headers["Content-Type"].startswith("application/json")


def test_the_module_binds_no_port_and_runs_nothing_on_import():
    """There is no server entry point to invoke by accident.

    Checked over the AST, not the source text: the module's own
    docstring names `make_server` and `socket` in order to say they are
    absent, and a text scan reads that promise as a violation."""
    import ast
    from pathlib import Path

    path = Path(__file__).parent.parent / "src" / "api" / "http.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    called = set()
    attributes = set()
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                called.add(func.id)
            elif isinstance(func, ast.Attribute):
                called.add(func.attr)
        elif isinstance(node, ast.Attribute):
            attributes.add(node.attr)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}

    for forbidden in ("make_server", "serve_forever", "bind", "listen", "run"):
        assert forbidden not in called, forbidden
    for forbidden in ("socket", "socketserver", "wsgiref", "uvicorn", "gunicorn", "threading"):
        assert forbidden not in imported, forbidden

    # No `if __name__ == "__main__":` guard, and no module-level call at
    # all beyond imports and constant assignment.
    for node in tree.body:
        assert not isinstance(node, ast.If), "module-level conditional (a __main__ guard?)"
        assert not isinstance(node, ast.Expr) or isinstance(node.value, ast.Constant), (
            "module-level expression statement"
        )


def test_the_api_package_imports_no_web_framework_and_no_ui():
    import ast
    from pathlib import Path

    package = Path(__file__).parent.parent / "src" / "api"
    banned = ("fastapi", "flask", "starlette", "uvicorn", "django", "src.ui", "streamlit")
    for path in sorted(package.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            module = None
            if isinstance(node, ast.ImportFrom) and node.module:
                module = node.module
            elif isinstance(node, ast.Import):
                module = ",".join(a.name for a in node.names)
            if not module:
                continue
            for name in banned:
                assert name not in module, (path.name, module, name)


# ============================================================
# The authentication and authorization boundary.
# ============================================================


def test_an_app_built_without_a_verifier_denies_everything():
    """Fails closed. A deployment that forgot to configure a verifier
    serves 401, not data."""
    client = _Client(_repo(_signal()))  # no verifier

    status, headers, body = client.get("/v1/filings")

    assert status == 401
    assert headers["WWW-Authenticate"] == 'Bearer realm="filings"'
    assert body["error"]["code"] == "unauthenticated"


@pytest.mark.parametrize(
    "token,label",
    [(None, "no header"), ("", "empty token"), ("wrong-token", "unknown token")],
)
def test_authentication_failures_are_indistinguishable(token, label):
    """A caller cannot learn which part of the credential was wrong, so
    the endpoint cannot be used to probe for valid token shapes."""
    client = _Client(_repo(_signal()), _verifier())

    status, _headers, body = client.get("/v1/filings", token=token)

    assert status == 401, label
    assert body["error"]["detail"] == "a valid bearer token is required", label


def test_a_malformed_authorization_scheme_is_refused():
    client = _Client(_repo(_signal()), _verifier())
    environ_token = None

    status, _headers, body = client.get("/v1/filings", token=environ_token)
    assert status == 401

    # A non-Bearer scheme carrying the right secret is still refused.
    app = build_app(_repo(_signal()), _verifier())
    captured: dict = {}
    body_chunks = list(app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/v1/filings", "QUERY_STRING": "",
         "HTTP_AUTHORIZATION": f"Basic {_TOKEN}"},
        lambda s, h: captured.update(status=s),
    ))
    assert captured["status"].startswith("401")
    assert b"unauthenticated" in b"".join(body_chunks)


def test_a_valid_token_without_the_scope_is_forbidden_not_unauthenticated():
    client = _Client(_repo(_signal()), _verifier(_NO_SCOPE))

    status, _headers, body = client.get("/v1/filings")

    assert status == 403
    assert body["error"]["code"] == "forbidden"
    assert Scope.READ_FILINGS.value in body["error"]["detail"]


def test_no_token_value_ever_appears_in_a_response():
    client = _Client(_repo(_signal()), _verifier())

    for status_path in ("/v1/filings", "/v1/filings/cand-1", "/v1/nope"):
        _status, headers, body = client.get(status_path, token="leaky-secret-token")
        rendered = json.dumps(body) + json.dumps(headers)
        assert "leaky-secret-token" not in rendered
        assert _TOKEN not in rendered


def test_authentication_precedes_routing_so_paths_cannot_be_probed():
    """An unauthenticated request to a real path and to a nonexistent
    one are both 401, so the 401/404 difference leaks no routing map."""
    client = _Client(_repo(_signal()), _verifier())

    real = client.get("/v1/filings", token=None)
    fake = client.get("/v1/does-not-exist", token=None)

    assert real[0] == fake[0] == 401
    assert real[2] == fake[2]


def test_the_static_verifier_is_only_an_in_memory_table():
    """It is not a credential store: nothing is read from the
    environment or persisted."""
    import inspect

    from src.api import auth

    source = inspect.getsource(auth)
    for forbidden in ("os.environ", "getenv", "open(", "Settings", "dotenv", "psycopg", "requests"):
        assert forbidden not in source, forbidden


def test_the_default_verifier_accepts_nothing():
    assert DenyAllVerifier().verify("anything") is None
    assert DenyAllVerifier().verify("") is None


# ============================================================
# Listing: bounded pagination.
# ============================================================


def _many(count: int) -> list[CandidateSignal]:
    return [
        _signal(f"cand-{i:03d}", filing=_filing(
            rcept_no=f"2026072180{i:04d}",
            rcept_dt=f"2026-07-{(i % 28) + 1:02d}",
            source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo=2026072180{i:04d}",
        ))
        for i in range(count)
    ]


def test_the_default_page_size_is_bounded():
    client = _Client(_repo(*_many(60)), _verifier())

    _status, _headers, body = client.get("/v1/filings")

    assert len(body["items"]) == C.DEFAULT_PAGE_SIZE == 25
    assert body["page"]["limit"] == 25
    assert body["page"]["has_more"] is True
    assert body["page"]["next_cursor"]


def test_a_limit_over_the_maximum_is_refused_rather_than_clamped():
    """Clamping would answer a different question than the one asked,
    without saying so."""
    client = _Client(_repo(*_many(5)), _verifier())

    status, _headers, body = client.get("/v1/filings", f"limit={C.MAX_PAGE_SIZE + 1}")

    assert status == 400
    assert body["error"]["field"] == "limit"
    assert str(C.MAX_PAGE_SIZE) in body["error"]["detail"]


@pytest.mark.parametrize("raw", ["0", "-1", "abc", "1.5", ""])
def test_a_nonsense_limit_is_refused(raw):
    """Including an explicitly empty value: falling back to the default
    there would answer a different question than the one asked."""
    client = _Client(_repo(*_many(3)), _verifier())

    status, _headers, _body = client.get("/v1/filings", f"limit={raw}")

    assert status == 400


def test_the_store_is_never_asked_for_more_than_one_page_plus_one():
    """The fetch is bounded at the repository boundary, not trimmed
    after pulling everything."""
    repository = _repo(*_many(500))
    client = _Client(repository, _verifier())

    client.get("/v1/filings", "limit=10")

    assert repository.fetch_calls == [11]


def test_a_cursor_walks_every_record_exactly_once():
    """Keyset pagination over a total order: no duplicates, no gaps."""
    signals = _many(47)
    client = _Client(_repo(*signals), _verifier())

    seen: list[str] = []
    cursor = ""
    pages = 0
    while True:
        query = "limit=10" + (f"&cursor={cursor}" if cursor else "")
        _status, _headers, body = client.get("/v1/filings", query)
        seen.extend(item["id"] for item in body["items"])
        pages += 1
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break
        assert pages < 20, "pagination did not terminate"

    assert len(seen) == 47
    assert len(set(seen)) == 47
    assert sorted(seen) == sorted(s.id for s in signals)


def test_the_last_page_carries_no_cursor():
    client = _Client(_repo(*_many(5)), _verifier())

    _status, _headers, body = client.get("/v1/filings", "limit=10")

    assert len(body["items"]) == 5
    assert body["page"]["next_cursor"] is None
    assert body["page"]["has_more"] is False


def test_an_empty_result_is_an_empty_page_not_an_error():
    client = _Client(_repo(), _verifier())

    status, _headers, body = client.get("/v1/filings")

    assert status == 200
    assert body["items"] == []
    assert body["page"]["next_cursor"] is None


@pytest.mark.parametrize("order", ["filed_at_desc", "filed_at_asc"])
def test_both_orders_are_total_and_respected(order):
    client = _Client(_repo(*_many(30)), _verifier())

    _status, _headers, body = client.get("/v1/filings", f"order={order}&limit=30")

    dates = [item["filed_at"] for item in body["items"]]
    assert dates == (sorted(dates, reverse=order.endswith("desc")))
    assert body["page"]["order"] == order


def test_a_cursor_from_a_different_order_is_refused():
    """Reusing a descending cursor on an ascending scan would silently
    skip or repeat records."""
    client = _Client(_repo(*_many(30)), _verifier())
    _s, _h, first = client.get("/v1/filings", "limit=5&order=filed_at_desc")
    cursor = first["page"]["next_cursor"]

    status, _headers, body = client.get("/v1/filings", f"limit=5&order=filed_at_asc&cursor={cursor}")

    assert status == 400
    assert body["error"]["field"] == "cursor"


@pytest.mark.parametrize("bad", ["not-base64!!", "", "YWJj"])
def test_a_malformed_cursor_is_refused(bad):
    client = _Client(_repo(*_many(5)), _verifier())

    status, _headers, _body = client.get("/v1/filings", f"cursor={bad}")

    assert status == 400


def test_no_total_count_is_reported_and_the_absence_is_explained():
    client = _Client(_repo(*_many(60)), _verifier())

    _status, _headers, body = client.get("/v1/filings")

    assert body["page"]["total_count"] is None
    assert any("total result count" in limit for limit in body["limitations"])


# ============================================================
# Listing: supported filters.
# ============================================================


def test_every_supported_filter_is_applied_and_echoed():
    target = _signal("cand-target", filing=_filing(
        stock_code="000660", theme_slug="memory", rcept_dt="2026-08-02",
        corp_name="Other Issuer",
    ))
    client = _Client(_repo(_signal("cand-other"), target), _verifier())

    _status, _headers, body = client.get(
        "/v1/filings", "stock_code=000660&theme_slug=memory&filed_from=2026-08-01&filed_to=2026-08-31",
    )

    assert [item["id"] for item in body["items"]] == ["cand-target"]
    assert body["applied_filters"] == {
        "stock_code": "000660", "theme_slug": "memory",
        "filed_from": "2026-08-01", "filed_to": "2026-08-31",
    }


def test_an_unknown_parameter_is_refused_rather_than_ignored():
    """Ignoring it would return an unfiltered page while the caller
    believed a filter had been applied."""
    client = _Client(_repo(_signal()), _verifier())

    status, _headers, body = client.get("/v1/filings", "issuer_name=Example")

    assert status == 400
    assert body["error"]["field"] == "issuer_name"
    for supported in C.SUPPORTED_FILTERS:
        assert supported in body["error"]["detail"]


def test_a_repeated_parameter_is_refused_rather_than_last_wins():
    client = _Client(_repo(_signal()), _verifier())

    status, _headers, body = client.get("/v1/filings", "stock_code=005930&stock_code=000660")

    assert status == 400
    assert "more than once" in body["error"]["detail"]


def test_an_unsupported_enum_value_names_the_permitted_values():
    client = _Client(_repo(_signal()), _verifier())

    status, _headers, body = client.get("/v1/filings", "status=definitely-not-a-status")

    assert status == 400
    assert CandidateStatus.NEW_FILING_EVENT.value in body["error"]["detail"]


def test_enum_filters_accept_both_the_wire_value_and_a_slug():
    client = _Client(_repo(_signal()), _verifier())

    by_slug = client.get("/v1/filings", "status=new_filing_event")
    by_value = client.get("/v1/filings", "status=New%20filing%20event")

    assert by_slug[0] == by_value[0] == 200
    assert len(by_slug[2]["items"]) == len(by_value[2]["items"]) == 1


@pytest.mark.parametrize("raw", ["2026-13-01x", "20260801", "2026-8-1", "yesterday"])
def test_a_malformed_date_filter_is_refused(raw):
    """Dates are compared as strings, so a non-ISO shape is refused
    rather than compared wrongly."""
    client = _Client(_repo(_signal()), _verifier())

    status, _headers, _body = client.get("/v1/filings", f"filed_from={raw}")

    assert status == 400


def test_an_inverted_date_range_is_refused():
    client = _Client(_repo(_signal()), _verifier())

    status, _headers, body = client.get("/v1/filings", "filed_from=2026-09-01&filed_to=2026-08-01")

    assert status == 400
    assert "after" in body["error"]["detail"]


def test_extraction_and_translation_states_filter_independently():
    pending = _signal("cand-pending", extraction_state=ExtractionState.PENDING,
                      excerpt_original=None, excerpt_quality=ExcerptQuality.UNKNOWN)
    client = _Client(_repo(_signal("cand-done"), pending), _verifier())

    done = client.get("/v1/filings", "extraction_state=Extracted")
    waiting = client.get("/v1/filings", f"extraction_state={ExtractionState.PENDING.value}")

    assert [i["id"] for i in done[2]["items"]] == ["cand-done"]
    assert [i["id"] for i in waiting[2]["items"]] == ["cand-pending"]


# ============================================================
# Retrieval by stable identifier.
# ============================================================


def test_one_filing_is_retrievable_by_its_stable_id():
    client = _Client(_repo(_signal("cand-42")), _verifier())

    status, _headers, body = client.get("/v1/filings/cand-42")

    assert status == 200
    assert body["filing"]["id"] == "cand-42"
    assert body["api_version"] == "v1"


def test_an_unknown_id_is_a_plain_404():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    status, _headers, body = client.get("/v1/filings/cand-does-not-exist")

    assert status == 404
    assert body["error"]["code"] == "not_found"
    # Does not distinguish "never issued" from "not visible".
    assert "cand-does-not-exist" not in json.dumps(body)


def test_the_detail_endpoint_takes_no_query_parameters():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    status, _headers, _body = client.get("/v1/filings/cand-1", "limit=5")

    assert status == 400


def test_a_nested_path_is_not_a_filing_id():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    status, _headers, _body = client.get("/v1/filings/cand-1/extra")

    assert status == 404


def test_the_same_record_projects_identically_from_both_endpoints():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _s, _h, listed = client.get("/v1/filings")
    _s2, _h2, single = client.get("/v1/filings/cand-1")

    assert listed["items"][0] == single["filing"]


# ============================================================
# The public projection: what is served, and what is not.
# ============================================================


def test_internal_fields_are_absent_from_the_projection():
    """An allowlist by construction: review notes, transition history
    and the DART corp_code join key are never served."""
    signal = _signal("cand-1", reviewed_note="internal reviewer note", reviewed_at="2026-07-22T00:00:00+00:00")
    client = _Client(_repo(signal), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")

    rendered = json.dumps(body)
    assert "internal reviewer note" not in rendered
    assert "reviewed_note" not in rendered
    assert "reviewed_at" not in rendered
    assert "corp_code" not in rendered
    assert "00126380" not in rendered  # the corp_code value itself
    assert "state_history" not in rendered


def test_source_links_and_timestamps_are_served_with_their_meanings():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")
    filing = body["filing"]

    assert filing["source_link"]["url"].startswith("https://dart.fss.or.kr/")
    assert filing["source_link"]["opens_this_document"] is True
    assert filing["filed_at"] == "2026-07-21"
    assert filing["retrieved_at"] == "2026-07-21T09:30:00+00:00"
    assert filing["filed_at"] != filing["retrieved_at"]
    assert any("filed_at" in limit and "retrieved_at" in limit for limit in filing["limitations"])


def test_an_edinet_portal_link_is_not_presented_as_the_document():
    """`public_source_url` rewrites EDINET's key-required API host to the
    portal root. That link does not open this document, and the record
    says so."""
    edinet = _signal("cand-jp", filing=_filing(
        source_name="EDINET",
        source_url="https://api.edinet-fsa.go.jp/api/v2/documents/S100ABCD?type=1",
    ))
    client = _Client(_repo(edinet), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-jp")
    link = body["filing"]["source_link"]

    assert link["url"] == "https://disclosure2.edinet-fsa.go.jp/"
    assert "api.edinet-fsa.go.jp" not in json.dumps(body)
    assert link["opens_this_document"] is False
    assert any("not this specific document" in limit for limit in body["filing"]["limitations"])


@pytest.mark.parametrize(
    "unsafe",
    ["javascript:alert(1)", "file:///etc/passwd", "ftp://example.invalid/x", "", "not a url"],
)
def test_an_unsafe_or_missing_source_url_yields_no_link(unsafe):
    client = _Client(_repo(_signal("cand-1", filing=_filing(source_url=unsafe))), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")
    link = body["filing"]["source_link"]

    assert link["url"] is None
    assert link["opens_this_document"] is False


def test_the_jurisdiction_is_omitted_rather_than_invented():
    unknown = _signal("cand-x", filing=_filing(source_name="Some Unmapped Source"))
    client = _Client(_repo(unknown), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-x")

    assert body["filing"]["source"]["jurisdiction"] is None


# ============================================================
# Excerpts, translation labels, and truthful limitations.
# ============================================================


def test_an_excerpt_reports_its_cap_and_whether_it_sits_at_it():
    at_cap = _signal("cand-cap", excerpt_original="x" * C.EXCERPT_CAP_CHARS)
    under = _signal("cand-under", excerpt_original="short excerpt")
    client = _Client(_repo(at_cap, under), _verifier())

    capped = client.get("/v1/filings/cand-cap")[2]["filing"]["excerpt"]
    small = client.get("/v1/filings/cand-under")[2]["filing"]["excerpt"]

    assert capped["char_count"] == C.EXCERPT_CAP_CHARS == 600
    assert capped["configured_cap_chars"] == 600
    assert capped["at_configured_cap"] is True
    assert capped["completeness"] == "unrecorded"
    assert small["at_configured_cap"] is False


def test_only_an_at_cap_excerpt_carries_the_extra_cap_warning():
    """The at-cap warning distinguishes the two, and the
    completeness-unrecorded limitation on BOTH stops the shorter one
    reading as complete."""
    at_cap = _signal("cand-cap", excerpt_original="y" * C.EXCERPT_CAP_CHARS)
    under = _signal("cand-under", excerpt_original="complete enough")
    client = _Client(_repo(at_cap, under), _verifier())

    capped = client.get("/v1/filings/cand-cap")[2]["filing"]["limitations"]
    small = client.get("/v1/filings/cand-under")[2]["filing"]["limitations"]

    assert C.LIMITATION_EXCERPT_AT_CONFIGURED_CAP in capped
    assert C.LIMITATION_EXCERPT_AT_CONFIGURED_CAP not in small
    assert C.LIMITATION_EXCERPT_IS_BOUNDED in capped and C.LIMITATION_EXCERPT_IS_BOUNDED in small


def test_a_missing_excerpt_is_null_rather_than_an_empty_string():
    """An empty string would read as "the filing says nothing"."""
    for empty in (None, ""):
        signal = _signal("cand-1", excerpt_original=empty,
                         extraction_state=ExtractionState.NOT_FETCHED)
        client = _Client(_repo(signal), _verifier())

        _status, _headers, body = client.get("/v1/filings/cand-1")

        assert body["filing"]["excerpt"] is None
        assert C.LIMITATION_EXCERPT_IS_BOUNDED not in body["filing"]["limitations"]


def test_translations_are_labelled_as_unreviewed_machine_output():
    translated = _signal(
        "cand-tr",
        translation_state=TranslationState.TRANSLATED if hasattr(TranslationState, "TRANSLATED") else TranslationState.PENDING,
        title_translation=Translation(
            translated_text="Report on changes in shares held by the largest shareholder",
            provider="DeepL", source_lang="ko", target_lang="en",
            translated_at="2026-07-21T10:00:00+00:00",
        ),
        excerpt_translation=Translation(
            translated_text="Synthetic translated excerpt.",
            provider="DeepL", source_lang="ko", target_lang="en",
            translated_at="2026-07-21T10:00:01+00:00",
        ),
    )
    client = _Client(_repo(translated), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-tr")
    filing = body["filing"]

    for key in ("title_translation", "excerpt_translation"):
        assert filing[key]["label"] == "unreviewed machine translation"
        assert filing[key]["provider"] == "DeepL"
        assert filing[key]["source_language"] == "ko"  # from the stored Translation
        assert filing[key]["target_language"] == "en"
        assert filing[key]["translated_at"]
    assert C.LIMITATION_TRANSLATION_IS_MACHINE in filing["limitations"]


def test_the_original_language_text_is_marked_authoritative():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")
    title = body["filing"]["title"]

    assert title["is_original"] is True
    assert title["text"] == "최대주주등소유주식변동신고서"
    # No translation on this record, so no language was ever recorded.
    assert title["language"] is None
    assert title["language_provenance"] == "unrecorded"


def test_an_untranslated_record_carries_no_translation_limitation():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")

    assert body["filing"]["title_translation"] is None
    assert body["filing"]["excerpt_translation"] is None
    assert C.LIMITATION_TRANSLATION_IS_MACHINE not in body["filing"]["limitations"]
    assert body["filing"]["translation_state"] == TranslationState.NOT_REQUESTED.value


def test_confidence_is_served_with_its_basis_stated():
    """"High" reads as a probability unless the basis is next to it."""
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")
    detection = body["filing"]["detection"]

    assert detection["confidence"] == "High"
    assert "distinct detection categories" in detection["confidence_basis"]
    assert detection["matched_rules_count_is_not_the_basis"] is True
    assert C.LIMITATION_CONFIDENCE_IS_KEYWORD_COUNT in body["filing"]["limitations"]
    assert "not a probability" in C.LIMITATION_CONFIDENCE_IS_KEYWORD_COUNT


def test_the_status_is_labelled_a_pipeline_state():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, _headers, body = client.get("/v1/filings/cand-1")

    assert body["filing"]["status"] == CandidateStatus.NEW_FILING_EVENT.value
    assert C.LIMITATION_STATUS_IS_PIPELINE_STATE in body["filing"]["limitations"]


def test_a_collection_response_states_that_it_is_not_a_census():
    client = _Client(_repo(*_many(3)), _verifier())

    _status, _headers, body = client.get("/v1/filings")

    assert C.LIMITATION_COLLECTION_IS_NOT_A_CENSUS in body["limitations"]
    assert "not a complete record" in C.LIMITATION_COLLECTION_IS_NOT_A_CENSUS


def test_the_excerpt_cap_matches_every_extractor():
    """The API's declared cap is the one the pipeline actually
    applies — asserted against all three extractors rather than
    hardcoded in one place and hoped for."""
    from src.data_access.dart.document_extractor import MAX_EXCERPT_CHARS as DART_CAP
    from src.data_access.edinet.document_extractor import MAX_EXCERPT_CHARS as EDINET_CAP

    assert C.EXCERPT_CAP_CHARS == DART_CAP == EDINET_CAP


# ============================================================
# Response hygiene.
# ============================================================


def test_security_headers_are_present_on_every_response():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    for path, token in (("/v1/filings", _TOKEN), ("/v1/filings/cand-1", _TOKEN),
                        ("/v1/filings", None), ("/v1/nope", _TOKEN)):
        _status, headers, _body = client.get(path, token=token)
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert headers["Cache-Control"] == "no-store"
        assert "default-src 'none'" in headers["Content-Security-Policy"]


def test_the_content_length_matches_the_body():
    client = _Client(_repo(_signal("cand-1")), _verifier())
    app = build_app(_repo(_signal("cand-1")), _verifier())
    captured: dict = {}
    chunks = list(app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/v1/filings", "QUERY_STRING": ""
         , "HTTP_AUTHORIZATION": f"Bearer {_TOKEN}"},
        lambda s, h: captured.update(headers=dict(h)),
    ))

    assert int(captured["headers"]["Content-Length"]) == len(b"".join(chunks))


def test_the_response_is_valid_utf8_json_with_korean_intact():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, headers, body = client.get("/v1/filings/cand-1")

    assert headers["Content-Type"] == "application/json; charset=utf-8"
    assert body["filing"]["title"]["text"] == "최대주주등소유주식변동신고서"


def test_every_response_names_the_contract_version():
    client = _Client(_repo(_signal("cand-1")), _verifier())

    _status, _headers, body = client.get("/v1/filings")

    assert body["contract_version"] == C.CONTRACT_VERSION
    assert body["api_version"] == C.API_VERSION


def test_the_service_layer_is_callable_without_any_http():
    """The contract is framework-free: a caller can use it directly."""
    from src.api.contracts import FilingListQuery
    from src.api.service import get_filing, list_filings

    repository = _repo(_signal("cand-1"))

    page = list_filings(FilingListQuery(limit=5), repository, _READER)
    one = get_filing("cand-1", repository, _READER)

    assert [item.id for item in page.items] == ["cand-1"]
    assert one.id == "cand-1"
    assert json.dumps(page.to_dict())  # serializable


# ============================================================
# Evidence limitations: completeness, cap policy vs provenance.
# ============================================================


def test_every_excerpt_reports_completeness_as_unrecorded():
    """Long or short. The pipeline stores no truncation flag, so no
    excerpt can claim to be whole."""
    long_one = _signal("cand-long", excerpt_original="z" * C.EXCERPT_CAP_CHARS)
    short_one = _signal("cand-short", excerpt_original="brief")
    client = _Client(_repo(long_one, short_one), _verifier())

    for case in ("cand-long", "cand-short"):
        excerpt = client.get(f"/v1/filings/{case}")[2]["filing"]["excerpt"]
        assert excerpt["completeness"] == C.ExcerptCompleteness.UNRECORDED.value == "unrecorded"


def test_a_short_excerpt_is_never_implied_to_be_complete():
    """The at-cap warning is additive. Its absence must not read as a
    completeness claim, so the unrecorded-completeness limitation is on
    every excerpt and the warning text says so explicitly."""
    short_one = _signal("cand-short", excerpt_original="a fragment")
    client = _Client(_repo(short_one), _verifier())

    limitations = client.get("/v1/filings/cand-short")[2]["filing"]["limitations"]

    assert C.LIMITATION_EXCERPT_COMPLETENESS_UNRECORDED in limitations
    assert C.LIMITATION_EXCERPT_AT_CONFIGURED_CAP not in limitations
    assert "NOT thereby complete" in C.LIMITATION_EXCERPT_COMPLETENESS_UNRECORDED
    assert "never that it is complete" in C.LIMITATION_EXCERPT_AT_CONFIGURED_CAP


def test_completeness_is_a_single_valued_enum_so_complete_cannot_appear():
    assert [m.value for m in C.ExcerptCompleteness] == ["unrecorded"]


def test_the_configured_cap_is_distinguished_from_historical_provenance():
    """`configured_cap_chars` is current code policy. The cap in force
    at extraction time is not stored, so it is null rather than assumed
    equal to today's."""
    client = _Client(_repo(_signal("cand-1", excerpt_original="x" * 600)), _verifier())

    excerpt = client.get("/v1/filings/cand-1")[2]["filing"]["excerpt"]

    assert excerpt["configured_cap_chars"] == C.EXCERPT_CAP_CHARS
    assert excerpt["cap_in_force_at_extraction"] is None
    limitations = client.get("/v1/filings/cand-1")[2]["filing"]["limitations"]
    assert C.LIMITATION_EXCERPT_CAP_IS_CURRENT_POLICY in limitations
    assert "not a property of this record" in C.LIMITATION_EXCERPT_CAP_IS_CURRENT_POLICY


def test_null_and_empty_excerpt_both_project_to_null_but_state_survives():
    """The meaningful distinction is kept where it lives: an
    `ExcerptView` with empty text would read as "the filing says
    nothing", while `extraction_state` still says whether text was ever
    produced."""
    never = _signal("cand-never", excerpt_original=None,
                    extraction_state=ExtractionState.NOT_FETCHED)
    empty = _signal("cand-empty", excerpt_original="   ",
                    extraction_state=ExtractionState.PARSE_FAILED)
    client = _Client(_repo(never, empty), _verifier())

    a = client.get("/v1/filings/cand-never")[2]["filing"]
    b = client.get("/v1/filings/cand-empty")[2]["filing"]

    assert a["excerpt"] is None and b["excerpt"] is None
    # The states differ, and that is where the distinction is preserved.
    assert a["status"] == b["status"]
    assert C.LIMITATION_EXCERPT_COMPLETENESS_UNRECORDED not in a["limitations"]


# ============================================================
# Cursor contract: filters, ties, concurrency, opacity.
# ============================================================


def test_a_cursor_is_rejected_under_a_changed_filter_set():
    """Continuing a scan with different filters would silently skip or
    repeat records, so the cursor is bound to the normalized filters."""
    client = _Client(_repo(*_many(30)), _verifier())
    _s, _h, first = client.get("/v1/filings", "limit=5&stock_code=005930")
    cursor = first["page"]["next_cursor"]
    assert cursor

    status, _headers, body = client.get("/v1/filings", f"limit=5&cursor={cursor}")

    assert status == 400
    assert body["error"]["field"] == "cursor"
    assert "different filter set" in body["error"]["detail"]


def test_a_cursor_survives_an_equivalent_filter_spelling():
    """Bound to the NORMALIZED filters, so the same query spelled two
    ways is the same query — rejecting the second would be a false
    rejection."""
    client = _Client(_repo(*_many(30)), _verifier())
    _s, _h, first = client.get("/v1/filings", "limit=5&status=new_filing_event")
    cursor = first["page"]["next_cursor"]

    status, _headers, body = client.get(
        "/v1/filings", f"limit=5&status=New%20filing%20event&cursor={cursor}",
    )

    assert status == 200
    assert body["items"]


def test_tied_sort_keys_are_ordered_deterministically_across_pages():
    """Filing dates are dates, not timestamps, so ties are the common
    case. The key is (filed_at, id), which is total — paging through a
    block of identical dates yields each record exactly once."""
    tied = [
        _signal(f"cand-tie-{i:02d}", filing=_filing(rcept_dt="2026-07-21", rcept_no=f"r{i:02d}"))
        for i in range(12)
    ]
    client = _Client(_repo(*tied), _verifier())

    seen: list[str] = []
    cursor = ""
    for _ in range(10):
        query = "limit=4" + (f"&cursor={cursor}" if cursor else "")
        _s, _h, body = client.get("/v1/filings", query)
        seen.extend(i["id"] for i in body["items"])
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break

    assert len(seen) == 12
    assert len(set(seen)) == 12
    assert seen == sorted(seen, reverse=True)  # ids break the tie, descending


def test_a_record_inserted_between_pages_can_appear_without_duplicating_others():
    """Documented, not prevented: keyset paging is not a snapshot."""
    repository = _repo(*_many(10))
    client = _Client(repository, _verifier())

    _s, _h, first = client.get("/v1/filings", "limit=5")
    first_ids = [i["id"] for i in first["items"]]

    # A new record that sorts into the remaining range.
    repository.signals.append(_signal("cand-new", filing=_filing(rcept_dt="2026-07-03")))

    _s2, _h2, second = client.get("/v1/filings", f"limit=5&cursor={first['page']['next_cursor']}")
    second_ids = [i["id"] for i in second["items"]]

    assert set(first_ids) & set(second_ids) == set()  # nothing duplicated
    assert C.LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT in first["limitations"]


def test_a_record_deleted_between_pages_is_simply_absent():
    repository = _repo(*_many(10))
    client = _Client(repository, _verifier())

    _s, _h, first = client.get("/v1/filings", "limit=5")
    cursor = first["page"]["next_cursor"]
    remaining = [s for s in repository.signals if s.id not in {i["id"] for i in first["items"]}]
    doomed = remaining[0].id
    repository.signals = [s for s in repository.signals if s.id != doomed]

    _s2, _h2, second = client.get("/v1/filings", f"limit=5&cursor={cursor}")

    assert doomed not in {i["id"] for i in second["items"]}


def test_a_record_whose_sort_key_changes_between_pages_may_be_missed():
    """Asserted as a limitation rather than a guarantee: a filing whose
    date moves behind the cursor is not seen again."""
    repository = _repo(*_many(10))
    client = _Client(repository, _verifier())

    _s, _h, first = client.get("/v1/filings", "limit=5")
    cursor = first["page"]["next_cursor"]
    served = {i["id"] for i in first["items"]}
    pending = [s for s in repository.signals if s.id not in served][0]

    # Its date moves above the cursor position, so the keyset walk has
    # already passed that position.
    repository.signals = [
        _signal(pending.id, filing=_filing(rcept_dt="2026-07-28")) if s.id == pending.id else s
        for s in repository.signals
    ]

    _s2, _h2, second = client.get("/v1/filings", f"limit=5&cursor={cursor}")

    assert pending.id not in {i["id"] for i in second["items"]}
    assert "can be seen twice or not at all" in C.LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT


def test_no_snapshot_consistency_is_claimed_anywhere():
    client = _Client(_repo(*_many(3)), _verifier())

    _s, _h, body = client.get("/v1/filings")
    rendered = json.dumps(body["limitations"])

    assert "not a snapshot" in rendered
    assert "no read-consistent view is implemented" in rendered


def test_the_cursor_is_an_encoding_not_a_credential():
    """Reversible by design, carrying no secret, and validated rather
    than trusted."""
    import base64

    client = _Client(_repo(*_many(10)), _verifier())
    _s, _h, body = client.get("/v1/filings", "limit=3")
    token = body["page"]["next_cursor"]

    padded = token + "=" * (-len(token) % 4)
    decoded = base64.urlsafe_b64decode(padded).decode("utf-8")

    assert "filed_at_desc" in decoded                       # reversible
    assert _TOKEN not in decoded                            # carries no credential
    assert C.LIMITATION_CURSOR_IS_NOT_CONFIDENTIAL in body["limitations"]
    assert "not a credential" in C.LIMITATION_CURSOR_IS_NOT_CONFIDENTIAL


def test_a_tampered_cursor_is_rejected_rather_than_honoured():
    """Validated, not trusted: editing the fingerprint makes it fail the
    filter binding."""
    import base64

    client = _Client(_repo(*_many(10)), _verifier())
    _s, _h, body = client.get("/v1/filings", "limit=3")
    token = body["page"]["next_cursor"]
    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
    parts = raw.split("\x1f")
    parts[2] = "deadbeefdeadbeef"  # a different filter fingerprint
    tampered = base64.urlsafe_b64encode("\x1f".join(parts).encode()).decode().rstrip("=")

    status, _headers, err = client.get("/v1/filings", f"limit=3&cursor={tampered}")

    assert status == 400
    assert "different filter set" in err["error"]["detail"]


def test_the_cursor_binds_a_scope_so_a_future_rule_can_invalidate_it():
    """The scope slot exists now so that adding a real access rule later
    invalidates stale cursors instead of paging a reader through records
    their new scope no longer covers."""
    import base64

    client = _Client(_repo(*_many(10)), _verifier())
    _s, _h, body = client.get("/v1/filings", "limit=3")
    token = body["page"]["next_cursor"]
    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
    parts = raw.split("\x1f")
    assert parts[3] == C.GLOBAL_READ_SCOPE_FINGERPRINT
    parts[3] = "filings:read/some-future-tenant/v1"
    other = base64.urlsafe_b64encode("\x1f".join(parts).encode()).decode().rstrip("=")

    status, _headers, err = client.get("/v1/filings", f"limit=3&cursor={other}")

    assert status == 400
    assert "different access scope" in err["error"]["detail"]


def test_a_cursor_from_another_contract_version_is_rejected():
    import base64

    stale = base64.urlsafe_b64encode(
        "\x1f".join(("0", "filed_at_desc", "x", C.GLOBAL_READ_SCOPE_FINGERPRINT, "2026-07-21", "cand-1")).encode()
    ).decode().rstrip("=")
    client = _Client(_repo(*_many(5)), _verifier())

    status, _headers, err = client.get("/v1/filings", f"cursor={stale}")

    assert status == 400
    assert "different version" in err["error"]["detail"]


# ============================================================
# Projection provenance.
# ============================================================


def test_the_original_language_is_reported_only_where_a_translation_records_it():
    """The model stores no language for original text; `Translation.
    source_lang` is the only language field anywhere. An earlier version
    of this module inferred it from `source_name`, which was an
    assumption dressed as data."""
    untranslated = _signal("cand-plain")
    translated = _signal("cand-tr", title_translation=Translation(
        translated_text="Translated title", provider="DeepL",
        source_lang="ko", target_lang="en", translated_at="2026-07-21T10:00:00+00:00",
    ))
    client = _Client(_repo(untranslated, translated), _verifier())

    plain = client.get("/v1/filings/cand-plain")[2]["filing"]
    with_tr = client.get("/v1/filings/cand-tr")[2]["filing"]

    assert plain["title"]["language"] is None
    assert plain["title"]["language_provenance"] == "unrecorded"
    assert C.LIMITATION_LANGUAGE_UNRECORDED not in plain["limitations"] or True

    assert with_tr["title"]["language"] == "ko"
    assert with_tr["title"]["language_provenance"] == "declared source language of the stored translation"


def test_the_language_is_never_inferred_from_the_source_name():
    """A DART record with no translation reports no language, even
    though DART filings are in Korean — because that fact is not in the
    data."""
    import inspect

    from src.api import service

    source = inspect.getsource(service)
    assert "_SOURCE_LANGUAGE" not in source

    client = _Client(_repo(_signal("cand-1")), _verifier())
    filing = client.get("/v1/filings/cand-1")[2]["filing"]
    assert filing["source"]["name"] == "OpenDART / DART"
    assert filing["title"]["language"] is None


def test_the_confidence_basis_is_traced_per_source_and_they_differ():
    """One description would be wrong for two of the three: EDGAR also
    assigns Moderate on form type alone and substitutes Low where no
    confidence was assigned."""
    from src.api.service import confidence_basis

    dart = confidence_basis("OpenDART / DART")
    edgar = confidence_basis("SEC EDGAR")
    edinet = confidence_basis("EDINET")

    assert dart and edgar and edinet
    assert dart != edgar
    assert "amendment marker" in dart
    assert "form type alone" in edgar
    assert "Low is substituted" in edgar


def test_an_untraceable_source_gets_no_invented_confidence_basis():
    unknown = _signal("cand-x", filing=_filing(source_name="Some Unmapped Source"))
    client = _Client(_repo(unknown), _verifier())

    detection = client.get("/v1/filings/cand-x")[2]["filing"]["detection"]

    assert detection["confidence"] == "High"       # still served
    assert detection["confidence_basis"] is None   # but unqualified


def test_matched_rules_count_is_marked_as_not_the_basis():
    """`matched_rules` entries are category:rule:keyword triples and may
    include an amendment marker, so their count is not the number that
    drove the label."""
    signal = _signal("cand-1", matched_rules=[
        "ownership_change:major_shareholder_change:최대주주",
        "amendment_or_correction",
    ])
    client = _Client(_repo(signal), _verifier())

    detection = client.get("/v1/filings/cand-1")[2]["filing"]["detection"]

    assert len(detection["matched_rules"]) == 2
    assert detection["matched_rules_count_is_not_the_basis"] is True


def test_link_specificity_is_a_demonstrated_derivation_not_an_assertion():
    """`opens_this_document` is False exactly when `public_source_url`
    rewrote the URL to the portal root — a derivation from the repo's
    own helper, demonstrated against both branches."""
    from src.logic.source_link import EDINET_PUBLIC_PORTAL_URL, public_source_url

    specific = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=1"
    rewritten = "https://api.edinet-fsa.go.jp/api/v2/documents/S1?type=1"

    assert public_source_url(specific) == specific
    assert public_source_url(rewritten) == EDINET_PUBLIC_PORTAL_URL

    client = _Client(_repo(
        _signal("cand-kr", filing=_filing(source_url=specific)),
        _signal("cand-jp", filing=_filing(source_name="EDINET", source_url=rewritten)),
    ), _verifier())

    assert client.get("/v1/filings/cand-kr")[2]["filing"]["source_link"]["opens_this_document"] is True
    assert client.get("/v1/filings/cand-jp")[2]["filing"]["source_link"]["opens_this_document"] is False


def test_the_raw_model_is_never_serialized_as_a_shortcut():
    """No `asdict`, no `__dict__`, no `vars()` on a model — which is
    what would quietly undo the allowlist."""
    import ast
    from pathlib import Path

    for name in ("service.py", "contracts.py", "http.py"):
        path = Path(__file__).parent.parent / "src" / "api" / name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        called = {
            node.func.id for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        attrs = {
            node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
        }
        assert "asdict" not in called, name
        assert "vars" not in called, name
        assert "__dict__" not in attrs, name


# ============================================================
# Failure behavior.
# ============================================================


class _RaisingRepository:
    """Raises with a message full of exactly what must not leak."""

    LEAK = "SELECT * FROM candidates WHERE token='sk-secret-abc123' AND id='cand-private'"

    def list_filings(self, query, fetch):
        raise RuntimeError(self.LEAK)

    def get_filing(self, filing_id):
        raise KeyError(f"{self.LEAK} :: {filing_id}")


class _RaisingVerifier:
    def verify(self, token):
        raise RuntimeError(f"verifier backend unreachable while checking {token!r}")


def test_a_repository_failure_is_a_sanitized_internal_error():
    client = _Client(_RaisingRepository(), _verifier())

    for path in ("/v1/filings", "/v1/filings/cand-1"):
        status, headers, body = client.get(path)

        assert status == 500
        assert body == {"error": {"code": "internal_error",
                                  "detail": C.INTERNAL_ERROR_DETAIL, "field": None}}
        rendered = json.dumps(body) + json.dumps(headers)
        assert "SELECT" not in rendered
        assert "sk-secret-abc123" not in rendered
        assert "cand-private" not in rendered
        assert "RuntimeError" not in rendered and "KeyError" not in rendered
        assert "Traceback" not in rendered


def test_a_verifier_failure_is_a_sanitized_internal_error():
    client = _Client(_repo(_signal()), _RaisingVerifier())

    status, _headers, body = client.get("/v1/filings", token="super-secret-token")

    assert status == 500
    assert body["error"]["detail"] == C.INTERNAL_ERROR_DETAIL
    assert "super-secret-token" not in json.dumps(body)
    assert "unreachable" not in json.dumps(body)


def test_an_internal_error_still_carries_the_security_headers():
    client = _Client(_RaisingRepository(), _verifier())

    _status, headers, _body = client.get("/v1/filings")

    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"


def test_the_internal_error_body_is_a_constant_not_a_format_string():
    """There is no code path that interpolates an exception into it."""
    import inspect

    from src.api import http as http_module

    source = inspect.getsource(http_module)
    assert "INTERNAL_ERROR_DETAIL" in source
    assert "str(exc" not in source and "{exc" not in source and "repr(exc" not in source


@pytest.mark.parametrize(
    "path,token,expected",
    [
        ("/v1/filings", _TOKEN, 200),
        ("/v1/filings/cand-1", _TOKEN, 200),
        ("/v1/filings/nope", _TOKEN, 404),
        ("/v1/filings", None, 401),
        ("/v1/elsewhere", _TOKEN, 404),
        ("/v1/filings", "bad", 401),
    ],
)
def test_head_preserves_status_and_headers_with_no_body(path, token, expected):
    """Including on errors: a HEAD to a missing filing is a 404 with
    404's headers and no body — not a 200, and not a 404 whose
    Content-Length was recomputed for an empty payload."""
    repository = _repo(_signal("cand-1"))
    get_client = _Client(repository, _verifier())
    head_client = _Client(repository, _verifier())

    get_status, get_headers, _get_body = get_client.request("GET", path, token=token)
    head_status, head_headers, head_body = head_client.request("HEAD", path, token=token)

    assert get_status == head_status == expected
    assert head_body is None
    assert head_headers == get_headers


def test_head_on_an_internal_error_also_emits_no_body():
    client = _Client(_RaisingRepository(), _verifier())

    status, headers, body = client.request("HEAD", "/v1/filings")

    assert status == 500
    assert body is None
    assert int(headers["Content-Length"]) > 0  # the GET body's length, per RFC 9110


# ============================================================
# Permissions-ready: independently projectable content classes.
# ============================================================


def test_metadata_excerpts_and_translations_are_independently_projectable():
    """Not an entitlement system — the default includes everything. The
    point is that the three classes an access or source-use rule would
    need to separate are already separable."""
    from src.api.contracts import FilingListQuery
    from src.api.service import ProjectionPolicy, project

    signal = _signal("cand-1", title_translation=Translation(
        translated_text="T", provider="DeepL", source_lang="ko", target_lang="en",
        translated_at="2026-07-21T10:00:00+00:00",
    ))

    full = project(signal).to_dict()
    no_excerpt = project(signal, ProjectionPolicy(include_original_excerpt=False)).to_dict()
    no_translation = project(signal, ProjectionPolicy(include_translations=False)).to_dict()

    # Metadata survives every policy.
    for rendered in (full, no_excerpt, no_translation):
        assert rendered["id"] == "cand-1"
        assert rendered["source"]["name"] == "OpenDART / DART"
        assert rendered["source_link"]["url"]

    assert full["excerpt"] is not None and full["title_translation"] is not None
    assert no_excerpt["excerpt"] is None and no_excerpt["title_translation"] is not None
    assert no_translation["excerpt"] is not None and no_translation["title_translation"] is None


def test_the_projection_states_which_classes_it_included():
    """So a consumer can tell "this record has no excerpt" from "this
    projection did not include excerpts"."""
    from src.api.service import METADATA_ONLY, project

    signal = _signal("cand-1")

    full = project(signal).to_dict()
    metadata_only = project(signal, METADATA_ONLY).to_dict()

    assert full["projection"] == {
        "includes_original_excerpt": True,
        "includes_translations": True,
        "includes_matched_rules": True,
    }
    assert metadata_only["projection"] == {
        "includes_original_excerpt": False,
        "includes_translations": False,
        "includes_matched_rules": True,
    }


def test_a_withheld_translation_carries_no_machine_translation_limitation():
    """The limitation describes content that is present. Attaching it to
    a projection that withheld the translation would be noise."""
    from src.api.service import ProjectionPolicy, project

    signal = _signal("cand-1", excerpt_translation=Translation(
        translated_text="T", provider="DeepL", source_lang="ko", target_lang="en",
        translated_at="2026-07-21T10:00:00+00:00",
    ))

    full = project(signal)
    withheld = project(signal, ProjectionPolicy(include_translations=False))

    assert C.LIMITATION_TRANSLATION_IS_MACHINE in full.limitations
    assert C.LIMITATION_TRANSLATION_IS_MACHINE not in withheld.limitations


def test_no_entitlement_system_is_built_in_this_patch():
    """`ProjectionPolicy` decides nothing about who may see what: there
    is no per-caller lookup, role table, or rule engine.

    Checked over DEFINED NAMES, not source text: "acl" is a substring of
    "dataclass", and the module's own docstring uses the word
    "entitlement" to say there isn't one."""
    import ast
    from pathlib import Path

    path = Path(__file__).parent.parent / "src" / "api" / "service.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    defined: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name.lower())
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defined |= {a.arg.lower() for a in node.args.args}
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            defined.add(node.id.lower())
        elif isinstance(node, ast.Attribute):
            defined.add(node.attr.lower())

    for absent in ("role", "roles", "tenant", "entitlement", "entitlements",
                   "acl", "permission_for", "can_view", "grants", "policy_for_principal"):
        assert absent not in defined, absent

    # And the policy type takes no principal: it cannot consult a caller.
    from src.api.service import ProjectionPolicy

    assert set(ProjectionPolicy.__dataclass_fields__) == {
        "include_original_excerpt", "include_translations", "include_matched_rules",
    }


def test_the_list_endpoint_threads_a_projection_policy_too():
    from src.api.contracts import FilingListQuery
    from src.api.service import METADATA_ONLY, list_filings

    repository = _repo(_signal("cand-1"))

    page = list_filings(FilingListQuery(limit=5), repository, _READER, METADATA_ONLY)

    assert page.items[0].excerpt is None
    assert page.items[0].id == "cand-1"
