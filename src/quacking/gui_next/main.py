"""
NiceGUI application entry point for the Quacking GUI.

Slim orchestrator that wires event handlers, connection management,
page routes, and app lifecycle together.
"""

from typing import Any

from nicegui import app, ui

# Import pages package to register all @ui.page routes
import quacking.gui_next.pages  # noqa: F401
import quacking.gui_next.state as _state_mod
from quacking.gui_next.client import AsyncQuackingDaemonClient
from quacking.gui_next.components.panels import (
    approvals_panel,
    escalations_panel,
    status_panel,
    worktree_panel,
)
from quacking.gui_next.state import disconnect_from_daemon, refresh_all_data, state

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
        if _state_mod.client:
            steps = await _state_mod.client.get_progress()
            state.update_steps(steps)
            status_panel.refresh()
            worktree_panel.refresh()

    elif event_name == "escalation.new":
        # Refresh escalations and show notification
        if _state_mod.client:
            escalations = await _state_mod.client.get_escalations()
            state.update_escalations(escalations)
            escalations_panel.refresh()
            ui.notify("New escalation requires attention", type="warning")

    elif event_name == "approval.needed":
        # Refresh approvals
        if _state_mod.client:
            approvals = await _state_mod.client.get_pending_approvals()
            state.update_approvals(approvals)
            approvals_panel.refresh()
            ui.notify("Approval required", type="info")

    elif event_name in ("orchestration.started", "orchestration.complete", "orchestration.failed"):
        # Refresh status on orchestration lifecycle events
        if _state_mod.client:
            status = await _state_mod.client.get_status()
            state.update_from_status(status)
            status_panel.refresh()
            if event_name == "orchestration.failed":
                ui.notify("Orchestration failed", type="negative")
            elif event_name == "orchestration.complete":
                ui.notify("Orchestration complete", type="positive")

    elif event_name == "rate_limit.hit":
        # Show rate limit warning notification
        data = event.get("data", {})
        model = data.get("model", "unknown")
        wait = data.get("wait_seconds", 0)
        step_id = data.get("step_id", "")
        agent = data.get("agent_type", "")
        ui.notify(
            f"Rate limit hit: {agent} ({model}) — waiting {wait}s"
            + (f" [step {step_id}]" if step_id else ""),
            type="warning",
            timeout=wait * 1000,  # Keep visible for the wait duration
        )

    elif event_name == "phase.changed":
        # Refresh status
        if _state_mod.client:
            status = await _state_mod.client.get_status()
            state.update_from_status(status)
            status_panel.refresh()


async def connect_to_daemon(notify: bool = True) -> None:
    """Connect to the daemon and start listening for events."""
    try:
        if _state_mod.client and _state_mod.client.is_connected():
            if notify:
                ui.notify("Already connected", type="info")
            return

        if notify:
            ui.notify(f"Connecting to {state.daemon_url}...", type="info")

        _state_mod.client = AsyncQuackingDaemonClient(state.daemon_url)
        _state_mod.client.on_event(handle_daemon_event)

        connected = await _state_mod.client.connect()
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


# =============================================================================
# App Lifecycle
# =============================================================================


@app.on_connect
async def on_client_connect() -> None:
    """Run when a client connects - connect to daemon if not already connected."""
    if not (_state_mod.client and _state_mod.client.is_connected()):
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
        daemon_url: WebSocket URL of the Quacking daemon
        reload: Enable auto-reload for development
    """
    state.daemon_url = daemon_url

    ui.run(
        title="Quacking - VDD Dashboard",
        port=port,
        reload=reload,
        show=False,  # Don't auto-open browser (CLI handles this)
    )


if __name__ == "__main__":
    run_app()
