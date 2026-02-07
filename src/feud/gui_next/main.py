"""
NiceGUI application entry point for the Feud GUI.

Provides a real-time dashboard with WebSocket push updates.
"""

import asyncio
from typing import Any

from nicegui import app, ui

from feud.gui_next.client import AsyncFeudDaemonClient
from feud.gui_next.state import reset_state, state

# Global client instance
client: AsyncFeudDaemonClient | None = None


# =============================================================================
# Event Handlers
# =============================================================================


async def handle_daemon_event(event: dict[str, Any]) -> None:
    """Handle push events from the daemon.

    The daemon broadcasts: {"type": "event", "event": "<name>", "data": {...}}
    """
    event_name = event.get("event", "")

    if event_name == "step.complete":
        # Refresh step progress
        if client:
            steps = await client.get_progress()
            state.update_steps(steps)
            status_panel.refresh()
            worktree_panel.refresh()

    elif event_name == "escalation.new":
        # Refresh escalations and show notification
        if client:
            escalations = await client.get_escalations()
            state.update_escalations(escalations)
            escalations_panel.refresh()
            ui.notify("New escalation requires attention", type="warning")

    elif event_name == "approval.needed":
        # Refresh approvals
        if client:
            approvals = await client.get_pending_approvals()
            state.update_approvals(approvals)
            approvals_panel.refresh()
            ui.notify("Approval required", type="info")

    elif event_name in ("orchestration.started", "orchestration.complete", "orchestration.failed"):
        # Refresh status on orchestration lifecycle events
        if client:
            status = await client.get_status()
            state.update_from_status(status)
            status_panel.refresh()
            if event_name == "orchestration.failed":
                ui.notify("Orchestration failed", type="negative")
            elif event_name == "orchestration.complete":
                ui.notify("Orchestration complete", type="positive")

    elif event_name == "phase.changed":
        # Refresh status
        if client:
            status = await client.get_status()
            state.update_from_status(status)
            status_panel.refresh()


async def connect_to_daemon(notify: bool = True) -> None:
    """Connect to the daemon and start listening for events."""
    global client

    try:
        if client and client.is_connected():
            if notify:
                ui.notify("Already connected", type="info")
            return

        if notify:
            ui.notify(f"Connecting to {state.daemon_url}...", type="info")

        client = AsyncFeudDaemonClient(state.daemon_url)
        client.on_event(handle_daemon_event)

        connected = await client.connect()
        if connected:
            state.connected = True
            state.error = None
            await refresh_all_data()
            if notify:
                ui.notify("Connected to daemon", type="positive")
            status_panel.refresh()
        else:
            state.connected = False
            state.error = "Failed to connect to daemon"
            if notify:
                ui.notify("Cannot connect to daemon", type="negative")
            status_panel.refresh()
    except Exception as e:
        state.connected = False
        state.error = str(e)
        if notify:
            ui.notify(f"Connection error: {e}", type="negative")
        status_panel.refresh()


async def disconnect_from_daemon() -> None:
    """Disconnect from the daemon."""
    global client
    if client:
        await client.disconnect()
        client = None
    reset_state()


async def refresh_all_data() -> None:
    """Fetch all data from the daemon."""
    if not client:
        return

    status = await client.get_status()
    state.update_from_status(status)

    steps = await client.get_progress()
    state.update_steps(steps)

    escalations = await client.get_escalations()
    state.update_escalations(escalations)

    approvals = await client.get_pending_approvals()
    state.update_approvals(approvals)

    metrics = await client.get_metrics()
    state.update_metrics(metrics)


# =============================================================================
# UI Components
# =============================================================================


@ui.refreshable
def status_panel() -> None:
    """Status panel showing current phase and progress."""
    with ui.card().classes("w-full"):
        ui.label("Status").classes("text-xl font-bold mb-2")

        if not state.connected:
            with ui.row().classes("items-center gap-2"):
                ui.icon("cloud_off", color="red")
                ui.label(state.error or "Not connected").classes("text-red-500")

            ui.button("Connect", on_click=connect_to_daemon).classes("mt-2")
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
                    if client:
                        ui.notify("Pausing...", type="info")
                        success = await client.pause()
                        if success:
                            ui.notify("Paused", type="positive")
                            status = await client.get_status()
                            state.update_from_status(status)
                            status_panel.refresh()

                ui.button("Pause", icon="pause", on_click=on_pause).props("color=warning")

            elif state.phase == "paused":

                async def on_resume() -> None:
                    if client:
                        ui.notify("Resuming...", type="info")
                        success = await client.resume()
                        if success:
                            ui.notify("Resumed", type="positive")
                            status = await client.get_status()
                            state.update_from_status(status)
                            status_panel.refresh()

                ui.button("Resume", icon="play_arrow", on_click=on_resume).props("color=primary")


