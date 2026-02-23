"""
Async WebSocket client for connecting to the Quacking daemon.

Designed for use with NiceGUI's async event loop. Provides:
- Async request/response methods
- Background event listener for push updates
- Event handler registration for real-time UI updates
- Automatic reconnection with exponential backoff
- Structured logging via structlog
"""

import asyncio
import json
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as ws_connect

from quacking.core.logging import get_logger

logger = get_logger("quacking.gui_next.client")


# =============================================================================
# Data Models
# =============================================================================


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
    ci_passed: bool | None = None
    ci_details: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentMetricsSummary:
    """Per-agent metrics summary for GUI display."""

    agent_type: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost: float = 0.0
    invocations: int = 0


@dataclass
class StepMetrics:
    """Per-step metrics for detailed tracking."""

    step_id: str
    agent_type: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    duration_seconds: float = 0.0
    model: str = ""


@dataclass
class Metrics:
    """Metrics summary from the daemon."""

    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost: float = 0.0
    by_agent: dict[str, AgentMetricsSummary] = field(default_factory=dict)
    by_model: dict[str, AgentMetricsSummary] = field(default_factory=dict)
    by_step: list[StepMetrics] = field(default_factory=list)
    total_duration_seconds: float = 0.0


@dataclass
class GUIFinding:
    """A code review finding for GUI display."""

    id: str
    step_id: str
    category: str = ""
    severity: str = "medium"
    description: str = ""
    blocking: bool = False
    code_location: str = ""
    evidence: str = ""
    dimension: str = ""
    status: str = "open"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GUIFinding":
        """Parse a raw dict into a GUIFinding."""
        return cls(
            id=data.get("id", ""),
            step_id=data.get("step_id", ""),
            category=data.get("category", ""),
            severity=data.get("severity", "medium"),
            description=data.get("description", ""),
            blocking=data.get("blocking", False),
            code_location=data.get("code_location", ""),
            evidence=data.get("evidence", ""),
            dimension=data.get("dimension", ""),
            status=data.get("status", "open"),
        )


@dataclass
class DaemonEvent:
    """Typed wrapper for a push event from the daemon."""

    type: str = "event"
    event: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "DaemonEvent":
        """Parse a raw dict into a DaemonEvent."""
        return cls(
            type=raw.get("type", "event"),
            event=raw.get("event", ""),
            data=raw.get("data", {}),
        )


@dataclass
class ApprovalTokenEstimate:
    """Token estimate for an approval request."""

    input_tokens: int = 0
    cached_tokens: int = 0
    estimated_output_tokens: int = 0
    estimated_cost: float = 0.0
    total_input: int = 0


@dataclass
class PendingApproval:
    """A pending approval request as seen by the GUI."""

    id: str
    agent_type: str
    step_id: str | None = None
    project_id: str | None = None
    phase: str | None = None
    model: str = ""
    system_prompt_preview: str = ""
    user_message_preview: str = ""
    token_estimate: ApprovalTokenEstimate = field(default_factory=ApprovalTokenEstimate)
    messages_count: int = 0
    created_at: str | None = None
    status: str = "pending"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PendingApproval":
        """Parse a raw dict into a PendingApproval."""
        te = data.get("token_estimate", {})
        return cls(
            id=data.get("id", ""),
            agent_type=data.get("agent_type", ""),
            step_id=data.get("step_id"),
            project_id=data.get("project_id"),
            phase=data.get("phase"),
            model=data.get("model", ""),
            system_prompt_preview=data.get("system_prompt_preview", ""),
            user_message_preview=data.get("user_message_preview", ""),
            token_estimate=ApprovalTokenEstimate(
                input_tokens=te.get("input_tokens", 0),
                cached_tokens=te.get("cached_tokens", 0),
                estimated_output_tokens=te.get("estimated_output_tokens", 0),
                estimated_cost=te.get("estimated_cost", 0.0),
                total_input=te.get("total_input", 0),
            ),
            messages_count=data.get("messages_count", 0),
            created_at=data.get("created_at"),
            status=data.get("status", "pending"),
        )


