"""
Reactive state management for the Quacking GUI.

Provides a centralized state container that components can observe
and update. State changes trigger UI refreshes via NiceGUI's reactive system.

Also holds the global ``client`` reference so that all modules can access
the daemon connection without circular imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from quacking.core.logging import get_logger
from quacking.gui_next.client import (
    DaemonStatus,
    Escalation,
    Metrics,
    PendingApproval,
    StepProgress,
)

if TYPE_CHECKING:
    from quacking.gui_next.client import AsyncQuackingDaemonClient

logger = get_logger("quacking.gui_next.state")


@dataclass
class RateLimitRecord:
    """Record of a rate limit event."""

    agent_type: str
    model: str
    wait_seconds: int
    step_id: str
    timestamp: str


@dataclass
class ProjectSummary:
    """Summary of a project for multi-project views."""

    project_id: str
    name: str
    status: str = "unknown"
    phase: str = "idle"
    steps_completed: int = 0
    steps_total: int = 0
    total_cost: float = 0.0
    last_updated: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectSummary":
        """Parse a raw dict into a ProjectSummary."""
        return cls(
            project_id=data.get("project_id", ""),
            name=data.get("name", ""),
            status=data.get("status", "unknown"),
            phase=data.get("phase", "idle"),
            steps_completed=data.get("steps_completed", 0),
            steps_total=data.get("steps_total", 0),
            total_cost=data.get("total_cost", 0.0),
            last_updated=data.get("last_updated"),
        )

    @property
    def progress_percent(self) -> float:
        """Calculate completion percentage."""
        if self.steps_total == 0:
            return 0.0
        return (self.steps_completed / self.steps_total) * 100

    @property
    def status_color(self) -> str:
        """Get a badge color based on status."""
        colors = {
            "completed": "green",
            "building": "blue",
            "planning": "indigo",
            "reviewing": "purple",
            "failed": "red",
            "idle": "gray",
        }
        return colors.get(self.status, "gray")


@dataclass
class AppState:
    """
    Centralized application state.

    Components can read from this and trigger refreshes when state changes.
    """

    # Connection state
    connected: bool = False
    daemon_url: str = "ws://localhost:8765"
    error: str | None = None
    auth_token: str | None = None

    # Project state
    project_name: str | None = None
    project_folder: str | None = None
    project_id: str | None = None

    # Multi-project state
    projects: list[ProjectSummary] = field(default_factory=list)
    active_project_id: str | None = None

    # Orchestration state
    phase: str = "idle"
    current_step: str | None = None
    steps_completed: int = 0
    steps_total: int = 0
    builder_busy: bool = False

    # Data collections
    steps: list[StepProgress] = field(default_factory=list)
    escalations: list[Escalation] = field(default_factory=list)
    pending_approvals: list[PendingApproval] = field(default_factory=list)
    metrics: Metrics = field(default_factory=Metrics)
    history: dict[str, Any] = field(default_factory=lambda: {"nodes": [], "edges": []})

    # Rate limit tracking
    rate_limit_history: list[RateLimitRecord] = field(default_factory=list)
    rate_limit_active: bool = False
    rate_limit_message: str = ""

    # UI state
    current_page: str = "dashboard"
    selected_step: str | None = None
    sidebar_collapsed: bool = False

    def update_from_status(self, status: DaemonStatus) -> None:
        """Update state from a DaemonStatus response."""
        self.connected = status.connected
        self.error = status.error
        self.phase = status.phase
        self.current_step = status.current_step
        self.steps_completed = status.steps_completed
        self.steps_total = status.steps_total
        self.builder_busy = status.builder_busy
        self.project_name = status.project_name
        self.project_folder = status.project_folder

    def update_steps(self, steps: list[StepProgress]) -> None:
        """Update step progress list."""
        self.steps = steps

    def update_escalations(self, escalations: list[Escalation]) -> None:
        """Update escalations list."""
        self.escalations = escalations

    def update_approvals(self, approvals: list[PendingApproval]) -> None:
        """Update pending approvals list."""
        self.pending_approvals = approvals

    def update_metrics(self, metrics: Metrics) -> None:
        """Update metrics."""
        self.metrics = metrics

    def update_history(self, history: dict[str, Any]) -> None:
        """Update history DAG."""
        self.history = history

    @property
    def progress_percent(self) -> float:
        """Calculate completion percentage."""
        if self.steps_total == 0:
            return 0.0
        return (self.steps_completed / self.steps_total) * 100

    @property
    def has_project(self) -> bool:
        """Check if a project is loaded."""
        return self.project_name is not None

    @property
    def is_running(self) -> bool:
        """Check if orchestration is running."""
        return self.phase in ("planning", "building", "reviewing")

    @property
    def pending_escalation_count(self) -> int:
        """Get count of pending escalations."""
        return len(self.escalations)

    @property
    def pending_approval_count(self) -> int:
        """Get count of pending approvals."""
        return len(self.pending_approvals)

    @property
    def project_count(self) -> int:
        """Get count of tracked projects."""
        return len(self.projects)

    @property
    def has_multiple_projects(self) -> bool:
        """Check if multiple projects are being tracked."""
        return len(self.projects) > 1

    def update_projects(self, projects: list[ProjectSummary]) -> None:
        """Update the multi-project list."""
        self.projects = projects

    def set_active_project(self, project_id: str) -> None:
        """Set the active project by ID."""
        self.active_project_id = project_id

    def remove_project(self, project_id: str) -> None:
        """Remove a project from the list."""
        self.projects = [p for p in self.projects if p.project_id != project_id]
        if self.active_project_id == project_id:
            self.active_project_id = None


# Global state instance
state = AppState()

# Global client instance (shared across all gui_next modules)
client: AsyncQuackingDaemonClient | None = None


def reset_state() -> None:
    """Reset state to defaults (e.g., when disconnecting)."""
    global state
    state = AppState(daemon_url=state.daemon_url, auth_token=state.auth_token)


async def refresh_all_data() -> None:
    """Fetch all data from the daemon and update state."""
    if not client:
        return

    logger.debug("refresh_all_data")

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


async def disconnect_from_daemon() -> None:
    """Disconnect from the daemon and reset state."""
    global client
    if client:
        await client.disconnect()
        client = None
    reset_state()
    logger.info("disconnected_from_daemon")
