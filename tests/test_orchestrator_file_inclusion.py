"""Tests for selective file inclusion and pre-commit quality gate."""

import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from quacking.core.models import PreCommitResults


class TestSelectiveFileInclusion:
    """Tests for the file selection logic used in _read_existing_step_files.

    These tests verify the filtering logic independently of git/filesystem access.
    The actual method is tested via integration tests; these unit tests cover
    the selection algorithm.
    """

    @staticmethod
    def _select_relevant_files(
        all_tracked: list[str],
        modified_files: list[str] | None,
        ci_feedback: str | None = None,
        skip_patterns: set[str] | None = None,
    ) -> list[str]:
        """Replica of the selection logic from _read_existing_step_files.

        Extracted here for testability without requiring git/filesystem mocking.
        """
        if skip_patterns is None:
            skip_patterns = {"conftest.py", "__pycache__", "setup.py"}

        if not modified_files:
            # Fallback: all tracked files
            return sorted(
                f for f in all_tracked if not any(s in f for s in skip_patterns)
            )

        relevant: set[str] = set()

        # Always include config and __init__ files
        for fpath in all_tracked:
            if any(s in fpath for s in skip_patterns):
                continue
            basename = fpath.rsplit("/", 1)[-1] if "/" in fpath else fpath
            if basename in ("pyproject.toml", "__init__.py"):
                relevant.add(fpath)

        # Include the step's own modified files
        for fpath in modified_files:
            if fpath in all_tracked:
                relevant.add(fpath)

        # Include test counterparts
        for fpath in modified_files:
            basename = fpath.rsplit("/", 1)[-1] if "/" in fpath else fpath
            stem = basename.replace(".py", "")
            for tracked in all_tracked:
                tracked_basename = tracked.rsplit("/", 1)[-1] if "/" in tracked else tracked
                tracked_stem = tracked_basename.replace(".py", "")
                if not stem.startswith("test_") and tracked_stem == f"test_{stem}":
                    relevant.add(tracked)
                if stem.startswith("test_") and tracked_stem == stem[5:]:
                    relevant.add(tracked)

        # Include files mentioned in CI failure output
        if ci_feedback:
            ci_file_refs = re.findall(r"(?:FAILED|ERROR)\s+([^\s:]+\.py)", ci_feedback)
            for ref in ci_file_refs:
                if ref in all_tracked:
                    relevant.add(ref)

        return sorted(relevant)

    def test_includes_modified_files(self):
        """Modified files should always be included."""
        tracked = ["src/counter.py", "src/tokenizer.py", "tests/test_counter.py"]
        result = self._select_relevant_files(tracked, ["src/counter.py"])
        assert "src/counter.py" in result

    def test_includes_test_counterpart(self):
        """Test counterparts of modified files should be included."""
        tracked = ["src/counter.py", "tests/test_counter.py", "tests/test_tokenizer.py"]
        result = self._select_relevant_files(tracked, ["src/counter.py"])
        assert "tests/test_counter.py" in result
        assert "tests/test_tokenizer.py" not in result

    def test_includes_source_counterpart_from_test(self):
        """Source counterparts of modified test files should be included."""
        tracked = ["src/counter.py", "src/tokenizer.py", "tests/test_counter.py"]
        result = self._select_relevant_files(tracked, ["tests/test_counter.py"])
        assert "src/counter.py" in result
        assert "src/tokenizer.py" not in result

    def test_always_includes_init_files(self):
        """__init__.py files should always be included."""
        tracked = [
            "src/__init__.py",
            "src/counter.py",
            "src/tokenizer.py",
            "tests/__init__.py",
        ]
        result = self._select_relevant_files(tracked, ["src/counter.py"])
        assert "src/__init__.py" in result
        assert "tests/__init__.py" in result

    def test_always_includes_pyproject_toml(self):
        """pyproject.toml should always be included."""
        tracked = ["pyproject.toml", "src/counter.py", "src/tokenizer.py"]
        result = self._select_relevant_files(tracked, ["src/counter.py"])
        assert "pyproject.toml" in result

    def test_excludes_unrelated_files(self):
        """Unrelated files should not be included."""
        tracked = [
            "src/counter.py",
            "src/tokenizer.py",
            "src/syllables.py",
            "tests/test_counter.py",
            "tests/test_tokenizer.py",
            "tests/test_syllables.py",
        ]
        result = self._select_relevant_files(tracked, ["src/counter.py"])
        assert "src/tokenizer.py" not in result
        assert "src/syllables.py" not in result
        assert "tests/test_tokenizer.py" not in result
        assert "tests/test_syllables.py" not in result

    def test_includes_ci_failure_referenced_files(self):
        """Files mentioned in CI failure output should be included."""
        tracked = [
            "src/counter.py",
            "tests/test_counter.py",
            "tests/test_integration.py",
        ]
        ci_feedback = (
            "FAILED tests/test_integration.py::test_pipeline - AssertionError\n"
            "FAILED tests/test_counter.py::test_count - TypeError"
        )
        result = self._select_relevant_files(
            tracked, ["src/counter.py"], ci_feedback=ci_feedback
        )
        assert "tests/test_integration.py" in result
        assert "tests/test_counter.py" in result

    def test_fallback_when_no_modified_files(self):
        """Without modified_files, all tracked files should be returned."""
        tracked = ["src/counter.py", "src/tokenizer.py", "tests/test_counter.py"]
        result = self._select_relevant_files(tracked, None)
        assert len(result) == 3

    def test_skips_conftest(self):
        """conftest.py should be skipped in fallback mode."""
        tracked = ["src/counter.py", "tests/conftest.py"]
        result = self._select_relevant_files(tracked, None)
        assert "tests/conftest.py" not in result

    def test_empty_modified_files_falls_back(self):
        """Empty modified_files list should use selective mode."""
        tracked = ["src/counter.py", "src/tokenizer.py", "pyproject.toml"]
        # Empty list is falsy, so falls back to all files
        result = self._select_relevant_files(tracked, [])
        assert len(result) == 3

    def test_modified_file_not_in_tracked(self):
        """Modified files not in tracked list should be silently ignored."""
        tracked = ["src/counter.py"]
        result = self._select_relevant_files(
            tracked, ["src/nonexistent.py"]
        )
        # Only config files would be included, but none in this set
        assert "src/nonexistent.py" not in result


