"""Reusable @ui.refreshable panel components for the Quacking GUI."""

import asyncio
from typing import Any

from nicegui import ui

import quacking.gui_next.state as _state_mod
from quacking.core.logging import get_logger
from quacking.gui_next.client import PendingApproval
from quacking.gui_next.state import state

logger = get_logger("quacking.gui_next.components.panels")


def format_approval_label(approval: PendingApproval) -> str:
    """Build a display label for a pending approval request.

    Handles None values gracefully — phase and project_id may be None
    when the approval is created before step context is set (e.g. during planning).
    """
    agent = approval.agent_type or "Agent"
    phase = approval.phase or ""
    project = approval.project_id or ""
    parts = [agent]
    if phase:
        parts.append(phase)
    if project:
        # Display slug as title case (e.g. "my-project" -> "My Project")
        parts.append(f"({project.replace('-', ' ').title()})")
    return " - ".join(parts)


@ui.refreshable
def status_panel() -> None:
    """Status panel showing current phase and progress."""
    with ui.card().classes("w-full"):
        ui.label("Status").classes("text-xl font-bold mb-2")

        if not state.connected:
            with ui.row().classes("items-center gap-2"):
                ui.icon("cloud_off", color="red")
                ui.label(state.error or "Not connected").classes("text-red-500")

            # Lazy import to avoid circular dependency (main imports panels)
            async def do_connect() -> None:
                from quacking.gui_next.main import connect_to_daemon

                await connect_to_daemon()

            ui.button("Connect", on_click=do_connect).classes("mt-2")
            return

        # Phase indicator
        phase_colors = {
            "idle": "gray",
            "planning": "blue",
            "building": "orange",
            "reviewing": "purple",
            "paused": "yellow",
            "complete": "green",
            "failed": "red",
        }
        phase_color = phase_colors.get(state.phase, "gray")

        with ui.row().classes("items-center gap-2 mb-4"):
            ui.badge(state.phase.upper(), color=phase_color)
            if state.project_name:
                ui.label(state.project_name).classes("text-lg font-medium")

        # Rate limit indicator
        if state.rate_limit_active:
            with ui.row().classes("items-center gap-2 mb-2 p-2 bg-yellow-50 rounded"):
                ui.icon("hourglass_top", color="orange")
                ui.label(state.rate_limit_message).classes("text-sm text-orange-700")

        # Progress bar
        if state.steps_total > 0:
            ui.linear_progress(
                value=state.steps_completed / state.steps_total,
                show_value=False,
            ).classes("mb-2")
            ui.label(
                f"{state.steps_completed} / {state.steps_total} steps ({state.progress_percent:.0f}%)"
            ).classes("text-sm text-gray-600")

        # Builder status / Agent activity
        if state.builder_busy:
            with ui.row().classes("items-center gap-2 mt-2"):
                ui.spinner(size="sm")
                ui.label(state.current_step or "Working...").classes("text-sm")

        # Pause/Resume controls
        with ui.row().classes("gap-2 mt-4"):
            if state.phase in ("building", "reviewing", "planning"):

                async def on_pause() -> None:
                    if _state_mod.client:
                        ui.notify("Pausing...", type="info")
                        success = await _state_mod.client.pause()
                        if success:
                            ui.notify("Paused", type="positive")
                            status = await _state_mod.client.get_status()
                            state.update_from_status(status)
                            status_panel.refresh()

                ui.button("Pause", icon="pause", on_click=on_pause).props("color=warning")

            elif state.phase == "paused":

                async def on_resume() -> None:
                    if _state_mod.client:
                        ui.notify("Resuming...", type="info")
                        success = await _state_mod.client.resume()
                        if success:
                            ui.notify("Resumed", type="positive")
                            status = await _state_mod.client.get_status()
                            state.update_from_status(status)
                            status_panel.refresh()

                ui.button("Resume", icon="play_arrow", on_click=on_resume).props("color=primary")

            # Abort button — available during any active phase
            if state.phase in ("building", "reviewing", "planning", "paused"):

                async def on_abort() -> None:
                    if _state_mod.client:
                        ui.notify("Aborting...", type="warning")
                        success = await _state_mod.client.abort()
                        if success:
                            ui.notify("Orchestration aborted", type="negative")
                            status = await _state_mod.client.get_status()
                            state.update_from_status(status)
                            status_panel.refresh()

                ui.button("Abort", icon="stop", on_click=on_abort).props("color=negative")


_TRUNCATE_LEN = 2000


