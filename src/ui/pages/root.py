"""The root path: Today, drawn at "/" itself.

Something must own "/". Streamlit picks the page marked ``default=True``
and, if no page is marked, silently promotes the first one in the list
and mutates its ``_default`` (streamlit/commands/navigation.py). There is
no such thing as "no default page".

That matters because ``Page.url_path`` is ``"" if self._default else
self._url_path`` (streamlit/navigation/page.py). The default page has no
public URL of its own: it drops out of the routing table, and every
``st.page_link`` pointing at it renders ``href=""``, which resolves to
whatever page the reader is already on. Dashboard briefly held that role
and paid all three prices: ``/dashboard`` answered with a "Page not
found" toast, and the sidebar's own Dashboard link and the wordmark
became inert.

So the default page is this one, a route nothing links to, and Dashboard
stays an ordinary page with a real ``url_path`` of "dashboard",
reachable by URL and linkable from the sidebar.

Until 2026-12-19 this page redirected: ``st.switch_page`` to Dashboard,
so every launch ran the app script twice and the browser rebuilt the
page between the two runs (about 0.6 s of each launch, measured locally:
launch speed pass, design/DECISIONS.md 2026-12-19). Now it renders
Today in place, under Today's own chrome (app.py passes nav key
"dashboard", so the rail marks Today active). The address bar stays "/"
on launch; the sidebar's Today link and the wordmark still point at
"/dashboard", which renders the same page.
"""
from __future__ import annotations


def render() -> None:
    """Today, exactly as /dashboard renders it."""
    from src.ui.pages import dashboard

    dashboard.render()