def show_step_detail_dialog(step: Any) -> None:
    """Show a dialog with full step details and transcripts."""

    async def load_invocations() -> None:
        """Load step invocations (prompt/response pairs)."""
        if client:
            result = await client.get_step_invocations(step.step_id)
            invocations = result.get("invocations", [])
            invocations_container.clear()
            with invocations_container:
                if invocations:
                    for inv in invocations:
                        with ui.expansion(
                            f"{inv.get('agent_type', 'Agent')} - {inv.get('phase', '')} "
                            f"({inv.get('tokens', 0):,} tokens)"
                        ).classes("w-full"):
                            if inv.get("prompt"):
                                ui.label("Prompt:").classes("font-bold mt-2")
                                prompt_text = inv["prompt"][:3000]
                                if len(inv["prompt"]) > 3000:
                                    prompt_text += "\n... (truncated)"
                                ui.code(prompt_text, language="markdown").classes("w-full")

                            if inv.get("response"):
                                ui.label("Response:").classes("font-bold mt-2")
                                response_text = inv["response"][:3000]
                                if len(inv["response"]) > 3000:
                                    response_text += "\n... (truncated)"
                                ui.code(response_text, language="markdown").classes("w-full")
                else:
                    ui.label("No invocations recorded yet").classes("text-gray-500 italic")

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
            ui.label("Loading...").classes("text-gray-500 italic")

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
                            if client:
                                success = await client.resolve_escalation(e, o)
                                if success:
                                    escalations = await client.get_escalations()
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

            async def approve(a_id: str = approval.get("id", "")) -> None:
                if client:
                    success = await client.approve_request(a_id)
                    if success:
                        approvals = await client.get_pending_approvals()
                        state.update_approvals(approvals)
                        approvals_panel.refresh()
                        ui.notify("Approved")

            async def reject(a_id: str = approval.get("id", "")) -> None:
                if client:
                    success = await client.reject_request(a_id)
                    if success:
                        approvals = await client.get_pending_approvals()
                        state.update_approvals(approvals)
                        approvals_panel.refresh()
                        ui.notify("Rejected")

            with ui.card().classes("w-full mb-2"):
                with ui.row().classes("justify-between items-start"):
                    with ui.column():
                        ui.label(
                            f"{approval.get('agent_type', 'Agent')} - {approval.get('phase', '')}"
                        ).classes("font-medium")
                        token_est = approval.get("token_estimate", {})
                        ui.label(
                            f"~{token_est.get('total_input', 0):,} tokens, ${token_est.get('estimated_cost', 0):.3f}"
                        ).classes("text-sm text-gray-600")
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


@ui.refreshable
async def activity_timeline_panel() -> None:
    """Activity timeline showing recent agent prompts/responses."""
    with ui.card().classes("w-full"):
        ui.label("Activity Timeline").classes("text-xl font-bold mb-2")

        if not client or not state.connected:
            ui.label("Connect to daemon to see activity").classes("text-gray-500 italic")
            return

        result = await client.get_activity_timeline(limit=10)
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


