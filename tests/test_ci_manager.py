"""Tests for CI Manager."""

import tempfile
from pathlib import Path

import pytest

from quacking.core.ci_manager import (
    CIError,
    CIManager,
    RunResult,
)
from quacking.core.models import (
    CIConfig,
    CoverageRequirements,
    HookConfig,
    RunnerConfig,
)


class TestRunResult:
    """Tests for RunResult dataclass."""

    def test_successful_result(self):
        result = RunResult(
            success=True,
            exit_code=0,
            stdout="Test passed",
            stderr="",
            duration_seconds=1.5,
        )

        assert result.success is True
        assert result.exit_code == 0
        assert result.timed_out is False

    def test_failed_result(self):
        result = RunResult(
            success=False,
            exit_code=1,
            stdout="",
            stderr="Error message",
            duration_seconds=0.5,
        )

        assert result.success is False
        assert result.exit_code == 1

    def test_timed_out_result(self):
        result = RunResult(
            success=False,
            exit_code=-1,
            stdout="",
            stderr="Command timed out",
            duration_seconds=30.0,
            timed_out=True,
        )

        assert result.timed_out is True


class TestCIManager:
    """Tests for CIManager class."""

    @pytest.fixture
    def project_dir(self):
        """Create a temporary project directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def manager(self, project_dir):
        """Create a CIManager with default config."""
        return CIManager(project_dir)

    def test_init_with_defaults(self, project_dir):
        """Test initialization with default config."""
        manager = CIManager(project_dir)

        assert manager.project_path == project_dir
        assert manager.config is not None
        assert len(manager.config.pre_commit_hooks) > 0

    def test_init_with_custom_config(self, project_dir):
        """Test initialization with custom config."""
        config = CIConfig(
            pre_commit_hooks=[
                HookConfig("custom-hook", "echo test", blocking=True, timeout_seconds=5),
            ],
            post_commit_runners=[],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        assert len(manager.config.pre_commit_hooks) == 1
        assert manager.config.pre_commit_hooks[0].name == "custom-hook"


class TestCIManagerRunCommand:
    """Tests for _run_command method."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def manager(self, project_dir):
        return CIManager(project_dir)

    @pytest.mark.asyncio
    async def test_run_command_success(self, manager):
        """Test running a successful command."""
        result = await manager._run_command("echo hello", timeout_seconds=10)

        assert result.success is True
        assert result.exit_code == 0
        assert "hello" in result.stdout

    @pytest.mark.asyncio
    async def test_run_command_failure(self, manager):
        """Test running a failing command."""
        result = await manager._run_command("exit 1", timeout_seconds=10)

        assert result.success is False
        assert result.exit_code == 1

    @pytest.mark.asyncio
    async def test_run_command_captures_stderr(self, manager):
        """Test that stderr is captured."""
        result = await manager._run_command("echo error >&2", timeout_seconds=10)

        assert "error" in result.stderr

    @pytest.mark.asyncio
    async def test_run_command_timeout(self, manager):
        """Test command timeout handling."""
        result = await manager._run_command("sleep 10", timeout_seconds=1)

        assert result.success is False
        assert result.timed_out is True


