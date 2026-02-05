"""
Integration tests for Escalation Flow.

These tests verify:
- Escalation blocking build progress (HIGH urgency only)
- Escalation resolution continuing build
- Multiple simultaneous escalations handling
- Urgency level behavior (HIGH blocks, LOW/MEDIUM don't)
"""

import tempfile
from datetime import datetime
from pathlib import Path

import pytest

from feud.core.escalation_handler import EscalationError, EscalationHandler
from feud.core.models import (
    Escalation,
    EscalationOption,
    EscalationType,
    EscalationUrgency,
)


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def escalation_dir():
    """Create temporary directory for escalation storage."""
    with tempfile.TemporaryDirectory() as temp_dir:
        yield Path(temp_dir)


@pytest.fixture
def handler(escalation_dir):
    """Create escalation handler with no callback."""
    return EscalationHandler(escalation_dir)


@pytest.fixture
def standard_options():
    """Standard yes/no options for tests."""
    return [
        EscalationOption(id="yes", label="Yes", description="Approve"),
        EscalationOption(id="no", label="No", description="Reject"),
    ]


@pytest.fixture
def three_way_options():
    """Three-way options for tests."""
    return [
        EscalationOption(id="approve", label="Approve", description="Accept the change"),
        EscalationOption(id="reject", label="Reject", description="Deny the change"),
        EscalationOption(id="defer", label="Defer", description="Decide later"),
    ]


def create_high_urgency_escalation(
    handler: EscalationHandler,
    step_id: str = "step-001",
    options: list[EscalationOption] | None = None,
) -> Escalation:
    """Helper to create a HIGH urgency escalation."""
    if options is None:
        options = [
            EscalationOption(id="yes", label="Yes", description="Approve"),
            EscalationOption(id="no", label="No", description="Reject"),
        ]
    return handler.create_escalation(
        esc_type=EscalationType.SECURITY_CONCERN,
        urgency=EscalationUrgency.HIGH,
        step_id=step_id,
        context="Test context",
        question="Should we proceed?",
        options=options,
    )


def create_low_urgency_escalation(
    handler: EscalationHandler,
    step_id: str = "step-001",
    options: list[EscalationOption] | None = None,
) -> Escalation:
    """Helper to create a LOW urgency escalation."""
    if options is None:
        options = [
            EscalationOption(id="yes", label="Yes", description="Approve"),
            EscalationOption(id="no", label="No", description="Reject"),
        ]
    return handler.create_escalation(
        esc_type=EscalationType.SCOPE_CHANGE,
        urgency=EscalationUrgency.LOW,
        step_id=step_id,
        context="Test context",
        question="Should we proceed?",
        options=options,
    )


# =============================================================================
# Escalation Blocking Tests
# =============================================================================


class TestEscalationBlocking:
    """Tests for escalation blocking build progress."""

    def test_high_urgency_blocks_progress(self, handler, standard_options):
        """HIGH urgency escalation should block progress."""
        # No blocking initially
        assert not handler.has_blocking_escalations()

        # Create HIGH urgency escalation
        esc = handler.create_escalation(
            esc_type=EscalationType.SECURITY_CONCERN,
            urgency=EscalationUrgency.HIGH,
            step_id="step-001",
            context="Security issue detected",
            question="Should we proceed?",
            options=standard_options,
        )

        # Should now be blocking
        assert handler.has_blocking_escalations()
        assert handler.has_pending_escalations()

    def test_medium_urgency_does_not_block(self, handler, standard_options):
        """MEDIUM urgency escalation should NOT block progress."""
        handler.create_escalation(
            esc_type=EscalationType.SPEC_CONFLICT,
            urgency=EscalationUrgency.MEDIUM,
            step_id="step-001",
            context="Spec conflict",
            question="How to proceed?",
            options=standard_options,
        )

        # Has pending but NOT blocking
        assert handler.has_pending_escalations()
        assert not handler.has_blocking_escalations()

    def test_low_urgency_does_not_block(self, handler, standard_options):
        """LOW urgency escalation should NOT block progress."""
        handler.create_escalation(
            esc_type=EscalationType.SCOPE_CHANGE,
            urgency=EscalationUrgency.LOW,
            step_id="step-001",
            context="Minor scope change",
            question="Allow scope change?",
            options=standard_options,
        )

        # Has pending but NOT blocking
        assert handler.has_pending_escalations()
        assert not handler.has_blocking_escalations()

    def test_multiple_urgency_levels_only_high_blocks(self, handler, standard_options):
        """Only HIGH urgency should block when mixed urgencies present."""
        # Create LOW urgency
        handler.create_escalation(
            esc_type=EscalationType.SCOPE_CHANGE,
            urgency=EscalationUrgency.LOW,
            step_id="step-001",
            context="Low priority",
            question="Proceed?",
            options=standard_options,
        )

        # Not blocking yet
        assert not handler.has_blocking_escalations()

        # Add MEDIUM
        handler.create_escalation(
            esc_type=EscalationType.SPEC_CONFLICT,
            urgency=EscalationUrgency.MEDIUM,
            step_id="step-002",
            context="Medium priority",
            question="Proceed?",
            options=standard_options,
        )

        # Still not blocking
        assert not handler.has_blocking_escalations()

        # Add HIGH - now should block
        handler.create_escalation(
            esc_type=EscalationType.SECURITY_CONCERN,
            urgency=EscalationUrgency.HIGH,
            step_id="step-003",
            context="High priority",
            question="Proceed?",
            options=standard_options,
        )

        # Now blocking
        assert handler.has_blocking_escalations()
        assert len(handler.get_pending_escalations()) == 3


