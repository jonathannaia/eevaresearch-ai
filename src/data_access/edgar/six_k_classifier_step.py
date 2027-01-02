"""The shadow step for the Form 6-K content classifier (design/research/
fpi-coverage.md §8, PR F2), dormant behind
`EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED` (off by default).

`edgar_pipeline.run_pipeline` calls `run_step` only when that flag AND
F1's `EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED` are on, right after F1's map
step. With either flag off, nothing here runs.

It reads the maps F1 stored (`edgar_6k_document_maps.json` in the scan's
cache directory), so it makes no SEC request of its own. For each 6-K
whose map has settled and that the database does not yet hold, or holds
from an older map or an older classifier version, it:
- classifies each announcement of the map with
  `six_k_classifier.classify_map` (one class per announcement, not per
  6-K);
- writes the 6-K's row and its announcements to edgar_6k_filings /
  edgar_6k_announcements, in one transaction per 6-K.

A map whose read failed, or that had no content, is still written, as a
filing row with no announcements and its map_status, so "found nothing"
and "the read failed" stay apart in the database as in F1's store.

It creates no candidate, sets no tier and publishes nothing: F4 is the
first reader that publishes. A write failure is reported by class name
only, and never fails the scan.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from src.data_access.edgar import six_k_classifier as classifier
from src.data_access.edgar import six_k_document_map as document_map
from src.data_access.edgar import six_k_document_map_step as map_step

# Classifying is local work (no request), so the bound only keeps one
# run's database writes small. A backlog drains over later runs.
MAX_FILINGS_PER_RUN = 50
_SETTLED = (document_map.STATUS_MAPPED, document_map.STATUS_NO_CONTENT, document_map.STATUS_READ_FAILED)


@dataclass(frozen=True)
class ClassifierStepReport:
    filings_classified: int = 0
    announcements: int = 0
    # (class_key, count) for this run's announcements, most common first.
    by_class: tuple[tuple[str, int], ...] = ()
    no_content: int = 0
    read_failed: int = 0
    # Settled maps still to classify after this run (over the bound).
    still_due: int = 0
    # The class name of the write failure that stopped this run, if any.
    stopped_by: str | None = None

    def summary_line(self) -> str:
        classes = " ".join(f"{key}={count}" for key, count in self.by_class) or "none"
        line = (
            f"EDGAR: 6-K classifier (shadow) — filings={self.filings_classified} "
            f"announcements={self.announcements} [{classes}] no_content={self.no_content} "
            f"read_failed={self.read_failed} still_due={self.still_due}"
        )
        if self.stopped_by:
            line += f" stopped_by={self.stopped_by}"
        return line


def _map_of(entry: dict) -> document_map.SixKDocumentMap:
    data = entry.get("map")
    if isinstance(data, dict) and data.get("status"):
        return document_map.map_from_dict(data)
    return document_map.read_failed(entry.get("problem") or "map_missing")


def _due(entries: list[dict], states: dict[str, tuple[str | None, str]]) -> list[dict]:
    return [
        entry for entry in entries
        if states.get(entry["accession"]) != (entry.get("mapped_at"), classifier.CLASSIFIER_VERSION)
    ]


def run_step(cache_dir: Path, repository, now: datetime | None = None) -> ClassifierStepReport:
    """`repository` is a backend_factory SixKClassificationRepository (or
    any object with load_filing_states and save_classification)."""
    now = now or datetime.now(timezone.utc)
    store = map_step.load_store(cache_dir)
    settled = sorted(
        (e for e in store.values() if e.get("status") in _SETTLED and e.get("accession")),
        key=lambda e: (e.get("filing_date") or "", e["accession"]),
    )
    states = repository.load_filing_states([e["accession"] for e in settled])
    due = _due(settled, states)

    classes: Counter[str] = Counter()
    filings = announcements_written = no_content = read_failed = 0
    stopped_by = None
    stamp = now.isoformat()
    for entry in due[:MAX_FILINGS_PER_RUN]:
        six_k_map = _map_of(entry)
        announcements = classifier.classify_map(six_k_map, entry.get("form") or "")
        filing = classifier.FilingClassification(
            accession_no=entry["accession"],
            cik=entry.get("cik") or "",
            form=entry.get("form") or "",
            filing_date=entry.get("filing_date"),
            primary_document=entry.get("primary_document") or "",
            map_status=six_k_map.status,
            map_problem=six_k_map.problem,
            mapped_at=entry.get("mapped_at"),
            announcement_count=len(announcements),
            classifier_version=classifier.CLASSIFIER_VERSION,
            classified_at=stamp,
        )
        try:
            repository.save_classification(filing, announcements)
        except Exception as exc:  # noqa: BLE001 — a write failure stops this run, never the scan
            stopped_by = type(exc).__name__
            break
        filings += 1
        announcements_written += len(announcements)
        classes.update(a.class_key for a in announcements)
        no_content += six_k_map.status == document_map.STATUS_NO_CONTENT
        read_failed += six_k_map.status == document_map.STATUS_READ_FAILED

    return ClassifierStepReport(
        filings_classified=filings,
        announcements=announcements_written,
        by_class=tuple(sorted(classes.items(), key=lambda item: (-item[1], item[0]))),
        no_content=no_content,
        read_failed=read_failed,
        still_due=len(due) - filings,
        stopped_by=stopped_by,
    )
