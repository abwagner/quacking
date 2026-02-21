"""
Integration tests for multi-step build flows.

These tests verify dependency resolution, parallel execution eligibility,
step failures with retries, and maximum retry limit handling.
"""

from datetime import datetime

import pytest

from quacking.core.config import BatchingConfig
from quacking.core.models import (
    BuildPlan,
    BuildStep,
    CIResults,
    StepStatus,
    SuiteResults,
)
from quacking.core.work_scheduler import WorkScheduler

# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def batching_config():
    """Default batching configuration for tests."""
    return BatchingConfig()


@pytest.fixture
def ci_pass():
    """CI results that pass all checks."""
    return CIResults(
        commit_hash="test-commit",
        timestamp=datetime.now(),
        lint_passed=True,
        type_check_passed=True,
        coverage_overall=90.0,
        unit_tests=SuiteResults(total=5, passed=5, failed=0, skipped=0, duration_seconds=1.0),
    )


@pytest.fixture
def ci_fail():
    """CI results that fail."""
    return CIResults(
        commit_hash="test-commit",
        timestamp=datetime.now(),
        lint_passed=True,
        type_check_passed=True,
        coverage_overall=90.0,
        unit_tests=SuiteResults(total=5, passed=3, failed=2, skipped=0, duration_seconds=1.0),
    )


@pytest.fixture
def simple_plan():
    """Simple 2-step plan with dependency."""
    return BuildPlan(
        project_id="test",
        created_at=datetime.now(),
        components=[],
        steps=[
            BuildStep(
                step_id="step-001",
                component="core",
                description="First step",
                requirements=["REQ-001"],
                dependencies=[],
            ),
            BuildStep(
                step_id="step-002",
                component="core",
                description="Second step",
                requirements=["REQ-002"],
                dependencies=["step-001"],
            ),
        ],
    )


@pytest.fixture
def diamond_plan():
    """Diamond dependency pattern: A → {B, C} → D."""
    return BuildPlan(
        project_id="test",
        created_at=datetime.now(),
        components=[],
        steps=[
            BuildStep(
                step_id="A",
                component="core",
                description="Root step",
                requirements=["REQ-A"],
                dependencies=[],
            ),
            BuildStep(
                step_id="B",
                component="core",
                description="Branch B",
                requirements=["REQ-B"],
                dependencies=["A"],
            ),
            BuildStep(
                step_id="C",
                component="core",
                description="Branch C",
                requirements=["REQ-C"],
                dependencies=["A"],
            ),
            BuildStep(
                step_id="D",
                component="core",
                description="Final step",
                requirements=["REQ-D"],
                dependencies=["B", "C"],
            ),
        ],
    )


def complete_step_through_review(scheduler: WorkScheduler, step_id: str, ci_results: CIResults):
    """Helper to complete a step through the full lifecycle."""
    scheduler.assign_to_builder(step_id)
    scheduler.on_step_committed(step_id, f"commit-{step_id}")
    scheduler.on_ci_complete(step_id, ci_results)
    scheduler.on_review_complete(step_id, [], "pass")


# =============================================================================
# Diamond Dependency Tests
# =============================================================================