# =============================================================================
# Configuration
# =============================================================================


@dataclass
class ReconnectionConfig:
    """Configuration for automatic reconnection."""

    enabled: bool = True
    initial_delay: float = 1.0
    max_delay: float = 60.0
    backoff_factor: float = 2.0
    max_attempts: int = 0  # 0 = unlimited
    jitter: bool = True


@dataclass
class AuthConfig:
    """Authentication configuration for daemon connection."""

    token: str | None = None
    header_name: str = "Authorization"


# Type alias for event handlers
EventHandler = Callable[[DaemonEvent], Awaitable[None] | None]


class AsyncQuackingDaemonClient:
    """
    Async client for the Quacking daemon WebSocket API.

    Designed for NiceGUI integration with:
    - Async request/response pattern
    - Background event listener
    - Event handler registration for push updates
    - Automatic reconnection with exponential backoff
    """

    def __init__(
        self,
        url: str = "ws://localhost:8765",
        reconnect: ReconnectionConfig | None = None,
        auth: AuthConfig | None = None,
    ):
        """
        Initialize the daemon client.

        Args:
            url: WebSocket URL of the daemon
            reconnect: Reconnection configuration (defaults to enabled)
            auth: Authentication configuration
        """
        self.url = url
        self._ws: ClientConnection | None = None
        self._request_id = 0
        self._pending_requests: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._event_handlers: list[EventHandler] = []
        self._listener_task: asyncio.Task[None] | None = None
        self._running = False
        self._reconnect_config = reconnect or ReconnectionConfig()
        self._reconnect_attempt = 0
        self._reconnecting = False
        self._auth = auth or AuthConfig()

    async def connect(self) -> bool:
        """
        Connect to the daemon and start the event listener.

        Returns:
            True if connected successfully
        """
        try:
            extra_headers: dict[str, str] = {}
            if self._auth.token:
                extra_headers[self._auth.header_name] = f"Bearer {self._auth.token}"

            self._ws = await ws_connect(
                self.url,
                open_timeout=2,
                close_timeout=2,
                additional_headers=extra_headers if extra_headers else None,
            )
            self._running = True
            self._reconnect_attempt = 0
            self._listener_task = asyncio.create_task(self._listen_for_messages())
            logger.info("connected", url=self.url)
            return True
        except Exception as e:
            logger.warning("connect_failed", url=self.url, error=str(e))
            self._ws = None
            return False

    async def disconnect(self) -> None:
        """Disconnect from the daemon."""
        self._running = False
        self._reject_pending_requests("Disconnecting")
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
            except Exception as e:
                logger.debug("disconnect_close_error", error=str(e))
            self._ws = None
        logger.info("disconnected")

    def is_connected(self) -> bool:
        """Check if connected to daemon."""
        return self._ws is not None and self._running

    def on_event(self, handler: EventHandler) -> None:
        """
        Register an event handler for push updates.

        Args:
            handler: Async or sync callable that receives a DaemonEvent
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

    # =========================================================================
    # Connection Internals
    # =========================================================================

    def _reject_pending_requests(self, reason: str = "Connection lost") -> None:
        """Reject all pending request futures with ConnectionError."""
        count = len(self._pending_requests)
        for future in self._pending_requests.values():
            if not future.done():
                future.set_exception(ConnectionError(reason))
        self._pending_requests.clear()
        if count:
            logger.info("pending_requests_rejected", count=count, reason=reason)

    async def _reconnect_loop(self) -> None:
        """Attempt to reconnect with exponential backoff."""
        if not self._reconnect_config.enabled or self._reconnecting:
            return
        self._reconnecting = True
        try:
            while True:
                if (
                    self._reconnect_config.max_attempts > 0
                    and self._reconnect_attempt >= self._reconnect_config.max_attempts
                ):
                    logger.warning(
                        "reconnect_max_attempts",
                        attempts=self._reconnect_attempt,
                    )
                    break

                self._reconnect_attempt += 1
                delay = min(
                    self._reconnect_config.initial_delay
                    * (self._reconnect_config.backoff_factor ** (self._reconnect_attempt - 1)),
                    self._reconnect_config.max_delay,
                )
                if self._reconnect_config.jitter:
                    delay *= 0.5 + random.random()

                logger.info(
                    "reconnecting",
                    attempt=self._reconnect_attempt,
                    delay=round(delay, 1),
                )
                await asyncio.sleep(delay)

                try:
                    extra_headers: dict[str, str] = {}
                    if self._auth.token:
                        extra_headers[self._auth.header_name] = f"Bearer {self._auth.token}"

                    self._ws = await ws_connect(
                        self.url,
                        open_timeout=2,
                        close_timeout=2,
                        additional_headers=extra_headers if extra_headers else None,
                    )
                    self._running = True
                    self._reconnect_attempt = 0
                    self._listener_task = asyncio.create_task(self._listen_for_messages())
                    logger.info("reconnected", url=self.url)
                    await self._dispatch_event(
                        DaemonEvent(type="event", event="connection.restored", data={})
                    )
                    return
                except Exception as e:
                    logger.warning(
                        "reconnect_failed",
                        attempt=self._reconnect_attempt,
                        error=str(e),
                    )
        finally:
            self._reconnecting = False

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
                    logger.warning("malformed_json", message=message[:100])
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
                    await self._dispatch_event(DaemonEvent.from_dict(data))

        except Exception as e:
            logger.error("listener_connection_lost", error=str(e))
            self._running = False
            self._ws = None
            self._reject_pending_requests("Connection lost")
            asyncio.create_task(self._reconnect_loop())

    async def _dispatch_event(self, event: DaemonEvent) -> None:
        """Dispatch event to all registered handlers."""
        for handler in self._event_handlers:
            try:
                result = handler(event)
                if asyncio.iscoroutine(result):
                    await result
            except Exception as e:
                logger.warning(
                    "event_handler_error",
                    handler=getattr(handler, "__name__", "unknown"),
                    event_name=event.event,
                    error=str(e),
                )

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
            logger.warning("get_status_failed", error=str(e))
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
                    ci_passed=s.get("ci_passed"),
                    ci_details=s.get("ci_details", {}),
                )
                for s in steps
            ]
        except Exception as e:
            logger.warning("get_progress_failed", error=str(e))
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
        except Exception as e:
            logger.warning("get_escalations_failed", error=str(e))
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
        except Exception as e:
            logger.warning("resolve_escalation_failed", escalation_id=escalation_id, error=str(e))
            return False

    async def get_metrics(self) -> Metrics:
        """Get metrics summary."""
        try:
            response = await self._send_request("metrics")
            data = response.get("data", {})

            by_agent: dict[str, AgentMetricsSummary] = {}
            for agent_type, agent_data in data.get("by_agent", {}).items():
                by_agent[agent_type] = AgentMetricsSummary(
                    agent_type=agent_type,
                    input_tokens=agent_data.get("input_tokens", 0),
                    output_tokens=agent_data.get("output_tokens", 0),
                    total_tokens=agent_data.get("total_tokens", 0),
                    cost=agent_data.get("cost", 0.0),
                    invocations=agent_data.get("invocations", 0),
                )

            by_model: dict[str, AgentMetricsSummary] = {}
            for model_name, model_data in data.get("by_model", {}).items():
                by_model[model_name] = AgentMetricsSummary(
                    agent_type=model_name,
                    input_tokens=model_data.get("input_tokens", 0),
                    output_tokens=model_data.get("output_tokens", 0),
                    total_tokens=model_data.get("total_tokens", 0),
                    cost=model_data.get("cost", 0.0),
                    invocations=model_data.get("invocations", 0),
                )

            by_step: list[StepMetrics] = []
            for step_data in data.get("by_step", []):
                by_step.append(
                    StepMetrics(
                        step_id=step_data.get("step_id", ""),
                        agent_type=step_data.get("agent_type", ""),
                        input_tokens=step_data.get("input_tokens", 0),
                        output_tokens=step_data.get("output_tokens", 0),
                        cost=step_data.get("cost", 0.0),
                        duration_seconds=step_data.get("duration_seconds", 0.0),
                        model=step_data.get("model", ""),
                    )
                )

            return Metrics(
                total_input_tokens=data.get("total_input_tokens", 0),
                total_output_tokens=data.get("total_output_tokens", 0),
                total_cost=data.get("total_cost", 0.0),
                by_agent=by_agent,
                by_model=by_model,
                by_step=by_step,
                total_duration_seconds=data.get("total_duration_seconds", 0.0),
            )
        except Exception as e:
            logger.warning("get_metrics_failed", error=str(e))
            return Metrics()

    async def get_history(
        self, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        """Get build history DAG."""
        try:
            response = await self._send_request(
                "history", limit=limit, offset=offset
            )
            data: dict[str, Any] = response.get("data", {"nodes": [], "edges": []})
            return data
        except Exception as e:
            logger.warning("get_history_failed", error=str(e))
            return {"nodes": [], "edges": []}

    # =========================================================================
    # Control Methods
    # =========================================================================

    async def pause(self) -> bool:
        """Pause the orchestration."""
        try:
            await self._send_request("pause")
            return True
        except Exception as e:
            logger.warning("pause_failed", error=str(e))
            return False

    async def resume(self) -> bool:
        """Resume paused orchestration."""
        try:
            await self._send_request("resume")
            return True
        except Exception as e:
            logger.warning("resume_failed", error=str(e))
            return False

    async def abort(self) -> bool:
        """Abort the current orchestration."""
        try:
            await self._send_request("abort")
            return True
        except Exception as e:
            logger.warning("abort_failed", error=str(e))
            return False

    async def skip_step(self, step_id: str) -> bool:
        """Skip a specific step."""
        try:
            await self._send_request("skip_step", step_id=step_id)
            return True
        except Exception as e:
            logger.warning("skip_step_failed", step_id=step_id, error=str(e))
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
            logger.warning("start_failed", error=str(e))
            return False, str(e)

    async def get_config(self) -> dict[str, Any]:
        """Get current configuration."""
        try:
            response = await self._send_request("config")
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception as e:
            logger.warning("get_config_failed", error=str(e))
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
        except Exception as e:
            logger.warning("get_recoverable_projects_failed", error=str(e))
            return []

    async def resume_project(self, project_id: str) -> tuple[bool, str | None]:
        """Resume a project from its saved build plan."""
        try:
            await self._send_request("resume_project", project_id=project_id)
            return True, None
        except Exception as e:
            logger.warning("resume_project_failed", project_id=project_id, error=str(e))
            return False, str(e)

    async def load_project(self, project_path: str) -> tuple[bool, str | None]:
        """Load an existing project from a directory."""
        try:
            await self._send_request("load_project", project_path=project_path)
            return True, None
        except Exception as e:
            logger.warning("load_project_failed", project_path=project_path, error=str(e))
            return False, str(e)

    async def start_planning(self) -> tuple[bool, str | None]:
        """Start planning for the currently loaded project."""
        try:
            await self._send_request("start_planning")
            return True, None
        except Exception as e:
            logger.warning("start_planning_failed", error=str(e))
            return False, str(e)

    async def get_project_info(self) -> dict[str, Any]:
        """Get detailed info about the currently loaded project."""
        try:
            response = await self._send_request("project_info")
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception as e:
            logger.warning("get_project_info_failed", error=str(e))
            return {}

    async def list_all_projects(self) -> list[dict[str, Any]]:
        """Get all projects with summary data."""
        try:
            response = await self._send_request("list_all_projects")
            data: list[dict[str, Any]] = response.get("data", [])
            return data
        except Exception as e:
            logger.warning("list_all_projects_failed", error=str(e))
            return []

    async def get_project_details(self, project_id: str) -> dict[str, Any]:
        """Get detailed info for a specific project."""
        try:
            response = await self._send_request(
                "project_details", project_id=project_id
            )
            data: dict[str, Any] = response.get("data", {})
            return data
        except Exception as e:
            logger.warning(
                "get_project_details_failed",
                project_id=project_id,
                error=str(e),
            )
            return {}

    async def get_step_findings(self, step_id: str) -> list[GUIFinding]:
        """Get code review findings for a specific step."""
        try:
            response = await self._send_request("step_findings", step_id=step_id)
            data: list[dict[str, Any]] = response.get("data", [])
            return [GUIFinding.from_dict(f) for f in data]
        except Exception as e:
            logger.warning("get_step_findings_failed", step_id=step_id, error=str(e))
            return []

    async def get_project_findings(self, project_id: str) -> list[GUIFinding]:
        """Get all findings for a project."""
        try:
            response = await self._send_request(
                "project_findings", project_id=project_id
            )
            data: list[dict[str, Any]] = response.get("data", [])
            return [GUIFinding.from_dict(f) for f in data]
        except Exception as e:
            logger.warning(
                "get_project_findings_failed",
                project_id=project_id,
                error=str(e),
            )
            return []

    # =========================================================================
    # Approval Methods
    # =========================================================================

    async def get_pending_approvals(self) -> list[PendingApproval]:
        """Get list of pending approval requests."""
        try:
            response = await self._send_request("approval_pending")
            data: list[dict[str, Any]] = response.get("data", [])
            return [PendingApproval.from_dict(d) for d in data]
        except Exception as e:
            logger.warning("get_pending_approvals_failed", error=str(e))
            return []

    async def approve_request(self, approval_id: str) -> bool:
        """Approve a pending request."""
        try:
            await self._send_request("approval_approve", approval_id=approval_id)
            return True
        except Exception as e:
            logger.warning("approve_request_failed", approval_id=approval_id, error=str(e))
            return False

    async def reject_request(self, approval_id: str, reason: str = "Rejected via GUI") -> bool:
        """Reject a pending request."""
        try:
            await self._send_request("approval_reject", approval_id=approval_id, reason=reason)
            return True
        except Exception as e:
            logger.warning("reject_request_failed", approval_id=approval_id, error=str(e))
            return False

    async def get_approval_history(self, limit: int = 50) -> dict[str, Any]:
        """Get request history and statistics."""
        try:
            response = await self._send_request("approval_history", limit=limit)
            data: dict[str, Any] = response.get("data", {"history": [], "stats": {}, "trend": []})
            return data
        except Exception as e:
            logger.warning("get_approval_history_failed", error=str(e))
            return {"history": [], "stats": {}, "trend": []}

    async def get_approval_config(self) -> dict[str, Any]:
        """Get current approval configuration."""
        try:
            response = await self._send_request("approval_config")
            data: dict[str, Any] = response.get("data", {"mode": "always", "threshold": 10000})
            return data
        except Exception as e:
            logger.warning("get_approval_config_failed", error=str(e))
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
        except Exception as e:
            logger.warning("set_approval_config_failed", error=str(e))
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
        except Exception as e:
            logger.warning("get_step_transcript_failed", step_id=step_id, error=str(e))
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
        except Exception as e:
            logger.warning("get_step_approvals_failed", error=str(e))
            return []

    async def get_step_invocations(self, step_id: str) -> dict[str, Any]:
        """Get invocations (prompt/response pairs) for a specific step."""
        try:
            response = await self._send_request("step_invocations", step_id=step_id)
            data: dict[str, Any] = response.get(
                "data", {"step_id": step_id, "invocations": [], "total": 0}
            )
            return data
        except Exception as e:
            logger.warning("get_step_invocations_failed", step_id=step_id, error=str(e))
            return {"step_id": step_id, "invocations": [], "total": 0}

    async def get_activity_timeline(self, limit: int = 30) -> dict[str, Any]:
        """Get recent transcript activity for the activity timeline."""
        try:
            response = await self._send_request("activity_timeline", limit=limit)
            data: dict[str, Any] = response.get("data", {"entries": [], "total": 0})
            return data
        except Exception as e:
            logger.warning("get_activity_timeline_failed", error=str(e))
            return {"entries": [], "total": 0}