# =============================================================================
# Escalation Resolution Tests
# =============================================================================


class TestEscalationResolution:
    """Tests for escalation resolution continuing build."""

    def test_resolution_unblocks_progress(self, handler, standard_options):
        """Resolving a HIGH urgency escalation should unblock progress."""
        esc = create_high_urgency_escalation(handler, options=standard_options)

        # Blocked
        assert handler.has_blocking_escalations()

        # Resolve
        handler.resolve(esc.id, "yes", rationale="Approved for testing")

        # No longer blocked
        assert not handler.has_blocking_escalations()
        assert not handler.has_pending_escalations()

    def test_resolution_stores_decision(self, handler, standard_options):
        """Resolution should store decision and rationale."""
        esc = create_high_urgency_escalation(handler, options=standard_options)

        handler.resolve(
            esc.id,
            decision="yes",
            rationale="Risk is acceptable",
            resolved_by="human",
        )

        resolved = handler.get_escalation(esc.id)
        assert resolved is not None
        assert resolved.decision == "yes"
        assert resolved.rationale == "Risk is acceptable"
        assert resolved.resolved_by == "human"
        assert resolved.resolved_at is not None

    def test_resolution_persists_to_disk(self, escalation_dir, standard_options):
        """Resolution should persist to disk."""
        handler1 = EscalationHandler(escalation_dir)
        esc = create_high_urgency_escalation(handler1, options=standard_options)

        handler1.resolve(esc.id, "yes", rationale="Approved")

        # New handler should load resolved state
        handler2 = EscalationHandler(escalation_dir)

        assert not handler2.has_blocking_escalations()
        resolved = handler2.get_escalation(esc.id)
        assert resolved is not None
        assert resolved.decision == "yes"

    def test_invalid_decision_raises_error(self, handler, standard_options):
        """Resolving with invalid decision should raise EscalationError."""
        esc = create_high_urgency_escalation(handler, options=standard_options)

        with pytest.raises(EscalationError) as exc_info:
            handler.resolve(esc.id, "invalid_option")

        assert "Invalid decision" in str(exc_info.value)
        assert "invalid_option" in str(exc_info.value)

    def test_double_resolution_raises_error(self, handler, standard_options):
        """Resolving an already resolved escalation should raise error."""
        esc = create_high_urgency_escalation(handler, options=standard_options)
        handler.resolve(esc.id, "yes")

        with pytest.raises(EscalationError) as exc_info:
            handler.resolve(esc.id, "no")

        assert "already resolved" in str(exc_info.value)

    def test_resolution_nonexistent_raises_error(self, handler):
        """Resolving nonexistent escalation should raise error."""
        with pytest.raises(EscalationError) as exc_info:
            handler.resolve("ESC-NOTFOUND", "yes")

        assert "not found" in str(exc_info.value)


# =============================================================================
# Multiple Simultaneous Escalations Tests
# =============================================================================


