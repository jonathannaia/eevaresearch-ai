"""Read-only diagnosis of EDINET issuer coverage. Prints only.

Run from the Render Shell, where EDGE_EDINET_SUBSCRIPTION_KEY is set:

    python -m scripts.diagnose_edinet_coverage            # last 90 days
    python -m scripts.diagnose_edinet_coverage --days 30

What it does: one EDINET document-list request per calendar day
(type=2, the same call the radar worker makes), paced by the client's
own 3-second interval, so 90 days take about 5 minutes. For each
tracked EDINET issuer it then counts, over the whole window:

  by_code    rows whose top-level edinetCode equals our EDINET code.
             This is the only rule the scan matches on.
  kept       of those, rows the scan's normalizer keeps (all required
             fields present).
  status_ok  of those, rows that pass the scan's status-field gate. A
             row that fails it is deferred by the scan, not stored.
  last6      by_code rows dated in the scan's own window (today-5 ..
             today, UTC). The coverage tracker reports Covered only
             when this is non-zero.
  sec5       rows whose secCode equals our 5-character code.
  sec4       rows whose secCode's first 4 characters equal ours (the
             4- vs 5-character form check).
  sec_other  secCode rows whose edinetCode is NOT ours. Non-zero means
             our EDINET code may be wrong.
  role       rows naming us only in issuerEdinetCode, subjectEdinetCode
             or subsidiaryEdinetCode, never matched by the scan by
             design (e.g. a large-shareholding report filed about us).

and a docTypeCode breakdown of by_code rows.

What it does not do: write any file, cache, table or log; call the
scan, the resolver or the database; retry. The key is read from the
environment by Settings and handed to EdinetClient, which sends it as
a request parameter; it is never printed. A failed day prints only the
error's class name and HTTP status, never exception text.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.config.tracked_companies import TrackedCompany, get_tracked_companies_for_source  # noqa: E402
from src.data_access.edinet import scan_service  # noqa: E402

_KEY_VAR = "EDGE_EDINET_SUBSCRIPTION_KEY"
_ROLE_FIELDS = ("issuerEdinetCode", "subjectEdinetCode", "subsidiaryEdinetCode")
_DEFAULT_DAYS = 90
_MAX_DAYS = 120


@dataclass
class IssuerTally:
    corp_code: str
    sec_code: str
    name: str
    by_code: int = 0
    kept: int = 0
    status_ok: int = 0
    last6: int = 0
    sec5: int = 0
    sec4: int = 0
    sec_other: int = 0
    role: int = 0
    doc_types: Counter = field(default_factory=Counter)
    other_codes: Counter = field(default_factory=Counter)


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _is_kept(entry: dict) -> bool:
    """Mirrors normalize_document_list's per-row rule: every required
    field present and not null/empty."""
    return all(entry.get(f) not in (None, "") for f in scan_service._REQUIRED_FIELDS)


def tally(results_by_day: dict[str, list[dict]], companies: tuple[TrackedCompany, ...], window_start: str) -> list[IssuerTally]:
    """Pure counting over raw document-list `results` entries keyed by
    query date (YYYY-MM-DD). `window_start` is the first date of the
    scan's own lookback window, for the `last6` column."""
    tallies = [IssuerTally(c.corp_code or "", c.krx_code or "", c.name) for c in companies]
    for day, entries in results_by_day.items():
        in_scan_window = day >= window_start
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            row_code = _text(entry.get("edinetCode"))
            row_sec = _text(entry.get("secCode"))
            roles = {_text(entry.get(f)) for f in _ROLE_FIELDS}
            for t in tallies:
                if not t.corp_code:
                    continue
                if row_code == t.corp_code:
                    t.by_code += 1
                    t.doc_types[_text(entry.get("docTypeCode")) or "?"] += 1
                    if in_scan_window:
                        t.last6 += 1
                    if _is_kept(entry):
                        t.kept += 1
                        if scan_service._status_fields_are_default({k: entry.get(k) for k in scan_service._UNCONFIRMED_STATUS_FIELDS}):
                            t.status_ok += 1
                elif t.corp_code in roles:
                    t.role += 1
                if row_sec and t.sec_code:
                    if row_sec == t.sec_code:
                        t.sec5 += 1
                    if row_sec[:4] == t.sec_code[:4]:
                        t.sec4 += 1
                        if row_code != t.corp_code:
                            t.sec_other += 1
                            t.other_codes[row_code or "(none)"] += 1
    return tallies


