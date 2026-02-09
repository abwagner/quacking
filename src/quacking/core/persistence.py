"""
Write-Ahead Log (WAL) Persistence for Quacking VDD Framework.

This module provides crash recovery through a Write-Ahead Log pattern.
Before any operation begins, its intent is logged. If the orchestrator
crashes, pending operations can be resumed on restart.

Design Rationale:
Unlike Gas Town's git worktree approach (optimized for parallel multi-agent
coordination), Quacking uses WAL for sequential crash recovery. This is simpler
to implement and sufficient for Quacking's single-Builder pipeline architecture.
"""

import json
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


class PersistenceError(Exception):
    """Raised when persistence operations fail."""

    pass


@dataclass
class WALEntry:
    """A single entry in the Write-Ahead Log."""

    id: str
    operation: str
    data: dict[str, Any]
    status: str  # "pending", "complete", "failed"
    timestamp: str
    agent_state: dict[str, Any] | None = None
    result: dict[str, Any] | None = None

    def to_json(self) -> str:
        """Serialize entry to JSON line."""
        return json.dumps(asdict(self), default=str)

    @classmethod
    def from_json(cls, line: str) -> "WALEntry":
        """Deserialize entry from JSON line."""
        data = json.loads(line)
        return cls(**data)


class WriteAheadLog:
    """
    Write-Ahead Log for crash recovery.

    The WAL is a simple append-only file where each line is a JSON object
    representing an operation. Operations transition through states:

    pending -> complete (success)
    pending -> failed (error)

    On startup, pending operations are identified for recovery.
    """

    def __init__(self, wal_path: Path):
        """
        Initialize the WAL.

        Args:
            wal_path: Path to the WAL file (e.g., .quacking/wal.jsonl)
        """
        self.wal_path = wal_path
        self._operation_count = 0

        # Ensure parent directory exists
        self.wal_path.parent.mkdir(parents=True, exist_ok=True)

        # Create WAL file if it doesn't exist
        if not self.wal_path.exists():
            self.wal_path.touch()

    def begin_operation(
        self,
        operation: str,
        data: dict[str, Any],
        agent_state: dict[str, Any] | None = None,
    ) -> str:
        """
        Log the start of an operation.

        This must be called BEFORE the operation begins to ensure
        recovery is possible if the process crashes.

        Args:
            operation: Operation type (e.g., "builder_step_start")
            data: Operation-specific data
            agent_state: Optional serialized agent conversation history

        Returns:
            Unique operation ID for later completion/failure marking
        """
        op_id = str(uuid.uuid4())[:8]

        entry = WALEntry(
            id=op_id,
            operation=operation,
            data=data,
            status="pending",
            timestamp=datetime.now().isoformat(),
            agent_state=agent_state,
        )

        self._append_entry(entry)
        self._operation_count += 1

        return op_id

    def complete_operation(self, op_id: str, result: dict[str, Any] | None = None) -> None:
        """
        Mark an operation as successfully completed.

        Args:
            op_id: Operation ID from begin_operation()
            result: Optional result data to store
        """
        entry = WALEntry(
            id=op_id,
            operation="",  # Not needed for status update
            data={},
            status="complete",
            timestamp=datetime.now().isoformat(),
            result=result,
        )
        self._append_entry(entry)

    def fail_operation(self, op_id: str, error: str) -> None:
        """
        Mark an operation as failed.

        Args:
            op_id: Operation ID from begin_operation()
            error: Error message describing the failure
        """
        entry = WALEntry(
            id=op_id,
            operation="",
            data={},
            status="failed",
            timestamp=datetime.now().isoformat(),
            result={"error": error},
        )
        self._append_entry(entry)

    def get_pending_operations(self) -> list[WALEntry]:
        """
        Get all pending (incomplete) operations.

        Used on startup to identify operations that need to be resumed.

        Returns:
            List of WALEntry objects with status "pending"
        """
        entries_by_id: dict[str, WALEntry] = {}

        if not self.wal_path.exists():
            return []

        with open(self.wal_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                try:
                    entry = WALEntry.from_json(line)

                    if entry.status == "pending":
                        entries_by_id[entry.id] = entry
                    elif entry.status in ("complete", "failed"):
                        # Remove from pending if it was completed/failed
                        entries_by_id.pop(entry.id, None)
                except json.JSONDecodeError:
                    # Skip corrupt entries
                    continue

        return list(entries_by_id.values())

    def get_operation(self, op_id: str) -> WALEntry | None:
        """
        Get the most recent entry for an operation ID.

        Args:
            op_id: Operation ID to look up

        Returns:
            WALEntry or None if not found
        """
        latest: WALEntry | None = None

        if not self.wal_path.exists():
            return None

        with open(self.wal_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                try:
                    entry = WALEntry.from_json(line)
                    if entry.id == op_id:
                        latest = entry
                except json.JSONDecodeError:
                    continue

        return latest

    def list_entries(self, limit: int = 100) -> list[WALEntry]:
        """
        List recent WAL entries.

        Args:
            limit: Maximum number of entries to return

        Returns:
            List of most recent entries (newest first)
        """
        entries: list[WALEntry] = []

        if not self.wal_path.exists():
            return []

        with open(self.wal_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                try:
                    entry = WALEntry.from_json(line)
                    entries.append(entry)
                except json.JSONDecodeError:
                    continue

        # Return newest first, limited
        return entries[-limit:][::-1]

    def _append_entry(self, entry: WALEntry) -> None:
        """Append an entry to the WAL file with fsync for durability."""
        with open(self.wal_path, "a") as f:
            f.write(entry.to_json() + "\n")
            f.flush()
            os.fsync(f.fileno())


class PersistentOrchestrator:
    """
    Mixin/wrapper providing WAL-based persistence for the orchestrator.

    Usage:
        persistence = PersistentOrchestrator(quacking_dir)

        # Before starting a step
        op_id = persistence.begin_builder_step(step_id, context, conversation)

        # ... execute step ...

        # After step completes
        persistence.complete_builder_step(op_id, result)

        # On startup, check for recovery
        pending = persistence.get_recovery_operations()
        if pending:
            for op in pending:
                # Resume operation based on op.operation type
    """

    def __init__(self, quacking_dir: Path):
        """
        Initialize persistence layer.

        Args:
            quacking_dir: Path to .quacking directory
        """
        self.quacking_dir = quacking_dir
        self.wal = WriteAheadLog(quacking_dir / "wal.jsonl")

    # =========================================================================
    # BUILDER OPERATIONS
    # =========================================================================

    def begin_builder_step(
        self,
        step_id: str,
        context: dict[str, Any],
        conversation: list[dict[str, Any]],
    ) -> str:
        """
        Log the start of a Builder step.

        Args:
            step_id: Build step ID
            context: Builder context being passed
            conversation: Builder's conversation history (for recovery)

        Returns:
            Operation ID
        """
        return self.wal.begin_operation(
            operation="builder_step_start",
            data={
                "step_id": step_id,
                "context_keys": list(context.keys()),  # Don't store full context
            },
            agent_state={
                "conversation": conversation,
                "step_id": step_id,
            },
        )

    def complete_builder_step(
        self,
        op_id: str,
        files_changed: list[str],
        commit_hash: str | None = None,
    ) -> None:
        """
        Mark a Builder step as complete.

        Args:
            op_id: Operation ID from begin_builder_step()
            files_changed: List of files modified
            commit_hash: Git commit hash if committed
        """
        self.wal.complete_operation(
            op_id,
            {
                "files_changed": files_changed,
                "commit_hash": commit_hash,
            },
        )

    # =========================================================================
    # REVIEW OPERATIONS
    # =========================================================================

    def begin_review(self, step_id: str, commit_hash: str) -> str:
        """
        Log the start of a review.

        Args:
            step_id: Step being reviewed
            commit_hash: Commit being reviewed

        Returns:
            Operation ID
        """
        return self.wal.begin_operation(
            operation="review_start",
            data={
                "step_id": step_id,
                "commit_hash": commit_hash,
            },
        )

    def complete_review(
        self,
        op_id: str,
        findings_count: int,
        verdict: str,
    ) -> None:
        """
        Mark a review as complete.

        Args:
            op_id: Operation ID from begin_review()
            findings_count: Number of findings
            verdict: Review verdict (pass/fail)
        """
        self.wal.complete_operation(
            op_id,
            {
                "findings_count": findings_count,
                "verdict": verdict,
            },
        )

    # =========================================================================
    # ESCALATION OPERATIONS
    # =========================================================================

    def begin_escalation(self, escalation_id: str, escalation_type: str) -> str:
        """
        Log a pending escalation.

        Args:
            escalation_id: Escalation ID
            escalation_type: Type of escalation

        Returns:
            Operation ID
        """
        return self.wal.begin_operation(
            operation="escalation_pending",
            data={
                "escalation_id": escalation_id,
                "type": escalation_type,
            },
        )

    def complete_escalation(self, op_id: str, decision: str) -> None:
        """
        Mark an escalation as resolved.

        Args:
            op_id: Operation ID from begin_escalation()
            decision: Human's decision
        """
        self.wal.complete_operation(op_id, {"decision": decision})

    # =========================================================================
    # RECOVERY
    # =========================================================================

    def get_recovery_operations(self) -> list[WALEntry]:
        """
        Get operations that need to be recovered after a crash.

        Returns:
            List of pending WAL entries to resume
        """
        return self.wal.get_pending_operations()

    def should_recover(self) -> bool:
        """
        Check if there are pending operations to recover.

        Returns:
            True if recovery is needed
        """
        return len(self.wal.get_pending_operations()) > 0

    def get_builder_state_for_recovery(self, op_id: str) -> dict[str, Any] | None:
        """
        Get the Builder's conversation state for recovery.

        Args:
            op_id: Operation ID of the interrupted step

        Returns:
            Agent state dict with conversation history, or None
        """
        entry = self.wal.get_operation(op_id)
        if entry and entry.agent_state:
            return entry.agent_state
        return None

    # =========================================================================
    # APPROVAL OPERATIONS
    # =========================================================================

    def begin_approval(self, approval_data: dict[str, Any]) -> str:
        """
        Log a pending approval request.

        Args:
            approval_data: Full approval request data (from PendingRequest.to_dict())

        Returns:
            Operation ID (same as approval_id for easy lookup)
        """
        approval_id = approval_data.get("id", "unknown")
        return self.wal.begin_operation(
            operation="approval_pending",
            data=approval_data,
        )

    def complete_approval(self, op_id: str, status: str, resolved_by: str) -> None:
        """
        Mark an approval as resolved.

        Args:
            op_id: Operation ID from begin_approval()
            status: "approved" or "rejected"
            resolved_by: Who resolved ("cli", "gui", "auto")
        """
        self.wal.complete_operation(
            op_id,
            {
                "status": status,
                "resolved_by": resolved_by,
            },
        )

    def get_pending_approvals(self) -> list[dict[str, Any]]:
        """
        Get all pending approval requests from WAL.

        Returns:
            List of approval data dicts that are still pending
        """
        pending = []
        for entry in self.wal.get_pending_operations():
            if entry.operation == "approval_pending":
                pending.append(entry.data)
        return pending