def show_step_detail_dialog(step: Any) -> None:
    """Show a dialog with full step details and transcripts."""
    invocations_page = {"value": 0}
    invocations_per_page = 5
    all_invocations: list[dict[str, Any]] = []

    def _truncate(text: str) -> str:
        if len(text) > _TRUNCATE_LEN:
            return text[:_TRUNCATE_LEN] + f"\n... ({len(text):,} chars total)"
        return text

    def _render_invocations_page() -> None:
        """Render current page of invocations."""
        invocations_container.clear()
        with invocations_container:
            if not all_invocations:
                ui.label("No invocations recorded yet").classes("text-gray-500 italic")
                return

            start = invocations_page["value"] * invocations_per_page
            page = all_invocations[start : start + invocations_per_page]
            total_pages = max(
                1, (len(all_invocations) + invocations_per_page - 1) // invocations_per_page
            )

            for inv in page:
                with ui.expansion(
                    f"{inv.get('agent_type', 'Agent')} - {inv.get('phase', '')} "
                    f"({inv.get('tokens', 0):,} tokens)"
                ).classes("w-full"):
                    if inv.get("prompt"):
                        ui.label("Prompt:").classes("font-bold mt-2")
                        ui.code(_truncate(inv["prompt"]), language="markdown").classes("w-full")
                    if inv.get("response"):
                        ui.label("Response:").classes("font-bold mt-2")
                        ui.code(_truncate(inv["response"]), language="markdown").classes("w-full")

            if total_pages > 1:
                with ui.row().classes("justify-center items-center gap-4 mt-2"):

                    def inv_prev() -> None:
                        if invocations_page["value"] > 0:
                            invocations_page["value"] -= 1
                            _render_invocations_page()

                    def inv_next() -> None:
                        if invocations_page["value"] < total_pages - 1:
                            invocations_page["value"] += 1
                            _render_invocations_page()

                    ui.button(icon="chevron_left", on_click=inv_prev).props("flat round size=sm")
                    ui.label(f"{invocations_page['value'] + 1} / {total_pages}").classes("text-sm")
                    ui.button(icon="chevron_right", on_click=inv_next).props("flat round size=sm")

    async def load_invocations() -> None:
        """Load step invocations (prompt/response pairs)."""
        if _state_mod.client:
            result = await _state_mod.client.get_step_invocations(step.step_id)
            all_invocations.extend(result.get("invocations", []))
            _render_invocations_page()

    with ui.dialog() as dialog, ui.card().classes("w-full max-w-4xl"):
        with ui.row().classes("justify-between items-center mb-4"):
            ui.label(step.step_id).classes("text-2xl font-bold")
            ui.button(icon="close", on_click=dialog.close).props("flat round")

        # Status badge
        status_colors = {
            "pending": "gray",
            "in_progress": "blue",
            "committed": "orange",
            "ci_passed": "green",
            "reviewed": "green",
            "failed": "red",
            "blocked": "gray",
            "skipped": "gray",
        }
        ui.badge(step.status.upper(), color=status_colors.get(step.status, "gray"))

        # Description
        ui.label("Description").classes("font-bold mt-4")
        ui.label(step.description).classes("text-gray-700")

        # Component
        if step.component:
            ui.label("Component").classes("font-bold mt-4")
            ui.label(step.component).classes("text-gray-700")

        # Dependencies
        if step.dependencies:
            ui.label("Dependencies").classes("font-bold mt-4")
            with ui.row().classes("gap-2 flex-wrap"):
                for dep in step.dependencies:
                    ui.badge(dep, color="blue")

        # Sub-tasks
        if step.sub_tasks:
            ui.label("Sub-tasks").classes("font-bold mt-4")
            for task in step.sub_tasks:
                ui.label(f"• {task}").classes("text-gray-700 ml-2")

        # Files changed
        if step.files_changed:
            ui.label("Files Changed").classes("font-bold mt-4")
            for f in step.files_changed[:10]:
                ui.label(f"• {f}").classes("text-gray-600 text-sm ml-2")
            if len(step.files_changed) > 10:
                ui.label(f"... and {len(step.files_changed) - 10} more").classes(
                    "text-gray-500 text-sm ml-2"
                )

        # Commit hash
        if step.commit_hash:
            ui.label("Commit").classes("font-bold mt-4")
            ui.label(step.commit_hash[:8]).classes("font-mono text-gray-700")

        # Timestamps
        with ui.row().classes("gap-8 mt-4"):
            if step.started_at:
                with ui.column():
                    ui.label("Started").classes("text-sm text-gray-500")
                    ui.label(step.started_at).classes("text-sm")
            if step.completed_at:
                with ui.column():
                    ui.label("Completed").classes("text-sm text-gray-500")
                    ui.label(step.completed_at).classes("text-sm")

        # Invocations / Transcripts
        ui.label("Transcripts").classes("font-bold mt-6 mb-2")
        invocations_container = ui.column().classes("w-full")
        with invocations_container:
            with ui.row().classes("items-center gap-2"):
                ui.spinner(size="sm")
                ui.label("Loading transcripts...").classes("text-gray-500 italic")

        # Load invocations asynchronously
        asyncio.create_task(load_invocations())

    dialog.open()