class TestPreCommitHooks:
    """Tests for pre-commit hook execution."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.mark.asyncio
    async def test_run_pre_commit_all_pass(self, project_dir):
        """Test running hooks when all pass."""
        config = CIConfig(
            pre_commit_hooks=[
                HookConfig("hook1", "echo pass1", blocking=True, timeout_seconds=5),
                HookConfig("hook2", "echo pass2", blocking=True, timeout_seconds=5),
            ],
            post_commit_runners=[],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        results = await manager.run_pre_commit_hooks()

        assert results.passed is True
        assert results.blocking_failure is None
        assert results.results["hook1"] is True
        assert results.results["hook2"] is True

    @pytest.mark.asyncio
    async def test_run_pre_commit_blocking_failure(self, project_dir):
        """Test that blocking hook failure stops execution."""
        config = CIConfig(
            pre_commit_hooks=[
                HookConfig("fail-hook", "exit 1", blocking=True, timeout_seconds=5),
                HookConfig("never-run", "echo should-not-run", blocking=True, timeout_seconds=5),
            ],
            post_commit_runners=[],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        results = await manager.run_pre_commit_hooks()

        assert results.passed is False
        assert results.blocking_failure == "fail-hook"
        # Second hook should not have run
        assert "never-run" not in results.results

    @pytest.mark.asyncio
    async def test_run_pre_commit_non_blocking_failure(self, project_dir):
        """Test that non-blocking hook failure doesn't stop execution."""
        config = CIConfig(
            pre_commit_hooks=[
                HookConfig("fail-hook", "exit 1", blocking=False, timeout_seconds=5),
                HookConfig("pass-hook", "echo pass", blocking=True, timeout_seconds=5),
            ],
            post_commit_runners=[],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        results = await manager.run_pre_commit_hooks()

        assert results.passed is True  # Non-blocking failure doesn't fail overall
        assert results.results["fail-hook"] is False
        assert results.results["pass-hook"] is True

    @pytest.mark.asyncio
    async def test_run_single_hook(self, project_dir):
        """Test running a single hook by name."""
        config = CIConfig(
            pre_commit_hooks=[
                HookConfig("target-hook", "echo found", blocking=True, timeout_seconds=5),
            ],
            post_commit_runners=[],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        result = await manager.run_single_hook("target-hook")

        assert result.success is True
        assert "found" in result.stdout

    @pytest.mark.asyncio
    async def test_run_single_hook_not_found(self, project_dir):
        """Test running non-existent hook raises error."""
        manager = CIManager(
            project_dir,
            config=CIConfig(
                pre_commit_hooks=[], post_commit_runners=[], coverage_requirements=None
            ),
        )

        with pytest.raises(CIError, match="Hook not found"):
            await manager.run_single_hook("nonexistent")


class TestPostCommitRunners:
    """Tests for post-commit runner execution."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.mark.asyncio
    async def test_run_post_commit_success(self, project_dir):
        """Test running post-commit runners successfully."""
        config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[
                RunnerConfig("test-runner", "echo '5 passed'", blocking=True, timeout_seconds=5),
            ],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        results = await manager.run_post_commit_runners("abc123")

        assert results.commit_hash == "abc123"
        assert results.all_blocking_passed is True

    @pytest.mark.asyncio
    async def test_run_post_commit_blocking_failure(self, project_dir):
        """Test that blocking runner failure is recorded."""
        config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[
                RunnerConfig("failing-runner", "exit 1", blocking=True, timeout_seconds=5),
            ],
            coverage_requirements=None,
        )
        manager = CIManager(project_dir, config=config)

        results = await manager.run_post_commit_runners("abc123")

        assert results.all_blocking_passed is False


class TestPytestOutputParsing:
    """Tests for pytest output parsing."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def manager(self, project_dir):
        return CIManager(project_dir)

    def test_parse_all_passed(self, manager):
        """Test parsing output with all tests passed."""
        output = "======================== 10 passed in 1.23s ========================"
        results = manager._parse_pytest_output(output)

        assert results.total == 10
        assert results.passed == 10
        assert results.failed == 0
        assert results.duration_seconds == 1.23

    def test_parse_mixed_results(self, manager):
        """Test parsing output with mixed results."""
        output = "======================== 8 passed, 2 failed, 1 skipped in 5.67s ========================"
        results = manager._parse_pytest_output(output)

        assert results.total == 11
        assert results.passed == 8
        assert results.failed == 2
        assert results.skipped == 1

    def test_parse_with_failures(self, manager):
        """Test parsing output with failure details."""
        output = """
FAILED tests/test_foo.py::test_bar
FAILED tests/test_baz.py::test_qux
======================== 2 failed in 0.5s ========================
"""
        results = manager._parse_pytest_output(output)

        assert results.failed == 2
        assert len(results.results) == 2


class TestCoverageExtraction:
    """Tests for coverage extraction."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def manager(self, project_dir):
        return CIManager(project_dir)

    def test_extract_coverage_total_format(self, manager):
        """Test extracting coverage from TOTAL line."""
        output = """
Name                      Stmts   Miss  Cover
---------------------------------------------
src/module.py                50      5    90%
src/other.py                100     20    80%
---------------------------------------------
TOTAL                       150     25    83%
"""
        coverage = manager._extract_coverage(output)
        assert coverage == 83.0

    def test_extract_coverage_percentage_format(self, manager):
        """Test extracting coverage from 'coverage: X%' format."""
        output = "Total coverage: 75.5%"
        coverage = manager._extract_coverage(output)
        assert coverage == 75.5

    def test_extract_coverage_none_found(self, manager):
        """Test that None is returned when no coverage found."""
        output = "No coverage information here"
        coverage = manager._extract_coverage(output)
        assert coverage is None


class TestCoverageRequirements:
    """Tests for coverage requirement checking."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_coverage_meets_requirements(self, project_dir):
        """Test when coverage meets all requirements."""
        config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[],
            coverage_requirements=CoverageRequirements(
                minimum_overall=80.0,
                minimum_new_code=90.0,
                fail_on_decrease=True,
            ),
        )
        manager = CIManager(project_dir, config=config)

        # Create mock results
        from datetime import datetime

        from quacking.core.models import CIResults

        results = CIResults(commit_hash="abc", timestamp=datetime.now())
        results.coverage_overall = 85.0
        results.coverage_new_code = 95.0
        results.coverage_diff = 1.0

        passed = manager._check_coverage(results)
        assert passed is True

    def test_coverage_skipped_when_no_source_files(self, project_dir):
        """Test that coverage check passes when step has no source files."""
        config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[],
            coverage_requirements=CoverageRequirements(
                minimum_overall=80.0,
                minimum_new_code=90.0,
                fail_on_decrease=True,
            ),
        )
        manager = CIManager(project_dir, config=config)

        from datetime import datetime

        from quacking.core.models import CIResults

        results = CIResults(commit_hash="abc", timestamp=datetime.now())
        results.coverage_overall = 0.0

        # Scaffold step: only config, __init__.py, and tests
        scaffold_files = [
            "pyproject.toml",
            "textstats/__init__.py",
            "tests/__init__.py",
            "tests/test_smoke.py",
            ".gitignore",
        ]
        passed = manager._check_coverage(results, scaffold_files)
        assert passed is True

    def test_coverage_enforced_when_source_files_present(self, project_dir):
        """Test that coverage check fails when source files exist but coverage is low."""
        config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[],
            coverage_requirements=CoverageRequirements(
                minimum_overall=80.0,
            ),
        )
        manager = CIManager(project_dir, config=config)

        from datetime import datetime

        from quacking.core.models import CIResults

        results = CIResults(commit_hash="abc", timestamp=datetime.now())
        results.coverage_overall = 0.0

        # Step with actual source code
        source_files = ["textstats/tokenizer.py", "tests/test_tokenizer.py"]
        passed = manager._check_coverage(results, source_files)
        assert passed is False

    def test_has_source_files(self, project_dir):
        """Test _has_source_files correctly identifies source code."""
        assert CIManager._has_source_files(["src/app.py"]) is True
        assert CIManager._has_source_files(["textstats/tokenizer.py"]) is True
        assert CIManager._has_source_files(["pyproject.toml", "tests/test_foo.py"]) is False
        assert CIManager._has_source_files(["pkg/__init__.py"]) is False
        assert CIManager._has_source_files(["conftest.py", ".gitignore"]) is False
        assert CIManager._has_source_files([]) is False

    def test_coverage_below_minimum(self, project_dir):
        """Test when overall coverage is below minimum."""
        config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[],
            coverage_requirements=CoverageRequirements(
                minimum_overall=80.0,
            ),
        )
        manager = CIManager(project_dir, config=config)

        from datetime import datetime

        from quacking.core.models import CIResults

        results = CIResults(commit_hash="abc", timestamp=datetime.now())
        results.coverage_overall = 70.0

        passed = manager._check_coverage(results)
        assert passed is False


