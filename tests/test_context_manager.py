"""Tests for Context Manager and Context Cache."""

import json
import os
import stat
import tempfile
from pathlib import Path

import pytest

from quacking.core.context_manager import (
    CacheMetrics,
    ContextCache,
    ContextHealth,
    ContextManager,
    ContextStatus,
    IsolationError,
)
from quacking.core.models import (
    BuildStep,
    CodeReviewerOutput,
    SpecChangeProposal,
)


class TestCacheMetrics:
    """Tests for CacheMetrics dataclass."""

    def test_default_values(self):
        metrics = CacheMetrics()

        assert metrics.hits == 0
        assert metrics.misses == 0
        assert metrics.invalidations == 0

    def test_hit_rate_zero_total(self):
        """Test hit rate when no accesses."""
        metrics = CacheMetrics()
        assert metrics.hit_rate == 0.0

    def test_hit_rate_all_hits(self):
        """Test hit rate with all hits."""
        metrics = CacheMetrics(hits=10, misses=0)
        assert metrics.hit_rate == 1.0

    def test_hit_rate_all_misses(self):
        """Test hit rate with all misses."""
        metrics = CacheMetrics(hits=0, misses=10)
        assert metrics.hit_rate == 0.0

    def test_hit_rate_mixed(self):
        """Test hit rate with mixed results."""
        metrics = CacheMetrics(hits=7, misses=3)
        assert metrics.hit_rate == 0.7


class TestContextCache:
    """Tests for ContextCache class."""

    @pytest.fixture
    def cache_dir(self):
        """Create a temporary cache directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def cache(self, cache_dir):
        """Create a ContextCache instance."""
        return ContextCache(cache_dir)

    def test_init_creates_dir(self, cache_dir):
        """Test that init creates cache directory."""
        cache_subdir = cache_dir / "nested" / "cache"
        cache = ContextCache(cache_subdir)

        assert cache_subdir.exists()

    def test_set_and_get_memory(self, cache):
        """Test basic set and get from memory cache."""
        cache.set("test", "key1", "key2", content="test content")

        result = cache.get("test", "key1", "key2")

        assert result == "test content"
        assert cache.metrics.hits == 1
        assert cache.metrics.misses == 0

    def test_get_miss(self, cache):
        """Test cache miss."""
        result = cache.get("nonexistent", "key")

        assert result is None
        assert cache.metrics.misses == 1

    def test_set_persists_to_disk(self, cache, cache_dir):
        """Test that set persists to disk."""
        cache.set("persist", "test", content="persisted content")

        # Verify disk file exists
        disk_files = list(cache_dir.glob("*.json"))
        assert len(disk_files) == 1

        # Verify content
        data = json.loads(disk_files[0].read_text())
        assert data["content"] == "persisted content"
        assert data["prefix"] == "persist"

    def test_get_from_disk(self, cache_dir):
        """Test loading from disk cache when not in memory."""
        # Create first cache and set value
        cache1 = ContextCache(cache_dir)
        cache1.set("disk", "test", content="disk content")

        # Create new cache (empty memory)
        cache2 = ContextCache(cache_dir)

        # Should load from disk
        result = cache2.get("disk", "test")

        assert result == "disk content"
        assert cache2.metrics.hits == 1

    def test_corrupt_disk_entry_handled(self, cache, cache_dir):
        """Test that corrupt disk entries are handled gracefully."""
        # Write corrupt JSON file
        corrupt_file = cache_dir / "corrupt.json"
        corrupt_file.write_text("not valid json {{{")

        # Should not crash when creating new cache
        new_cache = ContextCache(cache_dir)

        # Should return None for nonexistent keys
        assert new_cache.get("test") is None

    def test_invalidate_spec_cache(self, cache, cache_dir):
        """Test spec cache invalidation."""
        # Add some spec-related entries
        cache.set("spec_section", "part1", content="spec content 1")
        cache.set("canonical_spec", "hash", content="canonical content")
        cache.set("other", "key", content="other content")

        # Invalidate with new hash
        invalidated = cache.invalidate_spec_cache("new-hash-123")

        # Memory cache should be cleared
        assert len(cache._memory_cache) == 0
        assert cache.metrics.invalidations > 0

    def test_invalidate_same_hash_no_op(self, cache):
        """Test that same hash doesn't invalidate."""
        cache.set("spec_section", "part", content="content")
        cache._current_spec_hash = "same-hash"

        invalidated = cache.invalidate_spec_cache("same-hash")

        assert invalidated == 0

    def test_memory_eviction(self, cache):
        """Test that old entries are evicted when limit exceeded."""
        # Fill cache beyond limit
        for i in range(ContextCache.MAX_MEMORY_ENTRIES + 20):
            cache.set("evict", str(i), content=f"content-{i}")

        # Should have evicted some entries
        assert len(cache._memory_cache) <= ContextCache.MAX_MEMORY_ENTRIES

    def test_get_metrics(self, cache):
        """Test getting cache metrics."""
        cache.set("test", "key", content="value")
        cache.get("test", "key")  # hit
        cache.get("nonexistent")  # miss

        metrics = cache.get_metrics()

        assert metrics["hits"] == 1
        assert metrics["misses"] == 1
        assert metrics["memory_entries"] == 1
        assert "hit_rate" in metrics

    def test_clear(self, cache, cache_dir):
        """Test clearing all cache entries."""
        # Add entries
        cache.set("test1", "key", content="value1")
        cache.set("test2", "key", content="value2")

        # Clear
        cache.clear()

        # Memory cache should be empty
        assert len(cache._memory_cache) == 0

        # Disk cache should be empty
        assert list(cache_dir.glob("*.json")) == []


