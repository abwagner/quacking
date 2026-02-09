"""
WebSocket client for connecting to the Quacking daemon.
"""

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from queue import Queue
from typing import Any

from websockets.sync.client import ClientConnection
from websockets.sync.client import connect as ws_connect


@dataclass
class DaemonStatus:
    """Status response from the daemon."""

    phase: str = "unknown"
    current_step: str | None = None
    steps_completed: int = 0
    steps_total: int = 0
    pending_escalations: int = 0
    builder_busy: bool = False
    connected: bool = False
    error: str | None = None
    project_name: str | None = None
    project_folder: str | None = None
    github_url: str | None = None


@dataclass
class Escalation:
    """An escalation requiring human decision."""

    id: str
    type: str
    urgency: str
    step_id: str
    question: str
    context: str = ""
    options: list[dict[str, Any]] = field(default_factory=list)
    created_at: str | None = None


@dataclass
class StepProgress:
    """Progress information for a build step."""

    step_id: str
    description: str
    status: str
    component: str | None = None
    dependencies: list[str] = field(default_factory=list)
    commit_hash: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    # Enhanced tracking
    current_activity: str | None = None  # What the builder is currently doing
    sub_tasks: list[dict[str, Any]] = field(default_factory=list)  # Sub-tasks within this step
    estimated_loc: int = 0
    testing_requirements: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    retry_count: int = 0


@dataclass
class Metrics:
    """Metrics summary from the daemon."""

    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost: float = 0.0
    by_agent: dict[str, Any] = field(default_factory=dict)


