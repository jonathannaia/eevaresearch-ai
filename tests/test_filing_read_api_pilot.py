"""The pilot build: authentication, projection, assembly, and logging.

Everything here runs offline. Credentials are obviously synthetic —
every token in this file says so in its own text — and no real pilot
token is created, read, displayed or stored anywhere.

Where a database is involved, these tests use a RECORDING FAKE
connection, and that is all it is good for: it pins the connection
LIFECYCLE (opened only after authentication, closed on every path) and
nothing about Postgres behaviour. Postgres behaviour is in
tests/test_filing_read_api_pilot_postgres.py, which needs a real
server and skips without one.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import json
import logging
import re
import textwrap
from dataclasses import replace
from pathlib import Path

import pytest

from src.api import contracts as C
from src.api.auth import (
    DenyAllVerifier,
    DigestTokenVerifier,
    InvalidTokenDigestError,
    Principal,
    Scope,
    authenticate,
    normalize_token_digest,
)
from src.api.http import build_app
from src.api.pilot import (
    PILOT_SCOPES,
    PILOT_SUBJECT,
    RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT,
    READ_ONLY_SETTING_IS_NOT_THE_BOUNDARY,
    REQUIRED_SELECT_TABLES,
    PilotConfig,
    PilotNotConfiguredError,
    build_pilot_app,
    readiness,
)
from src.api.repository import InMemoryFilingRepository
from src.api.request_log import LOGGER_NAME, RequestLogRecord, route_template
from src.api.service import FULL_PROJECTION, METADATA_ONLY, PILOT_PROJECTION
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExcerptQuality,
    ExtractionState,
    FilingEvent,
    Translation,
    TranslationState,
)

# Obviously synthetic, and long enough to clear the minimum-length
# guard. Nothing derived from a real credential.
_PILOT_TOKEN = "SYNTHETIC-PILOT-TOKEN-not-a-real-credential-0001"
_WRONG_TOKEN = "SYNTHETIC-WRONG-TOKEN-not-a-real-credential-9999"
_PILOT_DIGEST = hashlib.sha256(_PILOT_TOKEN.encode("utf-8")).hexdigest()
# Loopback, port 1, no password: never connected to by any test here.
_FAKE_DSN = "host=127.0.0.1 port=1 dbname=synthetic-not-a-real-database"

_NOW = "2026-11-13T12:00:00+00:00"

# Two languages, so no assertion depends on the script of the text.
_LATIN = {
    "title": "Notice of Capital Raise",
    "issuer": "Example Semiconductor",
    "excerpt": "Synthetic excerpt text for the pilot tests.",
    "translated": "Synthetic translated excerpt for the pilot tests.",
}
_HANGUL = {
    "title": "신규시설투자등",
    "issuer": "예시반도체",
    "excerpt": "파일럿 테스트를 위한 합성 발췌 텍스트입니다.",
    "translated": "Synthetic translation of the Hangul excerpt.",
}
_CASES = pytest.mark.parametrize("text", [_LATIN, _HANGUL], ids=["latin", "hangul"])


def _signal(candidate_id: str, *, title: str, issuer: str, excerpt: str,
            translated: str, filed_at: str = "2026-08-17") -> CandidateSignal:
    """SYNTHETIC throughout: invented issuer, invented accession number."""
    filing = FilingEvent(
        rcept_no="0000000001-26-000001",
        corp_code="INTERNAL-JOIN-KEY-0001",
        corp_name=issuer,
        stock_code="EXSC",
        report_nm=title,
        rcept_dt=filed_at,
        flr_nm=issuer,
        pblntf_ty="8-K",
        theme_slug="ai-buildout",
        source_url="https://www.sec.gov/Archives/edgar/data/EXAMPLE/0000000001-26-000001/",
        retrieved_at=_NOW,
        source_name="SEC EDGAR",
        original_language="English",
    )
    return CandidateSignal(
        id=candidate_id,
        filing=filing,
        matched_rules=["financing:capital_raise:notes"],
        confidence="High",
        status=CandidateStatus.NEW_FILING_EVENT,
        extraction_state=ExtractionState.EXTRACTED,
        translation_state=TranslationState.TRANSLATED,
        excerpt_quality=ExcerptQuality.USABLE_TEXT,
        excerpt_original=excerpt,
        title_translation=Translation(
            translated_text=f"{title} (translated)", provider="DeepL",
            source_lang="ko", target_lang="en", translated_at=_NOW,
        ),
        excerpt_translation=Translation(
            translated_text=translated, provider="DeepL",
            source_lang="ko", target_lang="en", translated_at=_NOW,
        ),
    )


def _client(*signals: CandidateSignal, policy=PILOT_PROJECTION):
    """The REAL WSGI callable over the in-memory repository, bound to a
    projection policy. No database and no fake connection: these tests
    are about what the projection emits."""
    app = build_app(
        InMemoryFilingRepository(signals=list(signals)),
        DigestTokenVerifier.from_digest(_PILOT_DIGEST, subject=PILOT_SUBJECT),
        policy,
    )

    def request(method: str, path: str, query: str = "", token: str | None = _PILOT_TOKEN):
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query}
        if token is not None:
            environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        captured: dict = {}
        body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))
        return (
            int(captured["status"].split()[0]),
            captured["headers"],
            json.loads(body) if body else None,
        )

    return request


# ============================================================
# 1. Authentication.
# ============================================================


def test_the_configured_token_is_accepted_and_maps_to_the_pilot_principal():
    verifier = DigestTokenVerifier.from_digest(_PILOT_DIGEST, subject=PILOT_SUBJECT)

    principal = verifier.verify(_PILOT_TOKEN)

    assert principal == Principal(subject=PILOT_SUBJECT, scopes=PILOT_SCOPES)
    assert principal.has(Scope.READ_FILINGS)


def test_only_one_token_can_be_configured():
    """A pilot has one caller. The verifier has no token table, so a
    second credential cannot be added by configuration — adding one
    would be a code change someone has to make deliberately."""
    assert set(DigestTokenVerifier.__dataclass_fields__) == {"token_sha256", "principal"}


def test_the_plaintext_token_is_never_stored_on_the_verifier():
    verifier = DigestTokenVerifier.from_digest(_PILOT_DIGEST, subject=PILOT_SUBJECT)

    rendered = repr(verifier) + "".join(str(v) for v in vars(verifier).values())

    assert _PILOT_TOKEN not in rendered
    assert verifier.token_sha256 == _PILOT_DIGEST


@pytest.mark.parametrize(
    "configured",
    [
        "", "   ", "abc", "a" * 63, "a" * 65,
        "z" * 64,                        # right length, not hex
        "0x" + "a" * 62,                 # prefixed
        "a" * 32 + " " + "a" * 31,       # embedded space
        None, 123, b"a" * 64, ["a" * 64],
    ],
)
def test_a_malformed_digest_is_refused_at_configuration_time(configured):
    with pytest.raises(InvalidTokenDigestError):
        normalize_token_digest(configured)
    with pytest.raises(InvalidTokenDigestError):
        DigestTokenVerifier.from_digest(configured, subject=PILOT_SUBJECT)


def test_a_digest_is_accepted_in_either_case_and_normalized():
    """A value pasted from a tool that upper-cases hex is still a valid
    digest; it is normalized so comparison is against one spelling."""
    upper = DigestTokenVerifier.from_digest(_PILOT_DIGEST.upper(), subject=PILOT_SUBJECT)

    assert upper.token_sha256 == _PILOT_DIGEST
    assert upper.verify(_PILOT_TOKEN) is not None


def test_a_malformed_digest_error_does_not_echo_the_configured_value():
    """A misconfiguration is often a pasted secret, and this code cannot
    tell whether it was handed a digest or a token."""
    looks_like_a_token = "SYNTHETIC-PASTED-BY-MISTAKE-not-a-real-credential"

    with pytest.raises(InvalidTokenDigestError) as caught:
        normalize_token_digest(looks_like_a_token)

    assert looks_like_a_token not in str(caught.value)


def test_digests_are_compared_with_compare_digest_not_equality():
    """Read off the source of `verify`, so the timing-safe comparison
    cannot be swapped for `==` without this failing."""
    source = inspect.getsource(DigestTokenVerifier.verify)
    tree = ast.parse(source.strip())

    comparisons = [n for n in ast.walk(tree) if isinstance(n, ast.Compare)]
    equality_on_digests = [
        n for n in comparisons
        if any(isinstance(op, (ast.Eq, ast.NotEq)) for op in n.ops)
    ]
    calls = {
        n.func.attr for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }

    assert "compare_digest" in calls
    assert equality_on_digests == []


_CREDENTIAL_CASES = [
    pytest.param(None, id="absent"),
    pytest.param(f"Bearer {_WRONG_TOKEN}", id="wrong-token"),
    pytest.param("Bearer ", id="bearer-no-token"),
    pytest.param("Bearer", id="bearer-bare"),
    pytest.param(_PILOT_TOKEN, id="token-without-scheme"),
    pytest.param(f"Basic {_PILOT_TOKEN}", id="basic-scheme"),
    pytest.param(f"Token {_PILOT_TOKEN}", id="wrong-scheme"),
    pytest.param("Bearer short", id="too-short"),
    pytest.param(f"Bearer {_PILOT_TOKEN} extra", id="trailing-garbage"),
    pytest.param("", id="empty-header"),
    pytest.param("   ", id="whitespace-header"),
    pytest.param(f"bearer {_PILOT_DIGEST}", id="digest-presented-as-token"),
]


@pytest.mark.parametrize("header", _CREDENTIAL_CASES)
def test_every_bad_credential_gets_the_identical_sanitized_401(header):
    """Absent, wrong, malformed and non-Bearer are not distinguished:
    telling a caller which it was lets them probe for token shapes.

    The digest is included as a case because an attacker who obtained
    the CONFIGURED value must not be able to use it as a credential."""
    request = _client(_signal("c1", **_LATIN))

    status, headers, body = request("GET", "/v1/filings", token=None) if header is None else (
        _request_with_raw_header(request, header)
    )

    assert status == 401
    assert body == {
        "error": {
            "code": "unauthenticated",
            "detail": "a valid bearer token is required",
            "field": None,
        }
    }
    assert headers["WWW-Authenticate"] == 'Bearer realm="filings"'


def _request_with_raw_header(request, header: str):
    """`_client` prefixes "Bearer "; these cases need the raw header."""
    app = build_app(
        InMemoryFilingRepository(signals=[_signal("c1", **_LATIN)]),
        DigestTokenVerifier.from_digest(_PILOT_DIGEST, subject=PILOT_SUBJECT),
        PILOT_PROJECTION,
    )
    environ = {
        "REQUEST_METHOD": "GET", "PATH_INFO": "/v1/filings", "QUERY_STRING": "",
        "HTTP_AUTHORIZATION": header,
    }
    captured: dict = {}
    body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))
    return (
        int(captured["status"].split()[0]),
        captured["headers"],
        json.loads(body) if body else None,
    )


@pytest.mark.parametrize("header", _CREDENTIAL_CASES)
def test_no_401_response_echoes_any_part_of_the_presented_credential(header):
    request = _client(_signal("c1", **_LATIN))

    _s, headers, body = (
        request("GET", "/v1/filings", token=None) if header is None
        else _request_with_raw_header(request, header)
    )
    rendered = json.dumps(body) + json.dumps(headers)

    for secret in (_PILOT_TOKEN, _WRONG_TOKEN, _PILOT_DIGEST):
        assert secret not in rendered
    assert "Authorization" not in rendered


def test_the_401_bodies_are_byte_identical_across_every_failure_mode():
    """Not merely equal in shape: identical bytes, so no length or
    ordering difference distinguishes the cases."""
    request = _client(_signal("c1", **_LATIN))
    bodies = set()
    for header in [None, f"Bearer {_WRONG_TOKEN}", "Bearer", f"Basic {_PILOT_TOKEN}",
                   "Bearer short", "   "]:
        if header is None:
            _s, _h, body = request("GET", "/v1/filings", token=None)
        else:
            _s, _h, body = _request_with_raw_header(request, header)
        bodies.add(json.dumps(body, sort_keys=True))

    assert len(bodies) == 1


def test_deny_all_remains_the_default_for_existing_callers():
    """An app built without a verifier still accepts nothing. The pilot
    verifier is opt-in, not a new default."""
    app = build_app(InMemoryFilingRepository(signals=[_signal("c1", **_LATIN)]))
    environ = {
        "REQUEST_METHOD": "GET", "PATH_INFO": "/v1/filings", "QUERY_STRING": "",
        "HTTP_AUTHORIZATION": f"Bearer {_PILOT_TOKEN}",
    }
    captured: dict = {}
    body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))

    assert captured["status"].startswith("401")
    assert json.loads(body)["error"]["code"] == "unauthenticated"
    assert authenticate(f"Bearer {_PILOT_TOKEN}", DenyAllVerifier()) .__class__ is C.ApiError


# ============================================================
# 2. Pilot projection, through the real WSGI callable.
# ============================================================

_WITHHELD_FIELDS = ("excerpt", "excerpt_translation", "title_translation")


@_CASES
def test_the_pilot_projection_withholds_excerpts_and_all_translation_text(text):
    request = _client(_signal("c1", **text))

    status, _h, body = request("GET", "/v1/filings/c1")
    filing = body["filing"]

    assert status == 200
    for field in _WITHHELD_FIELDS:
        assert filing[field] is None, field
    assert filing["projection"] == {
        "includes_original_excerpt": False,
        "includes_translations": False,
        "includes_matched_rules": False,
    }


@_CASES
def test_no_withheld_value_appears_anywhere_in_the_rendered_body(text):
    """By VALUE, not by key: the check is that the text itself is
    absent from the serialized response, whatever its language."""
    signal = _signal("c1", **text)
    request = _client(signal)

    _s, _h, detail = request("GET", "/v1/filings/c1")
    _s2, _h2, listed = request("GET", "/v1/filings")
    rendered = json.dumps(detail, ensure_ascii=False) + json.dumps(listed, ensure_ascii=False)

    for withheld in (
        signal.excerpt_original,
        signal.excerpt_translation.translated_text,
        signal.title_translation.translated_text,
    ):
        assert withheld not in rendered, withheld


@_CASES
def test_matched_rules_are_omitted_rather_than_emptied(text):
    """Omitted, so a client cannot read a withheld field as "the
    pipeline matched no rule" — and the keyword text in those entries
    never reaches a response."""
    signal = _signal("c1", **text)
    request = _client(signal)

    _s, _h, detail = request("GET", "/v1/filings/c1")
    detection = detail["filing"]["detection"]

    assert "matched_rules" not in detection
    assert detection["matched_rules_withheld"] is True
    assert detection["confidence"] == "High"
    for rule in signal.matched_rules:
        assert rule not in json.dumps(detail, ensure_ascii=False)


@_CASES
def test_the_keyword_limitation_is_dropped_when_the_rules_are_withheld(text):
    """A warning about keyword text that was not disclosed would be a
    caveat with nothing behind it."""
    request = _client(_signal("c1", **text))

    _s, _h, detail = request("GET", "/v1/filings/c1")

    assert C.LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS not in \
        detail["filing"]["limitations"]


@_CASES
def test_title_issuer_and_validated_source_link_are_retained(text):
    """A provisional product scope, asserted so a later change to it is
    a deliberate edit to this test rather than a silent drift."""
    request = _client(_signal("c1", **text))

    _s, _h, detail = request("GET", "/v1/filings/c1")
    filing = detail["filing"]

    assert filing["title"]["text"] == text["title"]
    assert filing["issuer"]["name"] == text["issuer"]
    assert filing["source_link"]["url"].startswith("https://")


@_CASES
def test_list_and_detail_project_identically_under_the_pilot_policy(text):
    request = _client(_signal("c1", **text))

    _s, _h, listed = request("GET", "/v1/filings")
    _s2, _h2, detail = request("GET", "/v1/filings/c1")

    assert listed["items"][0] == detail["filing"]


def test_an_unsafe_source_link_is_still_withheld_under_the_pilot_policy():
    """The link is "validated", not "whatever was stored"."""
    signal = _signal("c1", **_LATIN)
    unsafe = replace(signal, filing=replace(signal.filing, source_url="javascript:alert(1)"))
    request = _client(unsafe)

    _s, _h, detail = request("GET", "/v1/filings/c1")

    assert detail["filing"]["source_link"]["url"] is None


@_CASES
def test_existing_non_pilot_callers_are_unchanged(text):
    """`FULL_PROJECTION` and `METADATA_ONLY` behave exactly as before:
    both still serve matched_rules, and FULL still serves everything."""
    full = _client(_signal("c1", **text), policy=FULL_PROJECTION)
    metadata = _client(_signal("c1", **text), policy=METADATA_ONLY)

    _s, _h, full_body = full("GET", "/v1/filings/c1")
    _s2, _h2, metadata_body = metadata("GET", "/v1/filings/c1")

    assert full_body["filing"]["excerpt"] is not None
    assert full_body["filing"]["title_translation"] is not None
    assert full_body["filing"]["detection"]["matched_rules"] == [
        "financing:capital_raise:notes"
    ]
    assert metadata_body["filing"]["excerpt"] is None
    assert metadata_body["filing"]["detection"]["matched_rules"] == [
        "financing:capital_raise:notes"
    ]
    assert "matched_rules_withheld" not in metadata_body["filing"]["detection"]


def test_an_app_built_without_a_policy_still_serves_the_full_projection():
    """The new flag defaults to permissive, so nothing an existing
    caller does changes."""
    app = build_app(
        InMemoryFilingRepository(signals=[_signal("c1", **_LATIN)]),
        DigestTokenVerifier.from_digest(_PILOT_DIGEST, subject=PILOT_SUBJECT),
    )
    environ = {
        "REQUEST_METHOD": "GET", "PATH_INFO": "/v1/filings/c1", "QUERY_STRING": "",
        "HTTP_AUTHORIZATION": f"Bearer {_PILOT_TOKEN}",
    }
    captured: dict = {}
    body = json.loads(b"".join(app(environ, lambda s, h: captured.update(status=s))))

    assert body["filing"]["detection"]["matched_rules"] == ["financing:capital_raise:notes"]
    assert body["filing"]["projection"]["includes_matched_rules"] is True


# ============================================================
# 3. Application assembly.
# ============================================================


class _FakeConnection:
    """A recording stand-in for a psycopg connection. NOT a database:
    it answers the readiness/catalogue shapes and returns no filings.

    It exists to observe the LIFECYCLE — opened, set read-only, closed —
    and nothing else."""

    def __init__(self, log: list[str], *, rows=None, fail_on_execute=False):
        self._log = log
        self._rows = rows if rows is not None else []
        self._fail = fail_on_execute
        self.read_only = None
        self.closed = False
        self._log.append("open")

    def execute(self, sql, params=None):
        if self._fail:
            raise RuntimeError("synthetic database failure, not a real one")
        self._log.append("execute")
        return self

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def rollback(self):
        self._log.append("rollback")

    def close(self):
        self.closed = True
        self._log.append("close")


def _recording_connect(log: list[str], **kwargs):
    made: list[_FakeConnection] = []

    def connect(dsn: str):
        log.append(f"connect:{dsn == _FAKE_DSN}")
        conn = _FakeConnection(log, **kwargs)
        made.append(conn)
        return conn

    connect.made = made  # type: ignore[attr-defined]
    return connect


def _pilot_request(app, method="GET", path="/v1/filings", query="", token=_PILOT_TOKEN):
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query}
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    captured: dict = {}
    body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))
    return (
        int(captured["status"].split()[0]),
        captured["headers"],
        json.loads(body) if body else None,
    )


def _config(**overrides) -> PilotConfig:
    base = dict(enabled=True, token_sha256=_PILOT_DIGEST, dsn=_FAKE_DSN)
    base.update(overrides)
    return PilotConfig(**base)


@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({"enabled": False}, PilotNotConfiguredError),
        ({"token_sha256": ""}, PilotNotConfiguredError),
        ({"token_sha256": "   "}, PilotNotConfiguredError),
        ({"dsn": ""}, PilotNotConfiguredError),
        ({"dsn": "   "}, PilotNotConfiguredError),
        ({"token_sha256": "not-a-digest"}, InvalidTokenDigestError),
        ({"token_sha256": "z" * 64}, InvalidTokenDigestError),
    ],
)
def test_construction_is_refused_when_the_pilot_is_disabled_or_misconfigured(
    overrides, expected
):
    """No half-configured app object exists to route traffic to."""
    with pytest.raises(expected):
        build_pilot_app(_config(**overrides), connect=_recording_connect([]))


def test_a_missing_setting_error_names_the_setting_not_its_value():
    with pytest.raises(PilotNotConfiguredError) as caught:
        build_pilot_app(_config(dsn=""), connect=_recording_connect([]))

    message = str(caught.value)
    assert "DSN" in message
    assert _PILOT_DIGEST not in message
    assert _FAKE_DSN not in message


def test_building_the_app_opens_no_connection():
    log: list[str] = []

    build_pilot_app(_config(), connect=_recording_connect(log))

    assert log == []


def test_importing_the_module_performs_no_network_or_database_activity():
    """Checked on the module's own top-level statements, not by trusting
    that an import "looked fine": a module-level connect would run on
    import and is exactly what must not exist."""
    path = Path(__file__).parent.parent / "src" / "api" / "pilot.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    forbidden = {"connect", "connect_in_memory", "make_server", "serve_forever",
                 "getenv", "get_settings", "migrate", "urlopen", "socket", "run"}
    module_level_calls: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call):
                func = inner.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                module_level_calls.add(name)

    assert not (module_level_calls & forbidden), sorted(module_level_calls & forbidden)

    # No `if __name__ == "__main__"` guard. Checked on the AST, because
    # the module's docstring uses that phrase to say there isn't one —
    # a text search finds the prose and fails.
    main_guards = [
        node for node in tree.body
        if isinstance(node, ast.If)
        and any(
            isinstance(inner, ast.Constant) and inner.value == "__main__"
            for inner in ast.walk(node.test)
        )
    ]
    assert main_guards == []


def test_an_unauthenticated_request_never_opens_a_connection():
    """The whole point of the preflight-before-connect order."""
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    status, _h, body = _pilot_request(app, token=None)

    assert status == 401
    assert log == []
    assert body["error"]["code"] == "unauthenticated"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_a_write_method_is_refused_before_any_connection_is_opened(method):
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    status, headers, _b = _pilot_request(app, method=method)

    assert status == 405
    assert headers["Allow"] == "GET, HEAD"
    assert log == []


def test_an_authenticated_request_opens_sets_read_only_and_closes():
    log: list[str] = []
    connect = _recording_connect(log)
    app = build_pilot_app(_config(), connect=connect)

    status, _h, body = _pilot_request(app)

    assert status == 200
    assert body["items"] == []
    assert log[0] == "connect:True"
    assert log[-1] == "close"
    assert connect.made[0].read_only is True
    assert connect.made[0].closed is True


def test_the_connection_is_closed_when_the_repository_raises():
    log: list[str] = []
    connect = _recording_connect(log, fail_on_execute=True)
    app = build_pilot_app(_config(), connect=connect)

    status, _h, body = _pilot_request(app)

    assert status == 500
    assert body["error"]["code"] == "internal_error"
    assert connect.made[0].closed is True
    assert log[-1] == "close"


def test_the_connection_is_closed_when_a_request_is_rejected_after_connecting():
    """An invalid query parameter is rejected inside `handle`, after the
    connection was opened. It must still be closed."""
    log: list[str] = []
    connect = _recording_connect(log)
    app = build_pilot_app(_config(), connect=connect)

    status, _h, _b = _pilot_request(app, query="limit=not-a-number")

    assert status == 400
    assert connect.made[0].closed is True


def test_a_connection_failure_becomes_a_sanitized_500():
    def refuse(dsn: str):
        raise RuntimeError(f"could not connect using {dsn} password=hunter2")

    app = build_pilot_app(_config(), connect=refuse)

    status, _h, body = _pilot_request(app)
    rendered = json.dumps(body)

    assert status == 500
    assert body["error"]["code"] == "internal_error"
    assert "hunter2" not in rendered
    assert _FAKE_DSN not in rendered
    assert "password" not in rendered


def test_one_connection_per_request_and_none_left_open():
    log: list[str] = []
    connect = _recording_connect(log)
    app = build_pilot_app(_config(), connect=connect)

    for _ in range(3):
        _pilot_request(app)

    assert log.count("connect:True") == 3
    assert log.count("close") == 3
    assert all(conn.closed for conn in connect.made)


def test_the_pilot_app_does_not_use_the_migrating_backend_factory():
    """`backend_factory`'s Postgres path calls migrate(), a DDL write.
    Checked over imported NAMES, because the docstring mentions it."""
    path = Path(__file__).parent.parent / "src" / "api" / "pilot.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}

    assert not any("backend_factory" in name for name in imported)
    # `from src.data_access.postgres_state_db import connection as ...`
    # records the module and the name separately, so both are checked.
    assert "src.data_access.postgres_state_db" in imported
    assert "connection" in imported


def test_the_required_select_tables_are_the_three_measured_ones():
    assert REQUIRED_SELECT_TABLES == ("candidates", "filing_events", "state_transitions")


# ============================================================
# 4. Readiness, without a database.
# ============================================================


def test_readiness_reports_a_configuration_problem_without_connecting():
    log: list[str] = []

    report = readiness(_config(enabled=False), connect=_recording_connect(log))

    assert report.ok is False
    assert log == []
    assert [c.name for c in report.failures()] == ["configuration"]


def test_readiness_reports_a_connection_failure_without_leaking_the_dsn():
    def refuse(dsn: str):
        raise RuntimeError(f"FATAL: password authentication failed for {dsn}")

    report = readiness(_config(), connect=refuse)
    rendered = report.operator_summary()

    assert report.ok is False
    assert _FAKE_DSN not in rendered
    assert "password" not in rendered.replace("password authentication", "")


def test_readiness_always_warns_that_rate_limiting_is_absent():
    """A green check must not read as "ready to expose"."""
    log: list[str] = []
    report = readiness(_config(enabled=False), connect=_recording_connect(log))

    assert RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT in report.warnings
    assert READ_ONLY_SETTING_IS_NOT_THE_BOUNDARY in report.warnings
    assert "Rate limiting is NOT implemented" in report.operator_summary()


def test_readiness_never_writes_migrates_or_bootstraps():
    """Checked over the statements the check issues: every one begins
    with SELECT."""
    from src.api import pilot as pilot_module

    source = "\n".join(
        textwrap.dedent(inspect.getsource(function))
        for function in (
            readiness, pilot_module._privilege_check, pilot_module._query_check,
        )
    )
    tree = ast.parse(source)

    # Collected as the FIRST ARGUMENT OF EVERY `.execute(...)` call,
    # not as "string literals that look like SQL": these functions'
    # own docstrings contain the words "SELECT privileges", so a
    # substring filter over all literals picks up the prose and the
    # check becomes meaningless.
    statements: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "execute"
            and node.args
        ):
            first = node.args[0]
            assert isinstance(first, ast.Constant) and isinstance(first.value, str), (
                "a non-literal statement is executed; this check cannot see it"
            )
            statements.append(first.value)

    assert statements, "no executed statement found — the check below would be vacuous"
    for statement in statements:
        upper = statement.upper()
        assert upper.lstrip().startswith("SELECT"), statement
        # Matched as WHOLE WORDS: "GRANT" is a substring of the column
        # alias "GRANTED" in `has_table_privilege(...) AS granted`, so a
        # substring test fails on a statement that is plainly a read.
        words = set(re.findall(r"[A-Z_]+", upper))
        for forbidden in ("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP",
                          "TRUNCATE", "GRANT", "MIGRATE"):
            assert forbidden not in words, (forbidden, statement)


# ============================================================
# 5. Logging.
# ============================================================


def test_a_served_request_logs_outcome_duration_route_and_principal(caplog):
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        _pilot_request(app, path="/v1/filings/c1")

    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "route=/v1/filings/{id}" in message
    assert "status=404" in message or "status=200" in message
    assert "outcome=" in message
    assert "duration_ms=" in message
    assert f"principal={PILOT_SUBJECT}" in message


def test_an_unauthenticated_request_logs_no_principal(caplog):
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        _pilot_request(app, token=None)

    message = caplog.records[0].getMessage()
    assert "principal=-" in message
    assert "status=401" in message


def test_the_log_never_contains_a_credential_or_a_dsn(caplog):
    """The leakage test. Every request shape, every secret-shaped
    value, checked against the whole emitted log."""
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    with caplog.at_level(logging.DEBUG):
        _pilot_request(app)
        _pilot_request(app, token=None)
        _pilot_request(app, token=_WRONG_TOKEN)
        _pilot_request(app, method="POST")
        _pilot_request(app, path="/v1/filings/c1")
        _pilot_request(
            app, query="source_name=OpenDART+%2F+DART&stock_code=005930&limit=5",
        )

    emitted = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (_PILOT_TOKEN, _WRONG_TOKEN, _PILOT_DIGEST, _FAKE_DSN,
                   "Bearer", "Authorization", "HTTP_AUTHORIZATION"):
        assert secret not in emitted, secret


def test_the_log_never_contains_the_raw_query_string_or_filter_values(caplog):
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    with caplog.at_level(logging.DEBUG):
        _pilot_request(app, query="source_name=OpenDART+%2F+DART&stock_code=005930")

    emitted = "\n".join(r.getMessage() for r in caplog.records)
    for fragment in ("source_name", "stock_code", "005930", "OpenDART", "%2F", "?"):
        assert fragment not in emitted, fragment


def test_the_log_never_contains_a_response_body_or_row_content(caplog):
    rows = [{"anything": "SYNTHETIC-ROW-CONTENT-must-not-be-logged"}]
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log, rows=rows))

    with caplog.at_level(logging.DEBUG):
        _pilot_request(app, token=None)
        _pilot_request(app, method="POST")

    emitted = "\n".join(r.getMessage() for r in caplog.records)
    assert "SYNTHETIC-ROW-CONTENT-must-not-be-logged" not in emitted
    # The log's own `outcome=client_error` contains the word "error", so
    # the check is for the SERIALIZED BODY's keys, which are quoted JSON
    # — not for bare words that the log line legitimately uses.
    for body_fragment in ('"error"', '"detail"', '"code"', '"items"', '"filing"', "{"):
        assert body_fragment not in emitted, body_fragment


def test_a_caller_supplied_path_is_logged_as_a_template_not_itself(caplog):
    """A 404 must not put an arbitrary path into the log."""
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log))

    with caplog.at_level(logging.DEBUG):
        _pilot_request(app, path="/v1/filings/../../etc/passwd")
        _pilot_request(app, path="/v1/secret-probe-path")

    emitted = "\n".join(r.getMessage() for r in caplog.records)
    assert "etc/passwd" not in emitted
    assert "secret-probe-path" not in emitted
    assert emitted.count("route=unmatched") == 2


def test_a_server_error_logs_at_warning_without_the_exception(caplog):
    log: list[str] = []
    app = build_pilot_app(_config(), connect=_recording_connect(log, fail_on_execute=True))

    with caplog.at_level(logging.DEBUG):
        _pilot_request(app)

    assert [r.levelname for r in caplog.records] == ["WARNING"]
    emitted = caplog.records[0].getMessage()
    assert "status=500 outcome=server_error" in emitted
    assert "synthetic database failure" not in emitted
    assert "Traceback" not in emitted


def test_the_log_record_takes_no_header_body_or_query_parameter():
    """Structural: a leak would require ADDING a parameter, which is a
    visible change rather than a forgotten scrub."""
    from src.api.request_log import log_request

    parameters = set(inspect.signature(log_request).parameters)
    fields = set(RequestLogRecord.__dataclass_fields__)

    assert parameters == {
        "logger", "method", "path", "status", "duration_ms", "principal_subject",
    }
    assert fields == {"method", "route", "status", "duration_ms", "principal"}
    for forbidden in ("headers", "environ", "body", "query", "query_string",
                      "authorization", "token", "dsn", "request"):
        assert forbidden not in parameters, forbidden
        assert forbidden not in fields, forbidden


@pytest.mark.parametrize(
    "path,expected",
    [
        ("/v1/filings", "/v1/filings"),
        ("/v1/filings/", "/v1/filings"),
        ("/v1/filings/cand-001", "/v1/filings/{id}"),
        ("/v1/filings/cand-001/", "/v1/filings/{id}"),
        ("/v1/filings/a/b", "unmatched"),
        ("/v1/other", "unmatched"),
        ("", "unmatched"),
    ],
)
def test_route_templates_carry_nothing_caller_supplied(path, expected):
    assert route_template(path) == expected