class TestContextHealth:
    """Tests for ContextHealth dataclass."""

    def test_create_healthy_context(self):
        health = ContextHealth(
            status=ContextStatus.HEALTHY,
            total_tokens=1000,
            limit=10000,
            usage_percent=0.1,
            message="Context usage healthy: 10.0% of limit",
        )

        assert health.status == ContextStatus.HEALTHY
        assert health.total_tokens == 1000
        assert health.usage_percent == 0.1

    def test_create_warning_context(self):
        health = ContextHealth(
            status=ContextStatus.WARNING,
            total_tokens=8500,
            limit=10000,
            usage_percent=0.85,
            message="Context usage high: 85.0% of limit",
        )

        assert health.status == ContextStatus.WARNING

    def test_create_critical_context(self):
        health = ContextHealth(
            status=ContextStatus.CRITICAL,
            total_tokens=9500,
            limit=10000,
            usage_percent=0.95,
            message="Context usage critical: 95.0% of limit",
        )

        assert health.status == ContextStatus.CRITICAL


class TestContextManager:
    """Tests for ContextManager class."""

    @pytest.fixture
    def orch_dir(self):
        """Create temporary orchestrator directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        """Create temporary project directory with git."""
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()

            # Initialize git
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )

            # Create initial files
            (proj / "README.md").write_text("# Test Project\n")
            (proj / "src").mkdir()
            (proj / "src" / "main.py").write_text("print('hello')\n")
            (proj / "docs").mkdir()

            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=proj,
                capture_output=True,
            )

            yield proj

    @pytest.fixture
    def manager(self, orch_dir, proj_dir):
        """Create ContextManager instance."""
        return ContextManager(
            project_id="test-project",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=True,
        )

    def test_init_creates_cache(self, orch_dir, proj_dir):
        """Test that cache is created on init."""
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=True,
        )

        assert manager._cache is not None
        assert (orch_dir / "cache").exists()

    def test_init_without_cache(self, orch_dir, proj_dir):
        """Test init with cache disabled."""
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=False,
        )

        assert manager._cache is None


class TestContextManagerFileOperations:
    """Tests for file I/O operations."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            (proj / "docs").mkdir()
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    @pytest.fixture
    def manager(self, orch_dir, proj_dir):
        return ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
        )

    def test_save_and_read_canonical_spec(self, manager, orch_dir):
        """Test saving and reading canonical spec."""
        manager.save_canonical_spec("# Canonical Spec\n\nContent here.")

        content = manager.read_canonical_spec()

        assert "Canonical Spec" in content
        assert (orch_dir / "canonical-spec.md").exists()

    def test_read_canonical_spec_not_found(self, manager):
        """Test reading non-existent canonical spec raises error."""
        with pytest.raises(FileNotFoundError):
            manager.read_canonical_spec()

    def test_save_and_read_builder_spec(self, manager, proj_dir):
        """Test saving and reading builder spec."""
        manager.save_builder_spec("# Builder Spec\n\nImplementation details.")

        content = manager.read_builder_spec()

        assert "Builder Spec" in content
        assert (proj_dir / "docs" / "builder-spec.md").exists()

    def test_read_builder_spec_not_found(self, manager):
        """Test reading non-existent builder spec returns empty."""
        content = manager.read_builder_spec()
        assert content == ""

    def test_save_and_read_feedback_doc(self, manager, orch_dir):
        """Test saving and reading feedback document."""
        manager.save_feedback_doc("# Feedback\n\n- Issue 1\n- Issue 2")

        content = manager.read_feedback_doc()

        assert "Feedback" in content
        assert "Issue 1" in content

    def test_read_feedback_doc_not_found(self, manager):
        """Test reading non-existent feedback doc returns empty."""
        content = manager.read_feedback_doc()
        assert content == ""

    def test_get_canonical_spec_hash(self, manager):
        """Test getting canonical spec hash."""
        manager.save_canonical_spec("Test content for hashing")

        hash1 = manager.get_canonical_spec_hash()

        assert len(hash1) == 16  # hash_spec_content returns 16 chars

    def test_canonical_spec_hash_changes(self, manager):
        """Test that hash changes with content."""
        manager.save_canonical_spec("Content version 1")
        hash1 = manager.get_canonical_spec_hash()

        manager.save_canonical_spec("Content version 2")
        hash2 = manager.get_canonical_spec_hash()

        assert hash1 != hash2


