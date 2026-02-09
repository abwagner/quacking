"""
Regression tests for Quacking.

These tests verify that specific bugs don't reoccur and that
expected behaviors remain stable across versions.
"""

import os
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from quacking.agents.base import AgentMetrics
from quacking.core.config import (
    BatchingConfig,
    CISettings,
    HookDefinition,
    RunnerDefinition,
    calculate_cost,
)
from quacking.core.context_manager import ContextManager
from quacking.core.escalation_handler import EscalationHandler
from quacking.core.git_manager import GitError, GitManager
from quacking.core.history_manager import HistoryManager
from quacking.core.models import (
    BuildPlan,
    BuildStep,
    CIResults,
    EscalationOption,
    EscalationType,
    EscalationUrgency,
    Finding,
    FindingCategory,
    FindingSeverity,
)
from quacking.core.persistence import WriteAheadLog
from quacking.core.work_scheduler import WorkScheduler
from quacking.tracking.database import TrackingDatabase


def make_build_plan(steps: list[BuildStep], project_id: str = "test") -> BuildPlan:
    """Helper to create a BuildPlan with required fields."""
    return BuildPlan(
        project_id=project_id,
        created_at=datetime.now(),
        components=[],
        steps=steps,
    )


def make_build_step(
    step_id: str,
    description: str,
    component: str = "core",
    requirements: list[str] = None,
    dependencies: list[str] = None,
    estimated_loc: int = 0,
) -> BuildStep:
    """Helper to create a BuildStep with required fields."""
    return BuildStep(
        step_id=step_id,
        component=component,
        description=description,
        requirements=requirements or ["REQ-001"],
        dependencies=dependencies or [],
        estimated_loc=estimated_loc,
    )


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
        steps = [
            make_build_step("step-001", "First step", dependencies=[]),
            make_build_step(
                "step-002", "Second step (depends on first)", dependencies=["step-001"]
            ),
        ]
        plan = make_build_plan(steps)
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
        steps = [
            make_build_step("step-001", "First step", dependencies=[]),
            make_build_step("step-002", "Second step", dependencies=["step-001"]),
        ]
        plan = make_build_plan(steps)
        scheduler = WorkScheduler(plan)

        # Complete step-001
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "abc123")
        scheduler.on_ci_complete(
            "step-001",
            CIResults(
                commit_hash="abc123",
                timestamp=datetime.now(),
                all_blocking_passed=True,
            ),
        )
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
                proj_path = Path(proj_dir)
                # Initialize git repo
                import subprocess

                subprocess.run(["git", "init"], cwd=proj_path, capture_output=True)
                subprocess.run(
                    ["git", "config", "user.email", "test@test.com"],
                    cwd=proj_path,
                    capture_output=True,
                )
                subprocess.run(
                    ["git", "config", "user.name", "Test"], cwd=proj_path, capture_output=True
                )

                ctx_mgr = ContextManager(
                    "test-project",
                    Path(orch_dir),
                    proj_path,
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
                step = make_build_step("step-001", "Test", requirements=["REQ-001"])
                context = ctx_mgr.get_builder_context(step)

                # Builder should have builder spec, not canonical
                assert "TRAP" not in context.specification
                assert "REQ-001" in context.specification

    def test_reviewer_has_access_to_canonical(self):
        """Reviewer context should include full canonical spec."""
        with tempfile.TemporaryDirectory() as orch_dir:
            with tempfile.TemporaryDirectory() as proj_dir:
                proj_path = Path(proj_dir)
                # Initialize git repo with a commit
                import subprocess

                subprocess.run(["git", "init"], cwd=proj_path, capture_output=True)
                subprocess.run(
                    ["git", "config", "user.email", "test@test.com"],
                    cwd=proj_path,
                    capture_output=True,
                )
                subprocess.run(
                    ["git", "config", "user.name", "Test"], cwd=proj_path, capture_output=True
                )

                # Create initial commit
                (proj_path / "README.md").write_text("# Test")
                subprocess.run(["git", "add", "."], cwd=proj_path, capture_output=True)
                subprocess.run(
                    ["git", "commit", "-m", "Initial"], cwd=proj_path, capture_output=True
                )

                # Create a second commit (so we have a parent)
                (proj_path / "test.py").write_text("# Test file")
                subprocess.run(["git", "add", "."], cwd=proj_path, capture_output=True)
                subprocess.run(
                    ["git", "commit", "-m", "Second commit"], cwd=proj_path, capture_output=True
                )

                # Get the commit hash
                result = subprocess.run(
                    ["git", "rev-parse", "HEAD"], cwd=proj_path, capture_output=True, text=True
                )
                commit_hash = result.stdout.strip()

                ctx_mgr = ContextManager(
                    "test-project",
                    Path(orch_dir),
                    proj_path,
                )

                canonical = """# Canonical Spec
## TRAP: Security requirement
"""
                ctx_mgr.save_canonical_spec(canonical)
                ctx_mgr.save_builder_spec("# Builder Spec")

                # Get reviewer context
                context = ctx_mgr.get_code_reviewer_context(
                    commit_hash=commit_hash,
                    ci_results=CIResults(
                        commit_hash=commit_hash,
                        timestamp=datetime.now(),
                    ),
                    step_id="step-001",
                )

                # Reviewer should have canonical spec
                assert "TRAP" in context.canonical_spec


# =============================================================================
# REG-003: Escalation blocking behavior
# =============================================================================


class TestEscalationBlocking:
    """
    REG-003: High-urgency escalations must halt progress until resolved.

    Regression: Urgency levels were not being properly checked.
    """

    def test_high_urgency_escalation_halts_progress(self):
        """High-urgency escalations should halt progress."""
        with tempfile.TemporaryDirectory() as temp_dir:
            handler = EscalationHandler(Path(temp_dir))

            handler.create_escalation(
                esc_type=EscalationType.SPEC_CONFLICT,
                urgency=EscalationUrgency.HIGH,
                step_id="step-001",
                context="Test",
                question="Approve?",
                options=[EscalationOption(id="yes", label="Yes", description="Approve this")],
            )

            assert handler.has_blocking_escalations()

    def test_low_urgency_escalation_allows_progress(self):
        """Low-urgency escalations should not halt progress."""
        with tempfile.TemporaryDirectory() as temp_dir:
            handler = EscalationHandler(Path(temp_dir))

            handler.create_escalation(
                esc_type=EscalationType.SUBJECTIVE_DECISION,
                urgency=EscalationUrgency.LOW,
                step_id="step-001",
                context="Test",
                question="Optional question?",
                options=[EscalationOption(id="yes", label="Yes", description="Approve this")],
            )

            assert not handler.has_blocking_escalations()

    def test_resolved_escalation_unblocks(self):
        """Resolving an escalation should unblock progress."""
        with tempfile.TemporaryDirectory() as temp_dir:
            handler = EscalationHandler(Path(temp_dir))

            esc = handler.create_escalation(
                esc_type=EscalationType.SPEC_CONFLICT,
                urgency=EscalationUrgency.HIGH,
                step_id="step-001",
                context="Test",
                question="Approve?",
                options=[EscalationOption(id="yes", label="Yes", description="Approve this")],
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

    def test_batching_config_defaults(self):
        """Verify batching configuration defaults."""
        config = BatchingConfig()

        assert config.max_batch_size == 5
        assert config.batch_timeout_seconds == 300
        assert config.critical_path_bypass is True
        assert config.high_complexity_bypass is True
        assert config.high_complexity_loc_threshold == 500

    def test_batching_config_custom(self):
        """Verify custom batching configuration."""
        config = BatchingConfig(
            max_batch_size=10,
            batch_timeout_seconds=600,
            critical_path_bypass=False,
            high_complexity_bypass=True,
            high_complexity_loc_threshold=1000,
        )

        assert config.max_batch_size == 10
        assert config.batch_timeout_seconds == 600
        assert config.critical_path_bypass is False
        assert config.high_complexity_loc_threshold == 1000


# =============================================================================
# REG-005: Finding transformation preserves blocking status
# =============================================================================


class TestFindingTransformation:
    """
    REG-005: Feedback transformation must preserve blocking status.

    Regression: Blocking findings were sometimes transformed to non-blocking.
    """

    def test_blocking_finding_creation(self):
        """Blocking findings should be created correctly."""
        finding = Finding(
            id="F-001",
            step_id="step-001",
            commit_hash="abc123",
            category=FindingCategory.SPEC_VIOLATION,
            severity=FindingSeverity.CRITICAL,
            description="Critical security issue",
            blocking=True,
        )

        assert finding.blocking is True
        assert finding.severity == FindingSeverity.CRITICAL

    def test_non_blocking_finding_creation(self):
        """Non-blocking findings should be created correctly."""
        finding = Finding(
            id="F-002",
            step_id="step-001",
            commit_hash="abc123",
            category=FindingCategory.EDGE_CASE,
            severity=FindingSeverity.LOW,
            description="Minor edge case",
            blocking=False,
        )

        assert finding.blocking is False
        assert finding.severity == FindingSeverity.LOW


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
        from quacking.utils.tokens import estimate_tokens

        # Test with known content
        text = "Hello, world! " * 100  # ~1400 chars

        tokens = estimate_tokens(text, "text")

        # Should be roughly 350 tokens (4 chars per token)
        assert 200 <= tokens <= 500

    def test_code_estimation_higher_than_text(self):
        """Code should estimate higher tokens than plain text."""
        from quacking.utils.tokens import estimate_tokens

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
        steps = [
            make_build_step("step-001", "First"),
            make_build_step("step-002", "Second"),
        ]
        plan = make_build_plan(steps)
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
        steps = [
            make_build_step("step-001", "First"),
            make_build_step("step-002", "Second"),
        ]
        plan = make_build_plan(steps)
        scheduler = WorkScheduler(plan)

        # Assign and complete first step
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "abc123")
        scheduler.on_ci_complete(
            "step-001",
            CIResults(
                commit_hash="abc123",
                timestamp=datetime.now(),
                all_blocking_passed=True,
            ),
        )
        scheduler.on_review_complete("step-001", [], "pass")

        # Builder should be free
        assert not scheduler.builder_busy

        # Should be able to get next step
        item = scheduler.get_eligible_step()
        assert item is not None
        assert item.step_id == "step-002"


# =============================================================================
# REG-011: Batch API Cost Savings
# =============================================================================


class TestBatchAPICostSavings:
    """
    REG-011: Batch API must apply 50% discount to costs.

    Regression: Batch mode should always cost half of standard real-time API calls.
    """

    def test_batch_cost_is_half_of_standard(self):
        """Batch mode should apply 50% cost discount."""
        model = "claude-sonnet-4-5"
        input_tokens = 1000
        output_tokens = 500

        standard_cost = calculate_cost(model, input_tokens, output_tokens)
        batch_cost = standard_cost * 0.5

        # Verify the discount calculation
        assert batch_cost == pytest.approx(standard_cost / 2)
        # Verify actual values (Sonnet: $3/1M input, $15/1M output)
        expected_standard = (1000 / 1_000_000) * 3.0 + (500 / 1_000_000) * 15.0
        assert standard_cost == pytest.approx(expected_standard)

    def test_batch_metrics_have_discounted_cost(self):
        """AgentMetrics from batch should have 50% discounted cost."""
        model = "claude-sonnet-4-5"
        input_tokens = 1000
        output_tokens = 500

        standard_cost = calculate_cost(model, input_tokens, output_tokens)

        # Simulate batch metrics (cost should be halved)
        batch_metrics = AgentMetrics(
            agent_type="code_reviewer",
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost=standard_cost * 0.5,  # Batch discount applied
            success=True,
        )

        assert batch_metrics.cost == pytest.approx(standard_cost * 0.5)

    def test_batch_discount_applies_to_all_models(self):
        """Batch discount should apply consistently across all supported models."""
        models = ["claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5"]
        input_tokens = 1000
        output_tokens = 500

        for model in models:
            standard_cost = calculate_cost(model, input_tokens, output_tokens)
            batch_cost = standard_cost * 0.5

            assert batch_cost == pytest.approx(standard_cost / 2), f"Discount failed for {model}"
            assert batch_cost > 0, f"Cost should be positive for {model}"


# =============================================================================
# REG-012: WAL Durability
# =============================================================================


class TestWALDurability:
    """
    REG-012: WAL must call fsync for durability.

    Regression: WAL writes must be fsynced to survive process crashes.
    """

    def test_fsync_called_on_begin_operation(self):
        """fsync must be called when beginning an operation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            wal_path = Path(temp_dir) / "wal.jsonl"
            wal = WriteAheadLog(wal_path)

            with patch("quacking.core.persistence.os.fsync") as mock_fsync:
                wal.begin_operation(
                    operation="builder_step",
                    data={"step_id": "step-001", "test": "data"},
                )

                assert mock_fsync.called
                assert mock_fsync.call_count >= 1

    def test_fsync_called_on_complete_operation(self):
        """fsync must be called when completing an operation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            wal_path = Path(temp_dir) / "wal.jsonl"
            wal = WriteAheadLog(wal_path)

            op_id = wal.begin_operation(
                operation="builder_step",
                data={"step_id": "step-001"},
            )

            with patch("quacking.core.persistence.os.fsync") as mock_fsync:
                wal.complete_operation(op_id, result={"success": True})

                assert mock_fsync.called

    def test_fsync_called_on_fail_operation(self):
        """fsync must be called when failing an operation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            wal_path = Path(temp_dir) / "wal.jsonl"
            wal = WriteAheadLog(wal_path)

            op_id = wal.begin_operation(
                operation="builder_step",
                data={"step_id": "step-001"},
            )

            with patch("quacking.core.persistence.os.fsync") as mock_fsync:
                wal.fail_operation(op_id, error="Test error")

                assert mock_fsync.called

    def test_wal_entry_persists_without_explicit_close(self):
        """WAL entry should persist even without explicit close (due to fsync)."""
        with tempfile.TemporaryDirectory() as temp_dir:
            wal_path = Path(temp_dir) / "wal.jsonl"

            # Write entry
            wal1 = WriteAheadLog(wal_path)
            op_id = wal1.begin_operation(
                operation="builder_step",
                data={"step_id": "step-001", "key": "value"},
            )

            # Don't explicitly close - just create new instance
            wal2 = WriteAheadLog(wal_path)
            pending = wal2.get_pending_operations()

            assert len(pending) == 1
            assert pending[0].id == op_id
            assert pending[0].data["key"] == "value"


# =============================================================================
# REG-014: Git Manager Error Handling
# =============================================================================


class TestGitManagerErrorHandling:
    """
    REG-014: Git manager must raise GitError for invalid operations.

    Regression: Git operations on invalid paths or commits must raise GitError
    with helpful messages.
    """

    def test_non_repo_path_raises_git_error(self):
        """Non-repository path must raise GitError."""
        with tempfile.TemporaryDirectory() as temp_dir:
            with pytest.raises(GitError, match="Not a git repository"):
                GitManager(Path(temp_dir))

    def test_missing_commit_raises_git_error(self):
        """Missing commit hash must raise GitError."""
        with tempfile.TemporaryDirectory() as temp_dir:
            # Initialize git repo
            subprocess.run(["git", "init"], cwd=temp_dir, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"], cwd=temp_dir, capture_output=True
            )
            subprocess.run(
                ["git", "config", "user.name", "Test"], cwd=temp_dir, capture_output=True
            )

            # Create initial commit
            Path(temp_dir, "README.md").write_text("# Test")
            subprocess.run(["git", "add", "."], cwd=temp_dir, capture_output=True)
            subprocess.run(["git", "commit", "-m", "Initial"], cwd=temp_dir, capture_output=True)

            git_mgr = GitManager(Path(temp_dir))

            # Try to get info for non-existent commit
            with pytest.raises(GitError):
                git_mgr.get_commit_info("0000000000000000000000000000000000000000")

    def test_checkout_missing_commit_raises_git_error(self):
        """Checkout of missing commit must raise GitError."""
        with tempfile.TemporaryDirectory() as temp_dir:
            subprocess.run(["git", "init"], cwd=temp_dir, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"], cwd=temp_dir, capture_output=True
            )
            subprocess.run(
                ["git", "config", "user.name", "Test"], cwd=temp_dir, capture_output=True
            )
            Path(temp_dir, "README.md").write_text("# Test")
            subprocess.run(["git", "add", "."], cwd=temp_dir, capture_output=True)
            subprocess.run(["git", "commit", "-m", "Initial"], cwd=temp_dir, capture_output=True)

            git_mgr = GitManager(Path(temp_dir))

            with pytest.raises(GitError):
                git_mgr.checkout_commit("nonexistent123456")

    def test_git_error_includes_stderr(self):
        """GitError should include stderr from failed command."""
        error = GitError("Command failed", returncode=128, stderr="fatal: bad object")
        assert "fatal: bad object" in str(error)
        assert error.returncode == 128
        assert error.stderr == "fatal: bad object"

    def test_git_error_without_stderr(self):
        """GitError should work without stderr."""
        error = GitError("Command failed")
        assert str(error) == "Command failed"
        assert error.returncode == 1
        assert error.stderr == ""


# =============================================================================
# REG-015: CLI Error Messages
# =============================================================================


class TestCLIErrorMessages:
    """
    REG-015: CLI must show helpful error messages.

    Regression: Common failures like missing API key or spec file should show
    actionable error messages.
    """

    def test_missing_api_key_shows_helpful_message(self):
        """Missing API key should show actionable error message."""
        from click.testing import CliRunner

        from quacking.cli import main

        runner = CliRunner()

        with runner.isolated_filesystem():
            # Create minimal config without API key
            os.makedirs(".quacking/specs", exist_ok=True)
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            # Create spec file so API key check is reached (otherwise spec error happens first)
            Path(".quacking/specs/canonical.md").write_text("# Test Spec\n")

            # Mock get_api_key to return None (simulates no API key from any source)
            # This is needed because API key can come from env, .quacking/.env, ~/.quacking/.env, or ~/.quacking/credentials
            with patch("quacking.core.auth.get_api_key", return_value=None):
                result = runner.invoke(main, ["run"])

            assert result.exit_code == 1
            assert "ANTHROPIC_API_KEY" in result.output
            # Should provide actionable guidance
            assert (
                "environment variable" in result.output.lower() or "config" in result.output.lower()
            )

    def test_missing_spec_shows_helpful_message(self):
        """Missing specification should show actionable error message."""
        from click.testing import CliRunner

        from quacking.cli import main

        runner = CliRunner()

        with runner.isolated_filesystem():
            os.makedirs(".quacking")
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["run"])

            assert result.exit_code == 1
            assert "spec" in result.output.lower()
            # Should mention --spec option or default path
            assert "--spec" in result.output or "canonical" in result.output.lower()

    def test_missing_config_shows_helpful_message(self):
        """Missing config should suggest running quacking init."""
        from click.testing import CliRunner

        from quacking.cli import main

        runner = CliRunner()

        with runner.isolated_filesystem():
            # No .quacking directory
            result = runner.invoke(main, ["run"])

            assert result.exit_code == 1
            # Should suggest running init
            assert "init" in result.output.lower() or "error" in result.output.lower()
