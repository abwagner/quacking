"""
Tests for WorkScheduler cascade detection and CI failure classification.
"""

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


@pytest.fixture
def plan():
    """Build plan with 3 steps for testing."""
    return BuildPlan(
        project_id="test",
        created_at=None,
        components=[],
        steps=[
            BuildStep(
                step_id="step-01",
                component="core",
                description="Implement tokenizer",
                requirements=["REQ-001"],
                dependencies=[],
            ),
            BuildStep(
                step_id="step-02",
                component="core",
                description="Implement counter",
                requirements=["REQ-002"],
                dependencies=["step-01"],
            ),
            BuildStep(
                step_id="step-03",
                component="core",
                description="Implement readability",
                requirements=["REQ-003"],
                dependencies=["step-02"],
            ),
        ],
    )


@pytest.fixture
def scheduler(plan):
    sched = WorkScheduler(plan, BatchingConfig())
    return sched


def _make_ci_pass():
    return CIResults(
        commit_hash="abc123",
        timestamp=None,
        all_blocking_passed=True,
        runner_output="",
        unit_tests=SuiteResults(total=10, passed=10, failed=0, skipped=0, duration_seconds=1.0),
    )


def _make_ci_fail(runner_output: str):
    return CIResults(
        commit_hash="abc123",
        timestamp=None,
        all_blocking_passed=False,
        runner_output=runner_output,
        unit_tests=SuiteResults(total=10, passed=8, failed=2, skipped=0, duration_seconds=1.0),
    )


class TestClassifyCIFailure:
    """Tests for WorkScheduler.classify_ci_failure()."""

    def test_own_failure_direct_match(self, scheduler):
        """Failures in files this step modified are classified as 'own'."""
        item = scheduler.get_build_item("step-02")
        item.modified_files = ["textstats/counter.py", "tests/test_counter.py"]

        result = scheduler.classify_ci_failure(
            "step-02",
            "FAILED tests/test_counter.py::test_count_words - AssertionError\n"
            "FAILED tests/test_counter.py::test_count_sentences - AssertionError",
        )
        assert result == "own"

    def test_cascade_failure(self, scheduler):
        """Failures only in other steps' test files are classified as 'cascade'."""
        item = scheduler.get_build_item("step-03")
        item.modified_files = ["textstats/readability.py", "tests/test_readability.py"]

        result = scheduler.classify_ci_failure(
            "step-03",
            "FAILED tests/test_syllables.py::test_count_syllables_hello\n"
            "FAILED tests/test_syllables.py::test_count_syllables_beautiful",
        )
        assert result == "cascade"

    def test_mixed_failure(self, scheduler):
        """Failures in both own and other files are classified as 'mixed'."""
        item = scheduler.get_build_item("step-03")
        item.modified_files = ["textstats/readability.py", "tests/test_readability.py"]

        result = scheduler.classify_ci_failure(
            "step-03",
            "FAILED tests/test_readability.py::test_flesch - AssertionError\n"
            "FAILED tests/test_syllables.py::test_count_syllables_hello",
        )
        assert result == "mixed"

    def test_heuristic_source_matching(self, scheduler):
        """test_counter.py is matched to counter.py via naming heuristic."""
        item = scheduler.get_build_item("step-02")
        # Step only modified the source file, not the test file
        item.modified_files = ["textstats/counter.py"]

        result = scheduler.classify_ci_failure(
            "step-02",
            "FAILED tests/test_counter.py::test_count_words",
        )
        assert result == "own"

    def test_no_modified_files_defaults_to_own(self, scheduler):
        """When modified_files is not set, conservatively assume 'own'."""
        result = scheduler.classify_ci_failure(
            "step-01",
            "FAILED tests/test_tokenizer.py::test_tokenize",
        )
        assert result == "own"

    def test_no_failed_tests_in_output_defaults_to_own(self, scheduler):
        """When no FAILED patterns found (e.g., coverage failure), assume 'own'."""
        item = scheduler.get_build_item("step-01")
        item.modified_files = ["textstats/tokenizer.py"]

        result = scheduler.classify_ci_failure(
            "step-01",
            "--- Coverage Check ---\n  textstats/tokenizer.py: 45%\nThreshold: 80%",
        )
        assert result == "own"