class TestContextManagerContextAssembly:
    """Tests for context assembly methods."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            (proj / "src").mkdir()
            (proj / "docs").mkdir()
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    @pytest.fixture
    def manager(self, orch_dir, proj_dir):
        mgr = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
        )
        # Setup spec files
        mgr.save_canonical_spec("# Canonical Specification\n\nRequirements here.")
        mgr.save_builder_spec("# Builder Specification\n\nImplementation here.")
        mgr.save_feedback_doc("# Feedback\n\n- No issues.")
        return mgr

    def test_get_builder_context(self, manager, proj_dir):
        """Test assembling builder context."""
        step = BuildStep(
            step_id="step-1",
            component="auth",
            description="Implement new feature",
            requirements=["REQ-001"],
            dependencies=[],
        )

        context = manager.get_builder_context(step)

        assert "Builder Specification" in context.specification
        assert "Feedback" in context.feedback
        assert context.codebase_path == proj_dir / "src"
        assert context.current_step == step

    def test_get_builder_context_with_summary(self, manager):
        """Test builder context with previous steps summary."""
        step = BuildStep(
            step_id="step-2",
            component="auth",
            description="Continue work",
            requirements=["REQ-002"],
            dependencies=["step-1"],
        )

        context = manager.get_builder_context(
            step,
            previous_steps_summary="Step 1 completed successfully.",
        )

        assert context.previous_steps_summary == "Step 1 completed successfully."

    def test_get_builder_context_with_ci_retry_fields(self, manager):
        """Test builder context with CI retry fields."""
        step = BuildStep(
            step_id="step-3",
            component="auth",
            description="Fix CI failures",
            requirements=["REQ-001"],
            dependencies=[],
        )

        existing_files = {"auth/login.py": "def login(): pass"}
        broken_files = {"auth/utils.py": "# utils"}

        context = manager.get_builder_context(
            step,
            ci_feedback="FAILED tests/test_auth.py",
            broken_file_contents=broken_files,
            existing_file_contents=existing_files,
        )

        assert context.ci_feedback == "FAILED tests/test_auth.py"
        assert context.broken_file_contents == broken_files
        assert context.existing_file_contents == existing_files

    def test_get_spec_reviewer_context(self, manager):
        """Test assembling spec reviewer context."""
        proposals = [
            SpecChangeProposal(
                id="proposal-1",
                step_id="step-1",
                change_type="expansion",
                section="API",
                proposed_text="New API spec",
                rationale="Better design",
            )
        ]

        context = manager.get_spec_reviewer_context(proposals, "step-1")

        assert "Canonical Specification" in context.canonical_spec
        assert "Builder Specification" in context.builder_spec
        assert len(context.proposed_changes) == 1
        assert context.step_id == "step-1"

    def test_get_spec_manager_context(self, manager):
        """Test assembling spec manager context."""
        code_eval = CodeReviewerOutput(
            step_id="step-1",
            findings=[],
            verdict="pass",
            summary="All checks passed",
        )

        context = manager.get_spec_manager_context(
            spec_eval=None,
            code_eval=code_eval,
            step_id="step-1",
        )

        assert "Canonical Specification" in context.canonical_spec
        assert "Builder Specification" in context.builder_spec
        assert context.code_eval == code_eval
        assert context.spec_eval is None


class TestContextManagerHealthChecks:
    """Tests for context health checking."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    @pytest.fixture
    def manager(self, orch_dir, proj_dir):
        return ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
        )

    def test_estimate_tokens(self, manager):
        """Test token estimation."""
        text = "A" * 400  # 400 chars
        tokens = manager.estimate_tokens(text)

        # At 4 chars per token, should be 100 tokens
        assert tokens == 100

    def test_check_context_health_healthy(self, manager):
        """Test health check with low usage."""
        messages = [{"content": "Short message"}]

        health = manager.check_context_health(messages)

        assert health.status == ContextStatus.HEALTHY
        assert health.usage_percent < 0.8

    def test_check_context_health_warning(self, manager):
        """Test health check with warning level usage."""
        # Create large messages to trigger warning (>80%)
        # Claude Opus has ~200k token limit, need ~160k tokens
        # At 4 chars per token, that's ~640k chars
        large_content = "A" * 700000
        messages = [{"content": large_content}]

        health = manager.check_context_health(messages)

        assert health.status == ContextStatus.WARNING
        assert health.usage_percent >= 0.8

    def test_check_context_health_critical(self, manager):
        """Test health check with critical level usage."""
        # Create even larger messages to trigger critical (>90%)
        large_content = "A" * 800000
        messages = [{"content": large_content}]

        health = manager.check_context_health(messages)

        assert health.status == ContextStatus.CRITICAL
        assert health.usage_percent >= 0.9