def _fetch(client, days: list[date]) -> tuple[dict[str, list[dict]], list[str]]:
    from src.data_access.edinet.errors import EdinetError

    results: dict[str, list[dict]] = {}
    failures: list[str] = []
    for i, day in enumerate(days, 1):
        key = day.isoformat()
        try:
            payload = client.get_document_list(key)
        except EdinetError as exc:
            failures.append(f"{key} {type(exc).__name__} status={getattr(exc, 'status', '-')}")
            continue
        entries = payload.get("results") if isinstance(payload, dict) else None
        meta = payload.get("metadata") if isinstance(payload, dict) else None
        status = _text(meta.get("status")) if isinstance(meta, dict) else ""
        if status != "200" or not isinstance(entries, list):
            failures.append(f"{key} bad-envelope metadata.status={status or '-'}")
            continue
        results[key] = entries
        if i % 10 == 0:
            print(f"  fetched {i}/{len(days)} days", flush=True)
    return results, failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only EDINET coverage diagnosis. Prints only.")
    parser.add_argument("--days", type=int, default=_DEFAULT_DAYS)
    args = parser.parse_args(argv)
    days_back = max(1, min(args.days, _MAX_DAYS))

    from src.config.settings import get_settings
    from src.data_access.edinet.client import EdinetClient

    settings = get_settings()
    print(f"{_KEY_VAR} configured: {bool(settings.edinet_subscription_key)}")
    if not settings.edinet_subscription_key:
        return 2

    companies = get_tracked_companies_for_source("EDINET")
    today = datetime.now(timezone.utc).date()
    days = [today - timedelta(days=n) for n in range(days_back, -1, -1)]
    scan_begin, _ = scan_service.date_window(scan_service.DEFAULT_LOOKBACK_DAYS)
    print(f"tracked EDINET issuers: {len(companies)}")
    print(f"window: {days[0]} .. {days[-1]} ({len(days)} days, UTC); scan window starts {scan_begin}")

    results, failures = _fetch(EdinetClient(settings.edinet_subscription_key), days)
    total_rows = sum(len(v) for v in results.values())
    print(f"days ok: {len(results)}  days failed: {len(failures)}  rows: {total_rows}")
    for line in failures:
        print(f"  FAILED {line}")

    tallies = tally(results, companies, scan_begin.isoformat())
    header = f"{'edinet':<7}{'sec':<6}{'by_code':>8}{'kept':>6}{'stat_ok':>8}{'last6':>6}{'sec5':>6}{'sec4':>6}{'sec_oth':>8}{'role':>6}  name / docTypeCode counts"
    print()
    print(header)
    for t in tallies:
        types = " ".join(f"{k}:{v}" for k, v in sorted(t.doc_types.items()))
        print(f"{t.corp_code:<7}{t.sec_code:<6}{t.by_code:>8}{t.kept:>6}{t.status_ok:>8}{t.last6:>6}{t.sec5:>6}{t.sec4:>6}{t.sec_other:>8}{t.role:>6}  {t.name} [{types}]")
    print()
    print(f"issuers with by_code > 0 in window: {sum(1 for t in tallies if t.by_code)} / {len(tallies)}")
    print(f"issuers with last6 > 0 (what the tracker calls Covered): {sum(1 for t in tallies if t.last6)} / {len(tallies)}")
    for t in tallies:
        if t.sec_other:
            codes = ", ".join(f"{k}x{v}" for k, v in t.other_codes.most_common(5))
            print(f"CHECK {t.corp_code} {t.name}: secCode rows under another edinetCode: {codes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
