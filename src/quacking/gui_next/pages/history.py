"""Build history page — event timeline visualization."""

from nicegui import ui

import quacking.gui_next.state as _state_mod
from quacking.gui_next.components.sidebar import create_sidebar
from quacking.gui_next.state import state


@ui.page("/history")
async def history_page() -> None:
    """Build history page showing event timeline."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Build History").classes("text-3xl font-bold mb-4")

        if not _state_mod.client or not state.connected:
            ui.label("Connect to daemon to see build history").classes("text-gray-500 italic")
            return

        # Fetch history
        history = await _state_mod.client.get_history(limit=100)
        nodes = history.get("nodes", [])

        if not nodes:
            ui.label("No build history yet").classes("text-gray-500 italic")
            return

        # Node type icons and colors (matches HistoryNodeType enum values)
        node_type_icons = {
            "plan_created": ("edit_note", "purple"),
            "step_assigned": ("play_circle", "blue"),
            "step_committed": ("save", "green"),
            "step_reviewed": ("verified", "green"),
            "spec_eval": ("rate_review", "purple"),
            "code_eval": ("code", "orange"),
            "spec_update": ("description", "blue"),
            "feedback_gen": ("feedback", "yellow"),
            "human_decision": ("person", "teal"),
            "context_reset": ("refresh", "gray"),
        }

        # Summary stats
        with ui.card().classes("w-full mb-4"):
            ui.label("Summary").classes("text-lg font-medium mb-2")
            with ui.row().classes("gap-8"):
                # Count nodes by type category
                step_nodes = sum(1 for n in nodes if n.get("type", "").startswith("step_"))
                eval_nodes = sum(
                    1 for n in nodes if n.get("type", "") in ("spec_eval", "code_eval")
                )
                plan_nodes = sum(
                    1 for n in nodes if n.get("type", "") in ("plan_created", "spec_update")
                )
                human_nodes = sum(
                    1 for n in nodes if n.get("type", "") in ("human_decision", "feedback_gen")
                )

                with ui.column():
                    ui.label("Total Nodes").classes("text-sm text-gray-600")
                    ui.label(f"{len(nodes)}").classes("text-lg font-medium")
                with ui.column():
                    ui.label("Step Events").classes("text-sm text-gray-600")
                    ui.label(f"{step_nodes}").classes("text-lg font-medium")
                with ui.column():
                    ui.label("Evaluations").classes("text-sm text-gray-600")
                    ui.label(f"{eval_nodes}").classes("text-lg font-medium")
                with ui.column():
                    ui.label("Planning").classes("text-sm text-gray-600")
                    ui.label(f"{plan_nodes}").classes("text-lg font-medium")
                with ui.column():
                    ui.label("Human Actions").classes("text-sm text-gray-600")
                    ui.label(f"{human_nodes}").classes("text-lg font-medium")

        # Timeline
        with ui.card().classes("w-full"):
            ui.label("Event Timeline").classes("text-lg font-medium mb-4")

            for node in nodes[:50]:  # Show first 50 nodes
                node_type = node.get("type", "unknown")
                timestamp = node.get("timestamp", "")
                data = node.get("data", {})

                # Get icon and color
                icon_name, icon_color = node_type_icons.get(node_type, ("info", "gray"))

                # Format timestamp - show just time if today, else show date+time
                time_display = timestamp
                if timestamp and "T" in timestamp:
                    _date_part, time_part = timestamp.split("T")
                    time_display = time_part[:8]

                with ui.row().classes("items-start gap-3 py-2 border-b hover:bg-gray-50"):
                    # Icon column
                    ui.icon(icon_name, color=icon_color).classes("mt-1")

                    # Node info
                    with ui.column().classes("flex-1"):
                        # Node type as header
                        ui.label(node_type.replace("_", " ").title()).classes("font-medium")

                        # Additional context from node and data
                        context_parts = []
                        # step_id is a top-level field on history nodes
                        step_id = node.get("step_id")
                        if step_id:
                            context_parts.append(f"Step: {step_id}")
                        if data:
                            if data.get("phase"):
                                context_parts.append(f"Phase: {data['phase']}")
                            if data.get("agent_type"):
                                context_parts.append(f"Agent: {data['agent_type']}")
                            if data.get("reason"):
                                context_parts.append(f"Reason: {data['reason'][:50]}")
                            if data.get("message"):
                                context_parts.append(data["message"][:80])

                        if context_parts:
                            ui.label(" | ".join(context_parts)).classes("text-sm text-gray-600")

                    # Timestamp
                    ui.label(time_display).classes("text-sm text-gray-500")

            if len(nodes) > 50:
                ui.label(f"... and {len(nodes) - 50} more events").classes(
                    "text-sm text-gray-500 mt-2"
                )
