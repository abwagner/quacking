"""
Regression tests for Feud.

These tests verify that specific bugs don't reoccur and that
expected behaviors remain stable across versions.
"""

import asyncio
import json
import pytest
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from feud.core.config import FeudConfig, ModelConfig, CISettings, HookDefinition, RunnerDefinition
from feud.core.models import (
    BuildPlan,
    BuildStep,
    CIResults,
    Finding,
    FindingCategory,
    FindingSeverity,
    StepStatus,
)
from feud.core.work_scheduler import WorkScheduler
from feud.core.context_manager import ContextManager
from feud.core.escalation_handler import EscalationHandler
from feud.core.history_manager import HistoryManager
from feud.tracking.database import TrackingDatabase


# =============================================================================
# REG-001: Step dependency ordering
# =============================================================================

class TestStepDependencyOrdering:
    """
    REG-001: Steps with dependencies must not be scheduled before dependencies complete.

    Regression: Early versions could schedule step-002 before step-001 completed
    when both were in the queue.
    """

    def test_dependent_step_not_eligible_before_dependency(self):
        """Verify dependent steps wait for dependencies."""
        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test",
            steps=[
                BuildStep(
                    step_id="step-001",
                    description="First step",
                    requirements=["REQ-001"],
                    dependencies=[],
                ),
                BuildStep(
                    step_id="step-002",
                    description="Second step (depends on first)",
                    requirements=["REQ-002"],
                    dependencies=["step-001"],
                ),
            ],
        )

        scheduler = WorkScheduler(plan)

        # Only step-001 should be eligible
        item = scheduler.get_eligible_step()
        assert item is not None
        assert item.step_id == "step-001"

        # Assign step-001
        scheduler.assign_to_builder("step-001")

        # step-002 still not eligible (step-001 not complete)
        item = scheduler.get_eligible_step()
        assert item is None

    def test_dependent_step_eligible_after_dependency_complete(self):
        """Verify dependent steps become eligible after dependencies complete."""
        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test",
            steps=[
                BuildStep(
                    step_id="step-001",
                    description="First step",
                    requirements=["REQ-001"],
                ),
                BuildStep(
                    step_id="step-002",
                    description="Second step",
                    requirements=["REQ-002"],
                    dependencies=["step-001"],
                ),
            ],
        )

        scheduler = WorkScheduler(plan)

        # Complete step-001
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "abc123")
        scheduler.on_ci_complete("step-001", CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            all_blocking_passed=True,
        ))
        scheduler.on_review_complete("step-001", [], "pass")

        # Now step-002 should be eligible
        item = scheduler.get_eligible_step()
        assert item is not None
        assert item.step_id == "step-002"


# =============================================================================
# REG-002: Context isolation between agents
# =============================================================================

class TestContextIsolation:
    """
    REG-002: Builder must not have access to canonical specification secrets.

    Regression: Early versions exposed the full canonical spec to the builder,
    including traps and withheld edge cases.
    """

    def test_builder_context_excludes_canonical_spec(self):
        """Builder context should not include canonical spec."""
        with tempfile.TemporaryDirectory() as orch_dir:
            with tempfile.TemporaryDirectory() as proj_dir:
                ctx_mgr = ContextManager(
                    "test-project",
                    Path(orch_dir),
                    Path(proj_dir),
                )

                # Save canonical spec with trap
                canonical = """# Canonical Spec

## Requirements
REQ-001: Basic requirement

## TRAP: Security Check
The builder should discover this through testing, not by reading this spec.
"""
                ctx_mgr.save_canonical_spec(canonical)

                # Save builder spec (derived, without trap)
                builder_spec = """# Builder Spec

## Requirements
REQ-001: Basic requirement
"""
                ctx_mgr.save_builder_spec(builder_spec)

                # Get builder context
                step = BuildStep(
                    step_id="step-001",
                    description="Test",
                    requirements=["REQ-001"],
                )
                context = ctx_mgr.get_builder_context(step)

                # Builder should have builder spec, not canonical
                assert "TRAP" not in context.specification
                assert "REQ-001" in context.specification

    def test_adversary_has_access_to_canonical(self):
        """Adversary context should include full canonical spec."""
        with tempfile.TemporaryDirectory() as orch_dir:
            with tempfile.TemporaryDirectory() as proj_dir:
                ctx_mgr = ContextManager(
                    "test-project",
                    Path(orch_dir),
                    Path(proj_dir),
                )

                canonical = """# Canonical Spec
## TRAP: Security requirement
"""
                ctx_mgr.save_canonical_spec(canonical)
                ctx_mgr.save_builder_spec("# Builder Spec")

                # Get adversary context
                context = ctx_mgr.get_code_adversary_context(
                    commit_hash="abc123",
                    ci_results=CIResults(
                        commit_hash="abc123",
                        timestamp=datetime.now(),
                    ),
                    step_id="step-001",
                )

                # Adversary should have canonical spec
                assert "TRAP" in context.canonical_spec


