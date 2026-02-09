"""Dashboard page — main overview with status, metrics, escalations, approvals."""

from nicegui import ui

from quacking.gui_next.components.panels import (
    activity_timeline_panel,
    approvals_panel,
    escalations_panel,
    metrics_panel,
    status_panel,
    worktree_panel,
)
from quacking.gui_next.components.sidebar import create_sidebar


@ui.page("/")
async def dashboard_page() -> None:
    """Main dashboard page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Dashboard").classes("text-3xl font-bold mb-4")

        with ui.row().classes("w-full gap-4"):
            with ui.column().classes("flex-1"):
                status_panel()
                metrics_panel()

            with ui.column().classes("flex-1"):
                escalations_panel()
                approvals_panel()

        with ui.row().classes("w-full gap-4 mt-4"):
            with ui.column().classes("flex-1"):
                worktree_panel()
            with ui.column().classes("flex-1"):
                await activity_timeline_panel()
