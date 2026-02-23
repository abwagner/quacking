"""Page components for the Quacking GUI.

Importing this package registers all @ui.page routes with NiceGUI.
"""

from quacking.gui_next.pages.approvals import approvals_page
from quacking.gui_next.pages.dashboard import dashboard_page
from quacking.gui_next.pages.escalations import escalations_page
from quacking.gui_next.pages.history import history_page
from quacking.gui_next.pages.metrics import metrics_page
from quacking.gui_next.pages.project_detail import project_detail_page
from quacking.gui_next.pages.projects import projects_page
from quacking.gui_next.pages.worktree import worktree_page

__all__ = [
    "approvals_page",
    "dashboard_page",
    "escalations_page",
    "history_page",
    "metrics_page",
    "project_detail_page",
    "projects_page",
    "worktree_page",
]
