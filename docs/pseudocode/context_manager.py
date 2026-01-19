"""
VDD Context Manager - Enforces strict isolation rules between agents.

This module manages what each agent can access, ensuring the Builder
cannot access the Canonical Specification or Orchestrator Repository.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class IsolationError(Exception):
    """Raised when repository isolation cannot be verified."""
    pass


@dataclass
class BuilderContext:
    """Context available to the Builder Agent"""
    specification: str  # Builder Specification only
    feedback: str  # Feedback document
    codebase: Path  # Source code directory
    # NO canonical spec
    # NO orchestrator repo access


@dataclass
class SpecAdvContext:
    """Context available to the Specification Adversary"""
    canonical_spec: str
    builder_spec: str
    proposed_changes: list
    # NO builder reasoning


@dataclass
class CodeAdvContext:
    """Context available to the Code Adversary"""
    canonical_spec: str
    builder_spec: str  # For drift detection
    code_at_commit: str
    test_environment: "TestEnv"
    # NO builder reasoning


class ContextManager:
    def __init__(self, project_id: str, orchestrator_repo: Path, project_repo: Path):
        self.project_id = project_id
        self.orch_repo = orchestrator_repo  # Builder CANNOT access
        self.proj_repo = project_repo       # Builder CAN access

        # Verify filesystem permissions
        self._verify_isolation()

    def _verify_isolation(self):
        """Ensure Builder cannot access orchestrator repo via Unix permissions.

        For most deployments, Unix Filesystem Permissions provides sufficient
        isolation with minimal overhead. For higher-security environments or
        cross-platform deployments, use separate containers instead.
        """
        import os
        import stat

        # Check orchestrator repo is not readable by Builder's user
        orch_stat = os.stat(self.orch_repo)

        # Verify no world-read permissions
        if orch_stat.st_mode & stat.S_IROTH:
            raise IsolationError(
                f"Orchestrator repo {self.orch_repo} has world-read permissions. "
                f"Run: chmod -R o-rwx {self.orch_repo}"
            )

        # Verify Builder user is not in orchestrator group
        builder_groups = os.getgroups()
        if orch_stat.st_gid in builder_groups:
            raise IsolationError(
                f"Builder user is in orchestrator group (gid={orch_stat.st_gid})"
            )

    def get_builder_context(self, step_id: str) -> BuilderContext:
        """Builder sees: Project Repo only"""
        return BuilderContext(
            specification=self._read_builder_spec(),
            feedback=self._read_feedback_doc(),
            codebase=self.proj_repo / "src",
            # NO canonical spec
            # NO orchestrator repo access
        )

    def get_spec_adversary_context(self, proposed_changes, commit_hash: str) -> SpecAdvContext:
        """Spec Adversary sees: Both specs + proposed changes"""
        return SpecAdvContext(
            canonical_spec=self._read_canonical_spec(),
            builder_spec=self._read_builder_spec(),
            proposed_changes=proposed_changes,
            # NO builder reasoning
        )

    def get_code_adversary_context(self, commit_hash: str) -> CodeAdvContext:
        """Code Adversary sees: Canonical + code at commit"""
        return CodeAdvContext(
            canonical_spec=self._read_canonical_spec(),
            builder_spec=self._read_builder_spec(),  # For drift detection
            code_at_commit=self._checkout_commit(commit_hash),
            test_environment=self._get_test_env(),
            # NO builder reasoning
        )

    def _read_canonical_spec(self) -> str:
        return (self.orch_repo / "projects" / self.project_id / "canonical-spec.md").read_text()

    def _read_builder_spec(self) -> str:
        return (self.proj_repo / "docs" / "builder-spec.md").read_text()

    def _read_feedback_doc(self) -> str:
        feedback_path = self.proj_repo / ".feud" / "feedback.md"
        if feedback_path.exists():
            return feedback_path.read_text()
        return ""

    def _checkout_commit(self, commit_hash: str) -> str:
        """Get code state at specific commit"""
        # Implementation placeholder
        pass

    def _get_test_env(self) -> "TestEnv":
        """Get test environment configuration"""
        # Implementation placeholder
        pass


class TestEnv:
    """Test environment configuration"""
    pass