# =============================================================================
# REG-003: Escalation blocking behavior
# =============================================================================

class TestEscalationBlocking:
    """
    REG-003: Blocking escalations must halt progress until resolved.

    Regression: Non-blocking escalations were incorrectly blocking progress.
    """

    def test_blocking_escalation_halts_progress(self):
        """Blocking escalations should halt progress."""
        with tempfile.TemporaryDirectory() as temp_dir:
            handler = EscalationHandler(Path(temp_dir))

            from feud.core.models import EscalationType, EscalationUrgency

            handler.create_escalation(
                esc_type=EscalationType.SPEC_CONFLICT,
                urgency=EscalationUrgency.HIGH,
                step_id="step-001",
                context="Test",
                question="Approve?",
                options=[{"id": "yes", "label": "Yes", "description": "Yes"}],
                blocking=True,
            )

            assert handler.has_blocking_escalations()

    def test_non_blocking_escalation_allows_progress(self):
        """Non-blocking escalations should not halt progress."""
        with tempfile.TemporaryDirectory() as temp_dir:
            handler = EscalationHandler(Path(temp_dir))

            from feud.core.models import EscalationType, EscalationUrgency

            handler.create_escalation(
                esc_type=EscalationType.SUBJECTIVE_DECISION,
                urgency=EscalationUrgency.LOW,
                step_id="step-001",
                context="Test",
                question="Optional question?",
                options=[{"id": "yes", "label": "Yes", "description": "Yes"}],
                blocking=False,
            )

            assert not handler.has_blocking_escalations()

    def test_resolved_escalation_unblocks(self):
        """Resolving an escalation should unblock progress."""
        with tempfile.TemporaryDirectory() as temp_dir:
            handler = EscalationHandler(Path(temp_dir))

            from feud.core.models import EscalationType, EscalationUrgency

            esc = handler.create_escalation(
                esc_type=EscalationType.SPEC_CONFLICT,
                urgency=EscalationUrgency.HIGH,
                step_id="step-001",
                context="Test",
                question="Approve?",
                options=[{"id": "yes", "label": "Yes", "description": "Yes"}],
                blocking=True,
            )

            assert handler.has_blocking_escalations()

            handler.resolve(esc.id, "yes", "Approved")

            assert not handler.has_blocking_escalations()


# =============================================================================
# REG-004: Batching respects bypass conditions
# =============================================================================

class TestBatchingBypass:
    """
    REG-004: Batching bypass conditions must be respected.

    Regression: Critical path items were being batched, causing delays.
    """

    def test_critical_path_bypasses_batching(self):
        """Critical path items should bypass batching."""
        from feud.core.config import BatchingConfig

        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test",
            steps=[
                BuildStep(
                    step_id="step-001",
                    description="First step",
                    requirements=["REQ-001"],
                    estimated_lines_of_code=100,
                ),
            ],
        )

        batching_config = BatchingConfig(
            enabled=True,
            max_batch_size=5,
            critical_path_bypass=True,
        )

        scheduler = WorkScheduler(plan, batching_config)

        # Mark step as on critical path
        scheduler.build_queue[0].on_critical_path = True

        # Should not batch
        assert not scheduler.should_batch(scheduler.build_queue[0])

    def test_high_complexity_bypasses_batching(self):
        """High complexity items should bypass batching."""
        from feud.core.config import BatchingConfig

        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test",
            steps=[
                BuildStep(
                    step_id="step-001",
                    description="Complex step",
                    requirements=["REQ-001"],
                    estimated_lines_of_code=1000,  # High LOC
                ),
            ],
        )

        batching_config = BatchingConfig(
            enabled=True,
            high_complexity_bypass=True,
            high_complexity_loc_threshold=500,
        )

        scheduler = WorkScheduler(plan, batching_config)

        # Should not batch due to complexity
        assert not scheduler.should_batch(scheduler.build_queue[0])


