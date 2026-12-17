"""scripts/repair_issuer_story_tiers.py against a real schema: the dry run
writes nothing, --apply writes exactly the planned tiers with an audit
row and reads them back, --downgrades-only leaves promotions alone, and a
second run is a no-op.

Skips (never fails) unless the disposable Postgres container is running;
see tests/_postgres_test_support.py.
"""
from __future__ import annotations

import pytest

from scripts import repair_issuer_story_tiers as repair
from tests._postgres_test_support import pg_isolated_dsn  # noqa: F401 — pytest fixture

_CAPACITY_COPY = "SK hynix said HBM capacity will expand 50% as AI memory demand grows."
_STORIES = (
    # (id, headline, excerpt, stored tier, stored reasons)
    ("iedm", "‘Memory performance is AI performance’: SK hynix presents vision for integrated AI memory "
     "platform in IEDM 2026 plenary keynote", _CAPACITY_COPY, "High Signal", '["quantified_change:capacity"]'),
    ("capped", "SK hynix Expands Collaboration With Partners", _CAPACITY_COPY, "High Signal",
     '["quantified_change:capacity"]'),
    ("results", "SK hynix Announces 3Q26 Financial Results", None, "High Signal",
     '["formal_earnings_materials:financial results"]'),
    ("promoted", "SK hynix Reports Third-Quarter Results and Raises 2026 Guidance", None, "Background",
     '["off_taxonomy_no_anchor"]'),
)


def _connect(dsn):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(dsn, row_factory=dict_row)


@pytest.fixture
def tier_dsn(pg_isolated_dsn, monkeypatch):  # noqa: F811
    from src.data_access.postgres_state_db import schema as postgres_schema

    with _connect(pg_isolated_dsn) as conn:
        postgres_schema.migrate(conn)
        for story_id, headline, excerpt, tier, reasons in _STORIES:
            conn.execute(
                """
                INSERT INTO daily_news_stories (
                    id, company_name, ticker, headline, status, version, created_at, updated_at,
                    materiality_tier, materiality_reasons
                ) VALUES (%s, 'SK Hynix', '000660', %s, 'Published', 2, '2026-12-15', '2026-12-15', %s, %s)
                """,
                (story_id, headline, tier, reasons),
            )
            conn.execute(
                """
                INSERT INTO daily_news_sources (
                    story_id, publisher, source_class, url, title, published_at, retrieved_at,
                    original_language, excerpt_original
                ) VALUES (%s, 'SK Hynix', 'Official company source', %s, %s, '2026-12-15', '2026-12-15',
                          'English', %s)
                """,
                # url is unique (idx_daily_news_sources_url).
                (story_id, f"https://news.skhynix.com/en/{story_id}", headline, excerpt),
            )
        conn.commit()

    class _S:
        state_db_url = pg_isolated_dsn

    monkeypatch.setattr(repair, "get_settings", lambda: _S())
    return pg_isolated_dsn


def _stories(dsn):
    with _connect(dsn) as conn:
        return {
            r["id"]: r for r in conn.execute(
                "SELECT id, materiality_tier, materiality_reasons, version FROM daily_news_stories"
            ).fetchall()
        }


def _audit(dsn):
    with _connect(dsn) as conn:
        return conn.execute(
            "SELECT story_id, status, detail FROM daily_news_state_transitions ORDER BY id"
        ).fetchall()


def test_the_dry_run_writes_nothing(tier_dsn, capsys):
    before = _stories(tier_dsn)
    assert repair.main([]) == 0
    assert _stories(tier_dsn) == before
    assert _audit(tier_dsn) == []
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert "[High -> Background]" in out and "[High -> Early]" in out and "[Background -> High]" in out


def test_apply_writes_the_planned_tiers_with_an_audit_row_and_reads_them_back(tier_dsn, capsys):
    assert repair.main(["--apply"]) == 0
    after = _stories(tier_dsn)
    assert after["iedm"]["materiality_tier"] == "Background"
    assert after["iedm"]["materiality_reasons"] == '["timely_disclosure_routine:event_appearance"]'
    assert after["capped"]["materiality_tier"] == "Watchlist"
    assert after["capped"]["materiality_reasons"].startswith('["excerpt_only_capped:quantified_change:capacity"')
    assert after["promoted"]["materiality_tier"] == "High Signal"
    # Untouched: already agrees with the rules.
    assert (after["results"]["materiality_tier"], after["results"]["version"]) == ("High Signal", 2)
    assert {after[i]["version"] for i in ("iedm", "capped", "promoted")} == {3}
    audit = {row["story_id"]: row for row in _audit(tier_dsn)}
    assert set(audit) == {"iedm", "capped", "promoted"}
    assert audit["iedm"]["status"] == "Published"
    assert audit["iedm"]["detail"] == (
        f'{repair.REPAIR_TAG}:High Signal->Background:["quantified_change:capacity"]'
    )
    out = capsys.readouterr().out
    assert "committed: 3 stories" in out
    assert "rows read back: 3 of 3   mismatched: 0   audit rows: 3" in out


def test_a_second_apply_is_a_no_op(tier_dsn, capsys):
    assert repair.main(["--apply"]) == 0
    first = _stories(tier_dsn)
    assert repair.main(["--apply"]) == 0
    assert _stories(tier_dsn) == first
    assert len(_audit(tier_dsn)) == 3
    assert "nothing to write." in capsys.readouterr().out


def test_downgrades_only_leaves_promotions_alone(tier_dsn):
    assert repair.main(["--apply", "--downgrades-only"]) == 0
    after = _stories(tier_dsn)
    assert after["promoted"]["materiality_tier"] == "Background"
    assert after["iedm"]["materiality_tier"] == "Background"
    assert after["capped"]["materiality_tier"] == "Watchlist"


def test_a_row_changed_since_it_was_read_aborts_the_whole_run(tier_dsn, monkeypatch, capsys):
    real_plan = repair.plan

    def _plan_then_concurrent_write(rows, *args, **kwargs):
        planned = real_plan(rows, *args, **kwargs)
        with _connect(tier_dsn) as other:
            other.execute("UPDATE daily_news_stories SET version = version + 1 WHERE id = 'capped'")
            other.commit()
        return planned

    monkeypatch.setattr(repair, "plan", _plan_then_concurrent_write)
    assert repair.main(["--apply"]) == 1
    after = _stories(tier_dsn)
    assert after["iedm"]["materiality_tier"] == "High Signal"
    assert _audit(tier_dsn) == []
    assert "changed since it was read" in capsys.readouterr().err
