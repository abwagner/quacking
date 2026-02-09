"""Work tree page — full step progress view."""

from nicegui import ui

from quacking.gui_next.components.panels import worktree_panel
from quacking.gui_next.components.sidebar import create_sidebar


@ui.page("/worktree")
async def worktree_page() -> None:
    """Full work tree page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Work Tree").classes("text-3xl font-bold mb-4")
        worktree_panel()
