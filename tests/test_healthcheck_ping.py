"""Dead man's switch pings.

The point of this mechanism is to cover the one failure the worker's
own alerts cannot: the worker not running. Every test here is about
not undermining that — pinging only on real successes, never letting a
ping break a scan, and never leaking the URL, which is the credential
that keeps a check green.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.data_access import healthcheck_ping as H

_URL = "https://hc.example.test/0000-ping-uuid-0000"


@dataclass
class _S:
    healthcheck_url_edgar: str | None = None
    healthcheck_url_dart: str | None = None
    healthcheck_url_edinet: str | None = None


def test_each_source_reads_its_own_url():
    s = _S(healthcheck_url_edgar="e", healthcheck_url_dart="d", healthcheck_url_edinet="j")
    assert H.url_for_source(s, "SEC EDGAR") == "e"
    assert H.url_for_source(s, "OpenDART / DART") == "d"
    assert H.url_for_source(s, "EDINET") == "j"


def test_an_unconfigured_source_is_a_no_op_not_an_error():
    """Normal state: local runs, the web service, a source mid-onboarding."""
    with patch.object(H.requests, "post") as post:
        assert H.ping_success(_S(), "SEC EDGAR") is False
        assert H.ping_failure(_S(), "SEC EDGAR") is False
    post.assert_not_called()


def test_an_unknown_source_name_pings_nothing():
    assert H.url_for_source(_S(healthcheck_url_edgar=_URL), "TDnet") is None


def test_a_success_ping_posts_the_bare_url():
    with patch.object(H.requests, "post", return_value=MagicMock(raise_for_status=lambda: None)) as post:
        assert H.ping_success(_S(healthcheck_url_dart=_URL), "OpenDART / DART") is True
    assert post.call_args.args[0] == _URL


def test_a_failure_ping_posts_the_fail_endpoint():
    with patch.object(H.requests, "post", return_value=MagicMock(raise_for_status=lambda: None)) as post:
        assert H.ping_failure(_S(healthcheck_url_dart=_URL), "OpenDART / DART") is True
    assert post.call_args.args[0] == _URL + "/fail"


def test_a_trailing_slash_does_not_produce_a_double_slash():
    with patch.object(H.requests, "post", return_value=MagicMock(raise_for_status=lambda: None)) as post:
        H.ping_failure(_S(healthcheck_url_dart=_URL + "/"), "OpenDART / DART")
    assert post.call_args.args[0] == _URL + "/fail"


def test_the_ping_is_bounded_so_a_slow_monitor_cannot_stall_a_tick():
    with patch.object(H.requests, "post", return_value=MagicMock(raise_for_status=lambda: None)) as post:
        H.ping_success(_S(healthcheck_url_edgar=_URL), "SEC EDGAR")
    assert post.call_args.kwargs["timeout"] == H._TIMEOUT_SECONDS
    assert H._TIMEOUT_SECONDS <= 10


@pytest.mark.parametrize("boom", [
    requests.Timeout("timed out"),
    requests.ConnectionError("unreachable"),
    requests.HTTPError("500"),
    ValueError("something else entirely"),
])
def test_a_failed_ping_is_swallowed_so_monitoring_never_breaks_a_scan(boom):
    with patch.object(H.requests, "post", side_effect=boom):
        assert H.ping_success(_S(healthcheck_url_edgar=_URL), "SEC EDGAR") is False


def test_a_failed_ping_never_logs_the_url(caplog):
    """requests puts the full URL in its exception message, and that URL
    is the thing that keeps a check green. Only the exception TYPE may
    be logged."""
    with caplog.at_level(logging.WARNING, logger="eeva.healthcheck_ping"):
        with patch.object(H.requests, "post", side_effect=requests.ConnectionError(f"failed to reach {_URL}")):
            H.ping_success(_S(healthcheck_url_edgar=_URL), "SEC EDGAR")
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "ConnectionError" in text
    assert _URL not in text and "ping-uuid" not in text


def test_no_function_in_the_module_formats_a_url_into_a_message():
    from pathlib import Path

    source = Path(H.__file__).read_text(encoding="utf-8")
    body = source.split('_logger = logging.getLogger')[1]
    assert "%s" in body
    # The logging call must not pass `url` as an argument.
    call = body[body.index("_logger.warning"):body.index("return False")]
    assert "url" not in call, "the ping URL must never reach a log record"


# --- the worker's call sites ---------------------------------------------------


def _worker_source() -> str:
    from pathlib import Path

    return (Path(__file__).parent.parent / "scripts" / "radar_worker.py").read_text(encoding="utf-8")


def test_success_pings_are_gated_on_the_same_rule_as_last_successful_at():
    """If the ping used a looser definition of success than
    advances_last_successful, the external check would stay green while
    the worker's own staleness alert fired — two monitors disagreeing
    about whether the thing works."""
    source = _worker_source()
    block = source[source.index("if status.advances_last_successful:"):]
    ping = block.index("healthcheck_ping.ping_success")
    second_guard = block.index("if status.advances_last_successful:", 1)
    assert second_guard < ping, "the success ping must sit inside an advances_last_successful guard"


def test_the_success_ping_happens_after_the_status_write():
    source = _worker_source()
    assert source.index("scan_status_repo.upsert_scan_status(status)") < source.index(
        "healthcheck_ping.ping_success"
    ), "a monitoring call must never precede the durable write it reports on"


def test_the_failure_ping_fires_only_for_a_credential_rejection():
    """A transient error must not flip the check down — it would page
    for a blip that the next tick fixes."""
    source = _worker_source()
    assert "if source_auth_failure.log_auth_failure(display_source, exc):" in source
    guarded = source[source.index("if source_auth_failure.log_auth_failure"):]
    assert guarded.index("healthcheck_ping.ping_failure") < guarded.index("_record_failure")