class TestContextManagerSummarization:
    """Tests for step summarization."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    @pytest.fixture
    def manager(self, orch_dir, proj_dir):
        return ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
        )

    def test_summarize_steps_no_old_steps(self, manager):
        """Test summarization when all steps are recent."""
        histories = [
            {"step_id": "step-1", "status": "complete"},
            {"step_id": "step-2", "status": "complete"},
        ]

        summary, recent = manager.summarize_steps(histories, keep_recent=3)

        assert summary == ""
        assert len(recent) == 2

    def test_summarize_steps_with_old(self, manager):
        """Test summarization with old steps to summarize."""
        histories = [
            {"step_id": "step-1", "status": "complete", "findings_count": 2},
            {"step_id": "step-2", "status": "complete", "findings_count": 0},
            {"step_id": "step-3", "status": "complete", "findings_count": 1},
            {"step_id": "step-4", "status": "in_progress", "findings_count": 0},
        ]

        summary, recent = manager.summarize_steps(histories, keep_recent=2)

        assert "Previous Steps Summary" in summary
        assert "step-1" in summary
        assert "step-2" in summary
        assert len(recent) == 2
        assert recent[0]["step_id"] == "step-3"

    def test_summarize_steps_includes_decisions(self, manager):
        """Test that key decisions are included in summary."""
        histories = [
            {
                "step_id": "step-1",
                "status": "complete",
                "findings_count": 1,
                "key_decisions": ["Used PostgreSQL", "Implemented caching"],
            },
            {"step_id": "step-2", "status": "in_progress"},
        ]

        summary, _ = manager.summarize_steps(histories, keep_recent=1)

        assert "Used PostgreSQL" in summary
        assert "Implemented caching" in summary


class TestContextManagerHandoff:
    """Tests for context handoff document creation."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    @pytest.fixture
    def manager(self, orch_dir, proj_dir):
        return ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
        )

    def test_create_context_handoff(self, manager):
        """Test creating context handoff document."""
        handoff = manager.create_context_handoff(
            completed_steps=["step-1: Auth", "step-2: Database"],
            active_decisions={"Database": "Using PostgreSQL", "Cache": "Redis"},
            pending_feedback=["Add validation", "Improve error handling"],
            current_files=["src/auth.py", "src/db.py"],
        )

        assert "# Context Handoff" in handoff
        assert "step-1: Auth" in handoff
        assert "step-2: Database" in handoff
        assert "PostgreSQL" in handoff
        assert "Redis" in handoff
        assert "Add validation" in handoff
        assert "`src/auth.py`" in handoff


