"""Browser smoke test only (tests/test_browser_style_smoke.py).

Python imports `sitecustomize` at startup from any directory on
PYTHONPATH. The smoke test puts this directory there for the Streamlit
server it starts, and sets EEVA_BROWSER_SMOKE_STUB_AUTH=1, so the server
sees a signed-in test user without Google. Nothing else ever puts this
directory on the path, and without the flag this file does nothing.
"""
import os

if os.environ.get("EEVA_BROWSER_SMOKE_STUB_AUTH") == "1":
    import streamlit.user_info as _user_info

    _user_info._get_user_info = lambda: {
        "is_logged_in": True, "email": "browser-smoke@example.test", "name": "Browser Smoke",
    }