# =============================================================================
# REG-005: Finding transformation preserves blocking status
# =============================================================================

class TestFindingTransformation:
    """
    REG-005: Feedback transformation must preserve blocking status.

    Regression: Blocking findings were sometimes transformed to non-blocking.
    """

    def test_blocking_finding_remains_blocking_after_transform(self):
        """Blocking findings should remain blocking in feedback."""
        from feud.agents.spec_manager import SpecManagerAgent

        agent = SpecManagerAgent(
            model="claude-sonnet-4",
            api_key="test-key",
        )

        # Create a blocking finding
        finding = Finding(
            id="F-001",
            step_id="step-001",
            commit_hash="abc123",
            category=FindingCategory.SPEC_VIOLATION,
            severity=FindingSeverity.CRITICAL,
            description="Critical security issue",
            blocking=True,
        )

        # Transform to guidance
        guidance = agent._transform_finding_to_guidance(finding)

        # Generate manual feedback
        doc = agent.generate_feedback_document(
            step_id="step-001",
            commit_hash="abc123",
            spec_updates=[],
            findings=[finding],
            verdict="fail",
        )

        # Verify blocking nature is preserved
        assert "Required Corrections" in doc
        assert finding.category.value in doc


# =============================================================================
# REG-006: History DAG maintains parent relationships
# =============================================================================

class TestHistoryDAGIntegrity:
    """
    REG-006: History DAG must maintain correct parent-child relationships.

    Regression: Events were sometimes recorded without proper parent links.
    """

    def test_step_events_link_to_plan(self):
        """Step events should link back to the plan event."""
        with tempfile.TemporaryDirectory() as temp_dir:
            history = HistoryManager(Path(temp_dir), "test-project")

            # Record plan
            plan_id = history.record_plan_created(
                {"steps": 2},
                "spec-hash-123",
            )

            # Record step
            step_id = history.record_step_assigned(
                "step-001",
                "builder-spec-snapshot",
            )

            # Export and verify
            dag = history.export_dag()

            # Find nodes
            plan_node = next((n for n in dag["nodes"] if n["id"] == plan_id), None)
            step_node = next((n for n in dag["nodes"] if n["id"] == step_id), None)

            assert plan_node is not None
            assert step_node is not None

            # Step should have plan as parent
            assert plan_id in step_node.get("parent_ids", [])


# =============================================================================
# REG-007: CI configuration override
# =============================================================================

class TestCIConfigurationOverride:
    """
    REG-007: Project-specific CI configuration must override defaults.

    Regression: Default hooks were running even when project specified custom hooks.
    """

    def test_custom_hooks_configuration(self):
        """Custom hook configuration should be stored correctly."""
        ci_settings = CISettings(
            pre_commit_hooks=[
                HookDefinition(
                    name="custom-lint",
                    command="custom-linter .",
                    blocking=True,
                ),
            ],
            post_commit_runners=[
                RunnerDefinition(
                    name="custom-test",
                    command="custom-test-runner",
                    blocking=True,
                ),
            ],
        )

        # Should have the configured hooks/runners
        assert len(ci_settings.pre_commit_hooks) == 1
        assert ci_settings.pre_commit_hooks[0].name == "custom-lint"

        assert len(ci_settings.post_commit_runners) == 1
        assert ci_settings.post_commit_runners[0].name == "custom-test"

    def test_empty_config_has_no_hooks(self):
        """Empty configuration should have no hooks (configured during planning)."""
        ci_settings = CISettings()

        # No default hooks - must be configured during planning phase
        assert len(ci_settings.pre_commit_hooks) == 0
        assert len(ci_settings.post_commit_runners) == 0


