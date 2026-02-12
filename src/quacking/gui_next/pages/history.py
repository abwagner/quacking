"""Build history page — event timeline and DAG visualization."""

from nicegui import ui

import quacking.gui_next.state as _state_mod
from quacking.gui_next.components.sidebar import create_sidebar
from quacking.gui_next.state import state
from quacking.gui_next.visualizations.dag import render_dag_graph


@ui.page("/history")
async def history_page() -> None:
    """Build history page showing event timeline and DAG."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Build History").classes("text-3xl font-bold mb-4")

        if not _state_mod.client or not state.connected:
            ui.label("Connect to daemon to see build history").classes("text-gray-500 italic")
            return

        # Fetch history
        history = await _state_mod.client.get_history(limit=100)
        nodes = history.get("nodes", [])
        edges = history.get("edges", [])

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

        # Tabbed view: Timeline + DAG
        with ui.tabs().classes("w-full") as tabs:
            timeline_tab = ui.tab("Timeline", icon="timeline")
            dag_tab = ui.tab("DAG", icon="hub")

        with ui.tab_panels(tabs, value=timeline_tab).classes("w-full"):
            # Timeline panel with pagination and filtering
            with ui.tab_panel(timeline_tab):
                with ui.card().classes("w-full"):
                    ui.label("Event Timeline").classes("text-lg font-medium mb-4")

                    # Filter controls
                    all_types = sorted({n.get("type", "unknown") for n in nodes})
                    type_options = ["All"] + all_types

                    with ui.row().classes("gap-4 mb-4 items-end"):
                        filter_select = ui.select(
                            type_options, value="All", label="Filter by type"
                        ).classes("w-48")
                        search_input = ui.input("Search", placeholder="Search nodes...").classes(
                            "w-48"
                        )

                    # Pagination state
                    page_size = 25
                    current_page = {"value": 0}

                    timeline_container = ui.column().classes("w-full")

                    def render_timeline() -> None:
                        timeline_container.clear()

                        # Apply filters
                        filtered = nodes
                        if filter_select.value != "All":
                            filtered = [n for n in filtered if n.get("type") == filter_select.value]
                        if search_input.value:
                            query = search_input.value.lower()
                            filtered = [
                                n
                                for n in filtered
                                if query in str(n.get("data", {})).lower()
                                or query in n.get("type", "").lower()
                                or query in (n.get("step_id") or "").lower()
                            ]

                        total = len(filtered)
                        total_pages = max(1, (total + page_size - 1) // page_size)
                        current_page["value"] = min(current_page["value"], total_pages - 1)
                        start = current_page["value"] * page_size
                        page_nodes = filtered[start : start + page_size]

                        with timeline_container:
                            for node in page_nodes:
                                node_type = node.get("type", "unknown")
                                timestamp = node.get("timestamp", "")
                                data = node.get("data", {})

                                icon_name, icon_color = node_type_icons.get(
                                    node_type, ("info", "gray")
                                )

                                time_display = timestamp
                                if timestamp and "T" in timestamp:
                                    _date_part, time_part = timestamp.split("T")
                                    time_display = time_part[:8]

                                with ui.row().classes(
                                    "items-start gap-3 py-2 border-b hover:bg-gray-50"
                                ):
                                    ui.icon(icon_name, color=icon_color).classes("mt-1")

                                    with ui.column().classes("flex-1"):
                                        ui.label(node_type.replace("_", " ").title()).classes(
                                            "font-medium"
                                        )

                                        context_parts = []
                                        step_id = node.get("step_id")
                                        if step_id:
                                            context_parts.append(f"Step: {step_id}")
                                        if data:
                                            if data.get("phase"):
                                                context_parts.append(f"Phase: {data['phase']}")
                                            if data.get("agent_type"):
                                                context_parts.append(f"Agent: {data['agent_type']}")
                                            if data.get("reason"):
                                                context_parts.append(
                                                    f"Reason: {data['reason'][:50]}"
                                                )
                                            if data.get("message"):
                                                context_parts.append(data["message"][:80])

                                        if context_parts:
                                            ui.label(" | ".join(context_parts)).classes(
                                                "text-sm text-gray-600"
                                            )

                                    ui.label(time_display).classes("text-sm text-gray-500")

                            # Pagination controls
                            if total_pages > 1:
                                with ui.row().classes("justify-center items-center gap-4 mt-4"):

                                    def prev_page() -> None:
                                        if current_page["value"] > 0:
                                            current_page["value"] -= 1
                                            render_timeline()

                                    def next_page() -> None:
                                        if current_page["value"] < total_pages - 1:
                                            current_page["value"] += 1
                                            render_timeline()

                                    ui.button(icon="chevron_left", on_click=prev_page).props(
                                        "flat round"
                                    ).bind_enabled_from(
                                        target_object=current_page,
                                        target_name="value",
                                        backward=lambda v: v > 0,
                                    )
                                    ui.label(
                                        f"Page {current_page['value'] + 1} of {total_pages}"
                                    ).classes("text-sm")
                                    ui.button(icon="chevron_right", on_click=next_page).props(
                                        "flat round"
                                    ).bind_enabled_from(
                                        target_object=current_page,
                                        target_name="value",
                                        backward=lambda v: v < total_pages - 1,
                                    )

                    filter_select.on("update:model-value", lambda: render_timeline())
                    search_input.on("update:model-value", lambda: render_timeline())
                    render_timeline()

            # DAG panel
            with ui.tab_panel(dag_tab):
                with ui.card().classes("w-full"):
                    ui.label("Process DAG").classes("text-lg font-medium mb-4")
                    render_dag_graph(nodes, edges, height=600)