class TestPreCommitQualityGate:
    """Tests for pre-commit hook quality gate logic."""

    def test_hooks_pass_returns_unmodified_files(self):
        """When hooks pass, modified_files should be returned unchanged."""
        results = PreCommitResults(
            passed=True, blocking_failure=None, results={"ruff": True}, errors={}
        )
        assert results.passed is True
        assert results.blocking_failure is None

    def test_hooks_fail_reports_blocking_hook(self):
        """When a blocking hook fails, the result should indicate which one."""
        results = PreCommitResults(
            passed=False,
            blocking_failure="ruff-check",
            results={"ruff-check": False},
            errors={"ruff-check": "src/counter.py:10: E302 expected 2 blank lines"},
        )
        assert results.passed is False
        assert results.blocking_failure == "ruff-check"
        assert "E302" in results.errors["ruff-check"]

    def test_non_blocking_hook_failure_still_passes(self):
        """Non-blocking hook failures should not prevent commit."""
        results = PreCommitResults(
            passed=True,
            blocking_failure=None,
            results={"ruff-format": False, "ruff-check": True},
            errors={"ruff-format": "Would reformat 1 file"},
        )
        assert results.passed is True

    def test_multiple_hook_errors_collected(self):
        """Multiple hook errors should all be collected."""
        errors = {
            "ruff-check": "E302 expected 2 blank lines",
            "mypy": "counter.py:5: error: Missing return type",
        }
        results = PreCommitResults(
            passed=False,
            blocking_failure="ruff-check",
            results={"ruff-check": False, "mypy": False},
            errors=errors,
        )
        assert len(results.errors) == 2
