"""
Git operations manager for Feud VDD Framework.

Handles all git interactions via subprocess calls to the git CLI.
This approach:
- Requires no Python dependencies (GitPython, dulwich)
- Uses the same git the developer has configured
- Supports all git configurations (SSH keys, GPG signing, hooks)
"""

import hashlib
import json
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional


class GitError(Exception):
    """Raised when a git operation fails."""

    def __init__(self, message: str, returncode: int = 1, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


@dataclass
class CommitInfo:
    """Information about a git commit."""
    hash: str
    short_hash: str
    author: str
    date: datetime
    message: str
    files_changed: list[str]


@dataclass
class DiffStat:
    """Statistics from a git diff."""
    files_changed: int
    insertions: int
    deletions: int


class GitManager:
    """Manages git operations for a repository."""

    def __init__(self, repo_path: Path):
        """
        Initialize the git manager.

        Args:
            repo_path: Path to the git repository
        """
        self.repo_path = repo_path
        self._verify_git_repo()

    def _verify_git_repo(self) -> None:
        """Verify the path is a valid git repository."""
        git_dir = self.repo_path / ".git"
        if not git_dir.exists():
            raise GitError(f"Not a git repository: {self.repo_path}")

    def _run_git(
        self,
        *args: str,
        capture: bool = True,
        check: bool = True,
        input_data: Optional[str] = None,
    ) -> str:
        """
        Execute a git command.

        Args:
            *args: Git command arguments
            capture: Whether to capture output
            check: Whether to raise on non-zero exit
            input_data: Optional input to pass to stdin

        Returns:
            Command output (stdout)

        Raises:
            GitError: If the command fails and check=True
        """
        cmd = ["git", *args]
        try:
            result = subprocess.run(
                cmd,
                cwd=self.repo_path,
                capture_output=capture,
                text=True,
                check=check,
                input=input_data,
            )
            return result.stdout.strip() if capture else ""
        except subprocess.CalledProcessError as e:
            raise GitError(
                f"Git command failed: {' '.join(cmd)}",
                returncode=e.returncode,
                stderr=e.stderr or "",
            )

    # =========================================================================
    # BASIC OPERATIONS
    # =========================================================================

    def get_current_commit(self) -> str:
        """Get the current HEAD commit hash."""
        return self._run_git("rev-parse", "HEAD")

    def get_current_branch(self) -> str:
        """Get the current branch name."""
        return self._run_git("rev-parse", "--abbrev-ref", "HEAD")

    def get_commit_info(self, commit_hash: str) -> CommitInfo:
        """Get detailed information about a commit."""
        # Get commit details
        format_str = "%H%n%h%n%an%n%aI%n%s"
        output = self._run_git("show", "-s", f"--format={format_str}", commit_hash)
        lines = output.split("\n")

        # Get changed files
        files_output = self._run_git(
            "diff-tree", "--no-commit-id", "--name-only", "-r", commit_hash
        )
        files_changed = [f for f in files_output.split("\n") if f]

        return CommitInfo(
            hash=lines[0],
            short_hash=lines[1],
            author=lines[2],
            date=datetime.fromisoformat(lines[3]),
            message=lines[4],
            files_changed=files_changed,
        )

    def is_clean(self) -> bool:
        """Check if the working directory is clean."""
        status = self._run_git("status", "--porcelain")
        return len(status) == 0

    def has_uncommitted_changes(self) -> bool:
        """Check if there are uncommitted changes."""
        return not self.is_clean()

    # =========================================================================
    # CHECKOUT AND BRANCHING
    # =========================================================================

    def checkout_commit(self, commit_hash: str, detach: bool = True) -> None:
        """
        Checkout a specific commit.

        Args:
            commit_hash: The commit to checkout
            detach: Whether to detach HEAD (default True for safety)
        """
        if detach:
            self._run_git("checkout", "--detach", commit_hash)
        else:
            self._run_git("checkout", commit_hash)

    def checkout_branch(self, branch: str, create: bool = False) -> None:
        """
        Checkout a branch.

        Args:
            branch: Branch name
            create: Create the branch if it doesn't exist
        """
        if create:
            self._run_git("checkout", "-B", branch)
        else:
            self._run_git("checkout", branch)

    def create_branch(self, branch: str, start_point: Optional[str] = None) -> None:
        """Create a new branch."""
        if start_point:
            self._run_git("branch", branch, start_point)
        else:
            self._run_git("branch", branch)

    def branch_exists(self, branch: str) -> bool:
        """Check if a branch exists."""
        try:
            self._run_git("rev-parse", "--verify", f"refs/heads/{branch}")
            return True
        except GitError:
            return False

    # =========================================================================
    # STAGING AND COMMITTING
    # =========================================================================

    def stage_files(self, files: list[str]) -> None:
        """Stage files for commit."""
        if files:
            self._run_git("add", *files)

    def stage_all(self) -> None:
        """Stage all changes."""
        self._run_git("add", "-A")

    def create_commit(
        self,
        message: str,
        files: Optional[list[str]] = None,
        allow_empty: bool = False,
    ) -> str:
        """
        Create a commit.

        Args:
            message: Commit message
            files: Files to stage (None = use already staged)
            allow_empty: Allow creating empty commits

        Returns:
            The new commit hash
        """
        if files:
            self.stage_files(files)

        args = ["commit", "-m", message]
        if allow_empty:
            args.append("--allow-empty")

        self._run_git(*args)
        return self.get_current_commit()

    def amend_commit(self, message: Optional[str] = None) -> str:
        """
        Amend the last commit.

        Args:
            message: New commit message (None = keep existing)

        Returns:
            The amended commit hash
        """
        args = ["commit", "--amend"]
        if message:
            args.extend(["-m", message])
        else:
            args.append("--no-edit")

        self._run_git(*args)
        return self.get_current_commit()

    # =========================================================================
    # DIFF AND HISTORY
    # =========================================================================

    def get_diff(
        self,
        from_ref: str,
        to_ref: str = "HEAD",
        files: Optional[list[str]] = None,
    ) -> str:
        """
        Get diff between two refs.

        Args:
            from_ref: Starting ref
            to_ref: Ending ref (default HEAD)
            files: Limit to specific files

        Returns:
            The diff output
        """
        args = ["diff", from_ref, to_ref]
        if files:
            args.append("--")
            args.extend(files)
        return self._run_git(*args)

    def get_diff_stat(self, from_ref: str, to_ref: str = "HEAD") -> DiffStat:
        """Get diff statistics between two refs."""
        output = self._run_git("diff", "--stat", "--shortstat", from_ref, to_ref)
        # Parse the last line which looks like:
        # "X files changed, Y insertions(+), Z deletions(-)"
        lines = output.strip().split("\n")
        if not lines:
            return DiffStat(0, 0, 0)

        last_line = lines[-1]
        files = insertions = deletions = 0

        import re

        if match := re.search(r"(\d+) files? changed", last_line):
            files = int(match.group(1))
        if match := re.search(r"(\d+) insertions?\(\+\)", last_line):
            insertions = int(match.group(1))
        if match := re.search(r"(\d+) deletions?\(-\)", last_line):
            deletions = int(match.group(1))

        return DiffStat(files, insertions, deletions)

    def get_file_at_commit(self, commit_hash: str, file_path: str) -> str:
        """Get file contents at a specific commit."""
        return self._run_git("show", f"{commit_hash}:{file_path}")

    def get_log(
        self,
        count: int = 10,
        since_ref: Optional[str] = None,
        format_str: str = "%H|%h|%s|%aI",
    ) -> list[dict]:
        """
        Get commit log.

        Args:
            count: Maximum number of commits
            since_ref: Only show commits after this ref
            format_str: Git log format string

        Returns:
            List of commit dictionaries
        """
        args = ["log", f"-{count}", f"--format={format_str}"]
        if since_ref:
            args.append(f"{since_ref}..HEAD")

        output = self._run_git(*args)
        if not output:
            return []

        commits = []
        for line in output.split("\n"):
            parts = line.split("|")
            if len(parts) >= 4:
                commits.append({
                    "hash": parts[0],
                    "short_hash": parts[1],
                    "message": parts[2],
                    "date": parts[3],
                })
        return commits

    # =========================================================================
    # RESET AND REVERT
    # =========================================================================

    def reset_hard(self, ref: str = "HEAD") -> None:
        """Hard reset to a ref (DESTRUCTIVE)."""
        self._run_git("reset", "--hard", ref)

    def reset_soft(self, ref: str) -> None:
        """Soft reset to a ref (keeps changes staged)."""
        self._run_git("reset", "--soft", ref)

    def revert_commit(self, commit_hash: str, no_commit: bool = False) -> None:
        """Revert a commit."""
        args = ["revert", commit_hash]
        if no_commit:
            args.append("--no-commit")
        self._run_git(*args)

    # =========================================================================
    # STASH
    # =========================================================================

    def stash_push(self, message: Optional[str] = None) -> None:
        """Stash current changes."""
        args = ["stash", "push"]
        if message:
            args.extend(["-m", message])
        self._run_git(*args)

    def stash_pop(self) -> None:
        """Pop the most recent stash."""
        self._run_git("stash", "pop")

    # =========================================================================
    # REMOTE OPERATIONS
    # =========================================================================

    def fetch(self, remote: str = "origin") -> None:
        """Fetch from remote."""
        self._run_git("fetch", remote)

    def pull(self, remote: str = "origin", branch: Optional[str] = None) -> None:
        """Pull from remote."""
        args = ["pull", remote]
        if branch:
            args.append(branch)
        self._run_git(*args)

    def push(
        self,
        remote: str = "origin",
        branch: Optional[str] = None,
        set_upstream: bool = False,
    ) -> None:
        """Push to remote."""
        args = ["push", remote]
        if set_upstream:
            args.append("-u")
        if branch:
            args.append(branch)
        self._run_git(*args)

    # =========================================================================
    # HOOKS
    # =========================================================================

    def run_hook(self, hook_name: str) -> tuple[bool, str]:
        """
        Run a git hook manually.

        Args:
            hook_name: Name of the hook (e.g., "pre-commit")

        Returns:
            Tuple of (success, output)
        """
        hook_path = self.repo_path / ".git" / "hooks" / hook_name
        if not hook_path.exists():
            return True, f"Hook {hook_name} not found"

        try:
            result = subprocess.run(
                [str(hook_path)],
                cwd=self.repo_path,
                capture_output=True,
                text=True,
            )
            return result.returncode == 0, result.stdout + result.stderr
        except Exception as e:
            return False, str(e)


class GitMetricsStore:
    """
    Stores metrics on a separate orphan branch.

    This keeps metrics history separate from the main codebase while
    maintaining it in git for versioning and auditability.
    """

    METRICS_BRANCH = "feud-metrics"

    def __init__(self, repo_path: Path):
        self.repo_path = repo_path
        self.git = GitManager(repo_path)
        self._ensure_metrics_branch()

    def _ensure_metrics_branch(self) -> None:
        """Create the metrics orphan branch if it doesn't exist."""
        if self.git.branch_exists(self.METRICS_BRANCH):
            return

        # Save current state
        original_branch = self.git.get_current_branch()
        had_changes = self.git.has_uncommitted_changes()

        if had_changes:
            self.git.stash_push("Temporary stash for metrics branch creation")

        try:
            # Create orphan branch
            self.git._run_git("checkout", "--orphan", self.METRICS_BRANCH)
            self.git._run_git("reset", "--hard")
            self.git.create_commit("Initialize metrics branch", allow_empty=True)

            # Return to original branch
            self.git.checkout_branch(original_branch)

            if had_changes:
                self.git.stash_pop()
        except GitError:
            # Try to recover
            self.git.checkout_branch(original_branch)
            if had_changes:
                try:
                    self.git.stash_pop()
                except GitError:
                    pass
            raise

    def save_step_metrics(self, step_id: str, metrics: dict) -> str:
        """
        Save metrics for a step.

        Args:
            step_id: The step identifier
            metrics: Metrics dictionary to save

        Returns:
            The commit hash
        """
        metrics_file = f"metrics/{step_id}.json"
        metrics_content = json.dumps(metrics, indent=2, default=str)

        # Save current state
        original_branch = self.git.get_current_branch()

        try:
            self.git.checkout_branch(self.METRICS_BRANCH)

            # Write metrics file
            metrics_path = self.repo_path / metrics_file
            metrics_path.parent.mkdir(parents=True, exist_ok=True)
            metrics_path.write_text(metrics_content)

            # Commit
            commit_hash = self.git.create_commit(
                f"Metrics for step {step_id}",
                files=[metrics_file],
            )

            return commit_hash
        finally:
            self.git.checkout_branch(original_branch)

    def get_step_metrics(self, step_id: str) -> Optional[dict]:
        """Get metrics for a step."""
        try:
            content = self.git.get_file_at_commit(
                self.METRICS_BRANCH,
                f"metrics/{step_id}.json",
            )
            return json.loads(content)
        except GitError:
            return None

    def list_all_metrics(self) -> list[str]:
        """List all step IDs with metrics."""
        try:
            output = self.git._run_git(
                "ls-tree",
                "-r",
                "--name-only",
                self.METRICS_BRANCH,
                "metrics/",
            )
            return [
                Path(f).stem
                for f in output.split("\n")
                if f.endswith(".json")
            ]
        except GitError:
            return []


def hash_spec_content(content: str) -> str:
    """
    Compute a deterministic hash of specification content.

    Normalizes whitespace for consistent hashing.
    """
    # Normalize line endings and trailing whitespace
    normalized = "\n".join(line.rstrip() for line in content.splitlines())
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]