class TestContextManagerCacheIntegration:
    """Tests for cache integration with ContextManager."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    def test_get_cache_metrics(self, orch_dir, proj_dir):
        """Test getting cache metrics."""
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=True,
        )

        metrics = manager.get_cache_metrics()

        assert metrics is not None
        assert "hits" in metrics
        assert "misses" in metrics
        assert "hit_rate" in metrics

    def test_get_cache_metrics_disabled(self, orch_dir, proj_dir):
        """Test getting cache metrics when cache disabled."""
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=False,
        )

        metrics = manager.get_cache_metrics()

        assert metrics is None

    def test_clear_cache(self, orch_dir, proj_dir):
        """Test clearing cache."""
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=True,
        )

        # Add something to cache
        manager._cache.set("test", "key", content="value")
        assert len(manager._cache._memory_cache) > 0

        # Clear cache
        manager.clear_cache()

        assert len(manager._cache._memory_cache) == 0
        assert manager._last_canonical_spec_hash is None

    def test_spec_change_invalidates_cache(self, orch_dir, proj_dir):
        """Test that spec changes invalidate cache."""
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
            enable_cache=True,
        )

        # Save initial spec and read it (sets hash)
        manager.save_canonical_spec("Version 1")
        manager.read_canonical_spec()
        initial_hash = manager._last_canonical_spec_hash

        # Add cache entry
        manager._cache.set("spec_section", "test", content="cached")

        # Change spec and read again
        manager.save_canonical_spec("Version 2")
        manager.read_canonical_spec()

        # Hash should have changed
        assert manager._last_canonical_spec_hash != initial_hash


class TestIsolationVerification:
    """Tests for repository isolation verification."""

    @pytest.fixture
    def orch_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orch = Path(tmpdir) / "orch"
            orch.mkdir()
            yield orch

    @pytest.fixture
    def proj_dir(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            proj = Path(tmpdir) / "project"
            proj.mkdir()
            subprocess.run(["git", "init"], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test User"],
                cwd=proj,
                capture_output=True,
            )
            (proj / "README.md").write_text("# Test\n")
            subprocess.run(["git", "add", "."], cwd=proj, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial"],
                cwd=proj,
                capture_output=True,
            )
            yield proj

    def test_isolation_with_world_readable_raises(self, orch_dir, proj_dir):
        """Test that world-readable orchestrator repo raises error."""
        # Make orchestrator world-readable
        os.chmod(orch_dir, stat.S_IRWXU | stat.S_IRWXG | stat.S_IROTH)

        with pytest.raises(IsolationError, match="world-read"):
            ContextManager(
                project_id="test",
                orchestrator_repo=orch_dir,
                project_repo=proj_dir,
                verify_isolation=True,
            )

    def test_isolation_without_world_readable(self, orch_dir, proj_dir):
        """Test that properly secured repo doesn't raise."""
        # Ensure no world permissions
        os.chmod(orch_dir, stat.S_IRWXU | stat.S_IRWXG)

        # Should not raise
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=True,
        )

        assert manager is not None

    def test_isolation_skipped_when_disabled(self, orch_dir, proj_dir):
        """Test that isolation check is skipped when disabled."""
        # Make world-readable
        os.chmod(orch_dir, stat.S_IRWXU | stat.S_IRWXG | stat.S_IROTH)

        # Should not raise with verify_isolation=False
        manager = ContextManager(
            project_id="test",
            orchestrator_repo=orch_dir,
            project_repo=proj_dir,
            verify_isolation=False,
        )

        assert manager is not None