class TestDiamondDependencies:
    """Tests for diamond dependency pattern A → {B, C} → D."""

    def test_only_root_initially_eligible(self, diamond_plan, batching_config):
        """Only step A is eligible at start."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        eligible = scheduler.get_eligible_step()
        assert eligible is not None
        assert eligible.step_id == "A"

    def test_branches_eligible_after_root_reviewed(self, diamond_plan, batching_config, ci_pass):
        """Steps B and C become eligible after A is reviewed."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        # Complete A through review
        complete_step_through_review(scheduler, "A", ci_pass)

        # B and C should both be eligible now
        first = scheduler.get_eligible_step()
        assert first is not None
        assert first.step_id in ["B", "C"]

        # Assign first, check second is also eligible
        scheduler.assign_to_builder(first.step_id)
        scheduler.on_step_committed(first.step_id, f"commit-{first.step_id}")
        scheduler.on_ci_complete(first.step_id, ci_pass)

        # Builder is free but first is in CI_PASSED (not REVIEWED yet)
        # Get next eligible - should be the other branch
        second = scheduler.get_eligible_step()
        other_step = "C" if first.step_id == "B" else "B"
        assert second is not None
        assert second.step_id == other_step

    def test_final_step_waits_for_both_branches(self, diamond_plan, batching_config, ci_pass):
        """Step D is only eligible after both B and C are reviewed."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        # Complete A
        complete_step_through_review(scheduler, "A", ci_pass)

        # Complete B only
        complete_step_through_review(scheduler, "B", ci_pass)

        # D should not be eligible (C not reviewed)
        eligible = scheduler.get_eligible_step()
        assert eligible is not None
        assert eligible.step_id == "C"  # C is eligible, not D

        # Complete C
        complete_step_through_review(scheduler, "C", ci_pass)

        # Now D should be eligible
        eligible = scheduler.get_eligible_step()
        assert eligible is not None
        assert eligible.step_id == "D"

    def test_full_diamond_flow(self, diamond_plan, batching_config, ci_pass):
        """Complete all steps in diamond pattern."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        # A
        complete_step_through_review(scheduler, "A", ci_pass)
        assert scheduler.get_step_status("A") == StepStatus.REVIEWED

        # B
        complete_step_through_review(scheduler, "B", ci_pass)
        assert scheduler.get_step_status("B") == StepStatus.REVIEWED

        # C
        complete_step_through_review(scheduler, "C", ci_pass)
        assert scheduler.get_step_status("C") == StepStatus.REVIEWED

        # D
        complete_step_through_review(scheduler, "D", ci_pass)
        assert scheduler.get_step_status("D") == StepStatus.REVIEWED

        # All complete
        assert scheduler.all_complete()


# =============================================================================
# Parallel Eligibility Tests
# =============================================================================


class TestParallelEligibility:
    """Tests for detecting when multiple steps become eligible."""

    def test_progress_tracking_after_root(self, diamond_plan, batching_config, ci_pass):
        """Progress shows correct counts after completing root."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        # Initial progress
        progress = scheduler.get_progress()
        assert progress["pending"] == 4
        assert progress["reviewed"] == 0

        # After A is reviewed
        complete_step_through_review(scheduler, "A", ci_pass)

        progress = scheduler.get_progress()
        assert progress["pending"] == 3  # B, C, D
        assert progress["reviewed"] == 1  # A

    def test_blocked_steps_before_root(self, diamond_plan, batching_config):
        """B, C, D are blocked waiting for A."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        blocked = scheduler.get_blocked_steps()

        # B and C wait for A, D waits for B and C
        step_ids = [step_id for step_id, _ in blocked]
        assert "B" in step_ids
        assert "C" in step_ids
        assert "D" in step_ids

        # Check what they're waiting for
        blocked_dict = dict(blocked)
        assert blocked_dict["B"] == ["A"]
        assert blocked_dict["C"] == ["A"]
        assert set(blocked_dict["D"]) == {"B", "C"}

    def test_blocked_steps_after_root(self, diamond_plan, batching_config, ci_pass):
        """B and C no longer blocked after A reviewed."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        complete_step_through_review(scheduler, "A", ci_pass)

        blocked = scheduler.get_blocked_steps()
        step_ids = [step_id for step_id, _ in blocked]

        # B and C are no longer blocked
        assert "B" not in step_ids
        assert "C" not in step_ids

        # D still blocked (waiting for B and C)
        assert "D" in step_ids


# =============================================================================
# Step Failure and Retry Tests
# =============================================================================


class TestStepFailureAndRetry:
    """Tests for step failures and retry handling."""

    def test_ci_failure_sets_status_and_increments_retry(self, simple_plan, batching_config):
        """CI failure sets CI_FAILED status and increments retry_count."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        # Assign and commit
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")

        # CI fails
        scheduler.on_ci_failed("step-001", "Tests failed")

        item = scheduler.get_build_item("step-001")
        assert item.status == StepStatus.CI_FAILED
        assert item.retry_count == 1

    def test_retry_resets_to_pending(self, simple_plan, batching_config):
        """Retry resets step to PENDING status."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")
        scheduler.on_ci_failed("step-001", "Tests failed")

        # Retry
        scheduler.retry_step("step-001")

        item = scheduler.get_build_item("step-001")
        assert item.status == StepStatus.PENDING
        assert item.commit_hash is None
        assert item.ci_results is None

    def test_retry_makes_step_eligible_again(self, simple_plan, batching_config):
        """After retry, step is eligible for builder again."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")
        scheduler.on_ci_failed("step-001", "Tests failed")
        scheduler.retry_step("step-001")

        # Step should be eligible
        eligible = scheduler.get_eligible_step()
        assert eligible is not None
        assert eligible.step_id == "step-001"

    def test_retry_count_accumulates(self, simple_plan, batching_config):
        """Retry count accumulates across multiple failures."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        # Fail and retry 3 times
        for i in range(3):
            scheduler.assign_to_builder("step-001")
            scheduler.on_step_committed("step-001", f"commit-{i}")
            scheduler.on_ci_failed("step-001", f"Failure {i}")
            scheduler.retry_step("step-001")

        item = scheduler.get_build_item("step-001")
        assert item.retry_count == 3

    def test_step_can_succeed_after_retry(self, simple_plan, batching_config, ci_pass):
        """Step can succeed after previous failure."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        # First attempt fails
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")
        scheduler.on_ci_failed("step-001", "Tests failed")
        scheduler.retry_step("step-001")

        # Second attempt succeeds
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-2")
        scheduler.on_ci_complete("step-001", ci_pass)
        scheduler.on_review_complete("step-001", [], "pass")

        item = scheduler.get_build_item("step-001")
        assert item.status == StepStatus.REVIEWED
        assert item.retry_count == 1  # Still recorded the previous failure


