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
from quacking.gui_next.state import state
from quacking.gui_next.utils.formatting import format_cost


@ui.page("/")
async def dashboard_page() -> None:
    """Main dashboard page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Dashboard").classes("text-3xl font-bold mb-4")

        # Multi-project summary cards
        if state.has_multiple_projects:
            with ui.card().classes("w-full mb-4"):
                ui.label("Projects Overview").classes("text-lg font-bold mb-2")
                with ui.row().classes("gap-4 flex-wrap"):
                    for proj in state.projects:
                        with ui.card().classes("p-3").style("min-width: 200px"):
                            with ui.row().classes("items-center gap-2"):
                                ui.label(proj.name).classes("font-medium text-sm")
                                ui.badge(
                                    proj.status, color=proj.status_color
                                ).props("dense")
                            if proj.steps_total > 0:
                                ui.linear_progress(
                                    value=proj.progress_percent / 100
                                ).classes("mt-1")
                            with ui.row().classes("justify-between mt-1"):
                                ui.label(
                                    f"{proj.steps_completed}/{proj.steps_total}"
                                ).classes("text-xs text-gray-500")
                                ui.label(format_cost(proj.total_cost)).classes(
                                    "text-xs text-gray-500"
                                )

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