@ui.refreshable
def worktree_panel() -> None:
    """Work tree panel showing step progress."""
    with ui.card().classes("w-full"):
        with ui.row().classes("justify-between items-center mb-2"):
            ui.label("Work Tree").classes("text-xl font-bold")
            ui.badge(f"{len(state.steps)} steps")

        if not state.steps:
            ui.label("No steps yet").classes("text-gray-500 italic")
            return

        # Status icons
        status_icons = {
            "pending": ("schedule", "gray"),
            "in_progress": ("play_circle", "blue"),
            "committed": ("save", "orange"),
            "ci_passed": ("check_circle", "green"),
            "reviewed": ("verified", "green"),
            "failed": ("error", "red"),
            "blocked": ("block", "gray"),
            "skipped": ("skip_next", "gray"),
        }

        for step in state.steps[:10]:  # Show first 10
            icon, color = status_icons.get(step.status, ("help", "gray"))

            def on_step_click(s: Any = step) -> None:
                show_step_detail_dialog(s)

            with (
                ui.row()
                .classes("items-center gap-2 py-2 border-b cursor-pointer hover:bg-gray-50")
                .on("click", on_step_click)
            ):
                ui.icon(icon, color=color)
                with ui.column().classes("flex-1"):
                    ui.label(step.step_id).classes("font-medium")
                    ui.label(
                        step.description[:50] + "..."
                        if len(step.description) > 50
                        else step.description
                    ).classes("text-sm text-gray-600")
                if step.current_activity:
                    ui.badge(step.current_activity[:20], color="blue")
                # Skip button for pending/in_progress steps
                if step.status in ("pending", "in_progress"):

                    async def on_skip(sid: str = step.step_id) -> None:
                        if _state_mod.client:
                            success = await _state_mod.client.skip_step(sid)
                            if success:
                                ui.notify(f"Skipped {sid}", type="info")
                                steps = await _state_mod.client.get_progress()
                                state.update_steps(steps)
                                worktree_panel.refresh()

                    ui.button(icon="skip_next", on_click=on_skip).props(
                        "flat round size=sm color=gray"
                    ).tooltip("Skip this step")
                ui.icon("chevron_right", color="gray")

        if len(state.steps) > 10:
            ui.label(f"... and {len(state.steps) - 10} more").classes("text-sm text-gray-500 mt-2")


@ui.refreshable
def escalations_panel() -> None:
    """Escalations panel showing pending decisions."""
    with ui.card().classes("w-full"):
        with ui.row().classes("justify-between items-center mb-2"):
            ui.label("Escalations").classes("text-xl font-bold")
            if state.pending_escalation_count > 0:
                ui.badge(str(state.pending_escalation_count), color="red")

        if not state.escalations:
            ui.label("No pending escalations").classes("text-gray-500 italic")
            return

        for esc in state.escalations[:5]:
            with ui.card().classes("w-full mb-2 bg-yellow-50"):
                ui.label(esc.question).classes("font-medium")
                if esc.context:
                    ui.label(esc.context[:100]).classes("text-sm text-gray-600")

                with ui.row().classes("gap-2 mt-2"):
                    for opt in esc.options[:4]:

                        async def resolve(e: str = esc.id, o: str = opt.get("id", "")) -> None:
                            if _state_mod.client:
                                success = await _state_mod.client.resolve_escalation(e, o)
                                if success:
                                    escalations = await _state_mod.client.get_escalations()
                                    state.update_escalations(escalations)
                                    escalations_panel.refresh()
                                    ui.notify("Escalation resolved")

                        ui.button(
                            opt.get("label", "Option"),
                            on_click=resolve,
                        ).props("size=sm")