def open_folder_dialog() -> str | None:
    """Open a native folder selection dialog using AppleScript on macOS."""
    import platform
    import subprocess

    if platform.system() == "Darwin":
        # Use AppleScript on macOS
        script = """
        tell application "System Events"
            activate
            set theFolder to choose folder with prompt "Select Folder"
            return POSIX path of theFolder
        end tell
        """
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0 and result.stdout.strip():
                path = result.stdout.strip()
                # Remove trailing slash if present
                return path.rstrip("/")
            return None
        except Exception:
            return None
    else:
        # Fallback for other platforms - use zenity or kdialog if available
        try:
            result = subprocess.run(
                ["zenity", "--file-selection", "--directory"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            pass
        return None


def open_file_dialog(filetypes: list[tuple[str, str]] | None = None) -> str | None:
    """Open a native file selection dialog using AppleScript on macOS."""
    import platform
    import subprocess

    if platform.system() == "Darwin":
        # Use AppleScript on macOS
        script = """
        tell application "System Events"
            activate
            set theFile to choose file with prompt "Select File"
            return POSIX path of theFile
        end tell
        """
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
            return None
        except Exception:
            return None
    else:
        # Fallback for other platforms
        try:
            result = subprocess.run(
                ["zenity", "--file-selection"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                return result.stdout.strip()
        except Exception:
            pass
        return None


# =============================================================================
# Page Layout
# =============================================================================


def create_sidebar() -> None:
    """Create the sidebar navigation."""
    with ui.left_drawer().classes("bg-gray-100"):
        ui.label("Feud").classes("text-2xl font-bold mb-4")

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


@ui.page("/")
async def dashboard_page() -> None:
    """Main dashboard page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Dashboard").classes("text-3xl font-bold mb-4")

        with ui.row().classes("w-full gap-4"):
            with ui.column().classes("flex-1"):
                status_panel()
                metrics_panel()

            with ui.column().classes("flex-1"):
                escalations_panel()
                approvals_panel()

        with ui.row().classes("w-full gap-4 mt-4"):
            with ui.column().classes("flex-1"):
                worktree_panel()
            with ui.column().classes("flex-1"):
                await activity_timeline_panel()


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
        # Projects Card (at top) - Current project, Load, Start New buttons
        # =====================================================================
        with ui.card().classes("w-full mb-4"):
            ui.label("Projects").classes("text-xl font-bold mb-4")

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
                                        if not client:
                                            ui.notify("Not connected to daemon", type="negative")
                                            return
                                        ui.notify("Starting planning...", type="info")
                                        success, error = await client.start_planning()
                                        if success:
                                            ui.notify("Planning started", type="positive")
                                            status = await client.get_status()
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
                            if not client:
                                ui.notify("Not connected to daemon", type="negative")
                                return
                            ui.notify(f"Loading {folder}...", type="info")
                            success, error = await client.load_project(folder)
                            if success:
                                ui.notify("Project loaded", type="positive")
                                status = await client.get_status()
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
                        if not client:
                            ui.notify("Not connected to daemon", type="negative")
                            return

                        ui.notify("Creating project...", type="info")
                        success, error = await client.start(
                            spec_path=None,
                            spec_content=uploaded_spec_content["content"],
                            project_name=project_name_input.value,
                            project_folder=selected_output_folder["path"],
                        )
                        if success:
                            ui.notify("Project created", type="positive")
                            show_new_project_form["visible"] = False
                            status = await client.get_status()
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

            if client and state.connected:
                recoverable = await client.get_recoverable_projects()
                if recoverable:
                    for proj in recoverable[:10]:
                        project_id = proj.get("project_id", "Unknown")
                        path = proj.get("path", "")
                        has_plan = proj.get("has_build_plan", False)

                        async def resume_project(pid: str = project_id) -> None:
                            if client:
                                ui.notify(f"Resuming {pid}...", type="info")
                                success, error = await client.resume_project(pid)
                                if success:
                                    ui.notify(f"Resumed {pid}", type="positive")
                                    status = await client.get_status()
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


@ui.page("/worktree")
async def worktree_page() -> None:
    """Full work tree page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Work Tree").classes("text-3xl font-bold mb-4")
        worktree_panel()


@ui.page("/escalations")
async def escalations_page() -> None:
    """Full escalations page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Escalations").classes("text-3xl font-bold mb-4")
        escalations_panel()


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

                    if client and state.connected:
                        config = await client.get_approval_config()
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
                            if client:
                                ui.notify("Saving configuration...", type="info")
                                success = await client.set_approval_config(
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

                    if client and state.connected:
                        history = await client.get_approval_history()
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
                                status = item.get("status", "unknown")
                                status_colors = {
                                    "approved": "green",
                                    "auto_approved": "blue",
                                    "rejected": "red",
                                    "pending": "orange",
                                }
                                with ui.row().classes("items-center gap-2 py-1 border-b"):
                                    ui.badge(
                                        status.replace("_", " ").title(),
                                        color=status_colors.get(status, "gray"),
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


@ui.page("/metrics")
async def metrics_page() -> None:
    """Full metrics page."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Metrics").classes("text-3xl font-bold mb-4")
        metrics_panel()


@ui.page("/history")
async def history_page() -> None:
    """Build history page showing event timeline."""
    create_sidebar()

    with ui.column().classes("w-full p-4"):
        ui.label("Build History").classes("text-3xl font-bold mb-4")

        if not client or not state.connected:
            ui.label("Connect to daemon to see build history").classes("text-gray-500 italic")
            return

        # Fetch history
        history = await client.get_history(limit=100)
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


# =============================================================================
# App Lifecycle
# =============================================================================


@app.on_connect
async def on_client_connect() -> None:
    """Run when a client connects - connect to daemon if not already connected."""
    if not (client and client.is_connected()):
        await connect_to_daemon(notify=False)


@app.on_shutdown
async def on_shutdown() -> None:
    """Run on app shutdown."""
    await disconnect_from_daemon()


def run_app(
    port: int = 8080,
    daemon_url: str = "ws://localhost:8765",
    reload: bool = False,
) -> None:
    """
    Run the NiceGUI application.

    Args:
        port: Port to run on
        daemon_url: WebSocket URL of the Feud daemon
        reload: Enable auto-reload for development
    """
    state.daemon_url = daemon_url

    ui.run(
        title="Feud - VDD Dashboard",
        port=port,
        reload=reload,
        show=False,  # Don't auto-open browser (CLI handles this)
    )


if __name__ == "__main__":
    run_app()
