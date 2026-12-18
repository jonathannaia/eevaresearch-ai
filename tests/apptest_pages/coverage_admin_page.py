"""Coverage page as an admin sees it: is_admin() patched true for this
page only (the sidebar's own check is left alone)."""
from unittest.mock import patch

from src.ui.pages import coverage
from src.ui.ui import with_chrome

with patch("src.ui.pages.coverage.is_admin", return_value=True):
    with_chrome(coverage.render, "coverage")()
