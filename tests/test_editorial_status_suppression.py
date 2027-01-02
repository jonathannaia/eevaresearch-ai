"""Editorial story status (2026-12-18): a suppressed story is kept but
never loaded, in the JSON cache and in Postgres (schema V35) alike."""
from __future__ import annotations

import datetime
import json

from src.data_access.daily_news import editorial_story_store
from src.data_access.postgres_state_db import editorial_story_repository, schema as postgres_schema
from src.models.daily_news_models import EditorialStory

from tests._postgres_test_support import pg_conn, pg_isolated_connection  # noqa: F401


def _story(story_id: str, **overrides) -> EditorialStory:
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    defaults = dict(
        id=story_id, headline=f"headline {story_id}", publisher="PR Newswire",
        source_url=f"https://www.prnewswire.com/{story_id}.html", published_at=now, retrieved_at=now,
        excerpt=None, matched_companies=("NVIDIA",), matched_themes=(), source_feed_id="prnewswire-rss",
    )
    defaults.update(overrides)
    return EditorialStory(**defaults)


# --- JSON cache ----------------------------------------------------------

def test_a_suppressed_story_is_not_loaded_but_stays_in_the_file(tmp_path):
    editorial_story_store.upsert_new_stories(tmp_path, [_story("a"), _story("b")])
    assert editorial_story_store.suppress_story(tmp_path, "a") is True
    assert set(editorial_story_store.load_stories(tmp_path)) == {"b"}
    raw = json.loads((tmp_path / "daily_news_editorial_stories.json").read_text(encoding="utf-8"))
    assert raw["a"]["status"] == "suppressed"
    assert raw["a"]["headline"] == "headline a"


def test_suppressing_twice_or_an_unknown_story_changes_nothing(tmp_path):
    editorial_story_store.upsert_new_stories(tmp_path, [_story("a")])
    assert editorial_story_store.suppress_story(tmp_path, "a") is True
    assert editorial_story_store.suppress_story(tmp_path, "a") is False
    assert editorial_story_store.suppress_story(tmp_path, "missing") is False


def test_a_later_upsert_neither_drops_nor_revives_a_suppressed_story(tmp_path):
    editorial_story_store.upsert_new_stories(tmp_path, [_story("a")])
    editorial_story_store.suppress_story(tmp_path, "a")
    result = editorial_story_store.upsert_new_stories(tmp_path, [_story("a"), _story("c")])
    assert set(result) == {"c"}
    raw = json.loads((tmp_path / "daily_news_editorial_stories.json").read_text(encoding="utf-8"))
    assert set(raw) == {"a", "c"} and raw["a"]["status"] == "suppressed"


def test_save_stories_keeps_suppressed_records(tmp_path):
    editorial_story_store.upsert_new_stories(tmp_path, [_story("a"), _story("b")])
    editorial_story_store.suppress_story(tmp_path, "a")
    editorial_story_store.save_stories(tmp_path, editorial_story_store.load_stories(tmp_path))
    raw = json.loads((tmp_path / "daily_news_editorial_stories.json").read_text(encoding="utf-8"))
    assert set(raw) == {"a", "b"}


def test_a_record_without_status_is_published(tmp_path):
    (tmp_path / "daily_news_editorial_stories.json").write_text(json.dumps({
        "old": {
            "id": "old", "headline": "h", "publisher": "p", "source_url": "https://x.test/1",
            "published_at": "2026-12-18T00:00:00+00:00", "retrieved_at": "2026-12-18T00:00:00+00:00",
            "source_feed_id": "f",
        },
    }), encoding="utf-8")
    assert set(editorial_story_store.load_stories(tmp_path)) == {"old"}


# --- Postgres (skips without the disposable container) -------------------

def test_schema_v35_adds_the_status_columns():
    # At least 35: later migrations (V36, FPI F2) add other tables.
    assert postgres_schema.CURRENT_SCHEMA_VERSION >= 35
    statements = dict(postgres_schema._MIGRATIONS)[35]
    joined = " ".join(statements)
    assert "editorial_stories ADD COLUMN status TEXT NOT NULL DEFAULT 'published'" in joined
    assert "editorial_story_revisions ADD COLUMN old_status" in joined
    assert "editorial_story_revisions ADD COLUMN new_status" in joined


def test_postgres_never_loads_a_suppressed_story(pg_conn):
    editorial_story_repository.upsert_new_stories(pg_conn, [_story("a"), _story("b")])
    pg_conn.execute("UPDATE editorial_stories SET status = 'suppressed' WHERE id = 'a'")
    pg_conn.commit()
    assert set(editorial_story_repository.load_stories(pg_conn)) == {"b"}
    assert pg_conn.execute("SELECT count(*) AS n FROM editorial_stories").fetchone()["n"] == 2


def test_postgres_related_coverage_skips_a_suppressed_duplicate(pg_conn):
    editorial_story_repository.upsert_new_stories(pg_conn, [
        _story("survivor"), _story("dup1", duplicate_of_story_id="survivor"),
        _story("dup2", duplicate_of_story_id="survivor"),
    ])
    pg_conn.execute("UPDATE editorial_stories SET status = 'suppressed' WHERE id = 'dup1'")
    pg_conn.commit()
    related = editorial_story_repository.load_related_coverage(pg_conn, "survivor")
    assert [s.id for s in related] == ["dup2"]


def test_postgres_a_suppressed_story_is_not_inserted_again(pg_conn):
    editorial_story_repository.upsert_new_stories(pg_conn, [_story("a")])
    pg_conn.execute("UPDATE editorial_stories SET status = 'suppressed' WHERE id = 'a'")
    pg_conn.commit()
    assert editorial_story_repository.upsert_new_stories(pg_conn, [_story("a")]) == {}
    assert pg_conn.execute("SELECT status FROM editorial_stories WHERE id = 'a'").fetchone()["status"] == "suppressed"
