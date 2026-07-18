"""
Escalation Handler for Quacking VDD Framework.

Manages human decision points in the VDD process. Escalations occur when:
- Spec changes require subjective judgment
- Security concerns need human review
- Reviewer agents disagree
- Resource limits are reached
- Scope changes are proposed

The system stays in its current state until escalations are resolved.
"""

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from quacking.core.models import (
    Escalation,
    EscalationOption,
    EscalationType,
    EscalationUrgency,
)


class EscalationError(Exception):
    """Raised when escalation handling fails."""

    pass


@dataclass
class EscalationSummary:
    """Summary of escalation queue status."""

    total: int
    pending: int
    resolved: int
    by_type: dict[str, int]
    by_urgency: dict[str, int]
    oldest_pending: datetime | None


class EscalationHandler:
    """
    Manages escalations requiring human decisions.

    Supports multiple pathways for human interaction:
    - File-based: Escalations written to file, responses read from file
    - Callback: Programmatic callback for interactive mode
    - API: For GUI/daemon integration

    The system operates as a state machine - it stays in the current
    state until escalations are resolved. No automatic timeouts.
    """

    def __init__(
        self,
        escalation_dir: Path,
        callback: Callable[[Escalation], str | None] | None = None,
        on_created: Callable[[Escalation], None] | None = None,
    ):
        """
        Initialize the escalation handler.

        Args:
            escalation_dir: Directory for file-based escalations
            callback: Optional callback for programmatic resolution
        """
        self.escalation_dir = escalation_dir
        self.escalation_dir.mkdir(parents=True, exist_ok=True)

        self.callback = callback
        self.on_created = on_created

        # In-memory escalation storage
        self._escalations: dict[str, Escalation] = {}

        # Load existing escalations
        self._load_escalations()

    def _load_escalations(self) -> None:
        """Load existing escalations from disk."""
        for file_path in self.escalation_dir.glob("*.json"):
            try:
                with open(file_path) as f:
                    data = json.load(f)
                escalation = self._dict_to_escalation(data)
                self._escalations[escalation.id] = escalation
            except Exception:
                pass

    def _persist_escalation(self, escalation: Escalation) -> None:
        """Persist an escalation to disk."""
        file_path = self.escalation_dir / f"{escalation.id}.json"
        with open(file_path, "w") as f:
            json.dump(self._escalation_to_dict(escalation), f, indent=2, default=str)

    def _escalation_to_dict(self, esc: Escalation) -> dict[str, Any]:
        """Convert escalation to dictionary."""
        return {
            "id": esc.id,
            "type": esc.type.value,
            "urgency": esc.urgency.value,
            "step_id": esc.step_id,
            "created_at": esc.created_at.isoformat(),
            "context": esc.context,
            "question": esc.question,
            "options": [
                {"id": o.id, "label": o.label, "description": o.description} for o in esc.options
            ],
            "recommendation": esc.recommendation,
            "attachments": esc.attachments,
            "resolved_at": esc.resolved_at.isoformat() if esc.resolved_at else None,
            "decision": esc.decision,
            "rationale": esc.rationale,
            "resolved_by": esc.resolved_by,
        }

    def _dict_to_escalation(self, data: dict[str, Any]) -> Escalation:
        """Convert dictionary to escalation."""
        return Escalation(
            id=data["id"],
            type=EscalationType(data["type"]),
            urgency=EscalationUrgency(data["urgency"]),
            step_id=data["step_id"],
            created_at=datetime.fromisoformat(data["created_at"]),
            context=data["context"],
            question=data["question"],
            options=[
                EscalationOption(
                    id=o["id"],
                    label=o["label"],
                    description=o["description"],
                )
                for o in data.get("options", [])
            ],
            recommendation=data.get("recommendation"),
            attachments=data.get("attachments"),
            resolved_at=(
                datetime.fromisoformat(data["resolved_at"]) if data.get("resolved_at") else None
            ),
            decision=data.get("decision"),
            rationale=data.get("rationale"),
            resolved_by=data.get("resolved_by"),
        )

    # =========================================================================
    # CREATION
    # =========================================================================

    def create_escalation(
        self,
        esc_type: EscalationType,
        urgency: EscalationUrgency,
        step_id: str,
        context: str,
        question: str,
        options: list[EscalationOption],
        recommendation: str | None = None,
        attachments: list[dict[str, str]] | None = None,
    ) -> Escalation:
        """
        Create a new escalation.

        Args:
            esc_type: Type of escalation
            urgency: Urgency level
            step_id: Associated step ID
            context: Context for the decision
            question: The question to answer
            options: Available options
            recommendation: Optional recommended option
            attachments: Optional list of {title, content} documents

        Returns:
            The created escalation
        """
        escalation = Escalation(
            id=f"ESC-{uuid.uuid4().hex[:8].upper()}",
            type=esc_type,
            urgency=urgency,
            step_id=step_id,
            created_at=datetime.now(),
            context=context,
            question=question,
            options=options,
            recommendation=recommendation,
            attachments=attachments,
        )

        self._escalations[escalation.id] = escalation
        self._persist_escalation(escalation)
        if self.on_created:
            self.on_created(escalation)

        return escalation

    def create_spec_conflict_escalation(
        self,
        step_id: str,
        proposed_change: str,
        canonical_citation: str,
        context: str,
    ) -> Escalation:
        """Create an escalation for a spec conflict."""
        return self.create_escalation(
            esc_type=EscalationType.SPEC_CONFLICT,
            urgency=EscalationUrgency.MEDIUM,
            step_id=step_id,
            context=context,
            question="The proposed spec change conflicts with canonical requirements. How should we proceed?",
            options=[
                EscalationOption(
                    "approve", "Approve Change", "Accept the proposed change, updating canonical"
                ),
                EscalationOption(
                    "reject",
                    "Reject Change",
                    "Reject the change, Builder must comply with canonical",
                ),
                EscalationOption(
                    "modify", "Modify Canonical", "The canonical spec should be updated"
                ),
            ],
            recommendation="reject",
        )

    def create_security_escalation(
        self,
        step_id: str,
        finding: str,
        severity: str,
        context: str,
    ) -> Escalation:
        """Create an escalation for a security concern."""
        return self.create_escalation(
            esc_type=EscalationType.SECURITY_CONCERN,
            urgency=EscalationUrgency.HIGH,
            step_id=step_id,
            context=context,
            question=f"Security concern detected ({severity}): {finding}. How should we proceed?",
            options=[
                EscalationOption("block", "Block Step", "Block this step until the issue is fixed"),
                EscalationOption("accept_risk", "Accept Risk", "Acknowledge the risk and proceed"),
                EscalationOption("defer", "Defer Fix", "Create a follow-up task to address this"),
            ],
            recommendation="block",
        )

    def create_scope_change_escalation(
        self,
        step_id: str,
        proposed_scope: str,
        original_scope: str,
        context: str,
    ) -> Escalation:
        """Create an escalation for a scope change."""
        return self.create_escalation(
            esc_type=EscalationType.SCOPE_CHANGE,
            urgency=EscalationUrgency.MEDIUM,
            step_id=step_id,
            context=context,
            question="The Builder is proposing a scope change. Should this be allowed?",
            options=[
                EscalationOption("allow", "Allow Scope Change", "Accept the expanded scope"),
                EscalationOption("deny", "Deny Scope Change", "Keep the original scope"),
                EscalationOption("partial", "Partial Allow", "Allow some changes but not others"),
            ],
        )

    # =========================================================================
    # RESOLUTION
    # =========================================================================

    def resolve(
        self,
        escalation_id: str,
        decision: str,
        rationale: str | None = None,
        resolved_by: str = "human",
    ) -> Escalation:
        """
        Resolve an escalation with a decision.

        Args:
            escalation_id: ID of the escalation to resolve
            decision: The decision (should match an option ID)
            rationale: Optional rationale for the decision
            resolved_by: Who resolved it

        Returns:
            The resolved escalation
        """
        if escalation_id not in self._escalations:
            raise EscalationError(f"Escalation not found: {escalation_id}")

        escalation = self._escalations[escalation_id]

        if escalation.resolved_at is not None:
            raise EscalationError(f"Escalation already resolved: {escalation_id}")

        # Validate decision is a valid option
        valid_options = {o.id for o in escalation.options}
        if decision not in valid_options:
            raise EscalationError(f"Invalid decision '{decision}'. Valid options: {valid_options}")

        escalation.resolved_at = datetime.now()
        escalation.decision = decision
        escalation.rationale = rationale
        escalation.resolved_by = resolved_by

        self._persist_escalation(escalation)

        return escalation

    def resolve_from_file(self, escalation_id: str) -> Escalation | None:
        """
        Try to resolve an escalation from a response file.

        Looks for a file named {escalation_id}.response.json with:
        {
            "decision": "option_id",
            "rationale": "optional reason"
        }
        """
        response_file = self.escalation_dir / f"{escalation_id}.response.json"
        if not response_file.exists():
            return None

        try:
            with open(response_file) as f:
                data = json.load(f)

            escalation = self.resolve(
                escalation_id,
                decision=data["decision"],
                rationale=data.get("rationale"),
                resolved_by="file",
            )

            # Remove response file
            response_file.unlink()

            return escalation

        except Exception as e:
            raise EscalationError(f"Failed to parse response file: {e}")

    def try_resolve_with_callback(self, escalation_id: str) -> Escalation | None:
        """Try to resolve using the callback (for interactive mode)."""
        if self.callback is None:
            return None

        if escalation_id not in self._escalations:
            return None

        escalation = self._escalations[escalation_id]
        if escalation.resolved_at is not None:
            return escalation

        # Call the callback
        decision = self.callback(escalation)
        if decision is None:
            return None

        return self.resolve(escalation_id, decision, resolved_by="callback")

    # =========================================================================
    # QUERIES
    # =========================================================================

    def get_escalation(self, escalation_id: str) -> Escalation | None:
        """Get an escalation by ID."""
        return self._escalations.get(escalation_id)

    def get_pending_escalations(self) -> list[Escalation]:
        """Get all unresolved escalations."""
        return [esc for esc in self._escalations.values() if esc.resolved_at is None]

    def get_pending_for_step(self, step_id: str) -> list[Escalation]:
        """Get pending escalations for a specific step."""
        return [
            esc
            for esc in self._escalations.values()
            if esc.step_id == step_id and esc.resolved_at is None
        ]

    def get_resolved_escalations(self) -> list[Escalation]:
        """Get all resolved escalations."""
        return [esc for esc in self._escalations.values() if esc.resolved_at is not None]

    def has_pending_escalations(self) -> bool:
        """Check if there are any pending escalations."""
        return any(esc.resolved_at is None for esc in self._escalations.values())

    def has_blocking_escalations(self) -> bool:
        """Check if there are high-urgency pending escalations."""
        return any(
            esc.resolved_at is None and esc.urgency == EscalationUrgency.HIGH
            for esc in self._escalations.values()
        )

    def get_summary(self) -> EscalationSummary:
        """Get a summary of escalation status."""
        all_esc = list(self._escalations.values())
        pending = [e for e in all_esc if e.resolved_at is None]
        resolved = [e for e in all_esc if e.resolved_at is not None]

        by_type: dict[str, int] = {}
        by_urgency: dict[str, int] = {}

        for esc in pending:
            by_type[esc.type.value] = by_type.get(esc.type.value, 0) + 1
            by_urgency[esc.urgency.value] = by_urgency.get(esc.urgency.value, 0) + 1

        oldest_pending = min(
            (e.created_at for e in pending),
            default=None,
        )

        return EscalationSummary(
            total=len(all_esc),
            pending=len(pending),
            resolved=len(resolved),
            by_type=by_type,
            by_urgency=by_urgency,
            oldest_pending=oldest_pending,
        )

    # =========================================================================
    # POLLING
    # =========================================================================

    def poll_for_responses(self) -> list[Escalation]:
        """
        Poll for response files and resolve any found.

        Returns:
            List of escalations that were resolved
        """
        resolved = []
        for esc in self.get_pending_escalations():
            try:
                result = self.resolve_from_file(esc.id)
                if result:
                    resolved.append(result)
            except EscalationError:
                pass
        return resolved

    def wait_for_resolution(
        self,
        escalation_id: str,
        poll_interval_seconds: float = 1.0,
        timeout_seconds: float | None = None,
    ) -> Escalation:
        """
        Wait for an escalation to be resolved (blocking).

        Note: In practice, the orchestrator should use async patterns
        rather than blocking waits. This is for simple use cases.

        Args:
            escalation_id: ID to wait for
            poll_interval_seconds: How often to check
            timeout_seconds: Optional timeout (None = wait forever)

        Returns:
            The resolved escalation

        Raises:
            EscalationError: If timeout reached
        """
        import time

        start = time.time()

        while True:
            # Check if already resolved
            esc = self.get_escalation(escalation_id)
            if esc and esc.resolved_at is not None:
                return esc

            # Try file-based resolution
            result = self.resolve_from_file(escalation_id)
            if result:
                return result

            # Try callback
            result = self.try_resolve_with_callback(escalation_id)
            if result:
                return result

            # Check timeout
            if timeout_seconds and (time.time() - start) > timeout_seconds:
                raise EscalationError(f"Timeout waiting for escalation {escalation_id}")

            time.sleep(poll_interval_seconds)

    # =========================================================================
    # PRESENTATION
    # =========================================================================

    def format_for_display(self, escalation: Escalation) -> str:
        """Format an escalation for display to humans."""
        lines = [
            "=" * 60,
            f"ESCALATION: {escalation.id}",
            "=" * 60,
            f"Type: {escalation.type.value}",
            f"Urgency: {escalation.urgency.value}",
            f"Step: {escalation.step_id}",
            f"Created: {escalation.created_at.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "CONTEXT:",
            escalation.context,
            "",
            "QUESTION:",
            escalation.question,
            "",
            "OPTIONS:",
        ]

        for i, opt in enumerate(escalation.options, 1):
            rec_marker = " (RECOMMENDED)" if escalation.recommendation == opt.id else ""
            lines.append(f"  [{i}] {opt.label}{rec_marker}")
            lines.append(f"      {opt.description}")

        if escalation.attachments:
            for attachment in escalation.attachments:
                lines.extend(
                    [
                        "",
                        f"--- {attachment.get('title', 'Attachment')} ---",
                        attachment.get("content", ""),
                    ]
                )

        if escalation.resolved_at:
            lines.extend(
                [
                    "",
                    "RESOLUTION:",
                    f"  Decision: {escalation.decision}",
                    f"  Rationale: {escalation.rationale or 'None provided'}",
                    f"  Resolved by: {escalation.resolved_by}",
                    f"  Resolved at: {escalation.resolved_at.strftime('%Y-%m-%d %H:%M:%S')}",
                ]
            )

        lines.append("=" * 60)
        return "\n".join(lines)

    def write_pending_summary(self, output_path: Path) -> None:
        """Write a summary of pending escalations to a file."""
        pending = self.get_pending_escalations()

        lines = [
            "# Pending Escalations",
            "",
            f"Total pending: {len(pending)}",
            "",
        ]

        for esc in sorted(pending, key=lambda e: (e.urgency.value, e.created_at)):
            lines.append(self.format_for_display(esc))
            lines.append("")

        output_path.write_text("\n".join(lines))
