"""Projection enforced at the HTTP boundary.

The service layer has had `ProjectionPolicy` for a while; until now
`build_app` could not pass one, so every HTTP response carried the full
projection. These tests pin the boundary: an app built with
`METADATA_ONLY` withholds original excerpts and machine translations on
every path that returns a record, and an app built without a policy
behaves exactly as before.

Assertions are on the EXACT field set and on the exact withheld values —
never on the language of the text. A record's text may be in any
language; "withheld" means the field is `null`, which is checkable
regardless.
"""
from __future__ import annotations

import json

import pytest

from src.api import contracts as C
from src.api.auth import Principal, Scope, StaticTokenVerifier
from src.api.http import build_app
from src.api.repository import InMemoryFilingRepository
from src.api.service import FULL_PROJECTION, METADATA_ONLY, ProjectionPolicy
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
_NOW = "2026-11-13T12:00:00+00:00"

# The exact top-level keys a filing record carries. Pinned so a field
# added later cannot reach a pilot response without this test failing.
_RECORD_KEYS = {
    "id", "source", "issuer", "title", "title_translation", "filed_at",
    "retrieved_at", "status", "theme_slug", "source_link", "detection",
    "excerpt", "excerpt_translation", "translation_state", "projection",
    "limitations",
}
# Content classes a metadata-only projection must withhold: present as
# keys, always null.
_WITHHELD_UNDER_METADATA_ONLY = {"excerpt", "excerpt_translation", "title_translation"}


def _translation(text: str) -> Translation:
    return Translation(
        translated_text=text, provider="DeepL", source_lang="ko",
        target_lang="en", translated_at=_NOW,
    )


def _signal(signal_id: str, *, title: str, excerpt: str, filed_at: str = "2026-08-17") -> CandidateSignal:
    """SYNTHETIC. `title`/`excerpt` are supplied per test so the same
    assertions can run over records in different languages."""
    return CandidateSignal(
        id=signal_id,
        filing=FilingEvent(
            rcept_no=f"SYNTH-{signal_id}", corp_code="SYNTH-JOIN-KEY",
            corp_name="Example Issuer", stock_code="EXIS", report_nm=title,
            rcept_dt=filed_at, flr_nm="Example Issuer", theme_slug="ai-buildout",
            source_url=f"https://example.invalid/filings/{signal_id}",
            retrieved_at=_NOW, source_name="SEC EDGAR", original_language="English",
        ),
        matched_rules=["financing:capital_raise:notes"],
        confidence="High",
        status=CandidateStatus.NEW_FILING_EVENT,
        extraction_state=ExtractionState.EXTRACTED,
        translation_state=TranslationState.PENDING,
        excerpt_quality=ExcerptQuality.USABLE_TEXT,
        excerpt_original=excerpt,
        title_translation=_translation(f"translated title {signal_id}"),
        excerpt_translation=_translation(f"translated excerpt {signal_id}"),
    )


def _client(*signals: CandidateSignal, policy=None, verifier=True):
    kwargs = {}
    if policy is not None:
        kwargs["policy"] = policy
    app = build_app(
        InMemoryFilingRepository(signals=list(signals)),
        StaticTokenVerifier({_TOKEN: _READER}) if verifier else None,
        **kwargs,
    )

    def request(method: str, path: str, query: str = "", token: str | None = _TOKEN):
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


# Two records whose text is in different scripts, so every assertion
# below is exercised against both without any assertion depending on
# which script it is.
_LATIN = dict(title="8-K Underwriting Agreement", excerpt="Synthetic Latin-script excerpt.")
_HANGUL = dict(title="최대주주등소유주식변동신고서", excerpt="합성 발췌문입니다.")
_CASES = pytest.mark.parametrize("text", [_LATIN, _HANGUL], ids=["latin", "hangul"])


# ============================================================
# The default is unchanged for existing callers.
# ============================================================


def test_an_app_built_without_a_policy_serves_the_full_projection():
    """Backwards compatibility: the parameter's default is the
    permissive one, so nothing an existing caller does changes."""
    request = _client(_signal("c1", **_LATIN))

    _s, _h, body = request("GET", "/v1/filings/c1")
    filing = body["filing"]

    assert filing["excerpt"] is not None
    assert filing["excerpt_translation"] is not None
    assert filing["title_translation"] is not None
    assert filing["projection"] == {
        "includes_original_excerpt": True, "includes_translations": True,
        "includes_matched_rules": True,
    }


def test_an_app_built_with_full_projection_is_identical_to_the_default():
    explicit = _client(_signal("c1", **_LATIN), policy=FULL_PROJECTION)
    implicit = _client(_signal("c1", **_LATIN))

    assert explicit("GET", "/v1/filings/c1")[2] == implicit("GET", "/v1/filings/c1")[2]
    assert explicit("GET", "/v1/filings")[2] == implicit("GET", "/v1/filings")[2]


