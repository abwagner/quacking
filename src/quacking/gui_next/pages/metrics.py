"""Metrics page — token usage and cost breakdown."""

from nicegui import ui

from quacking.gui_next.components.panels import metrics_panel
from quacking.gui_next.components.sidebar import create_sidebar


@ui.page("/metrics")
async def metrics_page() -> None:
    """Full metrics page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Metrics").classes("text-3xl font-bold mb-4")
        metrics_panel()
