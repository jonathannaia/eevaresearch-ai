"""Coverage in a real browser, as a signed-in non-admin: Taiwan is a market
whose companies are all "Being added", with no last-scan line
(design/DECISIONS.md, 2027-01-02 "Taiwan on Coverage as a planned market").

The style smoke test starts its server with an empty store, where the
customer view correctly says "Coverage is temporarily unavailable" and
never reaches the markets. This one seeds a SQLite store with one healthy
measured row per seed issuer first, so the page draws every market.

Run it the same way (skipped, with the reason, without Playwright or a
browser):

    python -m pytest tests/test_browser_coverage_taiwan_smoke.py

EEVA_BROWSER_EXECUTABLE and EEVA_BROWSER_SMOKE_SHOTS work as in
tests/test_browser_style_smoke.py.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api", reason="Playwright is not installed (pip install playwright)")

from tests.test_browser_style_smoke import (  # noqa: E402 — after the skip
    HARNESS_DIR,
    REPO_ROOT,
    _free_port,
    _open,
    _wait_healthy,
    browser,  # noqa: F401 — the shared Chromium fixture
)

from src.config.issuer_registry import SEED_ISSUERS  # noqa: E402
from src.config.taiwan_issuers import PLANNED_TAIWAN_ISSUERS  # noqa: E402
from src.data_access.state_db import connection, schema  # noqa: E402
from src.data_access.state_db.coverage_status_repository import (  # noqa: E402
    InstrumentLaneCoverage,
    upsert_coverage_status,
)


def _seed(db_path: Path) -> None:
    recent = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    conn = connection.connect(db_path)
    try:
        schema.migrate(conn)
        with connection.transaction(conn):
            for issuer in SEED_ISSUERS:
                upsert_coverage_status(conn, InstrumentLaneCoverage(
                    issuer_id=issuer.issuer_id, lane=issuer.issuer_id.split(":", 1)[0], expected=True,
                    coverage_state="Covered", last_attempt_at=recent, last_success_at=recent,
                    last_no_data_at=None, last_item_at=None, last_material_item_at=None,
                    consecutive_empty_runs=0, consecutive_failures=0, failure_class=None,
                    blocking_reason="", updated_at=recent,
                ))
    finally:
        conn.close()


@pytest.fixture(scope="module")
def seeded_url(tmp_path_factory):
    state = tmp_path_factory.mktemp("browser-coverage-taiwan")
    _seed(state / "state.db")
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(HARNESS_DIR), str(REPO_ROOT)]),
        "EEVA_BROWSER_SMOKE_STUB_AUTH": "1",  # signed in, and not an admin
        "EDGE_DB_BACKEND": "sqlite",
        "EDGE_STATE_DB_PATH": str(state / "state.db"),
    }
    for name in ("EDGE_PRIVATE_BETA_ALLOWED_EMAILS", "EDGE_STATE_DB_URL", "EEVA_ADMIN_EMAILS"):
        env.pop(name, None)
    log = open(state / "server.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "serve.py", "--server.address", "127.0.0.1",
         "--server.port", str(port), "--server.headless", "true", "--browser.gatherUsageStats", "false"],
        cwd=REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        _wait_healthy(f"http://127.0.0.1:{port}", 90, proc)
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


def test_a_non_admin_sees_taiwan_being_added(browser, seeded_url):  # noqa: F811
    page = _open(browser, seeded_url + "/coverage")
    try:
        page.wait_for_selector("text=Taiwan", timeout=60_000)
        text = page.inner_text('[data-testid="stMain"]')
        shots = os.environ.get("EEVA_BROWSER_SMOKE_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            page.get_by_text("Filings from TWSE and TPEx").scroll_into_view_if_needed()
            page.screenshot(path=str(Path(shots) / "coverage-taiwan.png"))
    finally:
        page.close()

    assert "Coverage is temporarily unavailable." not in text
    count = len(PLANNED_TAIWAN_ISSUERS)
    assert f"Filings from TWSE and TPEx · {count} companies" in text
    assert f"0 live · {count} being added" in text
    # The three filing sources keep their line; Taiwan has none.
    for source in ("SEC EDGAR", "OpenDART", "EDINET"):
        assert f"{source} — last successful scan" in text
    assert "TWSE and TPEx — last successful scan" not in text
    # Admin-only detail never reaches a customer.
    for internal in ("Planned: Taiwan", "Source enabled", "Market history", "Verified against", "Discovery queue"):
        assert internal not in text, internal