# =============================================================================
# Maximum Retry Limit Tests
# =============================================================================


class TestMaximumRetryLimit:
    """Tests for maximum retry limit tracking."""

    def test_retry_count_tracks_failures(self, simple_plan, batching_config):
        """Retry count correctly tracks number of failures."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        for i in range(5):
            scheduler.assign_to_builder("step-001")
            scheduler.on_step_committed("step-001", f"commit-{i}")
            scheduler.on_ci_failed("step-001", f"Failure {i}")
            scheduler.retry_step("step-001")

        item = scheduler.get_build_item("step-001")
        assert item.retry_count == 5

    def test_progress_shows_failed_step(self, simple_plan, batching_config):
        """Progress correctly shows failed steps."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")
        scheduler.on_ci_failed("step-001", "Tests failed")

        progress = scheduler.get_progress()
        assert progress["failed"] == 1


# =============================================================================
# Same-Failure Detection Tests
# =============================================================================


class TestSameFailureDetection:
    """Tests for identical CI failure detection."""

    def test_is_same_failure_identical(self):
        """Identical output is detected as the same failure."""
        output = "FAILED tests/test_foo.py::test_bar - ImportError: No module named 'baz'"
        assert WorkScheduler._is_same_failure(output, output) is True

    def test_is_same_failure_timing_differs(self):
        """Same failure with different timing is still detected."""
        a = "FAILED tests/test_foo.py::test_bar\n1 failed in 1.23s"
        b = "FAILED tests/test_foo.py::test_bar\n1 failed in 2.45s"
        assert WorkScheduler._is_same_failure(a, b) is True

    def test_is_same_failure_different_errors(self):
        """Different errors are not detected as the same failure."""
        a = "FAILED tests/test_foo.py::test_bar - ImportError"
        b = "FAILED tests/test_foo.py::test_baz - AssertionError"
        assert WorkScheduler._is_same_failure(a, b) is False

    def test_same_failure_exhausts_retries(self, simple_plan, batching_config):
        """Same failure on retry exhausts retry budget immediately."""
        scheduler = WorkScheduler(simple_plan, batching_config)
        ci_fail = CIResults(
            commit_hash="c1",
            timestamp=datetime.now(),
            all_blocking_passed=False,
            runner_output="FAILED tests/test_foo.py - ImportError\n",
        )

        # First failure
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")
        scheduler.on_ci_complete("step-001", ci_fail)
        item = scheduler.get_build_item("step-001")
        assert item.retry_count == 1
        scheduler.retry_step("step-001")

        # Second failure with identical output — should exhaust retries
        ci_fail2 = CIResults(
            commit_hash="c2",
            timestamp=datetime.now(),
            all_blocking_passed=False,
            runner_output="FAILED tests/test_foo.py - ImportError\n",
        )
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-2")
        scheduler.on_ci_complete("step-001", ci_fail2)
        item = scheduler.get_build_item("step-001")
        assert item.retry_count >= 100  # Exhausted

    def test_different_failure_does_not_exhaust(self, simple_plan, batching_config):
        """Different failure on retry does NOT exhaust retries."""
        scheduler = WorkScheduler(simple_plan, batching_config)
        ci_fail1 = CIResults(
            commit_hash="c1",
            timestamp=datetime.now(),
            all_blocking_passed=False,
            runner_output="FAILED tests/test_foo.py - ImportError\n",
        )

        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")
        scheduler.on_ci_complete("step-001", ci_fail1)
        scheduler.retry_step("step-001")

        # Different failure
        ci_fail2 = CIResults(
            commit_hash="c2",
            timestamp=datetime.now(),
            all_blocking_passed=False,
            runner_output="FAILED tests/test_bar.py - AssertionError\n",
        )
        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-2")
        scheduler.on_ci_complete("step-001", ci_fail2)
        item = scheduler.get_build_item("step-001")
        assert item.retry_count == 2  # Normal increment


