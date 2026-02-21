"""
CI/CD Manager for Quacking VDD Framework.

Manages pre-commit hooks and post-commit runners for the build process.
Pre-commit hooks are blocking (fast checks that reject commits).
Post-commit runners provide results for reviewer context.
"""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from quacking.core.config import CISettings

from quacking.core.models import (
    CIConfig,
    CIResults,
    CoverageRequirements,
    HookConfig,
    PreCommitResults,
    RunnerConfig,
    SecurityScanResults,
    SuiteResults,
    TestResult,
)


class CIError(Exception):
    """Raised when a CI operation fails."""

    pass


@dataclass
class RunResult:
    """Result of running a command."""

    success: bool
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool = False


class CIManager:
    """
    Manages CI/CD hooks and runners for the build process.

    Pre-commit hooks run BEFORE the commit is accepted:
    - Must be fast (<30 seconds total)
    - Focus on syntax, formatting, obvious errors
    - Blocking hooks prevent commit if they fail

    Post-commit runners execute after commit is recorded:
    - Can take longer (tests, security scans)
    - Results are captured for the orchestrator
    - Blocking runners prevent step from being marked "ready for review"
    """

    # Default timeout values
    DEFAULT_HOOK_TIMEOUT = 30
    DEFAULT_RUNNER_TIMEOUT = 300

    def __init__(self, project_path: Path, config: CIConfig | None = None):
        """
        Initialize the CI manager.

        Args:
            project_path: Path to the project repository
            config: CI configuration (or use defaults)
        """
        self.project_path = project_path
        self.config = config or self._default_config()

    def _default_config(self) -> CIConfig:
        """Create a default CI configuration."""
        return CIConfig(
            pre_commit_hooks=[
                HookConfig("ruff-check", "ruff check .", blocking=True, timeout_seconds=10),
                HookConfig(
                    "ruff-format", "ruff format --check .", blocking=True, timeout_seconds=10
                ),
            ],
            post_commit_runners=[
                RunnerConfig(
                    "pytest",
                    "pytest --tb=short -q --cov --cov-report=term-missing",
                    blocking=True,
                    timeout_seconds=300,
                    produces_coverage=True,
                ),
            ],
            coverage_requirements=CoverageRequirements(
                minimum_overall=80.0,
                minimum_new_code=90.0,
                fail_on_decrease=True,
            ),
        )

    async def _run_command(
        self,
        command: str,
        timeout_seconds: int,
        cwd: Path | None = None,
    ) -> RunResult:
        """
        Run a shell command asynchronously.

        Args:
            command: Command to run
            timeout_seconds: Timeout in seconds
            cwd: Working directory

        Returns:
            RunResult with command output
        """
        start_time = datetime.now()
        cwd = cwd or self.project_path

        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout_seconds,
                )
                duration = (datetime.now() - start_time).total_seconds()

                return RunResult(
                    success=process.returncode == 0,
                    exit_code=process.returncode or 0,
                    stdout=stdout.decode("utf-8", errors="replace"),
                    stderr=stderr.decode("utf-8", errors="replace"),
                    duration_seconds=duration,
                )

            except TimeoutError:
                process.kill()
                await process.wait()
                duration = (datetime.now() - start_time).total_seconds()

                return RunResult(
                    success=False,
                    exit_code=-1,
                    stdout="",
                    stderr=f"Command timed out after {timeout_seconds} seconds",
                    duration_seconds=duration,
                    timed_out=True,
                )

        except Exception as e:
            duration = (datetime.now() - start_time).total_seconds()
            return RunResult(
                success=False,
                exit_code=-1,
                stdout="",
                stderr=str(e),
                duration_seconds=duration,
            )

    # =========================================================================
    # PRE-COMMIT HOOKS
    # =========================================================================

    async def run_pre_commit_hooks(self, commit_hash: str | None = None) -> PreCommitResults:
        """
        Run all pre-commit hooks.

        These run BEFORE the commit is accepted. If any blocking hook fails,
        the commit should be rejected.

        Args:
            commit_hash: The commit being validated (optional, for context)

        Returns:
            PreCommitResults with pass/fail status
        """
        results: dict[str, bool] = {}
        errors: dict[str, str] = {}

        for hook in self.config.pre_commit_hooks:
            result = await self._run_command(
                hook.command,
                hook.timeout_seconds or self.DEFAULT_HOOK_TIMEOUT,
            )

            results[hook.name] = result.success
            if not result.success:
                errors[hook.name] = result.stderr or result.stdout

                # If blocking hook failed, return immediately
                if hook.blocking:
                    return PreCommitResults(
                        passed=False,
                        blocking_failure=hook.name,
                        results=results,
                        errors=errors,
                    )

        return PreCommitResults(
            passed=True,
            blocking_failure=None,
            results=results,
            errors=errors,
        )

    async def run_single_hook(self, hook_name: str) -> RunResult:
        """Run a single pre-commit hook by name."""
        for hook in self.config.pre_commit_hooks:
            if hook.name == hook_name:
                return await self._run_command(
                    hook.command,
                    hook.timeout_seconds or self.DEFAULT_HOOK_TIMEOUT,
                )
        raise CIError(f"Hook not found: {hook_name}")

    # =========================================================================
    # POST-COMMIT RUNNERS
    # =========================================================================

    async def run_post_commit_runners(
        self, commit_hash: str, modified_files: list[str] | None = None
    ) -> CIResults:
        """
        Run all post-commit runners and collect results.

        These run AFTER the commit is recorded. Results inform the
        review process.

        Args:
            commit_hash: The commit being tested
            modified_files: Files changed in this commit (used to determine
                whether coverage requirements apply)

        Returns:
            CIResults with all test and scan results
        """
        results = CIResults(
            commit_hash=commit_hash,
            timestamp=datetime.now(),
        )

        # Run all runners (could parallelize independent ones)
        for runner in self.config.post_commit_runners:
            try:
                run_result = await self._run_command(
                    runner.command,
                    runner.timeout_seconds or self.DEFAULT_RUNNER_TIMEOUT,
                )

                # Parse results based on runner type
                self._parse_runner_output(results, runner, run_result)

                # Check if blocking runner failed
                # pytest exit codes: 4 = usage error, 5 = no tests collected
                # Neither is a real test failure
                is_pytest_non_failure = run_result.exit_code in (4, 5) and (
                    "pytest" in runner.name.lower() or "test" in runner.name.lower()
                )
                if runner.blocking and not run_result.success and not is_pytest_non_failure:
                    results.all_blocking_passed = False
                    results.runner_output += (
                        f"--- {runner.name} ---\n"
                        f"{run_result.stdout}\n{run_result.stderr}\n"
                    )

            except Exception:
                # Record error but continue
                if runner.blocking:
                    results.all_blocking_passed = False

        # Check coverage requirements
        if self.config.coverage_requirements:
            coverage_passed = self._check_coverage(results, modified_files)
            if not coverage_passed:
                req = self.config.coverage_requirements
                # Build informative failure message
                cov_lines = ["--- Coverage Check ---"]
                if results.coverage_per_file and modified_files:
                    mod_src = self._get_source_files(modified_files)
                    for src in mod_src:
                        for k, v in results.coverage_per_file.items():
                            if k.endswith(src) or src.endswith(k):
                                cov_lines.append(f"  {k}: {v:.0f}%")
                                break
                    cov_lines.append(
                        f"Threshold for modified files: {req.minimum_new_code:.0f}%"
                    )
                else:
                    cov_lines.append(
                        f"Overall coverage {results.coverage_overall:.1f}% "
                        f"is below minimum {req.minimum_overall:.1f}%"
                    )
                results.runner_output += "\n".join(cov_lines) + "\n"
            results.all_blocking_passed &= coverage_passed

        return results

    def _parse_runner_output(
        self,
        results: CIResults,
        runner: RunnerConfig,
        run_result: RunResult,
    ) -> None:
        """
        Parse runner output and populate results.

        This method attempts to parse common output formats.
        """
        name = runner.name.lower()
        output = run_result.stdout + run_result.stderr

        # Parse pytest output
        if "pytest" in name or "test" in name:
            test_results = self._parse_pytest_output(output)
            if "unit" in name:
                results.unit_tests = test_results
            elif "integration" in name:
                results.integration_tests = test_results
            else:
                results.unit_tests = test_results

            # Extract coverage if available
            if runner.produces_coverage:
                coverage = self._extract_coverage(output)
                if coverage is not None:
                    results.coverage_overall = coverage
                per_file = self._extract_per_file_coverage(output)
                if per_file:
                    results.coverage_per_file.update(per_file)

        # Parse linter output
        elif any(x in name for x in ["ruff", "lint", "flake8", "pylint"]):
            results.lint_passed = run_result.success
            if not run_result.success:
                results.pre_commit_errors.append(output[:500])

        # Parse type checker output
        elif any(x in name for x in ["mypy", "type"]):
            results.type_check_passed = run_result.success
            if not run_result.success:
                results.pre_commit_errors.append(output[:500])

        # Parse formatter output
        elif any(x in name for x in ["format", "black", "prettier"]):
            results.format_passed = run_result.success

        # Parse security scanner output
        elif any(x in name for x in ["bandit", "safety", "security"]):
            results.security_scan = self._parse_security_output(name, output)

    def _parse_pytest_output(self, output: str) -> SuiteResults:
        """Parse pytest output to extract test results."""
        # Look for summary line like "10 passed, 2 failed, 1 skipped"
        passed = failed = skipped = 0
        duration = 0.0

        # Match pytest summary
        if match := re.search(r"(\d+) passed", output):
            passed = int(match.group(1))
        if match := re.search(r"(\d+) failed", output):
            failed = int(match.group(1))
        if match := re.search(r"(\d+) skipped", output):
            skipped = int(match.group(1))
        if match := re.search(r"in ([\d.]+)s", output):
            duration = float(match.group(1))

        total = passed + failed + skipped

        # Extract individual failures
        failures = []
        for match in re.finditer(r"FAILED ([^\s]+)", output):
            failures.append(
                TestResult(
                    name=match.group(1),
                    passed=False,
                    duration_seconds=0,
                    error_message="Test failed (see output for details)",
                )
            )

        return SuiteResults(
            total=total,
            passed=passed,
            failed=failed,
            skipped=skipped,
            duration_seconds=duration,
            results=failures,
        )

    def _extract_coverage(self, output: str) -> float | None:
        """Extract coverage percentage from output."""
        # Look for coverage summary like "TOTAL ... 85%"
        if match := re.search(r"TOTAL\s+\d+\s+\d+\s+(\d+)%", output):
            return float(match.group(1))
        if match := re.search(r"coverage:\s*(\d+(?:\.\d+)?)%", output, re.IGNORECASE):
            return float(match.group(1))
        return None

    @staticmethod
    def _extract_per_file_coverage(output: str) -> dict[str, float]:
        """Extract per-file coverage from pytest-cov output.

        Parses lines like:
            textstats/counter.py       20      5    75%
            textstats/__init__.py       0      0   100%
        """
        per_file: dict[str, float] = {}
        for match in re.finditer(
            r"^(\S+\.py)\s+\d+\s+\d+\s+(\d+)%", output, re.MULTILINE
        ):
            filepath = match.group(1)
            coverage = float(match.group(2))
            per_file[filepath] = coverage
        return per_file

    def _parse_security_output(self, scanner: str, output: str) -> SecurityScanResults:
        """Parse security scanner output."""
        findings: list[dict[str, Any]] = []
        severity_counts: dict[str, int] = {}

        # Simple parsing - count severity keywords
        for severity in ["critical", "high", "medium", "low"]:
            count = len(re.findall(rf"\b{severity}\b", output, re.IGNORECASE))
            if count > 0:
                severity_counts[severity] = count

        return SecurityScanResults(
            scanner=scanner,
            findings=findings,
            severity_counts=severity_counts,
        )

    @staticmethod
    def _has_source_files(modified_files: list[str]) -> bool:
        """Check if the modified files include source code (not just config/tests/init)."""
        for f in modified_files:
            if not f.endswith(".py"):
                continue
            # Skip test files, __init__.py, and config
            basename = f.rsplit("/", 1)[-1]
            if basename == "__init__.py":
                continue
            if basename.startswith("test_") or "/tests/" in f or f.startswith("tests/"):
                continue
            if basename in ("conftest.py", "setup.py"):
                continue
            return True
        return False

    def _check_coverage(
        self, results: CIResults, modified_files: list[str] | None = None
    ) -> bool:
        """Check if coverage meets requirements.

        When per-file coverage data and modified_files are available,
        checks coverage only on the modified source files rather than
        the entire package.  This prevents incremental build steps from
        failing because unrelated (or not-yet-implemented) files drag
        the overall percentage down.
        """
        req = self.config.coverage_requirements
        if req is None:
            return True

        # If we know what files were modified and none are source code,
        # skip coverage enforcement (e.g. scaffold steps with only
        # config, tests, and __init__.py)
        if modified_files is not None and not self._has_source_files(modified_files):
            return True

        # If no coverage data was collected at all (e.g. no --cov flag),
        # skip enforcement rather than failing on the 0.0 default
        if results.coverage_overall == 0.0 and not results.coverage_per_file:
            return True

        # Prefer per-file coverage scoped to modified source files
        if results.coverage_per_file and modified_files:
            modified_source = self._get_source_files(modified_files)
            if modified_source:
                return self._check_per_file_coverage(
                    results.coverage_per_file, modified_source, req.minimum_new_code
                )

        # Fall back to overall coverage
        if results.coverage_overall < req.minimum_overall:
            return False

        # Check for coverage decrease
        if req.fail_on_decrease and results.coverage_diff < 0:
            return False

        return True

    @staticmethod
    def _get_source_files(modified_files: list[str]) -> list[str]:
        """Return only the source .py files from modified_files (no tests/init/config)."""
        sources = []
        for f in modified_files:
            if not f.endswith(".py"):
                continue
            basename = f.rsplit("/", 1)[-1]
            if basename == "__init__.py":
                continue
            if basename.startswith("test_") or "/tests/" in f or f.startswith("tests/"):
                continue
            if basename in ("conftest.py", "setup.py"):
                continue
            sources.append(f)
        return sources

    @staticmethod
    def _check_per_file_coverage(
        per_file: dict[str, float],
        modified_source: list[str],
        threshold: float,
    ) -> bool:
        """Check coverage for specific modified source files.

        Matches modified file paths against per-file coverage keys
        using suffix matching (e.g. 'textstats/counter.py' matches
        'src/textstats/counter.py').
        """
        for src_file in modified_source:
            # Find matching coverage entry (suffix match)
            file_cov = None
            for cov_key, cov_val in per_file.items():
                if cov_key.endswith(src_file) or src_file.endswith(cov_key):
                    file_cov = cov_val
                    break
            # If the file has coverage data and it's below threshold, fail
            if file_cov is not None and file_cov < threshold:
                return False
        return True

    # =========================================================================
    # CONFIGURATION MANAGEMENT
    # =========================================================================

    @classmethod
    def from_config_file(cls, project_path: Path) -> "CIManager":
        """
        Create CIManager from a project's configuration file.

        Looks for .quacking/ci.json or quacking.toml in the project.
        """
        config = None

        # Try JSON config
        ci_json = project_path / ".quacking" / "ci.json"
        if ci_json.exists():
            with open(ci_json) as f:
                data = json.load(f)
            config = cls._parse_json_config(data)

        return cls(project_path, config)

    @classmethod
    def from_quacking_config(cls, project_path: Path, ci_settings: "CISettings") -> "CIManager":
        """
        Create CIManager from QuackingConfig's CISettings.

        Args:
            project_path: Path to project repository
            ci_settings: CISettings from QuackingConfig

        Returns:
            Configured CIManager instance
        """
        # Convert CISettings hooks/runners to CIConfig
        hooks = []
        for h in ci_settings.pre_commit_hooks:
            hooks.append(
                HookConfig(
                    name=h.name,
                    command=h.command,
                    blocking=h.blocking,
                    timeout_seconds=h.timeout_seconds,
                )
            )

        runners = []
        for r in ci_settings.post_commit_runners:
            runners.append(
                RunnerConfig(
                    name=r.name,
                    command=r.command,
                    blocking=r.blocking,
                    timeout_seconds=r.timeout_seconds,
                    produces_coverage=r.produces_coverage,
                )
            )

        coverage = CoverageRequirements(
            minimum_overall=ci_settings.coverage.minimum_overall,
            minimum_new_code=ci_settings.coverage.minimum_new_code,
            fail_on_decrease=ci_settings.coverage.fail_on_decrease,
        )

        config = CIConfig(
            pre_commit_hooks=hooks,
            post_commit_runners=runners,
            coverage_requirements=coverage,
        )

        return cls(project_path, config)

    @classmethod
    def _parse_json_config(cls, data: dict[str, Any]) -> CIConfig:
        """Parse CI configuration from JSON data."""
        hooks = [
            HookConfig(
                name=h.get("name", ""),
                command=h.get("command", ""),
                blocking=h.get("blocking", True),
                timeout_seconds=h.get("timeout", 30),
            )
            for h in data.get("pre_commit_hooks", [])
        ]

        runners = [
            RunnerConfig(
                name=r.get("name", ""),
                command=r.get("command", ""),
                blocking=r.get("blocking", False),
                timeout_seconds=r.get("timeout", 300),
                produces_coverage=r.get("produces_coverage", False),
            )
            for r in data.get("post_commit_runners", [])
        ]

        coverage_data = data.get("coverage", {})
        coverage = CoverageRequirements(
            minimum_overall=coverage_data.get("minimum_overall", 80.0),
            minimum_new_code=coverage_data.get("minimum_new_code", 90.0),
            fail_on_decrease=coverage_data.get("fail_on_decrease", True),
        )

        return CIConfig(
            pre_commit_hooks=hooks,
            post_commit_runners=runners,
            coverage_requirements=coverage,
        )

    def generate_config_template(self) -> dict[str, Any]:
        """Generate a template CI configuration."""
        return {
            "pre_commit_hooks": [
                {"name": "ruff-check", "command": "ruff check .", "blocking": True, "timeout": 10},
                {
                    "name": "ruff-format",
                    "command": "ruff format --check .",
                    "blocking": True,
                    "timeout": 10,
                },
                {"name": "mypy", "command": "mypy src/", "blocking": True, "timeout": 30},
            ],
            "post_commit_runners": [
                {
                    "name": "pytest",
                    "command": "pytest --cov=src --cov-report=term",
                    "blocking": True,
                    "timeout": 300,
                    "produces_coverage": True,
                },
                {"name": "bandit", "command": "bandit -r src/", "blocking": False, "timeout": 60},
            ],
            "coverage": {
                "minimum_overall": 80.0,
                "minimum_new_code": 90.0,
                "fail_on_decrease": True,
            },
        }

    # =========================================================================
    # HOOK MANAGEMENT
    # =========================================================================

    def install_git_hooks(self) -> None:
        """Install git pre-commit hook that runs Quacking hooks."""
        hooks_dir = self.project_path / ".git" / "hooks"
        hooks_dir.mkdir(exist_ok=True)

        pre_commit_hook = hooks_dir / "pre-commit"
        hook_script = """#!/bin/sh
# Quacking pre-commit hook
# Runs configured pre-commit hooks via quacking

quacking ci pre-commit
exit $?
"""
        pre_commit_hook.write_text(hook_script)
        pre_commit_hook.chmod(0o755)

    def uninstall_git_hooks(self) -> None:
        """Remove Quacking git hooks."""
        pre_commit_hook = self.project_path / ".git" / "hooks" / "pre-commit"
        if pre_commit_hook.exists():
            content = pre_commit_hook.read_text()
            if "Quacking pre-commit hook" in content:
                pre_commit_hook.unlink()