@ui.refreshable
def approvals_panel() -> None:
    """Approvals panel showing pending token approvals."""
    with ui.card().classes("w-full"):
        with ui.row().classes("justify-between items-center mb-2"):
            ui.label("Approvals").classes("text-xl font-bold")
            if state.pending_approval_count > 0:
                ui.badge(str(state.pending_approval_count), color="orange")

        if not state.pending_approvals:
            ui.label("No pending approvals").classes("text-gray-500 italic")
            return

        for approval in state.pending_approvals[:5]:

            async def approve(a_id: str = approval.id) -> None:
                if _state_mod.client:
                    success = await _state_mod.client.approve_request(a_id)
                    if success:
                        approvals = await _state_mod.client.get_pending_approvals()
                        state.update_approvals(approvals)
                        approvals_panel.refresh()
                        ui.notify("Approved")

            async def reject(a_id: str = approval.id) -> None:
                if _state_mod.client:
                    success = await _state_mod.client.reject_request(a_id)
                    if success:
                        approvals = await _state_mod.client.get_pending_approvals()
                        state.update_approvals(approvals)
                        approvals_panel.refresh()
                        ui.notify("Rejected")

            with ui.card().classes("w-full mb-2"):
                with ui.row().classes("justify-between items-start"):
                    with ui.column():
                        ui.label(format_approval_label(approval)).classes("font-medium")
                        te = approval.token_estimate
                        ui.label(f"~{te.total_input:,} tokens, ${te.estimated_cost:.3f}").classes(
                            "text-sm text-gray-600"
                        )
                    with ui.row().classes("gap-1"):
                        ui.button(icon="check", on_click=approve).props(
                            "flat color=positive size=sm"
                        )
                        ui.button(icon="close", on_click=reject).props(
                            "flat color=negative size=sm"
                        )


@ui.refreshable
def metrics_panel() -> None:
    """Metrics panel showing token usage and costs."""
    with ui.card().classes("w-full"):
        ui.label("Metrics").classes("text-xl font-bold mb-2")

        with ui.row().classes("gap-4"):
            with ui.column():
                ui.label("Input Tokens").classes("text-sm text-gray-600")
                ui.label(f"{state.metrics.total_input_tokens:,}").classes("text-lg font-medium")

            with ui.column():
                ui.label("Output Tokens").classes("text-sm text-gray-600")
                ui.label(f"{state.metrics.total_output_tokens:,}").classes("text-lg font-medium")

            with ui.column():
                ui.label("Total Cost").classes("text-sm text-gray-600")
                ui.label(f"${state.metrics.total_cost:.2f}").classes(
                    "text-lg font-medium text-green-600"
                )

        # Per-agent breakdown
        if state.metrics.by_agent:
            ui.separator().classes("my-4")
            ui.label("Per-Agent Breakdown").classes("text-lg font-medium mb-2")

            columns = [
                {"name": "agent", "label": "Agent", "field": "agent", "align": "left"},
                {"name": "tokens", "label": "Tokens", "field": "tokens", "align": "right"},
                {"name": "cost", "label": "Cost", "field": "cost", "align": "right"},
                {"name": "calls", "label": "Calls", "field": "calls", "align": "right"},
            ]
            rows = [
                {
                    "agent": summary.agent_type,
                    "tokens": f"{summary.total_tokens:,}",
                    "cost": f"${summary.cost:.3f}",
                    "calls": str(summary.invocations),
                }
                for summary in state.metrics.by_agent.values()
            ]
            ui.table(columns=columns, rows=rows).classes("w-full")


@ui.refreshable
async def activity_timeline_panel() -> None:
    """Activity timeline showing recent agent prompts/responses."""
    with ui.card().classes("w-full"):
        ui.label("Activity Timeline").classes("text-xl font-bold mb-2")

        if not _state_mod.client or not state.connected:
            ui.label("Connect to daemon to see activity").classes("text-gray-500 italic")
            return

        result = await _state_mod.client.get_activity_timeline(limit=10)
        entries = result.get("entries", [])

        if not entries:
            ui.label("No recent activity").classes("text-gray-500 italic")
            return

        for entry in entries:
            direction = entry.get("direction", "prompt")
            agent_type = entry.get("agent_type", "Agent")
            phase = entry.get("phase", "")
            step_id = entry.get("step_id", "")
            tokens = entry.get("tokens") or 0
            timestamp = entry.get("timestamp", "")

            # Direction icon and color
            if direction == "prompt":
                icon_name = "arrow_forward"
                icon_color = "blue"
            else:
                icon_name = "arrow_back"
                icon_color = "green"

            with ui.row().classes("items-center gap-2 py-1 border-b"):
                ui.icon(icon_name, color=icon_color)
                with ui.column().classes("flex-1"):
                    with ui.row().classes("items-center gap-2"):
                        ui.label(agent_type).classes("font-medium")
                        if phase:
                            ui.badge(phase, color="blue")
                    if step_id:
                        ui.label(f"Step: {step_id}").classes("text-sm text-gray-600")
                with ui.column().classes("text-right"):
                    ui.label(f"{tokens:,} tokens").classes("text-sm")
                    if timestamp:
                        # Show just the time portion if available
                        time_part = timestamp.split("T")[-1][:8] if "T" in timestamp else timestamp
                        ui.label(time_part).classes("text-xs text-gray-500")
