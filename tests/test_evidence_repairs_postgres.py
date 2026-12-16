"""The two evidence repairs (design/EVIDENCE_RULES.md G-C1, G-C2)
against a real schema: dry run writes nothing, --apply writes exactly
the planned text, a second run is a no-op.

Skips (never fails) unless the disposable Postgres container is running;
see tests/_postgres_test_support.py.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from scripts import create_theme
from scripts import repair_theme_evidence_wording as wording
from scripts import repair_translated_filing_quotes as quotes
from src.models.daily_news_models import EXCERPT_ORIGIN_MACHINE_TRANSLATION
from src.models.theme_research import ThemeVisibility
from tests._postgres_test_support import pg_isolated_dsn  # noqa: F401 — pytest fixture

NOTE_ONLY = "Investment as filed: ₩214,700,000,000."
NOTE_AND_TEXT = "Contract value as filed: ₩27,361,420,800. Term: 2026-12-08 to 2028-12-31. 1. Details of the Sales"
EDINET_TEXT = "Class of Stock: Common Stock 1 [Acquisition Status]"


def _settings(monkeypatch, module, dsn):
    class _S:
        state_db_url = dsn

    monkeypatch.setattr(module, "get_settings", lambda: _S())


def _connect(dsn):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(dsn, row_factory=dict_row)


# --- repair_translated_filing_quotes --------------------------------------

@pytest.fixture
def quote_dsn(pg_isolated_dsn, monkeypatch):  # noqa: F811
    from src.data_access.postgres_state_db import schema as postgres_schema

    rows = (
        ("dart-note", "filing-opendart", NOTE_ONLY),
        ("dart-both", "filing-opendart", NOTE_AND_TEXT),
        ("edinet", "filing-edinet", EDINET_TEXT),
        ("edgar", "filing-sec-edgar", "On November 22, 2026, the Board met."),
    )
    with _connect(pg_isolated_dsn) as conn:
        postgres_schema.migrate(conn)
        for story_id, feed, excerpt in rows:
            conn.execute(
                """
                INSERT INTO editorial_stories (
                    id, headline, publisher, source_url, published_at, retrieved_at, excerpt,
                    matched_companies_json, matched_themes_json, source_feed_id,
                    materiality_tier, materiality_reasons
                ) VALUES (%s, 'h', 'p', %s, '2026-12-15', '2026-12-15', %s,
                          '[]', '[]', %s, 'Early', '[]')
                """,
                # source_url is unique (idx_editorial_stories_url).
                (story_id, f"https://example.com/{story_id}", excerpt, feed),
            )
        conn.commit()
    _settings(monkeypatch, quotes, pg_isolated_dsn)
    return pg_isolated_dsn


def _story(dsn, story_id):
    with _connect(dsn) as conn:
        return conn.execute("SELECT * FROM editorial_stories WHERE id = %s", (story_id,)).fetchone()


def test_the_quote_repair_dry_run_writes_nothing(quote_dsn, capsys):
    assert quotes.main(["--dry-run"]) == 0
    assert _story(quote_dsn, "dart-note")["excerpt"] == NOTE_ONLY
    assert "DRY RUN" in capsys.readouterr().out


def test_the_quote_repair_moves_the_note_and_records_the_old_text(quote_dsn):
    assert quotes.main(["--apply"]) == 0
    note_only = _story(quote_dsn, "dart-note")
    assert (note_only["excerpt"], note_only["field_note"], note_only["excerpt_origin"]) == (None, NOTE_ONLY, None)
    both = _story(quote_dsn, "dart-both")
    assert both["excerpt"] == "1. Details of the Sales"
    assert both["field_note"] == "Contract value as filed: ₩27,361,420,800. Term: 2026-12-08 to 2028-12-31."
    assert both["excerpt_origin"] == EXCERPT_ORIGIN_MACHINE_TRANSLATION
    edinet = _story(quote_dsn, "edinet")
    assert (edinet["excerpt"], edinet["excerpt_origin"]) == (EDINET_TEXT, EXCERPT_ORIGIN_MACHINE_TRANSLATION)
    assert _story(quote_dsn, "edgar")["excerpt_origin"] is None
    with _connect(quote_dsn) as conn:
        revisions = conn.execute(
            "SELECT story_id, old_excerpt, old_field_note FROM editorial_story_revisions "
            "WHERE reason = %s ORDER BY story_id", (quotes.REPAIR_REASON,),
        ).fetchall()
    assert [(r["story_id"], r["old_excerpt"], r["old_field_note"]) for r in revisions] == [
        ("dart-both", NOTE_AND_TEXT, None), ("dart-note", NOTE_ONLY, None), ("edinet", EDINET_TEXT, None),
    ]
    assert quotes.main(["--apply"]) == 0  # second run: every row already has an origin or a note
    with _connect(quote_dsn) as conn:
        assert conn.execute(
            "SELECT count(*) n FROM editorial_story_revisions WHERE reason = %s", (quotes.REPAIR_REASON,)
        ).fetchone()["n"] == 3


# --- repair_theme_evidence_wording ----------------------------------------

def _undo(text: str | None) -> str | None:
    """The authored text as it was published, before the rewrites."""
    if text is None:
        return None
    for _table, _column, old, new in wording.REWRITES:
        text = text.replace(new, old)
    return text


@pytest.fixture
def theme_dsn(pg_isolated_dsn, monkeypatch):  # noqa: F811
    from src.data_access.postgres_state_db import schema as postgres_schema
    from src.data_access.postgres_state_db import theme_repository as pg_themes

    theme, evidence, company_map = create_theme.build_authored_theme(enable_authoring=True)
    theme = replace(
        theme, visibility=ThemeVisibility.PUBLISHED, what_to_watch_next=_undo(theme.what_to_watch_next),
    )
    with _connect(pg_isolated_dsn) as conn:
        postgres_schema.migrate(conn)
        pg_themes.insert_theme(conn, theme)
        for item in evidence:
            pg_themes.insert_theme_evidence_item(
                conn, replace(item, fact=_undo(item.fact), relevance=_undo(item.relevance)),
            )
        for entry in company_map:
            pg_themes.insert_theme_company_map_entry(conn, replace(entry, note=_undo(entry.note)))
        conn.commit()
    _settings(monkeypatch, wording, pg_isolated_dsn)
    return pg_isolated_dsn, theme, evidence, company_map


def test_the_wording_repair_dry_run_writes_nothing(theme_dsn, capsys):
    dsn, theme, _evidence, _map = theme_dsn
    assert wording.main(["--dry-run"]) == 0
    assert "rows to change: 16" in capsys.readouterr().out
    with _connect(dsn) as conn:
        assert '"' in conn.execute(
            "SELECT string_agg(fact, ' ') AS facts FROM theme_evidence_items"
        ).fetchone()["facts"]


def test_the_wording_repair_writes_the_authored_text(theme_dsn):
    dsn, theme, evidence, company_map = theme_dsn
    assert wording.main(["--apply"]) == 0
    with _connect(dsn) as conn:
        facts = {r["id"]: (r["fact"], r["relevance"]) for r in conn.execute(
            "SELECT id, fact, relevance FROM theme_evidence_items"
        ).fetchall()}
        notes = {r["id"]: r["note"] for r in conn.execute("SELECT id, note FROM theme_company_map_entries").fetchall()}
        watch = conn.execute(
            "SELECT what_to_watch_next FROM research_themes WHERE id = %s", (theme.id,)
        ).fetchone()["what_to_watch_next"]
    assert facts == {item.id: (item.fact, item.relevance) for item in evidence}
    assert notes == {entry.id: entry.note for entry in company_map}
    assert watch == create_theme._THEME_WHAT_TO_WATCH_NEXT
    assert wording.main(["--apply"]) == 0  # second run: nothing left to change
