"""
Async WebSocket client for connecting to the Quacking daemon.

Designed for use with NiceGUI's async event loop. Provides:
- Async request/response methods
- Background event listener for push updates
- Event handler registration for real-time UI updates
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect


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
    current_activity: str | None = None
    sub_tasks: list[dict[str, Any]] = field(default_factory=list)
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


# Type alias for event handlers
EventHandler = Callable[[dict[str, Any]], Awaitable[None] | None]


class AsyncQuackingDaemonClient:
    """
    Async client for the Quacking daemon WebSocket API.

    Designed for NiceGUI integration with:
    - Async request/response pattern
    - Background event listener
    - Event handler registration for push updates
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
        self._pending_requests: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._event_handlers: list[EventHandler] = []
        self._listener_task: asyncio.Task[None] | None = None
        self._running = False

    async def connect(self) -> bool:
        """
        Connect to the daemon and start the event listener.

        Returns:
            True if connected successfully
        """
        try:
            self._ws = await ws_connect(self.url, open_timeout=2, close_timeout=2)
            self._running = True
            self._listener_task = asyncio.create_task(self._listen_for_messages())
            return True
        except Exception:
            self._ws = None
            return False

    async def disconnect(self) -> None:
        """Disconnect from the daemon."""
        self._running = False
        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    def is_connected(self) -> bool:
        """Check if connected to daemon."""
        return self._ws is not None and self._running

    def on_event(self, handler: EventHandler) -> None:
        """
        Register an event handler for push updates.

        Args:
            handler: Async or sync callable that receives event dict
        """
        self._event_handlers.append(handler)

    def off_event(self, handler: EventHandler) -> None:
        """
        Unregister an event handler.

        Args:
            handler: Handler to remove
        """
        if handler in self._event_handlers:
            self._event_handlers.remove(handler)

    async def _listen_for_messages(self) -> None:
        """Background task to receive and dispatch messages."""
        if not self._ws:
            return

        try:
            async for message in self._ws:
                if not self._running:
                    break

                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    continue

                # Check if this is a response to a pending request
                request_id = data.get("request_id")
                if request_id and request_id in self._pending_requests:
                    future = self._pending_requests.pop(request_id)
                    if not future.done():
                        future.set_result(data)
                    continue

                # Otherwise, dispatch as an event
                if data.get("type") == "event":
                    await self._dispatch_event(data)

        except Exception:
            # Connection closed or error
            self._running = False

    async def _dispatch_event(self, event: dict[str, Any]) -> None:
        """Dispatch event to all registered handlers."""
        for handler in self._event_handlers:
            try:
                result = handler(event)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                pass  # Don't let handler errors crash the listener

    async def _send_request(
        self, action: str, timeout: float = 5.0, **params: Any
    ) -> dict[str, Any]:
        """
        Send a request to the daemon and wait for response.

        Args:
            action: The action to perform
            timeout: Timeout in seconds
            **params: Additional parameters

        Returns:
            Response data from daemon
        """
        if not self._ws:
            raise ConnectionError("Not connected to daemon")

        self._request_id += 1
        request_id = f"req-{self._request_id}"

        request = {"action": action, "request_id": request_id, **params}

        # Create future for response
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending_requests[request_id] = future

        try:
            await self._ws.send(json.dumps(request))
            response = await asyncio.wait_for(future, timeout=timeout)

            if response.get("type") == "error":
                raise Exception(response.get("message", "Unknown error"))

            return response
        except TimeoutError:
            self._pending_requests.pop(request_id, None)
            raise TimeoutError(f"Timeout waiting for response to '{action}'")

    # =========================================================================
    # Status & Progress Methods
    # =========================================================================

    async def get_status(self) -> DaemonStatus:
        """Get current orchestration status."""
        try:
            if not self.is_connected():
                connected = await self.connect()
                if not connected:
                    return DaemonStatus(
                        connected=False,
                        error="Cannot connect to daemon. Is 'quacking daemon' running?",
                    )

            response = await self._send_request("status")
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
            await self.disconnect()
            return DaemonStatus(connected=False, error=str(e))

    async def get_progress(self) -> list[StepProgress]:
        """Get detailed progress for all steps."""
        try:
            response = await self._send_request("progress")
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

    async def get_escalations(self) -> list[Escalation]:
        """Get pending escalations."""
        try:
            response = await self._send_request("escalations")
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

    async def resolve_escalation(
        self,
        escalation_id: str,
        decision: str,
        rationale: str | None = None,
    ) -> bool:
        """Resolve an escalation."""
        try:
            params: dict[str, Any] = {
                "escalation_id": escalation_id,
                "decision": decision,
            }
            if rationale:
                params["rationale"] = rationale

            await self._send_request("resolve", **params)
            return True
        except Exception:
            return False

    async def get_metrics(self) -> Metrics:
        """Get metrics summary."""
        try:
            response = await self._send_request("metrics")
            data = response.get("data", {})

            return Metrics(
                total_input_tokens=data.get("total_input_tokens", 0),
                total_output_tokens=data.get("total_output_tokens", 0),
                total_cost=data.get("total_cost", 0.0),
                by_agent=data.get("by_agent", {}),
            )
        except Exception:
            return Metrics()

    async def get_history(self, limit: int = 50) -> dict[str, Any]:
        """Get build history DAG."""
        try:
            response = await self._send_request("history", limit=limit)
            data: dict[str, Any] = response.get("data", {"nodes": [], "edges": []})
            return data
        except Exception:
            return {"nodes": [], "edges": []}

    # =========================================================================
    # Control Methods
    # =========================================================================

    async def pause(self) -> bool:
        """Pause the orchestration."""
        try:
            await self._send_request("pause")
            return True
        except Exception:
            return False

    async def resume(self) -> bool:
        """Resume paused orchestration."""
        try:
            await self._send_request("resume")
            return True
        except Exception:
            return False

    async def start(
        self,
        spec_path: str | None = None,
        spec_content: str | None = None,
        project_name: str | None = None,
        project_folder: str | None = None,
    ) -> tuple[bool, str | None]:
        """Start orchestration."""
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

            await self._send_request("start", **params)
            return True, None
        except Exception as e:
            return False, str(e)

    async def get_config(self) -> dict[str, Any]:
        """Get current configuration."""
        try:
            response = await self._send_request("config")
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception:
            return {}

    # =========================================================================
    # Project Methods
    # =========================================================================

    async def get_recoverable_projects(self) -> list[dict[str, Any]]:
        """Get list of projects that can be recovered."""
        try:
            response = await self._send_request("list_recoverable")
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception:
            return []

    async def resume_project(self, project_id: str) -> tuple[bool, str | None]:
        """Resume a project from its saved build plan."""
        try:
            await self._send_request("resume_project", project_id=project_id)
            return True, None
        except Exception as e:
            return False, str(e)

    async def load_project(self, project_path: str) -> tuple[bool, str | None]:
        """Load an existing project from a directory."""
        try:
            await self._send_request("load_project", project_path=project_path)
            return True, None
        except Exception as e:
            return False, str(e)

    async def start_planning(self) -> tuple[bool, str | None]:
        """Start planning for the currently loaded project."""
        try:
            await self._send_request("start_planning")
            return True, None
        except Exception as e:
            return False, str(e)

    async def get_project_info(self) -> dict[str, Any]:
        """Get detailed info about the currently loaded project."""
        try:
            response = await self._send_request("project_info")
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception:
            return {}

    # =========================================================================
    # Approval Methods
    # =========================================================================

    async def get_pending_approvals(self) -> list[dict[str, Any]]:
        """Get list of pending approval requests."""
        try:
            response = await self._send_request("approval_pending")
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception:
            return []

    async def approve_request(self, approval_id: str) -> bool:
        """Approve a pending request."""
        try:
            await self._send_request("approval_approve", approval_id=approval_id)
            return True
        except Exception:
            return False

    async def reject_request(self, approval_id: str, reason: str = "Rejected via GUI") -> bool:
        """Reject a pending request."""
        try:
            await self._send_request("approval_reject", approval_id=approval_id, reason=reason)
            return True
        except Exception:
            return False

    async def get_approval_history(self, limit: int = 50) -> dict[str, Any]:
        """Get request history and statistics."""
        try:
            response = await self._send_request("approval_history", limit=limit)
            data: dict[str, Any] = response.get("data", {"history": [], "stats": {}, "trend": []})
            return data
        except Exception:
            return {"history": [], "stats": {}, "trend": []}

    async def get_approval_config(self) -> dict[str, Any]:
        """Get current approval configuration."""
        try:
            response = await self._send_request("approval_config")
            data: dict[str, Any] = response.get("data", {"mode": "always", "threshold": 10000})
            return data
        except Exception:
            return {"mode": "always", "threshold": 10000}

    async def set_approval_config(
        self, mode: str | None = None, threshold: int | None = None
    ) -> bool:
        """Update approval configuration."""
        try:
            params: dict[str, Any] = {}
            if mode is not None:
                params["mode"] = mode
            if threshold is not None:
                params["threshold"] = threshold
            await self._send_request("approval_config", **params)
            return True
        except Exception:
            return False

    # =========================================================================
    # Transcript Methods
    # =========================================================================

    async def get_step_transcript(
        self,
        step_id: str,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Get transcript entries for a specific step."""
        try:
            response = await self._send_request(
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

    async def get_step_approvals(self, step_id: str | None = None) -> list[dict[str, Any]]:
        """Get pending approvals, optionally filtered by step."""
        try:
            params: dict[str, Any] = {}
            if step_id:
                params["step_id"] = step_id
            response = await self._send_request("step_approvals", **params)
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception:
            return []

    async def get_step_invocations(self, step_id: str) -> dict[str, Any]:
        """Get invocations (prompt/response pairs) for a specific step."""
        try:
            response = await self._send_request("step_invocations", step_id=step_id)
            data: dict[str, Any] = response.get(
                "data", {"step_id": step_id, "invocations": [], "total": 0}
            )
            return data
        except Exception:
            return {"step_id": step_id, "invocations": [], "total": 0}

    async def get_activity_timeline(self, limit: int = 30) -> dict[str, Any]:
        """Get recent transcript activity for the activity timeline."""
        try:
            response = await self._send_request("activity_timeline", limit=limit)
            data: dict[str, Any] = response.get("data", {"entries": [], "total": 0})
            return data
        except Exception:
            return {"entries": [], "total": 0}
