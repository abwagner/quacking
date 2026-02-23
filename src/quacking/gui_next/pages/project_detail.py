"""Project detail page — full overview of a single project."""

from nicegui import ui

import quacking.gui_next.state as _state_mod
from quacking.gui_next.client import GUIFinding
from quacking.gui_next.components.sidebar import create_sidebar
from quacking.gui_next.state import state
from quacking.gui_next.utils.formatting import format_cost, format_duration, format_tokens


@ui.page("/project/{project_id}")
async def project_detail_page(project_id: str) -> None:
    """Detailed view of a single project."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        # Header with back button
        with ui.row().classes("items-center gap-4 mb-4"):
            ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/projects")).props(
                "flat round"
            )
            ui.label("Project Detail").classes("text-3xl font-bold")

        if not state.connected or not _state_mod.client:
            ui.label("Connect to daemon to view project details").classes(
                "text-gray-500 italic"
            )
            return

        # Fetch project details
        details = await _state_mod.client.get_project_details(project_id)
        if not details:
            ui.label(f"Project '{project_id}' not found").classes("text-red-500")
            return

        project_name = details.get("name", project_id)
        project_status = details.get("status", "unknown")
        steps = details.get("steps", [])

        # Status overview card
        with ui.card().classes("w-full mb-4"):
            with ui.row().classes("justify-between items-center"):
                ui.label(project_name).classes("text-2xl font-bold")
                status_colors = {
                    "completed": "green",
                    "building": "blue",
                    "planning": "indigo",
                    "reviewing": "purple",
                    "failed": "red",
                    "idle": "gray",
                }
                color = status_colors.get(project_status, "gray")
                ui.badge(project_status, color=color).classes("text-sm")

            steps_completed = sum(1 for s in steps if s.get("status") == "completed")
            steps_total = len(steps)
            if steps_total > 0:
                progress = steps_completed / steps_total
                with ui.row().classes("w-full items-center gap-4 mt-4"):
                    ui.linear_progress(value=progress).classes("flex-1")
                    ui.label(f"{steps_completed}/{steps_total} steps").classes("text-sm")

        # Steps with CI status
        if steps:
            with ui.card().classes("w-full mb-4"):
                ui.label("Steps").classes("text-xl font-bold mb-2")
                for step in steps:
                    step_id = step.get("step_id", "")
                    step_status = step.get("status", "unknown")
                    description = step.get("description", "")
                    ci_passed = step.get("ci_passed")

                    with ui.row().classes("w-full items-center gap-2 py-1"):
                        # Status icon
                        status_icons = {
                            "completed": ("check_circle", "green"),
                            "in_progress": ("hourglass_top", "blue"),
                            "pending": ("schedule", "gray"),
                            "failed": ("error", "red"),
                        }
                        icon, icon_color = status_icons.get(
                            step_status, ("help", "gray")
                        )
                        ui.icon(icon, color=icon_color)
                        ui.label(f"{step_id}: {description}").classes("flex-1")

                        # CI badge
                        if ci_passed is True:
                            ui.badge("CI Passed", color="green").props("dense")
                        elif ci_passed is False:
                            ui.badge("CI Failed", color="red").props("dense")

                        ui.badge(step_status, color="gray").props("outline dense")

        # Metrics summary
        metrics = details.get("metrics", {})
        if metrics:
            with ui.card().classes("w-full mb-4"):
                ui.label("Metrics").classes("text-xl font-bold mb-2")
                with ui.row().classes("gap-8"):
                    with ui.column():
                        ui.label("Cost").classes("text-sm text-gray-500")
                        ui.label(format_cost(metrics.get("total_cost", 0))).classes(
                            "text-lg font-bold"
                        )
                    with ui.column():
                        ui.label("Tokens").classes("text-sm text-gray-500")
                        total_tokens = metrics.get("total_input_tokens", 0) + metrics.get(
                            "total_output_tokens", 0
                        )
                        ui.label(format_tokens(total_tokens)).classes("text-lg font-bold")
                    with ui.column():
                        ui.label("Duration").classes("text-sm text-gray-500")
                        ui.label(
                            format_duration(metrics.get("total_duration_seconds", 0))
                        ).classes("text-lg font-bold")

        # Findings summary
        findings_data = details.get("findings", [])
        if findings_data:
            findings = [GUIFinding.from_dict(f) for f in findings_data]
            with ui.card().classes("w-full mb-4"):
                ui.label("Findings").classes("text-xl font-bold mb-2")

                # Group by severity
                severity_counts: dict[str, int] = {}
                for f in findings:
                    severity_counts[f.severity] = severity_counts.get(f.severity, 0) + 1

                with ui.row().classes("gap-4"):
                    severity_colors = {
                        "critical": "red",
                        "high": "orange",
                        "medium": "yellow",
                        "low": "blue",
                    }
                    for sev in ["critical", "high", "medium", "low"]:
                        count = severity_counts.get(sev, 0)
                        if count > 0:
                            color = severity_colors.get(sev, "gray")
                            ui.badge(f"{sev}: {count}", color=color)

                # List blocking findings
                blocking = [f for f in findings if f.blocking]
                if blocking:
                    ui.label("Blocking Issues").classes("text-sm font-bold mt-2 text-red-600")
                    for f in blocking:
                        with ui.row().classes("items-start gap-2"):
                            ui.icon("block", color="red").classes("mt-1")
                            with ui.column():
                                ui.label(f.description).classes("text-sm")
                                if f.code_location:
                                    ui.label(f.code_location).classes(
                                        "text-xs text-gray-500"
                                    )