class TestMultipleSimultaneousEscalations:
    """Tests for handling multiple simultaneous escalations."""

    def test_multiple_high_urgency_all_must_resolve(self, handler, standard_options):
        """All HIGH urgency escalations must be resolved to unblock."""
        esc1 = create_high_urgency_escalation(handler, "step-001", standard_options)
        esc2 = create_high_urgency_escalation(handler, "step-002", standard_options)
        esc3 = create_high_urgency_escalation(handler, "step-003", standard_options)

        # All three blocking
        assert handler.has_blocking_escalations()
        assert len(handler.get_pending_escalations()) == 3

        # Resolve first - still blocked
        handler.resolve(esc1.id, "yes")
        assert handler.has_blocking_escalations()
        assert len(handler.get_pending_escalations()) == 2

        # Resolve second - still blocked
        handler.resolve(esc2.id, "yes")
        assert handler.has_blocking_escalations()
        assert len(handler.get_pending_escalations()) == 1

        # Resolve third - now unblocked
        handler.resolve(esc3.id, "yes")
        assert not handler.has_blocking_escalations()
        assert len(handler.get_pending_escalations()) == 0

    def test_get_pending_returns_all_unresolved(self, handler, standard_options):
        """get_pending_escalations should return all unresolved."""
        create_high_urgency_escalation(handler, "step-001", standard_options)
        create_high_urgency_escalation(handler, "step-002", standard_options)
        create_low_urgency_escalation(handler, "step-003", standard_options)

        pending = handler.get_pending_escalations()
        assert len(pending) == 3

        step_ids = {esc.step_id for esc in pending}
        assert step_ids == {"step-001", "step-002", "step-003"}

    def test_get_resolved_returns_all_resolved(self, handler, standard_options):
        """get_resolved_escalations should return all resolved."""
        esc1 = create_high_urgency_escalation(handler, "step-001", standard_options)
        esc2 = create_high_urgency_escalation(handler, "step-002", standard_options)
        create_high_urgency_escalation(handler, "step-003", standard_options)

        handler.resolve(esc1.id, "yes")
        handler.resolve(esc2.id, "no")

        resolved = handler.get_resolved_escalations()
        assert len(resolved) == 2

        resolved_ids = {esc.id for esc in resolved}
        assert esc1.id in resolved_ids
        assert esc2.id in resolved_ids

    def test_escalations_for_different_steps(self, handler, three_way_options):
        """Escalations can target different steps independently."""
        esc_step1 = create_high_urgency_escalation(handler, "step-001", three_way_options)
        esc_step2 = create_high_urgency_escalation(handler, "step-002", three_way_options)

        # Get pending for specific step
        step1_pending = handler.get_pending_for_step("step-001")
        assert len(step1_pending) == 1
        assert step1_pending[0].id == esc_step1.id

        step2_pending = handler.get_pending_for_step("step-002")
        assert len(step2_pending) == 1
        assert step2_pending[0].id == esc_step2.id

        # No pending for step-003
        step3_pending = handler.get_pending_for_step("step-003")
        assert len(step3_pending) == 0

    def test_summary_tracks_all_escalations(self, handler, standard_options):
        """Summary should track counts correctly."""
        create_high_urgency_escalation(handler, "step-001", standard_options)
        create_high_urgency_escalation(handler, "step-002", standard_options)
        esc3 = create_low_urgency_escalation(handler, "step-003", standard_options)

        summary = handler.get_summary()
        assert summary.total == 3
        assert summary.pending == 3
        assert summary.resolved == 0
        assert summary.by_urgency["high"] == 2
        assert summary.by_urgency["low"] == 1

        # Resolve one
        handler.resolve(esc3.id, "yes")

        summary = handler.get_summary()
        assert summary.pending == 2
        assert summary.resolved == 1


# =============================================================================
# File-Based Resolution Tests
# =============================================================================


class TestFileBasedResolution:
    """Tests for file-based resolution workflow."""

    def test_resolve_from_response_file(self, escalation_dir, standard_options):
        """Response file should resolve escalation."""
        import json

        handler = EscalationHandler(escalation_dir)
        esc = create_high_urgency_escalation(handler, options=standard_options)

        # Write response file
        response_file = escalation_dir / f"{esc.id}.response.json"
        response_file.write_text(json.dumps({"decision": "yes", "rationale": "File approved"}))

        # Resolve from file
        result = handler.resolve_from_file(esc.id)

        assert result is not None
        assert result.decision == "yes"
        assert result.rationale == "File approved"
        assert result.resolved_by == "file"
        assert not handler.has_blocking_escalations()

        # Response file should be deleted
        assert not response_file.exists()

    def test_poll_resolves_multiple(self, escalation_dir, standard_options):
        """poll_for_responses should resolve all found responses."""
        import json

        handler = EscalationHandler(escalation_dir)
        esc1 = create_high_urgency_escalation(handler, "step-001", standard_options)
        esc2 = create_high_urgency_escalation(handler, "step-002", standard_options)
        create_high_urgency_escalation(handler, "step-003", standard_options)

        # Write response files for first two
        (escalation_dir / f"{esc1.id}.response.json").write_text(
            json.dumps({"decision": "yes"})
        )
        (escalation_dir / f"{esc2.id}.response.json").write_text(
            json.dumps({"decision": "no"})
        )

        # Poll for responses
        resolved = handler.poll_for_responses()

        assert len(resolved) == 2
        assert len(handler.get_pending_escalations()) == 1  # Third still pending


# =============================================================================
# Callback Resolution Tests
# =============================================================================


