"""Tests for Git manager."""

import pytest
import tempfile
import subprocess
from pathlib import Path

from feud.core.git_manager import (
    GitManager,
    GitError,
    CommitInfo,
    DiffStat,
    hash_spec_content,
)


class TestGitError:
    """Tests for GitError exception."""

    def test_basic_error(self):
        error = GitError("Command failed")
        assert str(error) == "Command failed"
        assert error.returncode == 1
        assert error.stderr == ""

    def test_error_with_stderr(self):
        error = GitError("Command failed", returncode=128, stderr="fatal: not a git repo")
        assert "fatal: not a git repo" in str(error)
        assert error.returncode == 128


class TestGitManager:
    """Tests for GitManager class."""

    @pytest.fixture
    def git_repo(self):
        """Create a temporary git repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            # Initialize git repo
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=repo_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=repo_path,
                capture_output=True,
            )
            # Create initial commit
            (repo_path / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=repo_path,
                capture_output=True,
            )
            yield repo_path

    def test_init_with_valid_repo(self, git_repo):
        """Test initializing with a valid git repo."""
        manager = GitManager(git_repo)
        assert manager.repo_path == git_repo

    def test_init_with_invalid_path(self):
        """Test that invalid path raises GitError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with pytest.raises(GitError, match="Not a git repository"):
                GitManager(Path(tmpdir))

    def test_init_repo_creates_new(self):
        """Test init_repo creates a new repository."""
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir) / "new_repo"
            manager = GitManager.init_repo(repo_path)

            assert (repo_path / ".git").exists()
            assert (repo_path / "README.md").exists()

    def test_init_repo_existing(self, git_repo):
        """Test init_repo with existing repo returns manager."""
        manager = GitManager.init_repo(git_repo)
        assert manager.repo_path == git_repo


class TestGitManagerBasicOperations:
    """Tests for basic git operations."""

    @pytest.fixture
    def git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=repo_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=repo_path,
                capture_output=True,
            )
            (repo_path / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=repo_path,
                capture_output=True,
            )
            yield repo_path

    @pytest.fixture
    def manager(self, git_repo):
        return GitManager(git_repo)

    def test_get_current_commit(self, manager):
        """Test getting current commit hash."""
        commit_hash = manager.get_current_commit()
        assert len(commit_hash) == 40  # Full SHA

    def test_get_current_branch(self, manager):
        """Test getting current branch name."""
        branch = manager.get_current_branch()
        assert branch in ["main", "master"]

    def test_is_clean_true(self, manager):
        """Test is_clean returns True when no changes."""
        assert manager.is_clean() is True

    def test_is_clean_false(self, manager, git_repo):
        """Test is_clean returns False with changes."""
        (git_repo / "new_file.txt").write_text("content")
        assert manager.is_clean() is False

    def test_has_uncommitted_changes(self, manager, git_repo):
        """Test has_uncommitted_changes detection."""
        assert manager.has_uncommitted_changes() is False
        (git_repo / "new_file.txt").write_text("content")
        assert manager.has_uncommitted_changes() is True


class TestGitManagerCommitting:
    """Tests for staging and committing."""

    @pytest.fixture
    def git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=repo_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=repo_path,
                capture_output=True,
            )
            (repo_path / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=repo_path,
                capture_output=True,
            )
            yield repo_path

    @pytest.fixture
    def manager(self, git_repo):
        return GitManager(git_repo)

    def test_stage_files(self, manager, git_repo):
        """Test staging specific files."""
        (git_repo / "file1.txt").write_text("content1")
        (git_repo / "file2.txt").write_text("content2")

        manager.stage_files(["file1.txt"])

        # Check only file1 is staged
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=git_repo,
            capture_output=True,
            text=True,
        )
        assert "A  file1.txt" in status.stdout
        assert "?? file2.txt" in status.stdout

    def test_stage_all(self, manager, git_repo):
        """Test staging all changes."""
        (git_repo / "file1.txt").write_text("content1")
        (git_repo / "file2.txt").write_text("content2")

        manager.stage_all()

        # Both files should be staged
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=git_repo,
            capture_output=True,
            text=True,
        )
        assert "A  file1.txt" in status.stdout
        assert "A  file2.txt" in status.stdout

    def test_create_commit(self, manager, git_repo):
        """Test creating a commit."""
        (git_repo / "new_file.txt").write_text("content")

        before_hash = manager.get_current_commit()
        commit_hash = manager.create_commit("Add new file", files=["new_file.txt"])

        assert commit_hash != before_hash
        assert len(commit_hash) == 40

    def test_create_commit_allow_empty(self, manager):
        """Test creating an empty commit."""
        before_hash = manager.get_current_commit()
        commit_hash = manager.create_commit("Empty commit", allow_empty=True)
        assert commit_hash != before_hash

    def test_get_commit_info(self, manager, git_repo):
        """Test getting commit information."""
        (git_repo / "test_file.txt").write_text("test content")
        commit_hash = manager.create_commit("Test commit", files=["test_file.txt"])

        info = manager.get_commit_info(commit_hash)

        assert info.hash == commit_hash
        assert len(info.short_hash) == 7
        assert info.author == "Test User"
        assert info.message == "Test commit"
        assert "test_file.txt" in info.files_changed


