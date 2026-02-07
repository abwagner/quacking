"""Page components for the Feud GUI.

Importing this package registers all @ui.page routes with NiceGUI.
"""

from feud.gui_next.pages.approvals import approvals_page
from feud.gui_next.pages.dashboard import dashboard_page
from feud.gui_next.pages.escalations import escalations_page
from feud.gui_next.pages.history import history_page
from feud.gui_next.pages.metrics import metrics_page
from feud.gui_next.pages.projects import projects_page
from feud.gui_next.pages.worktree import worktree_page

__all__ = [
    "approvals_page",
    "dashboard_page",
    "escalations_page",
    "history_page",
    "metrics_page",
    "projects_page",
    "worktree_page",
]