class TestFilterCIOutput:
    """Tests for WorkScheduler.filter_ci_output_to_own_failures()."""

    def test_filters_cascade_failures(self, scheduler):
        item = scheduler.get_build_item("step-03")
        item.modified_files = ["textstats/readability.py", "tests/test_readability.py"]

        output = (
            "=== FAILURES ===\n"
            "FAILED tests/test_readability.py::test_flesch - AssertionError\n"
            "FAILED tests/test_syllables.py::test_count_syllables_hello\n"
            "FAILED tests/test_syllables.py::test_count_syllables_world\n"
            "=== 3 failed ==="
        )

        filtered = scheduler.filter_ci_output_to_own_failures("step-03", output)

        assert "test_readability.py" in filtered
        assert "test_syllables.py" not in filtered
        assert "=== FAILURES ===" in filtered
        assert "=== 3 failed ===" in filtered

    def test_keeps_all_non_failed_lines(self, scheduler):
        item = scheduler.get_build_item("step-02")
        item.modified_files = ["textstats/counter.py"]

        output = "Header line\nFAILED tests/test_other.py::test_x\nFooter line"
        filtered = scheduler.filter_ci_output_to_own_failures("step-02", output)

        assert "Header line" in filtered
        assert "Footer line" in filtered
        assert "test_other.py" not in filtered


class TestCascadeInOnCIComplete:
    """Tests for cascade detection integrated into on_ci_complete()."""

    def _advance_to_committed(self, scheduler, step_id, modified_files):
        """Helper: move a step to COMMITTED with modified_files."""
        scheduler.assign_to_builder(step_id)
        scheduler.on_step_committed(
            step_id, f"abc123_{step_id}", modified_files=modified_files
        )

    def test_cascade_failure_skips_retries(self, scheduler):
        """Cascade failures exhaust retries immediately."""
        self._advance_to_committed(
            scheduler, "step-01",
            modified_files=["textstats/tokenizer.py", "tests/test_tokenizer.py"],
        )

        ci_fail = _make_ci_fail(
            "FAILED tests/test_counter.py::test_count_words - ImportError"
        )
        scheduler.on_ci_complete("step-01", ci_fail)

        item = scheduler.get_build_item("step-01")
        assert item.status == StepStatus.CI_FAILED
        assert item.retry_count == 100  # Exhausted immediately
        assert item.ci_feedback.startswith("[CASCADE]")

    def test_own_failure_retries_normally(self, scheduler):
        """Own failures increment retry_count normally."""
        self._advance_to_committed(
            scheduler, "step-01",
            modified_files=["textstats/tokenizer.py", "tests/test_tokenizer.py"],
        )

        ci_fail = _make_ci_fail(
            "FAILED tests/test_tokenizer.py::test_tokenize - AssertionError"
        )
        scheduler.on_ci_complete("step-01", ci_fail)

        item = scheduler.get_build_item("step-01")
        assert item.status == StepStatus.CI_FAILED
        assert item.retry_count == 1
        assert not item.ci_feedback.startswith("[CASCADE]")

    def test_mixed_failure_filters_feedback(self, scheduler):
        """Mixed failures filter out cascade failures from builder feedback."""
        self._advance_to_committed(
            scheduler, "step-02",
            modified_files=["textstats/counter.py", "tests/test_counter.py"],
        )

        ci_fail = _make_ci_fail(
            "FAILED tests/test_counter.py::test_count - AssertionError\n"
            "FAILED tests/test_tokenizer.py::test_tokenize - ImportError"
        )
        scheduler.on_ci_complete("step-02", ci_fail)

        item = scheduler.get_build_item("step-02")
        assert item.retry_count == 1  # Normal retry
        assert "test_counter.py" in item.ci_feedback
        assert "test_tokenizer.py" not in item.ci_feedback

    def test_modified_files_stored_on_commit(self, scheduler):
        """on_step_committed stores modified_files on the queue item."""
        scheduler.assign_to_builder("step-01")
        scheduler.on_step_committed(
            "step-01", "abc123",
            modified_files=["foo.py", "bar.py"],
        )

        item = scheduler.get_build_item("step-01")
        assert item.modified_files == ["foo.py", "bar.py"]
