"""Dead man's switch pings, one per filing source.

WHY A PING AND NOT JUST A LOG LINE. The worker can already say loudly
that a source has stopped (radar_freshness.sources_overdue_for_success,
raised each tick) and that a credential was rejected
(source_auth_failure). Both of those are written BY the worker, which
means neither can report the one failure that matters most: the worker
not running at all. A process that has crashed, been starved, or never
restarted after a deploy writes no alarm of any kind, and every
internal check stays silent precisely when everything is wrong.

A dead man's switch inverts that. The worker's job is to say "still
alive, this source scanned", and silence is itself the alarm — raised
by something outside this system, which does not depend on our process,
our database, or our logging surviving.

WHAT COUNTS AS A SUCCESS is not decided here. The caller pings only
where ProviderScanStatus.advances_last_successful is true — the exact
same rule that moves last_successful_at — so the external check and the
internal alert can never disagree about whether a scan worked. A scan
that observed no issuer does not advance the timestamp and does not
ping; it is not a success just because it returned without raising.

THE URLS ARE SECRETS. Anyone holding one can keep a check green, which
is the precise failure this exists to catch. No function here logs,
prints, or puts a URL in an exception message, and the module never
reports which URL it used — only the source name.

NOTHING HERE CAN AFFECT A SCAN. Every call is best-effort behind a
short timeout with every exception swallowed: an unreachable monitoring
service must never turn a healthy scan into a failed one. That is also
why a ping is sent AFTER the scan status has been written, never
before.
"""
from __future__ import annotations

import logging

import requests

#: Short on purpose. A monitoring service that is slow is a monitoring
#: problem; blocking a scan tick on it would make this module the
#: outage.
_TIMEOUT_SECONDS = 5

#: Appended for the failure signal. Healthchecks.io and compatible
#: services treat <url>/fail as "this check is down now", which is what
#: turns a rejected credential into a notification without this process
#: needing to know how to send one.
_FAIL_SUFFIX = "/fail"

_logger = logging.getLogger("eeva.healthcheck_ping")


def url_for_source(settings, source: str) -> str | None:
    """The configured ping URL for a display source name, or None when
    no check is configured — a normal state, never an error."""
    return {
        "SEC EDGAR": settings.healthcheck_url_edgar,
        "OpenDART / DART": settings.healthcheck_url_dart,
        "EDINET": settings.healthcheck_url_edinet,
    }.get(source)


def _send(url: str, source: str, kind: str) -> bool:
    try:
        response = requests.post(url, timeout=_TIMEOUT_SECONDS)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 — monitoring must never break a scan
        # type() only: the message of a requests exception routinely
        # contains the full URL, which is the one thing that must not
        # reach a log.
        _logger.warning(
            'event="healthcheck_ping_failed" source="%s" kind="%s" error_type="%s"',
            source, kind, type(exc).__name__,
        )
        return False
    return True


def ping_success(settings, source: str) -> bool:
    """Tell the external check this source just scanned successfully.
    Returns whether the ping landed; callers ignore it, it exists for
    tests. No-op when no URL is configured."""
    url = url_for_source(settings, source)
    return _send(url, source, "success") if url else False


def ping_failure(settings, source: str) -> bool:
    """Flip this source's external check to down, so the monitoring
    service notifies immediately rather than waiting out the grace
    period. Used for a rejected credential, which will not fix itself
    and should not wait a day to be noticed."""
    url = url_for_source(settings, source)
    return _send(url.rstrip("/") + _FAIL_SUFFIX, source, "failure") if url else False