# ============================================================
# METADATA_ONLY at the HTTP boundary.
# ============================================================


@_CASES
def test_the_detail_endpoint_withholds_excerpts_and_translations(text):
    request = _client(_signal("c1", **text), policy=METADATA_ONLY)

    status, _h, body = request("GET", "/v1/filings/c1")
    filing = body["filing"]

    assert status == 200
    assert set(filing) == _RECORD_KEYS
    for field in sorted(_WITHHELD_UNDER_METADATA_ONLY):
        assert filing[field] is None, field
    assert filing["projection"] == {
        "includes_original_excerpt": False, "includes_translations": False,
        # METADATA_ONLY still serves them; PILOT_PROJECTION does not.
        "includes_matched_rules": True,
    }


@_CASES
def test_the_list_endpoint_withholds_excerpts_and_translations(text):
    request = _client(
        _signal("c1", **text), _signal("c2", filed_at="2026-08-16", **text),
        policy=METADATA_ONLY,
    )

    status, _h, body = request("GET", "/v1/filings")

    assert status == 200
    assert len(body["items"]) == 2
    for item in body["items"]:
        assert set(item) == _RECORD_KEYS
        for field in sorted(_WITHHELD_UNDER_METADATA_ONLY):
            assert item[field] is None, field


@_CASES
def test_no_withheld_text_appears_anywhere_in_the_rendered_body(text):
    """Checked by VALUE, not by language: the exact excerpt and
    translation strings must not appear anywhere in the response, at any
    depth, under any key."""
    signal = _signal("c1", **text)
    request = _client(signal, policy=METADATA_ONLY)

    for path in ("/v1/filings", "/v1/filings/c1"):
        _s, _h, body = request("GET", path)
        rendered = json.dumps(body, ensure_ascii=False)

        assert signal.excerpt_original not in rendered, path
        assert signal.excerpt_translation.translated_text not in rendered, path
        assert signal.title_translation.translated_text not in rendered, path
        # And the retained fields ARE present, so this is not vacuous.
        assert signal.filing.report_nm in rendered, path


@_CASES
def test_list_and_detail_stay_in_parity_under_metadata_only(text):
    request = _client(_signal("c1", **text), policy=METADATA_ONLY)

    _s, _h, listed = request("GET", "/v1/filings")
    _s2, _h2, detail = request("GET", "/v1/filings/c1")

    assert listed["items"][0] == detail["filing"]


def test_a_partial_policy_withholds_only_what_it_names():
    """The two classes are independent at the boundary, not a single
    on/off switch."""
    no_excerpt = _client(
        _signal("c1", **_LATIN), policy=ProjectionPolicy(include_original_excerpt=False),
    )("GET", "/v1/filings/c1")[2]["filing"]
    no_translation = _client(
        _signal("c1", **_LATIN), policy=ProjectionPolicy(include_translations=False),
    )("GET", "/v1/filings/c1")[2]["filing"]

    assert no_excerpt["excerpt"] is None
    assert no_excerpt["title_translation"] is not None
    assert no_translation["excerpt"] is not None
    assert no_translation["title_translation"] is None


# ============================================================
# Provisional scope: what METADATA_ONLY still serves.
# ============================================================


@_CASES
def test_original_titles_and_issuer_names_are_retained_by_this_scope(text):
    """A PROVISIONAL product scope decision, recorded as a test so it is
    a visible choice rather than an oversight. `report_nm` is the
    disclosure title verbatim from the source and `corp_name` is the
    issuer name as the source returns it — both are source-returned
    text, and retaining them is not permission to serve them
    externally."""
    request = _client(_signal("c1", **text), policy=METADATA_ONLY)

    filing = request("GET", "/v1/filings/c1")[2]["filing"]

    assert filing["title"]["text"] == text["title"]
    assert filing["title"]["is_original"] is True
    assert filing["issuer"]["name"] == "Example Issuer"


@_CASES
def test_matched_rules_can_expose_keyword_text_and_the_record_says_so(text):
    """`detection.matched_rules` entries carry a lexicon keyword that
    occurs in the filing title, so an entry discloses a fragment of that
    title even when the title itself is withheld. A metadata-only
    projection does NOT withhold this, and the limitation on every such
    record states it."""
    signal = _signal("c1", **text)
    request = _client(signal, policy=METADATA_ONLY)

    filing = request("GET", "/v1/filings/c1")[2]["filing"]

    assert filing["detection"]["matched_rules"] == ["financing:capital_raise:notes"]
    assert C.LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS in filing["limitations"]
    assert "discloses a fragment" in C.LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS


