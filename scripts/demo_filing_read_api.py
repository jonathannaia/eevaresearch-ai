"""Repeatable local demonstration of the read-only filing API.

    python scripts/demo_filing_read_api.py

Persists synthetic filings into an isolated SQLite state database, then
drives the real WSGI callable in-process — list, pagination, filter and
detail — and prints the actual responses.

No listening server, no port, no production data, no network, no model
call, no credential. This script reads no environment variable and no
`Settings`, so it cannot pick up a production credential even if one is
configured.

The database is in-memory by default and discarded when the process
exits. `--db PATH` writes an isolated file instead and REFUSES a path
that already exists, so it can never open or modify a database that
might be unrelated — including the project's own state file. Delete the
file yourself if you want to regenerate it.

The verifier is an explicitly injected test-only verifier, so
production's `DenyAllVerifier` default is untouched.

Every record is SYNTHETIC: invented issuers, invented identifiers,
invented figures. Nothing here is a real filing.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.api.auth import Principal, Scope, StaticTokenVerifier
from src.api.http import build_app
from src.api.persistence import build_repository
from src.data_access.state_db import candidate_repository, connection, schema
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExcerptQuality,
    ExtractionState,
    FilingEvent,
    Translation,
    TranslationState,
)

# A fixed literal, not a secret and not read from anywhere. It exists so
# the demonstration can exercise the authenticated path; it authenticates
# nothing outside this process.
DEMO_TOKEN = "demo-token-not-a-credential-TEST-ONLY"  # noqa: S105
_READER = Principal(subject="demo-reader", scopes=frozenset({Scope.READ_FILINGS}))
_NOW = "2026-11-13T12:00:00+00:00"

_ISSUERS = (
    ("Example Semiconductor", "EXSC", "SEC EDGAR", "ai-buildout", "English"),
    ("Example Memory Co., Ltd.", "EXMM", "OpenDART / DART", "memory", "Korean"),
    ("Example Optics", "EXOP", "SEC EDGAR", "photonics", "English"),
)


def _synthetic_records(count: int = 12) -> list[CandidateSignal]:
    """A small, deliberately tie-heavy fixture: several filings share a
    date, so pagination has to break ties on the id."""
    records: list[CandidateSignal] = []
    for index in range(count):
        name, stock, source, theme, language = _ISSUERS[index % len(_ISSUERS)]
        day = 10 + (index % 4)                      # four distinct dates, hence ties
        rcept_no = f"DEMO-26-{index:06d}"
        translated = index % 3 == 1                 # some records carry a translation
        records.append(CandidateSignal(
            id=f"demo-{index:03d}",
            filing=FilingEvent(
                rcept_no=rcept_no,
                corp_code="DEMO-INTERNAL-JOIN-KEY",
                corp_name=name,
                stock_code=stock,
                report_nm="최대주주등소유주식변동신고서" if language == "Korean" else "8-K",
                rcept_dt=f"2026-08-{day:02d}",
                flr_nm=name,
                pblntf_ty="8-K",
                theme_slug=theme,
                source_url=f"https://example.invalid/filings/{rcept_no}",
                retrieved_at=_NOW,
                source_name=source,
                original_language=language,
            ),
            matched_rules=["financing:capital_raise:notes"],
            confidence="High" if index % 2 == 0 else "Moderate",
            status=CandidateStatus.NEW_FILING_EVENT,
            extraction_state=ExtractionState.EXTRACTED,
            translation_state=(
                TranslationState.NOT_REQUESTED if not translated else TranslationState.PENDING
            ),
            excerpt_quality=ExcerptQuality.USABLE_TEXT,
            # Every third excerpt sits exactly at the cap, so the at-cap
            # warning is visible in the output.
            excerpt_original=("S" * 600) if index % 3 == 0 else f"Synthetic excerpt for demo-{index:03d}.",
            title_translation=(
                Translation(
                    translated_text=f"Translated title for demo-{index:03d}",
                    provider="DeepL", source_lang="ko", target_lang="en", translated_at=_NOW,
                ) if translated else None
            ),
        ))
    return records


def _persist(conn: sqlite3.Connection, records: list[CandidateSignal]) -> None:
    by_source: dict[str, list[CandidateSignal]] = {}
    for record in records:
        by_source.setdefault(record.filing.source_name, []).append(record)
    for source, group in by_source.items():
        candidate_repository.upsert_new_candidates(conn, source, group)


def _request(app, path: str, query: str = "", token: str | None = DEMO_TOKEN):
    environ = {"REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": query}
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    captured: dict = {}
    body = b"".join(app(environ, lambda s, h: captured.update(status=s)))
    return captured["status"], (json.loads(body) if body else None)


def _show(label: str, status: str, body, *, full: bool = False) -> None:
    print(f"\n{'=' * 72}\n{label}\n{'-' * 72}")
    print(f"HTTP {status}")
    if body is None:
        print("(no body)")
        return
    if full:
        print(json.dumps(body, ensure_ascii=False, indent=2))
        return
    if "items" in body:
        page = body["page"]
        print(f"items: {len(body['items'])} | limit {page['limit']} | order {page['order']} "
              f"| has_more {page['has_more']} | total_count {page['total_count']}")
        print(f"applied_filters: {body['applied_filters'] or '{}'}")
        for item in body["items"]:
            excerpt = item["excerpt"]
            flag = " [at cap]" if excerpt and excerpt["at_configured_cap"] else ""
            print(f"  {item['id']}  {item['filed_at']}  {item['issuer']['stock_code']:<5}"
                  f"  {item['source']['name']:<17}  {len(item['limitations'])} limitations{flag}")
        if page["next_cursor"]:
            print(f"next_cursor: {page['next_cursor'][:40]}…")
    else:
        print(json.dumps(body, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=None,
                        help="isolated SQLite file to CREATE; refused if it already exists. "
                             "Default is an in-memory database.")
    parser.add_argument("--records", type=int, default=12)
    args = parser.parse_args()

    if args.db is not None and args.db.exists():
        # Refused rather than opened: `connection.connect()` would happily
        # attach to an existing database, which could be the project's own
        # state file or anything else. A demonstration must not write into
        # a database it did not create.
        print(f"REFUSING: {args.db} already exists. This demonstration only ever creates a "
              f"new isolated database; delete the file yourself to regenerate it.", file=sys.stderr)
        return 2

    conn = connection.connect(args.db) if args.db else connection.connect_in_memory()
    schema.migrate(conn)

    records = _synthetic_records(args.records)
    _persist(conn, records)
    print(f"persisted {len(records)} SYNTHETIC filings into "
          f"{args.db or 'an in-memory SQLite state database'} (schema v{schema.CURRENT_SCHEMA_VERSION})")

    # Production's default verifier denies everything; this demonstration
    # injects a test verifier explicitly and changes no default.
    print("verifier: StaticTokenVerifier (TEST-ONLY, injected here); "
          "production default is DenyAllVerifier")
    app = build_app(
        build_repository("sqlite", conn),
        StaticTokenVerifier({DEMO_TOKEN: _READER}),
    )

    status, body = _request(app, "/v1/filings", "limit=5")
    _show("1. LIST — first page, 5 of 12", status, body)
    cursor = body["page"]["next_cursor"]

    status, body = _request(app, "/v1/filings", f"limit=5&cursor={cursor}")
    _show("2. LIST — second page via the cursor", status, body)

    status, body = _request(app, "/v1/filings", "limit=5&source_name=OpenDART+%2F+DART")
    _show("3. LIST — filtered by source_name", status, body)

    status, body = _request(app, "/v1/filings", "limit=3&order=filed_at_asc")
    _show("4. LIST — ascending order", status, body)

    status, body = _request(app, "/v1/filings/demo-001")
    _show("5. DETAIL — one filing by stable id (full response)", status, body, full=True)

    status, body = _request(app, "/v1/filings/demo-does-not-exist")
    _show("6. DETAIL — unknown id", status, body)

    status, body = _request(app, "/v1/filings", "limit=5", token=None)
    _show("7. LIST — unauthenticated", status, body)

    status, body = _request(app, "/v1/filings", "limit=500")
    _show("8. LIST — limit above the maximum is refused, not clamped", status, body)

    status, body = _request(app, "/v1/filings", "issuer_name=Example")
    _show("9. LIST — unknown parameter is refused, not ignored", status, body)

    conn.close()
    print(f"\n{'=' * 72}\ndone — no server was started, nothing was written outside the "
          f"{'file above' if args.db else 'in-memory database'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