class TestGitHookInstallation:
    """Tests for git hook installation."""

    @pytest.fixture
    def git_project(self):
        """Create a project with git initialized."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_dir = Path(tmpdir)
            git_dir = project_dir / ".git" / "hooks"
            git_dir.mkdir(parents=True)
            yield project_dir

    def test_install_git_hooks(self, git_project):
        """Test installing git pre-commit hook."""
        manager = CIManager(git_project)
        manager.install_git_hooks()

        hook_path = git_project / ".git" / "hooks" / "pre-commit"
        assert hook_path.exists()

        content = hook_path.read_text()
        assert "Quacking pre-commit hook" in content

    def test_uninstall_git_hooks(self, git_project):
        """Test uninstalling git hooks."""
        manager = CIManager(git_project)
        manager.install_git_hooks()

        hook_path = git_project / ".git" / "hooks" / "pre-commit"
        assert hook_path.exists()

        manager.uninstall_git_hooks()
        assert not hook_path.exists()

    def test_uninstall_preserves_non_quacking_hooks(self, git_project):
        """Test that non-Quacking hooks are not removed."""
        hook_path = git_project / ".git" / "hooks" / "pre-commit"
        hook_path.write_text("#!/bin/sh\necho 'custom hook'")

        manager = CIManager(git_project)
        manager.uninstall_git_hooks()

        # Should still exist since it's not a Quacking hook
        assert hook_path.exists()


class TestConfigGeneration:
    """Tests for configuration generation."""

    @pytest.fixture
    def project_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_generate_config_template(self, project_dir):
        """Test generating a config template."""
        manager = CIManager(project_dir)
        template = manager.generate_config_template()

        assert "pre_commit_hooks" in template
        assert "post_commit_runners" in template
        assert "coverage" in template

        # Check structure
        assert isinstance(template["pre_commit_hooks"], list)
        assert len(template["pre_commit_hooks"]) > 0
        assert "name" in template["pre_commit_hooks"][0]
        assert "command" in template["pre_commit_hooks"][0]