class TestGitManagerDiff:
    """Tests for diff operations."""

    @pytest.fixture
    def git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=repo_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=repo_path,
                capture_output=True,
            )
            (repo_path / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=repo_path,
                capture_output=True,
            )
            yield repo_path

    @pytest.fixture
    def manager(self, git_repo):
        return GitManager(git_repo)

    def test_get_diff(self, manager, git_repo):
        """Test getting diff between commits."""
        first_commit = manager.get_current_commit()

        (git_repo / "new_file.py").write_text("def hello():\n    print('hello')\n")
        second_commit = manager.create_commit("Add function", files=["new_file.py"])

        diff = manager.get_diff(first_commit, second_commit)

        assert "new_file.py" in diff
        assert "def hello" in diff

    def test_get_diff_stat(self, manager, git_repo):
        """Test getting diff statistics."""
        first_commit = manager.get_current_commit()

        (git_repo / "file1.py").write_text("line1\nline2\nline3\n")
        (git_repo / "file2.py").write_text("content\n")
        second_commit = manager.create_commit("Add files", files=["file1.py", "file2.py"])

        stat = manager.get_diff_stat(first_commit, second_commit)

        assert stat.files_changed == 2
        assert stat.insertions == 4
        assert stat.deletions == 0

    def test_get_file_at_commit(self, manager, git_repo):
        """Test getting file content at specific commit."""
        (git_repo / "README.md").write_text("# Version 1\n")
        manager.stage_all()
        first_commit = manager.create_commit("Version 1")

        (git_repo / "README.md").write_text("# Version 2\n")
        manager.stage_all()
        manager.create_commit("Version 2")

        # Get content at first commit
        content = manager.get_file_at_commit(first_commit, "README.md")
        assert content == "# Version 1"


class TestGitManagerBranching:
    """Tests for branch operations."""

    @pytest.fixture
    def git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=repo_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=repo_path,
                capture_output=True,
            )
            (repo_path / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=repo_path,
                capture_output=True,
            )
            yield repo_path

    @pytest.fixture
    def manager(self, git_repo):
        return GitManager(git_repo)

    def test_create_branch(self, manager):
        """Test creating a branch."""
        manager.create_branch("feature-branch")
        assert manager.branch_exists("feature-branch") is True

    def test_branch_exists_false(self, manager):
        """Test branch_exists for non-existent branch."""
        assert manager.branch_exists("nonexistent") is False

    def test_checkout_branch(self, manager):
        """Test checking out a branch."""
        manager.create_branch("test-branch")
        manager.checkout_branch("test-branch")
        assert manager.get_current_branch() == "test-branch"

    def test_checkout_branch_create(self, manager):
        """Test checkout with create flag."""
        manager.checkout_branch("new-branch", create=True)
        assert manager.get_current_branch() == "new-branch"
        assert manager.branch_exists("new-branch") is True


class TestGitManagerReset:
    """Tests for reset operations."""

    @pytest.fixture
    def git_repo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=repo_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=repo_path,
                capture_output=True,
            )
            (repo_path / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "README.md"], cwd=repo_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=repo_path,
                capture_output=True,
            )
            yield repo_path

    @pytest.fixture
    def manager(self, git_repo):
        return GitManager(git_repo)

    def test_reset_hard(self, manager, git_repo):
        """Test hard reset discards changes."""
        first_commit = manager.get_current_commit()

        (git_repo / "new_file.txt").write_text("content")
        manager.create_commit("Add file", files=["new_file.txt"])

        manager.reset_hard(first_commit)

        assert manager.get_current_commit() == first_commit
        assert not (git_repo / "new_file.txt").exists()

    def test_reset_soft(self, manager, git_repo):
        """Test soft reset keeps changes staged."""
        first_commit = manager.get_current_commit()

        (git_repo / "new_file.txt").write_text("content")
        manager.create_commit("Add file", files=["new_file.txt"])

        manager.reset_soft(first_commit)

        # File should still exist and be staged
        assert (git_repo / "new_file.txt").exists()


class TestHashSpecContent:
    """Tests for spec content hashing."""

    def test_hash_basic(self):
        """Test basic hashing."""
        hash1 = hash_spec_content("Hello World")
        assert len(hash1) == 16

    def test_hash_deterministic(self):
        """Test hashing is deterministic."""
        content = "# Spec\n\n## Section 1\n"
        hash1 = hash_spec_content(content)
        hash2 = hash_spec_content(content)
        assert hash1 == hash2

    def test_hash_different_content(self):
        """Test different content produces different hash."""
        hash1 = hash_spec_content("Content A")
        hash2 = hash_spec_content("Content B")
        assert hash1 != hash2

    def test_hash_normalizes_trailing_whitespace(self):
        """Test that trailing whitespace is normalized."""
        hash1 = hash_spec_content("Line 1  \nLine 2\n")
        hash2 = hash_spec_content("Line 1\nLine 2\n")
        assert hash1 == hash2

    def test_hash_normalizes_line_endings(self):
        """Test that line endings are normalized."""
        hash1 = hash_spec_content("Line 1\r\nLine 2")
        hash2 = hash_spec_content("Line 1\nLine 2")
        assert hash1 == hash2
