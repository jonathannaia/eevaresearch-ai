import streamlit as st

from src.ui.pages import daily_news
from src.ui.ui import with_chrome

# UI redesign item 2: the Feed now opens in its Compact table view. The
# card-level contracts these suites pin (approved card fields, source-type
# labels, translation control, historical badge, grouped-pair anatomy)
# all still hold — in the Cards view, which still draws exactly those
# cards. So this harness opens in Cards unless a test asks for a view
# itself; tests/test_feed_compact_view.py covers the Compact table using
# tests/apptest_pages/feed_compact_page.py.
if "view" not in st.query_params:
    st.query_params["view"] = "cards"

with_chrome(daily_news.render, "daily_news")()
