"""Production entry point: `streamlit run serve.py` (scripts/render_start.sh).

The app itself is still app.py, unchanged as a Streamlit script. This
file wraps it in st.App (Streamlit's own ASGI app, public since 1.5x) for
two things a plain `streamlit run app.py` has no hook for (launch speed
pass, design/DECISIONS.md 2026-12-19):

  * a lifespan that starts Today's warm-up at boot
    (src/ui/today_warmup.py): the page modules are imported and the
    shared reads are built before the first visitor, not by them;
  * /healthz: 503 until the first warm-up build was attempted (at most
    60 s), then 200. Not used by Render until it is set as the service's
    health check path (a dashboard setting; this PR only recommends it).

Everything else (routes, auth, static files, config.toml, secrets.toml)
is Streamlit's own, exactly as in `streamlit run app.py`, which still
works and still warms up, from the first page run instead of from boot.
"""
from __future__ import annotations

import time
from contextlib import asynccontextmanager

import streamlit as st
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

_BOOT = {"at": time.monotonic()}


@asynccontextmanager
async def _lifespan(_app):
    from src.config.settings import get_settings
    from src.ui import today_warmup

    _BOOT["at"] = time.monotonic()
    try:
        today_warmup.start(get_settings())
    except Exception:  # noqa: BLE001 — a warm-up that cannot start must never stop the app
        print("[warmup] Today warm-up did not start; pages read the stores directly.", flush=True)
    yield
    today_warmup.warmer().stop()


async def _healthz(_request: Request) -> PlainTextResponse:
    from src.ui import today_warmup

    if today_warmup.ready(_BOOT["at"]):
        return PlainTextResponse("ok")
    return PlainTextResponse("warming", status_code=503)


app = st.App("app.py", lifespan=_lifespan, routes=[Route("/healthz", _healthz)])
