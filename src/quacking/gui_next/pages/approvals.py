"""Approvals page — token approval queue, configuration, and history."""

from nicegui import ui

import quacking.gui_next.state as _state_mod
from quacking.gui_next.components.panels import approvals_panel
from quacking.gui_next.components.sidebar import create_sidebar
from quacking.gui_next.state import state


@ui.page("/approvals")
async def approvals_page() -> None:
    """Full approvals page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Approvals").classes("text-3xl font-bold mb-4")

        with ui.row().classes("w-full gap-4"):
            with ui.column().classes("flex-1"):
                # Pending approvals panel
                approvals_panel()

            with ui.column().classes("flex-1"):
                # Approval configuration
                with ui.card().classes("w-full mb-4"):
                    ui.label("Approval Configuration").classes("text-xl font-bold mb-4")

                    if _state_mod.client and state.connected:
                        config = await _state_mod.client.get_approval_config()
                        current_mode = config.get("mode", "threshold")
                        current_threshold = config.get("threshold", 10000)

                        ui.label("Approval Mode").classes("font-medium mb-1")
                        mode_select = ui.select(
                            options=["never", "threshold", "always"],
                            value=current_mode,
                        ).classes("w-full mb-4")

                        ui.label("Token Threshold").classes("font-medium mb-1")
                        ui.label(
                            "Auto-approve requests below this threshold (when mode is 'threshold')"
                        ).classes("text-sm text-gray-500 mb-1")
                        threshold_input = ui.number(
                            value=current_threshold,
                            min=1000,
                            max=500000,
                            step=1000,
                        ).classes("w-full mb-4")

                        async def save_config() -> None:
                            if _state_mod.client:
                                ui.notify("Saving configuration...", type="info")
                                success = await _state_mod.client.set_approval_config(
                                    mode=mode_select.value,
                                    threshold=int(threshold_input.value or 10000),
                                )
                                if success:
                                    ui.notify("Configuration saved", type="positive")
                                else:
                                    ui.notify("Failed to save configuration", type="negative")

                        ui.button("Save Configuration", icon="save", on_click=save_config).props(
                            "color=primary"
                        )
                    else:
                        ui.label("Connect to daemon to configure approvals").classes(
                            "text-gray-500 italic"
                        )

                # Approval History
                with ui.card().classes("w-full"):
                    ui.label("Approval History").classes("text-xl font-bold mb-4")

                    if _state_mod.client and state.connected:
                        history = await _state_mod.client.get_approval_history()
                        stats = history.get("stats", {})

                        # Stats summary
                        with ui.row().classes("gap-4 mb-4"):
                            with ui.column():
                                ui.label("Total Requests").classes("text-sm text-gray-600")
                                ui.label(f"{stats.get('total_requests', 0):,}").classes(
                                    "text-lg font-medium"
                                )
                            with ui.column():
                                ui.label("Total Tokens").classes("text-sm text-gray-600")
                                ui.label(f"{stats.get('total_input_tokens', 0):,}").classes(
                                    "text-lg font-medium"
                                )
                            with ui.column():
                                ui.label("Total Cost").classes("text-sm text-gray-600")
                                ui.label(f"${stats.get('total_cost', 0):.2f}").classes(
                                    "text-lg font-medium text-green-600"
                                )
                            with ui.column():
                                ui.label("Rejected").classes("text-sm text-gray-600")
                                ui.label(f"{stats.get('rejected_requests', 0):,}").classes(
                                    "text-lg font-medium text-red-600"
                                )

                        # Recent history list
                        history_items = history.get("history", [])[:10]
                        if history_items:
                            for item in history_items:
                                item_status = item.get("status", "unknown")
                                status_colors = {
                                    "approved": "green",
                                    "auto_approved": "blue",
                                    "rejected": "red",
                                    "pending": "orange",
                                }
                                with ui.row().classes("items-center gap-2 py-1 border-b"):
                                    ui.badge(
                                        item_status.replace("_", " ").title(),
                                        color=status_colors.get(item_status, "gray"),
                                    )
                                    ui.label(
                                        f"{item.get('agent_type', 'Agent')} - {item.get('phase', '')}"
                                    ).classes("flex-1")
                                    ui.label(f"{item.get('input_tokens', 0):,} tokens").classes(
                                        "text-sm text-gray-600"
                                    )
                        else:
                            ui.label("No approval history yet").classes("text-gray-500 italic")
                    else:
                        ui.label("Connect to daemon to see history").classes("text-gray-500 italic")
