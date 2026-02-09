"""
Token approval system for Quacking.

Provides:
- Token count estimation before API calls
- Approval queue for manual review
- Request history tracking
- Configurable approval modes (always, threshold, never)
"""

import asyncio
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from quacking.core.logging import get_logger

logger = get_logger(__name__)


class ApprovalMode(Enum):
    """When to require approval for API requests."""

    NEVER = "never"  # No approval required (fully automated)
    ALWAYS = "always"  # Every request requires approval
    THRESHOLD = "threshold"  # Only when tokens exceed threshold


class ApprovalStatus(Enum):
    """Status of a pending approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass
class TokenEstimate:
    """Estimated token counts for a pending request."""

    input_tokens: int
    cached_tokens: int = 0  # Tokens that may come from cache
    estimated_output_tokens: int = 0  # Based on max_tokens setting
    estimated_cost: float = 0.0

    @property
    def total_input(self) -> int:
        """Total input tokens (including potentially cached)."""
        return self.input_tokens + self.cached_tokens


@dataclass
class PendingRequest:
    """A request awaiting approval."""

    id: str
    agent_type: str
    step_id: str | None
    project_id: str | None
    phase: str | None
    model: str
    system_prompt_preview: str  # First 200 chars
    user_message_preview: str  # First 500 chars
    full_user_message: str  # Complete message for context
    token_estimate: TokenEstimate
    messages_count: int  # Number of messages in conversation
    created_at: datetime
    status: ApprovalStatus = ApprovalStatus.PENDING
    resolved_at: datetime | None = None
    resolved_by: str | None = None  # "cli", "gui", "auto"
    rejection_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "id": self.id,
            "agent_type": self.agent_type,
            "step_id": self.step_id,
            "project_id": self.project_id,
            "phase": self.phase,
            "model": self.model,
            "system_prompt_preview": self.system_prompt_preview,
            "user_message_preview": self.user_message_preview,
            "token_estimate": {
                "input_tokens": self.token_estimate.input_tokens,
                "cached_tokens": self.token_estimate.cached_tokens,
                "estimated_output_tokens": self.token_estimate.estimated_output_tokens,
                "estimated_cost": self.token_estimate.estimated_cost,
                "total_input": self.token_estimate.total_input,
            },
            "messages_count": self.messages_count,
            "created_at": self.created_at.isoformat(),
            "status": self.status.value,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "resolved_by": self.resolved_by,
            "rejection_reason": self.rejection_reason,
        }


@dataclass
class RequestHistoryEntry:
    """A completed request in the history."""

    id: str
    agent_type: str
    step_id: str | None
    phase: str | None
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost: float
    timestamp: datetime
    duration_seconds: float
    success: bool
    error: str | None = None
    approval_id: str | None = None  # Links to the approval that allowed this

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "id": self.id,
            "agent_type": self.agent_type,
            "step_id": self.step_id,
            "phase": self.phase,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "cost": self.cost,
            "timestamp": self.timestamp.isoformat(),
            "duration_seconds": self.duration_seconds,
            "success": self.success,
            "error": self.error,
            "approval_id": self.approval_id,
        }


class ApprovalManager:
    """
    Manages token approval queue and request history.

    This is a singleton-style manager that coordinates approval
    across CLI, GUI, and daemon interfaces.
    """

    def __init__(
        self,
        mode: ApprovalMode = ApprovalMode.THRESHOLD,
        token_threshold: int = 10000,
        history_file: Path | None = None,
        on_approval_needed: Callable[[PendingRequest], None] | None = None,
        on_approval_persisted: Callable[[PendingRequest], None] | None = None,
    ):
        """
        Initialize the approval manager.

        Args:
            mode: When to require approval
            token_threshold: Token count that triggers approval (for THRESHOLD mode)
            history_file: Optional file to persist history
            on_approval_needed: Callback when a new approval is needed (for UI updates)
            on_approval_persisted: Callback to persist approval to WAL for crash recovery
        """
        self.mode = mode
        self.token_threshold = token_threshold
        self.history_file = history_file
        self.on_approval_needed = on_approval_needed
        self.on_approval_persisted = on_approval_persisted

        # Pending approvals queue
        self._pending: dict[str, PendingRequest] = {}
        self._pending_events: dict[str, asyncio.Event] = {}

        # Request history (most recent first)
        self._history: list[RequestHistoryEntry] = []
        self._max_history = 1000  # Keep last 1000 requests

        # Stats
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._total_cost = 0.0
        self._total_requests = 0
        self._rejected_requests = 0

        # Load history if file exists
        if history_file and history_file.exists():
            self._load_history()

    def estimate_tokens(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int = 4096,
    ) -> TokenEstimate:
        """
        Estimate token count for a request.

        Uses a simple character-based estimation (roughly 4 chars per token).
        For more accuracy, could use tiktoken or Anthropic's count_tokens API.

        Args:
            system_prompt: The system prompt
            messages: List of message dicts
            model: Model name (affects pricing)
            max_tokens: Max output tokens setting

        Returns:
            TokenEstimate with counts and cost
        """

        # Simple estimation: ~4 characters per token
        # This is a rough approximation - could use tiktoken for accuracy
        def estimate_chars(text: str) -> int:
            if isinstance(text, list):
                # Handle structured content (cache format)
                total = 0
                for item in text:
                    if isinstance(item, dict) and "text" in item:
                        total += len(item["text"])
                return total
            return len(text) if text else 0

        system_chars = estimate_chars(system_prompt)
        message_chars = sum(estimate_chars(m.get("content", "")) for m in messages)

        total_chars = system_chars + message_chars
        estimated_input = total_chars // 4  # Rough: 4 chars per token

        # Estimate cost based on model
        from quacking.core.config import get_model_pricing

        pricing = get_model_pricing(model)
        input_cost = (estimated_input / 1_000_000) * pricing["input"]

        # Use a realistic output estimate (typically ~25% of max_tokens, min 1000)
        # Using max_tokens would vastly overestimate cost
        realistic_output = min(max(estimated_input // 2, 1000), max_tokens)
        output_cost = (realistic_output / 1_000_000) * pricing["output"]

        return TokenEstimate(
            input_tokens=estimated_input,
            cached_tokens=0,  # Can't know until after the call
            estimated_output_tokens=realistic_output,
            estimated_cost=input_cost + output_cost,
        )

    def requires_approval(self, estimate: TokenEstimate) -> bool:
        """Check if a request requires approval based on current mode."""
        if self.mode == ApprovalMode.NEVER:
            return False
        if self.mode == ApprovalMode.ALWAYS:
            return True
        # THRESHOLD mode
        return estimate.total_input >= self.token_threshold

    async def request_approval(
        self,
        agent_type: str,
        model: str,
        system_prompt: str,
        messages: list[dict[str, Any]],
        token_estimate: TokenEstimate,
        step_id: str | None = None,
        phase: str | None = None,
        project_id: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Request approval for an API call. Waits indefinitely until approved or rejected.

        Args:
            agent_type: Type of agent making the request
            model: Model being used
            system_prompt: The system prompt
            messages: Message list
            token_estimate: Estimated token counts
            step_id: Optional step ID
            phase: Optional phase
            project_id: Optional project ID for filtering

        Returns:
            Tuple of (approved: bool, rejection_reason: Optional[str])
        """
        request_id = str(uuid.uuid4())[:8]

        # Get last user message for preview
        user_messages = [m for m in messages if m.get("role") == "user"]
        last_message = user_messages[-1] if user_messages else {}
        message_content = last_message.get("content", "")
        if isinstance(message_content, list):
            message_content = message_content[0].get("text", "") if message_content else ""

        # Get system prompt preview
        system_preview = (
            system_prompt[:200] if isinstance(system_prompt, str) else str(system_prompt)[:200]
        )

        pending = PendingRequest(
            id=request_id,
            agent_type=agent_type,
            step_id=step_id,
            project_id=project_id,
            phase=phase,
            model=model,
            system_prompt_preview=system_preview + ("..." if len(system_prompt) > 200 else ""),
            user_message_preview=message_content[:500]
            + ("..." if len(message_content) > 500 else ""),
            full_user_message=message_content,
            token_estimate=token_estimate,
            messages_count=len(messages),
            created_at=datetime.now(),
        )

        self._pending[request_id] = pending
        self._pending_events[request_id] = asyncio.Event()

        logger.info(
            "approval_requested",
            request_id=request_id,
            agent_type=agent_type,
            step_id=step_id,
            estimated_tokens=token_estimate.input_tokens,
        )

        # Persist to WAL for crash recovery
        if self.on_approval_persisted:
            self.on_approval_persisted(pending)

        # Notify listeners (for UI updates)
        if self.on_approval_needed:
            self.on_approval_needed(pending)

        # Wait indefinitely for approval - no timeout
        # The approval state is persisted, so if daemon restarts,
        # the pending approval can be restored and the user can still approve
        await self._pending_events[request_id].wait()

        # Cleanup - remove from pending dict and events
        self._pending_events.pop(request_id, None)
        self._pending.pop(request_id, None)

        # Check result
        if pending.status == ApprovalStatus.APPROVED:
            return True, None
        else:
            return False, pending.rejection_reason

    def approve(self, request_id: str, resolved_by: str = "unknown") -> bool:
        """
        Approve a pending request.

        Args:
            request_id: ID of the request to approve
            resolved_by: Who approved ("cli", "gui", "auto")

        Returns:
            True if approved, False if not found
        """
        if request_id not in self._pending:
            return False

        pending = self._pending[request_id]
        pending.status = ApprovalStatus.APPROVED
        pending.resolved_at = datetime.now()
        pending.resolved_by = resolved_by

        logger.info("approval_granted", request_id=request_id, resolved_by=resolved_by)

        # Signal the waiting coroutine (if any)
        if request_id in self._pending_events:
            self._pending_events[request_id].set()
            # Note: cleanup happens in request_approval's finally block
        else:
            # No coroutine waiting - clean up immediately
            self._pending.pop(request_id, None)

        return True

    def reject(
        self, request_id: str, reason: str = "Rejected by user", resolved_by: str = "unknown"
    ) -> bool:
        """
        Reject a pending request.

        Args:
            request_id: ID of the request to reject
            reason: Rejection reason
            resolved_by: Who rejected

        Returns:
            True if rejected, False if not found
        """
        if request_id not in self._pending:
            return False

        pending = self._pending[request_id]
        pending.status = ApprovalStatus.REJECTED
        pending.resolved_at = datetime.now()
        pending.resolved_by = resolved_by
        pending.rejection_reason = reason

        self._rejected_requests += 1

        logger.info("approval_rejected", request_id=request_id, reason=reason)

        # Signal the waiting coroutine (if any)
        if request_id in self._pending_events:
            self._pending_events[request_id].set()
            # Note: cleanup happens in request_approval's finally block
        else:
            # No coroutine waiting - clean up immediately
            self._pending.pop(request_id, None)

        return True

    def get_pending(self) -> list[PendingRequest]:
        """Get all pending approval requests."""
        return [p for p in self._pending.values() if p.status == ApprovalStatus.PENDING]

    def get_pending_by_id(self, request_id: str) -> PendingRequest | None:
        """Get a specific pending request."""
        return self._pending.get(request_id)

    def restore_pending(self, pending_data: dict[str, Any]) -> None:
        """
        Restore a pending approval request from saved state (WAL recovery).

        This creates the pending request but does NOT create an event for it
        since the original requesting coroutine is gone. The user can still
        approve/reject it, but the agent that requested it will need to retry.

        Args:
            pending_data: Dictionary with pending request data
        """
        request_id = pending_data.get("id")
        if not request_id or request_id in self._pending:
            return

        token_est_data = pending_data.get("token_estimate", {})
        token_estimate = TokenEstimate(
            input_tokens=token_est_data.get("input_tokens", 0),
            cached_tokens=token_est_data.get("cached_tokens", 0),
            estimated_output_tokens=token_est_data.get("estimated_output_tokens", 0),
            estimated_cost=token_est_data.get("estimated_cost", 0.0),
        )

        pending = PendingRequest(
            id=request_id,
            agent_type=pending_data.get("agent_type", "unknown"),
            step_id=pending_data.get("step_id"),
            project_id=pending_data.get("project_id"),
            phase=pending_data.get("phase"),
            model=pending_data.get("model", "unknown"),
            system_prompt_preview=pending_data.get("system_prompt_preview", ""),
            user_message_preview=pending_data.get("user_message_preview", ""),
            full_user_message=pending_data.get("full_user_message", ""),
            token_estimate=token_estimate,
            messages_count=pending_data.get("messages_count", 0),
            created_at=datetime.fromisoformat(pending_data["created_at"])
            if pending_data.get("created_at")
            else datetime.now(),
        )

        self._pending[request_id] = pending
        # Note: No event created - the original coroutine is gone
        # User can approve/reject, but it won't unblock anything
        # The step will need to be retried after daemon restart

        logger.info("approval_restored", request_id=request_id, agent_type=pending.agent_type)

    def record_completed_request(
        self,
        agent_type: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cache_write_tokens: int,
        cost: float,
        duration_seconds: float,
        success: bool,
        step_id: str | None = None,
        phase: str | None = None,
        error: str | None = None,
        approval_id: str | None = None,
    ) -> RequestHistoryEntry:
        """
        Record a completed request in history.

        Args:
            Various metrics from the completed request

        Returns:
            The history entry
        """
        entry = RequestHistoryEntry(
            id=str(uuid.uuid4())[:8],
            agent_type=agent_type,
            step_id=step_id,
            phase=phase,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
            cost=cost,
            timestamp=datetime.now(),
            duration_seconds=duration_seconds,
            success=success,
            error=error,
            approval_id=approval_id,
        )

        # Add to history (most recent first)
        self._history.insert(0, entry)

        # Trim history if needed
        if len(self._history) > self._max_history:
            self._history = self._history[: self._max_history]

        # Update stats
        self._total_input_tokens += input_tokens
        self._total_output_tokens += output_tokens
        self._total_cost += cost
        self._total_requests += 1

        # Persist if configured
        if self.history_file:
            self._save_history()

        return entry

    def get_history(self, limit: int = 50) -> list[RequestHistoryEntry]:
        """Get recent request history."""
        return self._history[:limit]

    def get_stats(self) -> dict[str, Any]:
        """Get aggregate statistics."""
        return {
            "total_requests": self._total_requests,
            "total_input_tokens": self._total_input_tokens,
            "total_output_tokens": self._total_output_tokens,
            "total_cost": self._total_cost,
            "rejected_requests": self._rejected_requests,
            "pending_approvals": len(self.get_pending()),
            "history_count": len(self._history),
        }

    def get_token_trend(self, last_n: int = 20) -> list[dict[str, Any]]:
        """
        Get token count trend for the last N requests.

        Returns list of {timestamp, input_tokens, output_tokens, cost}
        """
        return [
            {
                "timestamp": e.timestamp.isoformat(),
                "input_tokens": e.input_tokens,
                "output_tokens": e.output_tokens,
                "cost": e.cost,
                "agent_type": e.agent_type,
            }
            for e in self._history[:last_n]
        ]

    def _save_history(self) -> None:
        """Save history to file."""
        if not self.history_file:
            return

        try:
            data = {
                "stats": self.get_stats(),
                "history": [e.to_dict() for e in self._history[:100]],  # Save last 100
            }
            self.history_file.parent.mkdir(parents=True, exist_ok=True)
            self.history_file.write_text(json.dumps(data, indent=2))
        except Exception as e:
            logger.warning("history_save_failed", error=str(e))

    def _load_history(self) -> None:
        """Load history from file."""
        if not self.history_file or not self.history_file.exists():
            return

        try:
            data = json.loads(self.history_file.read_text())
            stats = data.get("stats", {})
            self._total_requests = stats.get("total_requests", 0)
            self._total_input_tokens = stats.get("total_input_tokens", 0)
            self._total_output_tokens = stats.get("total_output_tokens", 0)
            self._total_cost = stats.get("total_cost", 0.0)
            self._rejected_requests = stats.get("rejected_requests", 0)

            # Load history entries
            for entry_data in data.get("history", []):
                entry = RequestHistoryEntry(
                    id=entry_data["id"],
                    agent_type=entry_data["agent_type"],
                    step_id=entry_data.get("step_id"),
                    phase=entry_data.get("phase"),
                    model=entry_data["model"],
                    input_tokens=entry_data["input_tokens"],
                    output_tokens=entry_data["output_tokens"],
                    cache_read_tokens=entry_data.get("cache_read_tokens", 0),
                    cache_write_tokens=entry_data.get("cache_write_tokens", 0),
                    cost=entry_data["cost"],
                    timestamp=datetime.fromisoformat(entry_data["timestamp"]),
                    duration_seconds=entry_data["duration_seconds"],
                    success=entry_data["success"],
                    error=entry_data.get("error"),
                    approval_id=entry_data.get("approval_id"),
                )
                self._history.append(entry)

        except Exception as e:
            logger.warning("history_load_failed", error=str(e))


# Global approval manager instance (set by orchestrator)
_approval_manager: ApprovalManager | None = None


def get_approval_manager() -> ApprovalManager | None:
    """Get the global approval manager."""
    return _approval_manager


def set_approval_manager(manager: ApprovalManager) -> None:
    """Set the global approval manager."""
    global _approval_manager
    _approval_manager = manager