def test_a_record_without_matched_rules_omits_that_limitation():
    """Attached per record, so it describes content that is present."""
    from dataclasses import replace

    bare = replace(_signal("c1", **_LATIN), matched_rules=[], confidence="")
    request = _client(bare, policy=METADATA_ONLY)

    filing = request("GET", "/v1/filings/c1")[2]["filing"]

    assert filing["detection"]["matched_rules"] == []
    assert C.LIMITATION_MATCHED_RULES_MAY_CARRY_SOURCE_KEYWORDS not in filing["limitations"]


# ============================================================
# Error paths and HEAD under a restrictive policy.
# ============================================================


@pytest.mark.parametrize(
    "path,query,token,expected",
    [
        ("/v1/filings/nope", "", _TOKEN, 404),
        ("/v1/filings", "limit=500", _TOKEN, 400),
        ("/v1/filings", "issuer_name=x", _TOKEN, 400),
        ("/v1/filings", "", None, 401),
        ("/v1/elsewhere", "", _TOKEN, 404),
    ],
)
def test_error_responses_are_unchanged_by_the_policy(path, query, token, expected):
    """A policy narrows records; it must not alter status codes or error
    bodies, and an error body carries no record content at all."""
    signal = _signal("c1", **_HANGUL)
    full = _client(signal)
    restricted = _client(signal, policy=METADATA_ONLY)

    full_result = full("GET", path, query, token)
    restricted_result = restricted("GET", path, query, token)

    assert full_result[0] == restricted_result[0] == expected
    assert full_result[2] == restricted_result[2]
    rendered = json.dumps(restricted_result[2], ensure_ascii=False)
    assert signal.excerpt_original not in rendered
    assert signal.filing.report_nm not in rendered


def test_a_method_not_allowed_response_is_unchanged_by_the_policy():
    signal = _signal("c1", **_LATIN)

    full = _client(signal)("POST", "/v1/filings")
    restricted = _client(signal, policy=METADATA_ONLY)("POST", "/v1/filings")

    assert full[0] == restricted[0] == 405
    assert full[1]["Allow"] == restricted[1]["Allow"] == "GET, HEAD"
    assert full[2] == restricted[2]


@_CASES
def test_head_under_a_restrictive_policy_emits_no_body_and_metadata_only_headers(text):
    """HEAD must send the headers the equivalent GET would — including
    the Content-Length of the POLICY-RESTRICTED body, not the full one —
    and no body at all."""
    signal = _signal("c1", **text)
    restricted = _client(signal, policy=METADATA_ONLY)
    full = _client(signal)

    get_status, get_headers, _b = restricted("GET", "/v1/filings/c1")
    head_status, head_headers, head_body = restricted("HEAD", "/v1/filings/c1")
    _fs, full_headers, _fb = full("GET", "/v1/filings/c1")

    assert head_status == get_status == 200
    assert head_body is None
    assert head_headers == get_headers
    # The restricted body is smaller, and HEAD reports the restricted size.
    assert int(head_headers["Content-Length"]) < int(full_headers["Content-Length"])


@pytest.mark.parametrize("path,token,expected", [
    ("/v1/filings/nope", _TOKEN, 404),
    ("/v1/filings", None, 401),
])
def test_head_on_an_error_is_unchanged_by_the_policy(path, token, expected):
    signal = _signal("c1", **_LATIN)
    restricted = _client(signal, policy=METADATA_ONLY)

    get_status, get_headers, _gb = restricted("GET", path, token=token)
    head_status, head_headers, head_body = restricted("HEAD", path, token=token)

    assert get_status == head_status == expected
    assert head_body is None
    assert head_headers == get_headers


def test_an_app_with_no_verifier_still_denies_under_a_restrictive_policy():
    """The policy does not interact with authentication: fail-closed
    stays fail-closed."""
    request = _client(_signal("c1", **_LATIN), policy=METADATA_ONLY, verifier=False)

    status, headers, body = request("GET", "/v1/filings")

    assert status == 401
    assert headers["WWW-Authenticate"] == 'Bearer realm="filings"'
    assert body["error"]["code"] == "unauthenticated"


def test_the_policy_is_applied_in_the_service_not_by_filtering_a_body():
    """Withheld content is never projected, so it cannot be left in on
    some other code path. Asserted structurally: `handle` passes the
    policy down and does not post-process a rendered body."""
    import inspect

    from src.api import http as http_module

    source = inspect.getsource(http_module)
    assert "policy=policy" in source
    assert "list_filings(query, repository, principal, policy)" in source
    assert "get_filing(filing_id, repository, principal, policy)" in source
    # No body-level scrubbing anywhere.
    for forbidden in ("pop(", "del body", "strip_fields", "redact"):
        assert forbidden not in source, forbidden
