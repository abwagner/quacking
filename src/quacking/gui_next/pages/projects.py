"""Projects management page — load, create, and resume projects."""

import asyncio
from collections.abc import Callable
from typing import Any

from nicegui import ui

import quacking.gui_next.state as _state_mod
from quacking.gui_next.components.panels import status_panel
from quacking.gui_next.components.sidebar import create_sidebar
from quacking.gui_next.state import ProjectSummary, state
from quacking.gui_next.utils.dialogs import open_folder_dialog
from quacking.gui_next.utils.formatting import format_cost


@ui.page("/projects")
async def projects_page() -> None:
    """Projects management page."""
    create_sidebar()

    # State for the new project form
    uploaded_spec_content: dict[str, str] = {"content": "", "name": ""}
    selected_output_folder: dict[str, str] = {"path": ""}
    show_new_project_form = {"visible": False}

    with ui.column().classes("w-full p-4"):
        ui.label("Projects").classes("text-3xl font-bold mb-4")

        # =====================================================================
        # All Projects list (multi-project view)
        # =====================================================================
        if state.connected and _state_mod.client:
            all_projects = await _state_mod.client.list_all_projects()
            if all_projects:
                with ui.card().classes("w-full mb-4"):
                    ui.label("All Projects").classes("text-xl font-bold mb-2")
                    for proj_data in all_projects:
                        proj = ProjectSummary.from_dict(proj_data)
                        with ui.card().classes("w-full mb-2"):
                            with ui.row().classes("justify-between items-center"):
                                with ui.column().classes("flex-1"):
                                    with ui.row().classes("items-center gap-2"):
                                        ui.label(proj.name).classes("font-medium")
                                        ui.badge(
                                            proj.status, color=proj.status_color
                                        ).props("dense")
                                    if proj.steps_total > 0:
                                        with ui.row().classes("items-center gap-2 mt-1"):
                                            ui.linear_progress(
                                                value=proj.progress_percent / 100
                                            ).classes("flex-1").style("max-width: 200px")
                                            ui.label(
                                                f"{proj.steps_completed}/{proj.steps_total}"
                                            ).classes("text-xs text-gray-500")
                                with ui.column().classes("items-end"):
                                    ui.label(format_cost(proj.total_cost)).classes(
                                        "text-sm font-medium"
                                    )

                                    def make_detail_click(
                                        pid: str = proj.project_id,
                                    ) -> Callable[[], None]:
                                        def handler() -> None:
                                            ui.navigate.to(f"/project/{pid}")

                                        return handler

                                    ui.button(
                                        "Details",
                                        icon="info",
                                        on_click=make_detail_click(),
                                    ).props("flat dense")

        # =====================================================================
        # Projects Card - Current project, Load, Start New buttons
        # =====================================================================
        with ui.card().classes("w-full mb-4"):
            ui.label("Current Project").classes("text-xl font-bold mb-4")

            if not state.connected:
                ui.label("Connect to daemon to manage projects").classes("text-gray-500 italic")
            else:
                # Current project info
                if state.project_name:
                    with ui.card().classes("w-full mb-4 bg-blue-50"):
                        ui.label("Current Project").classes("text-sm text-gray-500")
                        ui.label(state.project_name).classes("text-lg font-bold")
                        if state.project_folder:
                            ui.label(state.project_folder).classes("text-sm text-gray-600")

                        with ui.row().classes("gap-2 mt-2"):
                            if state.phase == "idle":

                                async def start_planning_click() -> None:
                                    try:
                                        if not _state_mod.client:
                                            ui.notify("Not connected to daemon", type="negative")
                                            return
                                        ui.notify("Starting planning...", type="info")
                                        success, error = await _state_mod.client.start_planning()
                                        if success:
                                            ui.notify("Planning started", type="positive")
                                            status = await _state_mod.client.get_status()
                                            state.update_from_status(status)
                                            status_panel.refresh()
                                        else:
                                            ui.notify(f"Failed: {error}", type="negative")
                                    except Exception as e:
                                        ui.notify(f"Error: {e}", type="negative")

                                # Pass async handler directly - NiceGUI supports this
                                ui.button(
                                    "Start Planning",
                                    icon="play_arrow",
                                    on_click=start_planning_click,
                                ).props("color=primary")
                else:
                    ui.label("No project loaded").classes("text-gray-500 italic mb-4")

                # Action buttons
                with ui.row().classes("gap-4 mt-4"):

                    async def load_project_via_finder() -> None:
                        """Open Finder to select a project folder and load it."""
                        # Run file dialog in executor (blocking operation)
                        loop = asyncio.get_running_loop()
                        folder = await loop.run_in_executor(None, open_folder_dialog)
                        if folder:
                            if not _state_mod.client:
                                ui.notify("Not connected to daemon", type="negative")
                                return
                            ui.notify(f"Loading {folder}...", type="info")
                            success, error = await _state_mod.client.load_project(folder)
                            if success:
                                ui.notify("Project loaded", type="positive")
                                status = await _state_mod.client.get_status()
                                state.update_from_status(status)
                                status_panel.refresh()
                                ui.navigate.to("/projects")  # Refresh page
                            else:
                                ui.notify(f"Failed: {error}", type="negative")
                        else:
                            ui.notify("No folder selected", type="warning")

                    # Pass async handler directly - NiceGUI supports this
                    ui.button(
                        "Load Project", icon="folder_open", on_click=load_project_via_finder
                    ).props("outline")

                    def on_start_new_project_click() -> None:
                        show_new_project_form["visible"] = True
                        new_project_form_container.refresh()

                    ui.button(
                        "Start New Project", icon="add", on_click=on_start_new_project_click
                    ).props("color=primary")

        # =====================================================================
        # New Project Form (hidden until "Start New Project" is clicked)
        # =====================================================================
        @ui.refreshable
        def new_project_form_container() -> None:
            if not show_new_project_form["visible"]:
                return

            with ui.card().classes("w-full mb-4"):
                with ui.row().classes("justify-between items-center mb-2"):
                    ui.label("New Project").classes("text-lg font-bold")

                    def on_cancel() -> None:
                        show_new_project_form["visible"] = False
                        uploaded_spec_content["content"] = ""
                        uploaded_spec_content["name"] = ""
                        selected_output_folder["path"] = ""
                        new_project_form_container.refresh()

                    ui.button(icon="close", on_click=on_cancel).props("flat round dense")

                # All inputs in a single row
                with ui.row().classes("w-full gap-4 items-end"):
                    # Project Name (required)
                    with ui.column().classes("flex-1"):
                        ui.label("Project Name *").classes("text-sm text-gray-600")
                        project_name_input = ui.input(
                            placeholder="my-project",
                        ).classes("w-full")

                    # Spec File Upload (required)
                    with ui.column().classes("flex-1"):
                        spec_file_label = ui.label("Spec File *").classes("text-sm text-gray-600")

                        async def handle_upload(e: Any) -> None:
                            content = await e.file.text()
                            uploaded_spec_content["content"] = content
                            uploaded_spec_content["name"] = e.file.name
                            spec_file_label.text = f"Spec: {e.file.name}"
                            spec_file_label.classes(remove="text-gray-600", add="text-green-600")
                            ui.notify(f"Uploaded: {e.file.name}", type="positive")
                            update_create_button_state()

                        ui.upload(
                            label="Upload spec",
                            on_upload=handle_upload,
                            auto_upload=True,
                        ).props("accept=.md,.txt dense").classes("w-full")

                    # Output Folder (required)
                    with ui.column().classes("flex-1"):
                        output_folder_label = ui.label("Output Folder *").classes(
                            "text-sm text-gray-600"
                        )

                        async def select_output_folder() -> None:
                            loop = asyncio.get_running_loop()
                            folder = await loop.run_in_executor(None, open_folder_dialog)
                            if folder:
                                selected_output_folder["path"] = folder
                                # Show just the folder name
                                folder_name = folder.split("/")[-1] or folder
                                output_folder_label.text = f"Folder: {folder_name}"
                                output_folder_label.classes(
                                    remove="text-gray-600", add="text-green-600"
                                )
                                update_create_button_state()

                        ui.button(
                            "Select Folder", icon="folder", on_click=select_output_folder
                        ).props("outline dense").classes("w-full")

                    # Create Project button
                    async def create_project() -> None:
                        if not project_name_input.value:
                            ui.notify("Project name is required", type="warning")
                            return
                        if not uploaded_spec_content.get("content"):
                            ui.notify("Please upload a spec file", type="warning")
                            return
                        if not selected_output_folder.get("path"):
                            ui.notify("Please select an output folder", type="warning")
                            return
                        if not _state_mod.client:
                            ui.notify("Not connected to daemon", type="negative")
                            return

                        ui.notify("Creating project...", type="info")
                        success, error = await _state_mod.client.start(
                            spec_path=None,
                            spec_content=uploaded_spec_content["content"],
                            project_name=project_name_input.value,
                            project_folder=selected_output_folder["path"],
                        )
                        if success:
                            ui.notify("Project created", type="positive")
                            show_new_project_form["visible"] = False
                            status = await _state_mod.client.get_status()
                            state.update_from_status(status)
                            status_panel.refresh()
                            ui.navigate.to("/projects")
                        else:
                            ui.notify(f"Failed: {error}", type="negative")

                    create_button = ui.button(
                        "Create", icon="check", on_click=create_project
                    ).props("color=primary disabled dense")

                def update_create_button_state(_e: Any = None) -> None:
                    has_name = bool(project_name_input.value)
                    has_spec = bool(uploaded_spec_content.get("content"))
                    has_folder = bool(selected_output_folder.get("path"))
                    if has_name and has_spec and has_folder:
                        create_button.props(remove="disabled")
                    else:
                        create_button.props(add="disabled")
                    create_button.update()

                project_name_input.on("update:model-value", update_create_button_state)

        new_project_form_container()

        # =====================================================================
        # Recoverable Projects section
        # =====================================================================
        with ui.card().classes("w-full"):
            ui.label("Recoverable Projects").classes("text-lg font-medium mb-2")
            ui.label("Projects with saved build plans that can be resumed").classes(
                "text-sm text-gray-500 mb-2"
            )

            if _state_mod.client and state.connected:
                recoverable = await _state_mod.client.get_recoverable_projects()
                if recoverable:
                    for recovery in recoverable[:10]:
                        project_id = recovery.get("project_id", "Unknown")
                        path = recovery.get("path", "")
                        has_plan = recovery.get("has_build_plan", False)

                        async def resume_project(pid: str = project_id) -> None:
                            if _state_mod.client:
                                ui.notify(f"Resuming {pid}...", type="info")
                                success, error = await _state_mod.client.resume_project(pid)
                                if success:
                                    ui.notify(f"Resumed {pid}", type="positive")
                                    status = await _state_mod.client.get_status()
                                    state.update_from_status(status)
                                    status_panel.refresh()
                                else:
                                    ui.notify(f"Failed: {error}", type="negative")

                        with ui.card().classes("w-full mb-2"):
                            with ui.row().classes("justify-between items-center"):
                                with ui.column():
                                    with ui.row().classes("items-center gap-2"):
                                        ui.label(project_id).classes("font-medium")
                                        if has_plan:
                                            ui.badge("Build Plan Saved", color="green")
                                    ui.label(path).classes("text-sm text-gray-600")
                                # Pass async handler directly
                                ui.button("Resume", icon="restore", on_click=resume_project).props(
                                    "color=primary"
                                )
                else:
                    ui.label("No recoverable projects found").classes("text-gray-500 italic")
            else:
                ui.label("Connect to daemon to see recoverable projects").classes(
                    "text-gray-500 italic"
                )