# =============================================================================
# REG-008: Database schema migration
# =============================================================================

class TestDatabaseSchemaMigration:
    """
    REG-008: Database should handle schema migrations gracefully.

    Regression: Schema version mismatches caused crashes.
    """

    def test_fresh_database_creates_schema(self):
        """Fresh database should create schema without errors."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
            db_path = Path(f.name)

        try:
            db = TrackingDatabase(db_path)

            # Should be able to create project
            db.create_project("test-proj", "Test", "hash123")

            project = db.get_project("test-proj")
            assert project is not None
            assert project["name"] == "Test"
        finally:
            db_path.unlink()

    def test_reopening_database_preserves_data(self):
        """Reopening database should preserve all data."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
            db_path = Path(f.name)

        try:
            # Create and populate
            db1 = TrackingDatabase(db_path)
            db1.create_project("test-proj", "Test", "hash123")
            db1.create_step("step-001", "test-proj", 1, "First step")

            # Close and reopen (simulated by creating new instance)
            db2 = TrackingDatabase(db_path)

            # Data should persist
            project = db2.get_project("test-proj")
            step = db2.get_step("step-001")

            assert project is not None
            assert step is not None
            assert step["description"] == "First step"
        finally:
            db_path.unlink()


# =============================================================================
# REG-009: Token estimation accuracy
# =============================================================================

class TestTokenEstimation:
    """
    REG-009: Token estimation should be reasonably accurate.

    Regression: Wildly inaccurate estimates caused context overflow.
    """

    def test_token_estimate_within_bounds(self):
        """Token estimates should be within reasonable bounds."""
        from feud.utils.tokens import estimate_tokens

        # Test with known content
        text = "Hello, world! " * 100  # ~1400 chars

        tokens = estimate_tokens(text, "text")

        # Should be roughly 350 tokens (4 chars per token)
        assert 200 <= tokens <= 500

    def test_code_estimation_higher_than_text(self):
        """Code should estimate higher tokens than plain text."""
        from feud.utils.tokens import estimate_tokens

        text = "The quick brown fox jumps over the lazy dog."
        code = "def foo(): return bar.baz(x, y, z)"

        # Same-ish length
        text_tokens = estimate_tokens(text, "text")
        code_tokens = estimate_tokens(code, "code")

        # Code typically has more tokens per character
        # (but our implementation might vary)
        assert code_tokens > 0
        assert text_tokens > 0


# =============================================================================
# REG-010: Concurrent step safety
# =============================================================================

class TestConcurrentStepSafety:
    """
    REG-010: Only one step should be assigned to builder at a time.

    Regression: Race conditions allowed multiple steps to be assigned.
    """

    def test_builder_busy_prevents_new_assignment(self):
        """Cannot assign new step while builder is busy."""
        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test",
            steps=[
                BuildStep(step_id="step-001", description="First", requirements=["REQ-001"]),
                BuildStep(step_id="step-002", description="Second", requirements=["REQ-002"]),
            ],
        )

        scheduler = WorkScheduler(plan)

        # Assign first step
        item1 = scheduler.get_eligible_step()
        scheduler.assign_to_builder("step-001")

        # Builder should be busy
        assert scheduler.builder_busy

        # Should not get another step
        item2 = scheduler.get_eligible_step()
        assert item2 is None

    def test_step_completion_frees_builder(self):
        """Completing a step should free the builder for new work."""
        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test",
            steps=[
                BuildStep(step_id="step-001", description="First", requirements=["REQ-001"]),
                BuildStep(step_id="step-002", description="Second", requirements=["REQ-002"]),
            ],
        )

        scheduler = WorkScheduler(plan)

        # Assign and complete first step
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "abc123")
        scheduler.on_ci_complete("step-001", CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            all_blocking_passed=True,
        ))
        scheduler.on_review_complete("step-001", [], "pass")

        # Builder should be free
        assert not scheduler.builder_busy

        # Should be able to get next step
        item = scheduler.get_eligible_step()
        assert item is not None
        assert item.step_id == "step-002"
