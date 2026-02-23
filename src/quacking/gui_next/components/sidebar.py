"""Sidebar navigation component."""

from nicegui import ui

from quacking.gui_next.state import disconnect_from_daemon, refresh_all_data, state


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

        # Active project info
        if state.has_project:
            with ui.card().classes("w-full mb-2 p-2"):
                ui.label(state.project_name or "").classes("text-sm font-bold truncate")
                if state.project_count > 1:
                    ui.label(f"{state.project_count} projects").classes(
                        "text-xs text-gray-500"
                    )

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

        # Daemon URL configuration
        ui.separator().classes("my-4")
        ui.label("Settings").classes("text-sm text-gray-500 mb-2")

        url_input = ui.input(
            "Daemon URL",
            value=state.daemon_url,
        ).classes("w-full")

        async def apply_daemon_url() -> None:
            new_url = url_input.value.strip()
            if not new_url or new_url == state.daemon_url:
                return
            await disconnect_from_daemon()
            state.daemon_url = new_url
            from quacking.gui_next.main import connect_to_daemon

            await connect_to_daemon()

        ui.button("Apply", icon="link", on_click=apply_daemon_url).props("size=sm").classes(
            "w-full mt-1"
        )

        def save_settings() -> None:
            from quacking.gui_next.utils.settings import GUISettings

            settings = GUISettings(
                daemon_url=state.daemon_url,
                sidebar_collapsed=state.sidebar_collapsed,
            )
            settings.save()
            ui.notify("Settings saved", type="positive")

        ui.button("Save Settings", icon="save", on_click=save_settings).props("size=sm").classes(
            "w-full mt-1"
        )