class QuackingDaemonClient:
    """
    Synchronous client for the Quacking daemon WebSocket API.

    Provides methods for querying status, controlling orchestration,
    and handling escalations.
    """

    def __init__(self, url: str = "ws://localhost:8765"):
        """
        Initialize the daemon client.

        Args:
            url: WebSocket URL of the daemon
        """
        self.url = url
        self._ws: ClientConnection | None = None
        self._request_id = 0
        self._event_queue: Queue[dict[str, Any]] = Queue()
        self._event_callbacks: list[Callable[..., Any]] = []
        self._listener_thread: threading.Thread | None = None
        self._running = False

    def connect(self) -> bool:
        """
        Connect to the daemon.

        Returns:
            True if connected successfully
        """
        try:
            self._ws = ws_connect(self.url, open_timeout=2, close_timeout=2)
            return True
        except Exception:
            self._ws = None
            return False

    def disconnect(self) -> None:
        """Disconnect from the daemon."""
        self._running = False
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

    def is_connected(self) -> bool:
        """Check if connected to daemon."""
        return self._ws is not None

    def _send_request(self, action: str, timeout: float = 5.0, **params: Any) -> dict[str, Any]:
        """
        Send a request to the daemon and wait for response.

        Args:
            action: The action to perform
            timeout: Timeout in seconds for waiting for response
            **params: Additional parameters

        Returns:
            Response data from daemon
        """
        if not self._ws:
            raise ConnectionError("Not connected to daemon")

        self._request_id += 1
        request_id = f"req-{self._request_id}"

        request = {"action": action, "request_id": request_id, **params}

        self._ws.send(json.dumps(request))

        # Wait for response with matching request_id (with timeout and max attempts)
        max_attempts = 10  # Prevent infinite loop
        for _ in range(max_attempts):
            try:
                response_text = self._ws.recv(timeout=timeout)
            except TimeoutError:
                raise TimeoutError(f"Timeout waiting for response to '{action}'")

            response: dict[str, Any] = json.loads(response_text)

            # Check if this is our response
            if response.get("request_id") == request_id:
                if response.get("type") == "error":
                    raise Exception(response.get("message", "Unknown error"))
                return response

            # Queue events for later processing
            if response.get("type") == "event":
                self._event_queue.put(response)

        raise TimeoutError(
            f"No response received for action '{action}' after {max_attempts} messages"
        )

    def get_status(self) -> DaemonStatus:
        """
        Get current orchestration status.

        Returns:
            DaemonStatus with current state
        """
        try:
            if not self.is_connected():
                connected = self.connect()
                if not connected:
                    return DaemonStatus(
                        connected=False,
                        error="Cannot connect to daemon. Is 'quacking daemon' running?",
                    )

            response = self._send_request("status")
            data = response.get("data", {})

            return DaemonStatus(
                phase=data.get("phase", "unknown"),
                current_step=data.get("current_step"),
                steps_completed=data.get("steps_completed", 0),
                steps_total=data.get("steps_total", 0),
                pending_escalations=data.get("pending_escalations", 0),
                builder_busy=data.get("builder_busy", False),
                connected=True,
                project_name=data.get("project_name"),
                project_folder=data.get("project_folder"),
                github_url=data.get("github_url"),
            )
        except Exception as e:
            # Disconnect on error so next call tries fresh connection
            self.disconnect()
            return DaemonStatus(connected=False, error=str(e))

    def get_progress(self) -> list[StepProgress]:
        """
        Get detailed progress for all steps.

        Returns:
            List of StepProgress objects
        """
        try:
            response = self._send_request("progress")
            data = response.get("data", {})
            steps = data.get("steps", [])

            return [
                StepProgress(
                    step_id=s.get("step_id", ""),
                    description=s.get("description", ""),
                    status=s.get("status", "unknown"),
                    component=s.get("component"),
                    dependencies=s.get("dependencies", []),
                    commit_hash=s.get("commit_hash"),
                    started_at=s.get("started_at"),
                    completed_at=s.get("completed_at"),
                    current_activity=s.get("current_activity"),
                    sub_tasks=s.get("sub_tasks", []),
                    estimated_loc=s.get("estimated_loc", 0),
                    testing_requirements=s.get("testing_requirements", []),
                    files_changed=s.get("files_changed", []),
                    retry_count=s.get("retry_count", 0),
                )
                for s in steps
            ]
        except Exception:
            return []

    def get_escalations(self) -> list[Escalation]:
        """
        Get pending escalations.

        Returns:
            List of Escalation objects
        """
        try:
            response = self._send_request("escalations")
            data = response.get("data", [])

            return [
                Escalation(
                    id=e.get("id", ""),
                    type=e.get("type", ""),
                    urgency=e.get("urgency", "medium"),
                    step_id=e.get("step_id", ""),
                    question=e.get("question", ""),
                    context=e.get("context", ""),
                    options=e.get("options", []),
                    created_at=e.get("created_at"),
                )
                for e in data
            ]
        except Exception:
            return []

    def resolve_escalation(
        self,
        escalation_id: str,
        decision: str,
        rationale: str | None = None,
    ) -> bool:
        """
        Resolve an escalation.

        Args:
            escalation_id: ID of the escalation
            decision: Option ID selected
            rationale: Optional explanation

        Returns:
            True if resolved successfully
        """
        try:
            params: dict[str, Any] = {
                "escalation_id": escalation_id,
                "decision": decision,
            }
            if rationale:
                params["rationale"] = rationale

            self._send_request("resolve", **params)
            return True
        except Exception:
            return False

    def get_metrics(self) -> Metrics:
        """
        Get metrics summary.

        Returns:
            Metrics object with token and cost data
        """
        try:
            response = self._send_request("metrics")
            data = response.get("data", {})

            return Metrics(
                total_input_tokens=data.get("total_input_tokens", 0),
                total_output_tokens=data.get("total_output_tokens", 0),
                total_cost=data.get("total_cost", 0.0),
                by_agent=data.get("by_agent", {}),
            )
        except Exception:
            return Metrics()

    def get_history(self, limit: int = 50) -> dict[str, Any]:
        """
        Get build history DAG.

        Args:
            limit: Maximum events to return

        Returns:
            History data with nodes and edges
        """
        try:
            response = self._send_request("history", limit=limit)
            data: dict[str, Any] = response.get("data", {"nodes": [], "edges": []})
            return data
        except Exception:
            return {"nodes": [], "edges": []}

    def pause(self) -> bool:
        """
        Pause the orchestration.

        Returns:
            True if pause signal sent
        """
        try:
            self._send_request("pause")
            return True
        except Exception:
            return False

    def resume(self) -> bool:
        """
        Resume paused orchestration.

        Returns:
            True if resume signal sent
        """
        try:
            self._send_request("resume")
            return True
        except Exception:
            return False

    def start(
        self,
        spec_path: str | None = None,
        spec_content: str | None = None,
        project_name: str | None = None,
        project_folder: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Start orchestration.

        Args:
            spec_path: Path to spec file
            spec_content: Inline spec content
            project_name: Name for the project
            project_folder: Folder where the project repo will be created

        Returns:
            Tuple of (success, error_message)
        """
        try:
            params: dict[str, Any] = {}
            if spec_path:
                params["spec_path"] = spec_path
            if spec_content:
                params["spec_content"] = spec_content
            if project_name:
                params["project_name"] = project_name
            if project_folder:
                params["project_folder"] = project_folder

            self._send_request("start", **params)
            return True, None
        except Exception as e:
            return False, str(e)

    def get_config(self) -> dict[str, Any]:
        """
        Get current configuration.

        Returns:
            Configuration dictionary
        """
        try:
            response = self._send_request("config")
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception:
            return {}

    def get_recoverable_projects(self) -> list[dict[str, Any]]:
        """
        Get list of projects that can be recovered.

        Returns:
            List of project dicts with recovery state
        """
        try:
            response = self._send_request("list_recoverable")
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception:
            return []

    def resume_project(self, project_id: str) -> tuple[bool, str | None]:
        """
        Resume a project from its saved build plan.

        Args:
            project_id: ID of the project to resume

        Returns:
            Tuple of (success, error_message)
        """
        try:
            self._send_request("resume_project", project_id=project_id)
            return True, None
        except Exception as e:
            return False, str(e)

    def load_project(self, project_path: str) -> tuple[bool, str | None]:
        """
        Load an existing project from a directory.

        Args:
            project_path: Path to the project directory

        Returns:
            Tuple of (success, error_message)
        """
        try:
            self._send_request("load_project", project_path=project_path)
            return True, None
        except Exception as e:
            return False, str(e)

    def start_planning(self) -> tuple[bool, str | None]:
        """
        Start planning for the currently loaded project.

        Uses the existing canonical spec file.

        Returns:
            Tuple of (success, error_message)
        """
        try:
            self._send_request("start_planning")
            return True, None
        except Exception as e:
            return False, str(e)

    def get_project_info(self) -> dict[str, Any]:
        """
        Get detailed info about the currently loaded project.

        Returns:
            Dict with project info including has_spec, has_build_plan, etc.
        """
        try:
            response = self._send_request("project_info")
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception:
            return {}

    def pop_events(self) -> list[dict[str, Any]]:
        """
        Get queued events.

        Returns:
            List of event dictionaries
        """
        events = []
        while not self._event_queue.empty():
            events.append(self._event_queue.get_nowait())
        return events

    # =========================================================================
    # Approval System Methods
    # =========================================================================

    def get_pending_approvals(self) -> list[dict[str, Any]]:
        """
        Get list of pending approval requests.

        Returns:
            List of pending request dicts
        """
        try:
            response = self._send_request("approval_pending")
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception:
            return []

    def approve_request(self, approval_id: str) -> bool:
        """
        Approve a pending request.

        Args:
            approval_id: ID of the approval request

        Returns:
            True if approved successfully
        """
        try:
            self._send_request("approval_approve", approval_id=approval_id)
            return True
        except Exception:
            return False

    def reject_request(self, approval_id: str, reason: str = "Rejected via GUI") -> bool:
        """
        Reject a pending request.

        Args:
            approval_id: ID of the approval request
            reason: Rejection reason

        Returns:
            True if rejected successfully
        """
        try:
            self._send_request("approval_reject", approval_id=approval_id, reason=reason)
            return True
        except Exception:
            return False

    def get_approval_history(self, limit: int = 50) -> dict[str, Any]:
        """
        Get request history and statistics.

        Args:
            limit: Maximum number of history entries

        Returns:
            Dict with history, stats, and trend data
        """
        try:
            response = self._send_request("approval_history", limit=limit)
            data: dict[str, Any] = response.get("data", {"history": [], "stats": {}, "trend": []})
            return data
        except Exception:
            return {"history": [], "stats": {}, "trend": []}

    def get_approval_config(self) -> dict[str, Any]:
        """
        Get current approval configuration.

        Returns:
            Dict with mode and threshold
        """
        try:
            response = self._send_request("approval_config")
            data: dict[str, Any] = response.get("data", {"mode": "always", "threshold": 10000})
            return data
        except Exception:
            return {"mode": "always", "threshold": 10000}

    def set_approval_config(self, mode: str | None = None, threshold: int | None = None) -> bool:
        """
        Update approval configuration.

        Args:
            mode: Approval mode (never, always, threshold)
            threshold: Token threshold for approval

        Returns:
            True if updated successfully
        """
        try:
            params: dict[str, Any] = {}
            if mode is not None:
                params["mode"] = mode
            if threshold is not None:
                params["threshold"] = threshold
            self._send_request("approval_config", **params)
            return True
        except Exception:
            return False

    # =========================================================================
    # Transcript Methods
    # =========================================================================

    def get_step_transcript(
        self,
        step_id: str,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """
        Get transcript entries for a specific step.

        Args:
            step_id: The step ID to get transcript for
            limit: Max entries to return (pagination)
            offset: Offset for pagination

        Returns:
            Dict with entries, total count, has_more flag
        """
        try:
            response = self._send_request(
                "step_transcript",
                step_id=step_id,
                limit=limit,
                offset=offset,
            )
            data: dict[str, Any] = response.get(
                "data", {"entries": [], "total": 0, "has_more": False}
            )
            return data
        except Exception:
            return {"entries": [], "total": 0, "has_more": False}

    def get_step_approvals(self, step_id: str | None = None) -> list[dict[str, Any]]:
        """
        Get pending approvals, optionally filtered by step.

        Args:
            step_id: Optional step ID to filter by

        Returns:
            List of pending approval dicts
        """
        try:
            params: dict[str, Any] = {}
            if step_id:
                params["step_id"] = step_id
            response = self._send_request("step_approvals", **params)
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception:
            return []

    def get_step_invocations(self, step_id: str) -> dict[str, Any]:
        """
        Get invocations (prompt/response pairs) for a specific step.

        Args:
            step_id: The step ID to get invocations for

        Returns:
            Dict with invocations list and total count
        """
        try:
            response = self._send_request("step_invocations", step_id=step_id)
            data: dict[str, Any] = response.get(
                "data", {"step_id": step_id, "invocations": [], "total": 0}
            )
            return data
        except Exception:
            return {"step_id": step_id, "invocations": [], "total": 0}

    def get_activity_timeline(self, limit: int = 30) -> dict[str, Any]:
        """
        Get recent transcript activity for the activity timeline.

        Args:
            limit: Max entries to return

        Returns:
            Dict with entries and total count
        """
        try:
            response = self._send_request("activity_timeline", limit=limit)
            data: dict[str, Any] = response.get("data", {"entries": [], "total": 0})
            return data
        except Exception:
            return {"entries": [], "total": 0}
