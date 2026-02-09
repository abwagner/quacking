"""Escalations page — pending decisions requiring human input."""

from nicegui import ui

from quacking.gui_next.components.panels import escalations_panel
from quacking.gui_next.components.sidebar import create_sidebar


@ui.page("/escalations")
async def escalations_page() -> None:
    """Full escalations page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Escalations").classes("text-3xl font-bold mb-4")
        escalations_panel()
