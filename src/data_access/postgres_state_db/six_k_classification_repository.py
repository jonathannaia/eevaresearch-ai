"""FPI F2: the 6-K content classifier's results — Postgres (psycopg).

Two tables (schema V36): edgar_6k_filings, one row per 6-K whose map
has settled, and edgar_6k_announcements, one row per announcement in
it, keyed by accession + announcement index. Written only by
src/data_access/edgar/six_k_classifier_step.py, behind
EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED; nothing that publishes reads
them.

Independently implemented per backend by the same no-dialect-
abstraction convention as the rest of this package; the SQLite
counterpart is state_db/six_k_classification_repository.py.
No commit here: the caller owns the transaction."""
from __future__ import annotations

import psycopg
from typing import Iterable

from src.data_access.edgar.six_k_classifier import (
    ANNOUNCEMENT_FIELDS,
    FILING_FIELDS,
    Announcement,
    FilingClassification,
)

_IN_CHUNK = 500


def load_filing_states(conn: psycopg.Connection, accessions: Iterable[str]) -> dict[str, tuple[str | None, str]]:
    """{accession: (mapped_at, classifier_version)} for the accessions
    that have a row. The step compares these with its own store to find
    the 6-Ks it has not classified yet, or classified from an older map
    or with an older classifier."""
    wanted = list(dict.fromkeys(accessions))
    states: dict[str, tuple[str | None, str]] = {}
    for start in range(0, len(wanted), _IN_CHUNK):
        chunk = wanted[start:start + _IN_CHUNK]
        marks = ", ".join("%s" for _ in chunk)
        for row in conn.execute(
            f"SELECT accession_no, mapped_at, classifier_version FROM edgar_6k_filings WHERE accession_no IN ({marks})",
            chunk,
        ):
            states[row["accession_no"]] = (row["mapped_at"], row["classifier_version"])
    return states


def replace_filing(
    conn: psycopg.Connection, filing: FilingClassification, announcements: Iterable[Announcement],
) -> None:
    """Writes one 6-K's row and replaces all of its announcements. The
    old announcements go first, so a re-classification that finds fewer
    announcements leaves none of the old ones behind."""
    conn.execute("DELETE FROM edgar_6k_announcements WHERE accession_no = %s", (filing.accession_no,))
    columns = ", ".join(FILING_FIELDS)
    marks = ", ".join("%s" for _ in FILING_FIELDS)
    updates = ", ".join(f"{name} = excluded.{name}" for name in FILING_FIELDS if name != "accession_no")
    conn.execute(
        f"INSERT INTO edgar_6k_filings ({columns}) VALUES ({marks}) "
        f"ON CONFLICT (accession_no) DO UPDATE SET {updates}",
        tuple(getattr(filing, name) for name in FILING_FIELDS),
    )
    announcement_columns = ", ".join(("accession_no",) + ANNOUNCEMENT_FIELDS)
    announcement_marks = ", ".join("%s" for _ in range(len(ANNOUNCEMENT_FIELDS) + 1))
    for announcement in announcements:
        conn.execute(
            f"INSERT INTO edgar_6k_announcements ({announcement_columns}) VALUES ({announcement_marks})",
            (filing.accession_no,) + tuple(getattr(announcement, name) for name in ANNOUNCEMENT_FIELDS),
        )


def get_filing(conn: psycopg.Connection, accession_no: str) -> FilingClassification | None:
    row = conn.execute(
        f"SELECT {', '.join(FILING_FIELDS)} FROM edgar_6k_filings WHERE accession_no = %s", (accession_no,),
    ).fetchone()
    if row is None:
        return None
    return FilingClassification(**{name: row[name] for name in FILING_FIELDS})


def get_announcements(conn: psycopg.Connection, accession_no: str) -> tuple[Announcement, ...]:
    rows = conn.execute(
        f"SELECT {', '.join(ANNOUNCEMENT_FIELDS)} FROM edgar_6k_announcements "
        "WHERE accession_no = %s ORDER BY announcement_index",
        (accession_no,),
    ).fetchall()
    return tuple(Announcement(**{name: row[name] for name in ANNOUNCEMENT_FIELDS}) for row in rows)


def count_announcements_by_class(conn: psycopg.Connection) -> dict[str, int]:
    return {
        row["class_key"]: int(row["n"])
        for row in conn.execute(
            "SELECT class_key, COUNT(*) AS n FROM edgar_6k_announcements GROUP BY class_key ORDER BY class_key"
        )
    }


def close(conn: psycopg.Connection) -> None:
    """Closes an OWNED connection. Idempotent and exception-safe."""
    try:
        conn.close()
    except Exception:  # noqa: BLE001 - cleanup never changes the outcome
        return