class TestCallbackResolution:
    """Tests for callback-based resolution workflow."""

    def test_callback_resolves_escalation(self, escalation_dir, standard_options):
        """Callback should resolve escalation."""
        decisions = {"step-001": "yes", "step-002": "no"}

        def callback(esc: Escalation) -> str | None:
            return decisions.get(esc.step_id)

        handler = EscalationHandler(escalation_dir, callback=callback)
        esc = create_high_urgency_escalation(handler, "step-001", standard_options)

        # Try resolve with callback
        result = handler.try_resolve_with_callback(esc.id)

        assert result is not None
        assert result.decision == "yes"
        assert result.resolved_by == "callback"

    def test_callback_returns_none_no_resolution(self, escalation_dir, standard_options):
        """Callback returning None should not resolve."""

        def callback(esc: Escalation) -> str | None:
            return None

        handler = EscalationHandler(escalation_dir, callback=callback)
        esc = create_high_urgency_escalation(handler, options=standard_options)

        result = handler.try_resolve_with_callback(esc.id)

        assert result is None
        assert handler.has_blocking_escalations()


# =============================================================================
# Specialty Escalation Creation Tests
# =============================================================================


class TestSpecialtyEscalations:
    """Tests for specialty escalation creation methods."""

    def test_create_spec_conflict_escalation(self, handler):
        """Spec conflict escalation should have correct properties."""
        esc = handler.create_spec_conflict_escalation(
            step_id="step-001",
            proposed_change="Add new parameter",
            canonical_citation="REQ-001",
            context="Builder wants to add optional parameter",
        )

        assert esc.type == EscalationType.SPEC_CONFLICT
        assert esc.urgency == EscalationUrgency.MEDIUM  # MEDIUM, not HIGH
        assert len(esc.options) == 3
        assert esc.recommendation == "reject"

        option_ids = {o.id for o in esc.options}
        assert option_ids == {"approve", "reject", "modify"}

    def test_create_security_escalation(self, handler):
        """Security escalation should have HIGH urgency."""
        esc = handler.create_security_escalation(
            step_id="step-001",
            finding="SQL injection vulnerability",
            severity="critical",
            context="Code review found potential SQL injection",
        )

        assert esc.type == EscalationType.SECURITY_CONCERN
        assert esc.urgency == EscalationUrgency.HIGH  # Always HIGH
        assert handler.has_blocking_escalations()

        option_ids = {o.id for o in esc.options}
        assert "block" in option_ids
        assert "accept_risk" in option_ids

    def test_create_scope_change_escalation(self, handler):
        """Scope change escalation should have correct properties."""
        esc = handler.create_scope_change_escalation(
            step_id="step-001",
            proposed_scope="Add caching layer",
            original_scope="Basic API endpoint",
            context="Builder wants to add Redis caching",
        )

        assert esc.type == EscalationType.SCOPE_CHANGE
        assert esc.urgency == EscalationUrgency.MEDIUM

        option_ids = {o.id for o in esc.options}
        assert option_ids == {"allow", "deny", "partial"}


# =============================================================================
# Persistence Tests
# =============================================================================


class TestEscalationPersistence:
    """Tests for escalation persistence across restarts."""

    def test_escalations_persist_across_restarts(self, escalation_dir, standard_options):
        """Escalations should persist and reload correctly."""
        handler1 = EscalationHandler(escalation_dir)
        esc1 = create_high_urgency_escalation(handler1, "step-001", standard_options)
        esc2 = create_low_urgency_escalation(handler1, "step-002", standard_options)

        # Destroy first handler
        del handler1

        # New handler should load existing escalations
        handler2 = EscalationHandler(escalation_dir)

        assert len(handler2.get_pending_escalations()) == 2
        assert handler2.has_blocking_escalations()

        loaded1 = handler2.get_escalation(esc1.id)
        assert loaded1 is not None
        assert loaded1.step_id == "step-001"
        assert loaded1.urgency == EscalationUrgency.HIGH

        loaded2 = handler2.get_escalation(esc2.id)
        assert loaded2 is not None
        assert loaded2.step_id == "step-002"
        assert loaded2.urgency == EscalationUrgency.LOW

    def test_partial_resolution_persists(self, escalation_dir, standard_options):
        """Partial resolution state should persist."""
        handler1 = EscalationHandler(escalation_dir)
        esc1 = create_high_urgency_escalation(handler1, "step-001", standard_options)
        esc2 = create_high_urgency_escalation(handler1, "step-002", standard_options)

        # Resolve one
        handler1.resolve(esc1.id, "yes")

        del handler1

        # New handler should see correct state
        handler2 = EscalationHandler(escalation_dir)

        assert len(handler2.get_pending_escalations()) == 1
        assert len(handler2.get_resolved_escalations()) == 1
        assert handler2.has_blocking_escalations()  # esc2 still pending

        # Resolve second
        handler2.resolve(esc2.id, "no")
        assert not handler2.has_blocking_escalations()
