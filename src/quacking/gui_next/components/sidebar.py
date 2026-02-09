"""Sidebar navigation component."""

from nicegui import ui

from quacking.gui_next.state import refresh_all_data, state


def create_sidebar() -> None:
    """Create the sidebar navigation."""
    with ui.left_drawer().classes("bg-gray-100"):
        ui.label("Quacking").classes("text-2xl font-bold mb-4")

        # Connection status
        if state.connected:
            with ui.row().classes("items-center gap-2 mb-4"):
                ui.icon("cloud_done", color="green")
                ui.label("Connected").classes("text-green-600")
        else:
            with ui.row().classes("items-center gap-2 mb-4"):
                ui.icon("cloud_off", color="red")
                ui.label("Disconnected").classes("text-red-600")

        # Navigation
        ui.label("Navigation").classes("text-sm text-gray-500 mt-4 mb-2")

        with ui.column().classes("gap-1"):
            ui.button("Dashboard", icon="dashboard", on_click=lambda: ui.navigate.to("/")).props(
                "flat align=left"
            ).classes("w-full")
            ui.button(
                "Projects", icon="folder", on_click=lambda: ui.navigate.to("/projects")
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Work Tree", icon="account_tree", on_click=lambda: ui.navigate.to("/worktree")
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Escalations", icon="warning", on_click=lambda: ui.navigate.to("/escalations")
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Approvals", icon="verified_user", on_click=lambda: ui.navigate.to("/approvals")
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Metrics", icon="analytics", on_click=lambda: ui.navigate.to("/metrics")
            ).props("flat align=left").classes("w-full")
            ui.button("History", icon="history", on_click=lambda: ui.navigate.to("/history")).props(
                "flat align=left"
            ).classes("w-full")

        # Refresh button
        ui.button("Refresh", icon="refresh", on_click=refresh_all_data).classes("w-full mt-4")