# =============================================================================
# Builder Busy State Tests
# =============================================================================


class TestBuilderBusyState:
    """Tests for builder busy state management."""

    def test_builder_busy_blocks_eligibility(self, diamond_plan, batching_config, ci_pass):
        """No step is eligible when builder is busy."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        # Assign A
        scheduler.assign_to_builder("A")
        assert scheduler.builder_busy

        # No step eligible while builder busy
        eligible = scheduler.get_eligible_step()
        assert eligible is None

    def test_builder_free_after_commit(self, simple_plan, batching_config):
        """Builder becomes free after committing."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        scheduler.assign_to_builder("step-001")
        assert scheduler.builder_busy

        scheduler.on_step_committed("step-001", "commit-1")
        assert not scheduler.builder_busy

    def test_builder_free_after_ci_complete(self, simple_plan, batching_config, ci_pass):
        """Builder remains free through CI and review."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        scheduler.assign_to_builder("step-001")
        scheduler.on_step_committed("step-001", "commit-1")

        # CI and review don't affect builder busy state
        assert not scheduler.builder_busy

        scheduler.on_ci_complete("step-001", ci_pass)
        assert not scheduler.builder_busy

        scheduler.on_review_complete("step-001", [], "pass")
        assert not scheduler.builder_busy


# =============================================================================
# State Consistency Tests
# =============================================================================


class TestStateConsistency:
    """Tests for scheduler state consistency."""

    def test_scheduler_state_reflects_queues(self, diamond_plan, batching_config, ci_pass):
        """Scheduler state accurately reflects queue states."""
        scheduler = WorkScheduler(diamond_plan, batching_config)

        state = scheduler.get_state()
        assert state.build_queue_size == 4
        assert state.pending_builds == 4
        assert not state.builder_busy

        # Complete A
        complete_step_through_review(scheduler, "A", ci_pass)

        state = scheduler.get_state()
        assert state.pending_builds == 3
        assert state.review_queue_size == 1  # A was queued for review

    def test_all_complete_false_until_done(self, simple_plan, batching_config, ci_pass):
        """all_complete() returns False until all steps reviewed."""
        scheduler = WorkScheduler(simple_plan, batching_config)

        assert not scheduler.all_complete()

        complete_step_through_review(scheduler, "step-001", ci_pass)
        assert not scheduler.all_complete()

        complete_step_through_review(scheduler, "step-002", ci_pass)
        assert scheduler.all_complete()
