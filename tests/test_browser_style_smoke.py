"""The stylesheet is applied in a real browser, on every main page.

Why this exists: PR 187 sent assets/styles.css through st.html instead
of st.markdown, and production rendered with no styles at all (reverted
in PR 188; design/DECISIONS.md 2026-12-19). Every AppTest still passed,
because AppTest sees only what Python sends, never what the browser does
with it. Here the browser did: st.html sanitizes with DOMPurify, whose
SAFE_FOR_XML check deletes an element whose text contains "<" followed
by a letter, "/" or "!", and the stylesheet's comments name HTML tags.

What it checks, per page (Today at "/" and "/dashboard", Feed, Coverage,
a Company page): our rules are in document.styleSheets, the theme tokens
are set on :root, and two properties only assets/styles.css sets differ
from what Streamlit gives without it (the sidebar is 248 px wide, the
page title is weight 600). It also proves the check can fail: with our
<style> removed from the page, the same check reports it missing.

Run it (one command, after `pip install playwright` and
`playwright install chromium`):

    python -m pytest tests/test_browser_style_smoke.py

It starts `streamlit run serve.py` (the production entry point) on a
free port with an empty SQLite store and a stub signed-in user. It is
skipped, with the reason, when Playwright or a browser is missing.
Optional environment variables:
  EEVA_BROWSER_EXECUTABLE   a Chromium binary, if Playwright's own is not installed
  EEVA_BROWSER_SMOKE_URL    check an already running server instead
  EEVA_BROWSER_SMOKE_SHOTS  a directory to save one screenshot per page
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed (pip install playwright)")

REPO_ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = Path(__file__).resolve().parent / "browser_harness"

PAGES = {
    "today": "/",
    "today_direct": "/dashboard",
    "feed": "/daily-news",
    "coverage": "/coverage",
    "company": "/company?issuer=edgar:NVDA",
}

# Read in the page. Nothing here is a colour: only whether our rules
# arrived, and two sizes our stylesheet sets.
_CHECK = """() => {
  let ourRules = 0;
  for (const sheet of document.styleSheets) {
    let rules = [];
    try { rules = [...sheet.cssRules]; } catch (e) { continue; }
    ourRules += rules.filter(r => (r.selectorText || '').includes('.er-')).length;
  }
  const sidebar = document.querySelector('[data-testid="stSidebar"]');
  const title = document.querySelector('.er-page-title');
  return {
    our_rules: ourRules,
    root_bg_token: getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(),
    sidebar_width: sidebar ? getComputedStyle(sidebar).width : null,
    title_weight: title ? getComputedStyle(title).fontWeight : null,
  };
}"""

_REMOVE_OUR_STYLE = """() => {
  for (const s of [...document.querySelectorAll('style')]) {
    if ((s.textContent || '').includes('.er-page-title')) s.remove();
  }
}"""


def _problems(found: dict) -> list[str]:
    problems = []
    if found["our_rules"] < 100:
        problems.append(f"only {found['our_rules']} .er- rules in document.styleSheets")
    if not found["root_bg_token"]:
        problems.append("the --bg theme token is not set on :root")
    if found["sidebar_width"] != "248px":
        problems.append(f"sidebar width is {found['sidebar_width']}, the stylesheet sets 248px")
    if found["title_weight"] is not None and found["title_weight"] != "600":
        problems.append(f"page title weight is {found['title_weight']}, the stylesheet sets 600")
    return problems


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_healthy(url: str, deadline_s: float, proc: subprocess.Popen | None) -> None:
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError("the Streamlit server exited during start-up")
        try:
            with urllib.request.urlopen(url + "/_stcore/health", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.25)
    raise TimeoutError("the Streamlit server did not become healthy")


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    given = os.environ.get("EEVA_BROWSER_SMOKE_URL", "").rstrip("/")
    if given:
        _wait_healthy(given, 30, None)
        yield given
        return
    state = tmp_path_factory.mktemp("browser-smoke")
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(HARNESS_DIR), str(REPO_ROOT)]),
        "EEVA_BROWSER_SMOKE_STUB_AUTH": "1",
        "EDGE_DB_BACKEND": "sqlite",
        "EDGE_STATE_DB_PATH": str(state / "state.db"),
    }
    env.pop("EDGE_PRIVATE_BETA_ALLOWED_EMAILS", None)
    env.pop("EDGE_STATE_DB_URL", None)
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


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        try:
            launched = playwright.chromium.launch()
        except Exception:  # noqa: BLE001 — Playwright's own browser is not installed
            executable = os.environ.get("EEVA_BROWSER_EXECUTABLE")
            if not executable:
                pytest.skip("no Chromium for Playwright: run `playwright install chromium` or set EEVA_BROWSER_EXECUTABLE")
            launched = playwright.chromium.launch(executable_path=executable)
        yield launched
        launched.close()


def _open(browser, url: str):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.goto(url)
    page.wait_for_selector('[data-testid="stSidebar"]', timeout=60_000)
    page.wait_for_selector('[data-testid="stApp"][data-test-script-state="notRunning"]', timeout=60_000)
    page.wait_for_timeout(500)
    return page


@pytest.mark.parametrize("name", sorted(PAGES))
def test_the_stylesheet_is_applied(browser, base_url, name):
    page = _open(browser, base_url + PAGES[name])
    try:
        found = page.evaluate(_CHECK)
        shots = os.environ.get("EEVA_BROWSER_SMOKE_SHOTS")
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(shots) / f"{name}.png"))
    finally:
        page.close()
    assert _problems(found) == [], found


def test_the_check_fails_when_the_stylesheet_is_missing(browser, base_url):
    """The same check, after removing our <style> from a page that had
    it: it must report the stylesheet missing (so a pass above means
    something)."""
    page = _open(browser, base_url + PAGES["today"])
    try:
        assert _problems(page.evaluate(_CHECK)) == []
        page.evaluate(_REMOVE_OUR_STYLE)
        page.wait_for_timeout(200)
        problems = _problems(page.evaluate(_CHECK))
    finally:
        page.close()
    assert any(".er- rules" in p for p in problems), problems
    assert any("sidebar width" in p for p in problems), problems
