"""Editorial Daily News v1 (design/DECISIONS.md) — persisted store of
every EditorialStory ever discovered. A separate cache file from
daily_news_store.py's daily_news_stories.json, mirroring that module's
own read-modify-write, single-authoritative-copy-per-id shape exactly —
zero change to daily_news_store.py or the issuer NewsStory it persists.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Protocol

from src.models.daily_news_models import EditorialStory, NewsMaterialityTier

_CACHE_FILENAME = "daily_news_editorial_stories.json"


class EditorialStoryPersistence(Protocol):
    """Narrow, source-neutral collaborator shape — mirrors
    daily_news_store.NewsStoryPersistence's own structural-typing seam."""

    def load_stories(self) -> dict[str, EditorialStory]: ...
    def upsert_new_stories(self, new_stories: list[EditorialStory]) -> dict[str, EditorialStory]: ...


def _cache_path(cache_dir: Path, filename: str = _CACHE_FILENAME) -> Path:
    return cache_dir / filename


def _story_from_dict(data: dict) -> EditorialStory:
    materiality_tier_raw = data.get("materiality_tier")
    return EditorialStory(
        id=data["id"], headline=data["headline"], publisher=data["publisher"],
        source_url=data["source_url"], published_at=data["published_at"], retrieved_at=data["retrieved_at"],
        excerpt=data.get("excerpt"), matched_companies=tuple(data.get("matched_companies", ())),
        matched_themes=tuple(data.get("matched_themes", ())), source_feed_id=data["source_feed_id"],
        # Materiality classification (design/DECISIONS.md) — same
        # additive, safe-default contract as daily_news_store.py's own
        # _story_from_dict.
        materiality_tier=NewsMaterialityTier(materiality_tier_raw) if materiality_tier_raw else None,
        materiality_reasons=tuple(data.get("materiality_reasons", ())),
        # Raw company recognition (design/DAILY_NEWS_IDENTIFIED_VS_
        # MATCHED_COMPANIES_DISCOVERY_2026_09_16.md) — additive,
        # safe-default: a record persisted before this field existed has
        # no "identified_companies" key, so .get(..., ()) returns an
        # empty tuple, exactly like every other optional field above.
        identified_companies=tuple(data.get("identified_companies", ())),
        # Related coverage — same additive, safe-default contract: a
        # record persisted before this field existed has no key, and
        # None is exactly right for it (it was a survivor).
        duplicate_of_story_id=data.get("duplicate_of_story_id"),
        # Excerpt origin and field note — same additive, safe-default
        # contract: absent for a record stored before these fields
        # existed.
        excerpt_origin=data.get("excerpt_origin"),
        field_note=data.get("field_note"),
    )


#: The same statuses as editorial_stories.status (Postgres schema V35).
#: A record whose "status" is suppressed stays in the file but is never
#: loaded; a record with no "status" key was stored before the field
#: existed and is published.
STATUS_SUPPRESSED = "suppressed"


def _read_records(cache_dir: Path, filename: str = _CACHE_FILENAME) -> dict[str, dict]:
    path = _cache_path(cache_dir, filename)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return raw


def _write_records(cache_dir: Path, records: dict[str, dict], filename: str = _CACHE_FILENAME) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    _cache_path(cache_dir, filename).write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def load_stories(cache_dir: Path, filename: str = _CACHE_FILENAME) -> dict[str, EditorialStory]:
    """Every stored story that is not suppressed."""
    return {
        story_id: _story_from_dict(data)
        for story_id, data in _read_records(cache_dir, filename).items()
        if data.get("status") != STATUS_SUPPRESSED
    }


def save_stories(cache_dir: Path, stories: dict[str, EditorialStory], filename: str = _CACHE_FILENAME) -> None:
    """Writes `stories`, keeping every suppressed record already in the
    file: suppression hides a story, it never deletes it."""
    records = {
        story_id: data for story_id, data in _read_records(cache_dir, filename).items()
        if data.get("status") == STATUS_SUPPRESSED
    }
    records.update({story_id: asdict(story) for story_id, story in stories.items()})
    _write_records(cache_dir, records, filename)


def upsert_new_stories(
    cache_dir: Path, new_stories: list[EditorialStory], filename: str = _CACHE_FILENAME,
) -> dict[str, EditorialStory]:
    """Adds any id not already present, suppressed ones included; leaves
    an existing entry untouched — mirrors daily_news_store.
    upsert_new_stories' own contract exactly. Returns the stories that
    are not suppressed, as load_stories() does."""
    records = _read_records(cache_dir, filename)
    changed = False
    for story in new_stories:
        if story.id not in records:
            records[story.id] = asdict(story)
            changed = True
    if changed:
        _write_records(cache_dir, records, filename)
    return load_stories(cache_dir, filename)


def suppress_story(cache_dir: Path, story_id: str, filename: str = _CACHE_FILENAME) -> bool:
    """Marks one stored story suppressed. False when there is no such
    story or it is already suppressed. The record is kept."""
    records = _read_records(cache_dir, filename)
    record = records.get(story_id)
    if record is None or record.get("status") == STATUS_SUPPRESSED:
        return False
    record["status"] = STATUS_SUPPRESSED
    _write_records(cache_dir, records, filename)
    return True
