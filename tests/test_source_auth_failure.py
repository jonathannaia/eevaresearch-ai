"""src/data_access/source_auth_failure.py — telling a rejected
credential apart from every other provider failure.

The bug this closes: scripts/radar_worker.py recorded
`failure_code=type(exc).__name__` for every provider exception, so a
rejected API key and a network blip were both "DartError" and neither
said anything louder than the other. On 2026-11-30 the OpenDART key had
been rejected for three days (status 100) with no alarm — DART filings
stopped while EDGAR carried on, and the only way to notice was to look.
"""
from __future__ import annotations

import logging

import pytest

from src.data_access import source_auth_failure as S
from src.data_access.dart.errors import (
    DartApiError, DartConfigError, DartParseError, DartRateLimitError, DartTimeoutError,
)
from src.data_access.edgar.errors import EdgarApiError, EdgarConfigError
from src.data_access.edinet.errors import (
    EdinetApiError, EdinetConfigError, EdinetForbiddenError, EdinetUnauthorizedError,
)


@pytest.mark.parametrize("exc", [
    DartConfigError("no key"),                       # never sent
    DartApiError("100", "invalid key"),              # the live 2026-11-30 failure
    DartApiError("101", "improper access"),
    EdgarConfigError("no user agent"),
    EdgarApiError(401, "unauthorized"),
    EdgarApiError(403, "forbidden"),
    EdinetConfigError("no subscription key"),
    EdinetUnauthorizedError(401, "unauthorized"),
    EdinetForbiddenError(403, "forbidden"),
])
def test_credential_failures_are_recognised(exc):
    assert S.is_auth_failure(exc) is True
    assert S.failure_code_for(exc) == S.AUTH_FAILURE_CODE


@pytest.mark.parametrize("exc", [
    DartRateLimitError("020", "request limit exceeded"),  # transient, heals itself
    DartApiError("013", "no data found"),                 # a normal empty result
    DartApiError("800", "service outage"),
    DartTimeoutError("timed out"),
    DartParseError("bad zip"),
    EdgarApiError(429, "too many requests"),
    EdgarApiError(500, "server error"),
    EdinetApiError(404, "not found"),
    EdinetApiError(429, "rate limited"),
    ValueError("a bug in our own code"),
])
def test_everything_else_keeps_its_own_failure_code(exc):
    assert S.is_auth_failure(exc) is False
    assert S.failure_code_for(exc) == type(exc).__name__


def test_rate_limiting_is_not_treated_as_a_credential_problem():
    """DART 020 is the one that would hurt most to misclassify: it is
    frequent, it resolves on its own, and calling it a credential
    failure would send someone to rotate a key that is fine."""
    assert S.is_auth_failure(DartRateLimitError("020", "limit")) is False


def test_classification_never_reads_the_message_text():
    """Provider messages are localised — DART answers in Korean — so
    substring matching would break on any rewording. A status 100 is a
    credential failure whatever it says, and a status 020 is not even
    if its text happens to mention a key."""
    assert S.is_auth_failure(DartApiError("100", "잘못된 인증키입니다")) is True
    assert S.is_auth_failure(DartApiError("100", "")) is True
    assert S.is_auth_failure(DartApiError("020", "invalid key invalid key")) is False


def test_the_log_line_is_loud_greppable_and_carries_no_secret(caplog):
    logger = logging.getLogger("test.source_auth")
    with caplog.at_level(logging.ERROR, logger="test.source_auth"):
        fired = S.log_auth_failure("OpenDART / DART", DartApiError("100", "잘못된 인증키입니다"), logger)
    assert fired is True
    record = caplog.records[-1]
    assert record.levelno == logging.ERROR
    text = record.getMessage()
    assert f'event="{S.AUTH_FAILURE_EVENT}"' in text
    assert 'source="OpenDART / DART"' in text
    assert 'provider_status="100"' in text
    # The provider's own message is NOT echoed: it is the one field that
    # could carry an unexpected payload, and it adds nothing actionable.
    assert "잘못된" not in text


def test_a_non_auth_failure_logs_nothing_at_all(caplog):
    logger = logging.getLogger("test.source_auth.quiet")
    with caplog.at_level(logging.ERROR, logger="test.source_auth.quiet"):
        fired = S.log_auth_failure("OpenDART / DART", DartTimeoutError("timeout"), logger)
    assert fired is False
    assert caplog.records == []


def test_the_worker_routes_every_provider_failure_through_this_module():
    """The classifier is only worth anything if the one place that
    catches provider exceptions actually uses it."""
    from pathlib import Path

    worker = Path(__file__).parent.parent / "scripts" / "radar_worker.py"
    source = worker.read_text(encoding="utf-8")
    assert "source_auth_failure.log_auth_failure(display_source, exc)" in source
    assert "source_auth_failure.failure_code_for(exc)" in source
    # The old unconditional class-name record must be gone from the
    # provider-scan failure path.
    assert "started_at, type(exc).__name__)" not in source
