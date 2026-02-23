"""
Context Manager for Quacking VDD Framework.

Enforces strict isolation rules between agents and manages
what each agent can access. The Builder cannot access the
Canonical Specification or Orchestrator Repository.
"""

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from quacking.core.config import CLAUDE_OPUS_4_6, get_model_context_limit
from quacking.core.logging import get_logger

logger = get_logger(__name__)
from quacking.core.git_manager import GitManager, hash_spec_content
from quacking.core.models import (
    BuilderContext,
    BuildStep,
    CIResults,
    CodeReviewerContext,
    CodeReviewerOutput,
    SpecChangeProposal,
    SpecManagerContext,
    SpecReviewerContext,
    SpecReviewerOutput,
)


class IsolationError(Exception):
    """Raised when repository isolation cannot be verified."""

    pass


class ContextStatus(Enum):
    """Status of context window usage."""

    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class ContextHealth:
    """Health information about context usage."""

    status: ContextStatus
    total_tokens: int
    limit: int
    usage_percent: float
    message: str


@dataclass
class CacheMetrics:
    """Metrics for cache usage."""

    hits: int = 0
    misses: int = 0
    invalidations: int = 0

    @property
    def hit_rate(self) -> float:
        """Calculate cache hit rate."""
        total = self.hits + self.misses
        if total == 0:
            return 0.0
        return self.hits / total


class ContextCache:
    """
    Hybrid memory/disk cache for context data.

    Caches expensive-to-compute context data like:
    - Spec section extractions (keyed by spec hash + requirements)
    - System prompts (keyed by agent type + model)
    - Canonical spec content (keyed by spec hash)

    Memory cache provides fast access; disk cache provides persistence
    across daemon restarts.
    """

    # Maximum memory cache size in entries
    MAX_MEMORY_ENTRIES = 100

    def __init__(self, cache_dir: Path):
        """
        Initialize the context cache.

        Args:
            cache_dir: Directory for disk cache (e.g., .quacking/cache)
        """
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        # Memory cache: {cache_key: (content, timestamp)}
        self._memory_cache: dict[str, tuple[str, datetime]] = {}

        # Track current spec hash for invalidation
        self._current_spec_hash: str | None = None

        # Metrics
        self.metrics = CacheMetrics()

    def _make_cache_key(self, prefix: str, *parts: str) -> str:
        """Create a cache key from parts."""
        combined = f"{prefix}:{':'.join(parts)}"
        return hashlib.sha256(combined.encode()).hexdigest()[:16]

    def _disk_path(self, cache_key: str) -> Path:
        """Get disk cache path for a key."""
        return self.cache_dir / f"{cache_key}.json"

    def get(self, prefix: str, *parts: str) -> str | None:
        """
        Get a cached value.

        Args:
            prefix: Cache namespace (e.g., 'spec_section', 'system_prompt')
            *parts: Key parts to combine

        Returns:
            Cached content or None if not found
        """
        cache_key = self._make_cache_key(prefix, *parts)

        # Check memory cache first
        if cache_key in self._memory_cache:
            self.metrics.hits += 1
            logger.debug("cache_hit", prefix=prefix, source="memory")
            return self._memory_cache[cache_key][0]

        # Check disk cache
        disk_path = self._disk_path(cache_key)
        if disk_path.exists():
            try:
                data = json.loads(disk_path.read_text())
                content: str = data["content"]

                # Promote to memory cache
                self._memory_cache[cache_key] = (content, datetime.now())
                self._evict_if_needed()

                self.metrics.hits += 1
                logger.debug("cache_hit", prefix=prefix, source="disk")
                return content
            except (json.JSONDecodeError, KeyError):
                # Corrupt cache entry, remove it
                disk_path.unlink(missing_ok=True)

        self.metrics.misses += 1
        logger.debug("cache_miss", prefix=prefix)
        return None

    def set(self, prefix: str, *parts: str, content: str) -> None:
        """
        Cache a value.

        Args:
            prefix: Cache namespace
            *parts: Key parts to combine
            content: Content to cache
        """
        cache_key = self._make_cache_key(prefix, *parts)

        # Store in memory
        self._memory_cache[cache_key] = (content, datetime.now())
        self._evict_if_needed()

        # Persist to disk
        disk_path = self._disk_path(cache_key)
        try:
            data = {
                "prefix": prefix,
                "parts": parts,
                "content": content,
                "cached_at": datetime.now().isoformat(),
            }
            disk_path.write_text(json.dumps(data))
            logger.debug("cache_set", prefix=prefix, key=cache_key)
        except OSError as e:
            logger.warning("cache_write_failed", error=str(e))

    def invalidate_spec_cache(self, new_spec_hash: str) -> int:
        """
        Invalidate all spec-related cache entries when spec changes.

        Args:
            new_spec_hash: The new spec hash

        Returns:
            Number of entries invalidated
        """
        if new_spec_hash == self._current_spec_hash:
            return 0

        self._current_spec_hash = new_spec_hash

        # Clear all spec-related entries from memory
        spec_prefixes = ("spec_section", "canonical_spec", "builder_spec")
        keys_to_remove = [
            k
            for k in self._memory_cache
            if any(self._disk_path(k).stem.startswith(p[:8]) for p in spec_prefixes)
        ]

        # Actually, easier approach: clear memory cache entries that have spec in metadata
        # Since we hash the keys, let's just clear all spec-prefixed disk files
        invalidated = 0
        for cache_file in self.cache_dir.glob("*.json"):
            try:
                data = json.loads(cache_file.read_text())
                if data.get("prefix", "").startswith("spec"):
                    cache_file.unlink()
                    invalidated += 1
            except (json.JSONDecodeError, OSError):
                pass

        # Clear memory cache entries (simpler: just clear all memory on spec change)
        self._memory_cache.clear()

        self.metrics.invalidations += invalidated
        logger.info("cache_invalidated", reason="spec_change", count=invalidated)
        return invalidated

    def _evict_if_needed(self) -> None:
        """Evict oldest entries if memory cache exceeds limit."""
        if len(self._memory_cache) <= self.MAX_MEMORY_ENTRIES:
            return

        # Sort by timestamp (oldest first)
        sorted_items = sorted(self._memory_cache.items(), key=lambda x: x[1][1])

        # Remove oldest 10%
        to_remove = len(sorted_items) // 10
        for key, _ in sorted_items[:to_remove]:
            del self._memory_cache[key]

    def get_metrics(self) -> dict[str, Any]:
        """Get cache metrics."""
        return {
            "hits": self.metrics.hits,
            "misses": self.metrics.misses,
            "hit_rate": f"{self.metrics.hit_rate:.1%}",
            "invalidations": self.metrics.invalidations,
            "memory_entries": len(self._memory_cache),
        }

    def clear(self) -> None:
        """Clear all cache entries."""
        self._memory_cache.clear()
        for cache_file in self.cache_dir.glob("*.json"):
            cache_file.unlink(missing_ok=True)
        logger.info("cache_cleared")


class ContextManager:
    """
    Manages context isolation and assembly for VDD agents.

    Enforces strict separation between:
    - Project Repository (Builder can access)
    - Orchestrator Repository (Builder CANNOT access)
    """

    # Token estimation (rough approximation: 4 chars per token)
    CHARS_PER_TOKEN = 4

    def __init__(
        self,
        project_id: str,
        orchestrator_repo: Path,
        project_repo: Path,
        verify_isolation: bool = True,
        enable_cache: bool = True,
    ):
        """
        Initialize the context manager.

        Args:
            project_id: Project identifier
            orchestrator_repo: Path to orchestrator repository (Builder CANNOT access)
            project_repo: Path to project repository (Builder CAN access)
            verify_isolation: Whether to verify filesystem isolation
            enable_cache: Whether to enable context caching for cost optimization
        """
        self.project_id = project_id
        self.orch_repo = orchestrator_repo
        self.proj_repo = project_repo

        # Git managers
        self.proj_git = GitManager(project_repo)

        # Context cache for cost optimization
        self._cache: ContextCache | None = None
        if enable_cache:
            cache_dir = orchestrator_repo / "cache"
            self._cache = ContextCache(cache_dir)
            logger.debug("context_cache_enabled", cache_dir=str(cache_dir))

        # Track spec hashes for cache invalidation
        self._last_canonical_spec_hash: str | None = None
        self._last_builder_spec_hash: str | None = None

        # Verify isolation if requested
        if verify_isolation:
            self._verify_isolation()

    def _verify_isolation(self) -> None:
        """
        Ensure Builder cannot access orchestrator repo via Unix permissions.

        This provides sufficient isolation for most deployments.
        For higher-security environments, use container isolation instead.
        """
        if not self.orch_repo.exists():
            # Orchestrator repo doesn't exist yet, will be created with proper permissions
            return

        orch_stat = os.stat(self.orch_repo)

        # Verify no world-read permissions
        if orch_stat.st_mode & stat.S_IROTH:
            raise IsolationError(
                f"Orchestrator repo {self.orch_repo} has world-read permissions. "
                f"Run: chmod -R o-rwx {self.orch_repo}"
            )

        # Note: In a real deployment, we would also verify the Builder user
        # is not in the orchestrator group. This is simplified for the implementation.

    # =========================================================================
    # PATH HELPERS
    # =========================================================================

    def _canonical_spec_path(self) -> Path:
        """Path to the canonical specification (in project's .quacking directory)."""
        return self.orch_repo / "canonical-spec.md"

    def _builder_spec_path(self) -> Path:
        """Path to the builder specification."""
        return self.proj_repo / "docs" / "builder-spec.md"

    def _feedback_doc_path(self) -> Path:
        """Path to the feedback document."""
        return self.orch_repo / "feedback.md"

    def _build_plan_path(self) -> Path:
        """Path to the build plan (in project's .quacking directory)."""
        return self.orch_repo / "build_plan.json"

    # =========================================================================
    # FILE I/O
    # =========================================================================

    def read_canonical_spec(self) -> str:
        """
        Read the canonical specification with caching.

        The canonical spec is cached because it's read many times per project
        (by Code Reviewer, Spec Reviewer, Spec Manager) but changes rarely.
        """
        path = self._canonical_spec_path()
        if not path.exists():
            raise FileNotFoundError(f"Canonical spec not found: {path}")

        # Get content hash for cache key
        content = path.read_text()
        content_hash = hash_spec_content(content)

        # Check if spec changed - invalidate cache if so
        if self._cache and content_hash != self._last_canonical_spec_hash:
            if self._last_canonical_spec_hash is not None:
                # Spec changed, invalidate related cache entries
                self._cache.invalidate_spec_cache(content_hash)
            self._last_canonical_spec_hash = content_hash

        return content

    def read_builder_spec(self) -> str:
        """
        Read the builder specification with cache invalidation tracking.

        Builder spec changes more frequently, but we track changes to invalidate
        any derived cached content.
        """
        path = self._builder_spec_path()
        if not path.exists():
            return ""

        content = path.read_text()

        # Track builder spec hash for change detection
        if self._cache:
            content_hash = hash_spec_content(content)
            if content_hash != self._last_builder_spec_hash:
                self._last_builder_spec_hash = content_hash

        return content

    def read_feedback_doc(self) -> str:
        """Read the current feedback document."""
        path = self._feedback_doc_path()
        if not path.exists():
            return ""
        return path.read_text()

    def save_canonical_spec(self, content: str) -> None:
        """Save the canonical specification."""
        path = self._canonical_spec_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

        # Set restrictive permissions
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)

    def save_builder_spec(self, content: str) -> None:
        """Save the builder specification."""
        path = self._builder_spec_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def save_feedback_doc(self, content: str) -> None:
        """Save the feedback document."""
        path = self._feedback_doc_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def get_canonical_spec_hash(self) -> str:
        """Get hash of the canonical specification."""
        content = self.read_canonical_spec()
        return hash_spec_content(content)

    def get_builder_spec_snapshot(self) -> str:
        """Get a snapshot of the builder specification."""
        return self.read_builder_spec()

    # =========================================================================
    # CODE ACCESS
    # =========================================================================

    def get_code_diff(self, from_commit: str, to_commit: str = "HEAD") -> str:
        """Get code diff between two commits."""
        return self.proj_git.get_diff(from_commit, to_commit)

    def get_code_at_commit(self, commit_hash: str) -> dict[str, str]:
        """
        Get all source files at a specific commit.

        Returns a dict of {file_path: content}.
        """
        # Get list of files
        files_output = self.proj_git._run_git("ls-tree", "-r", "--name-only", commit_hash, "src/")
        files = [f for f in files_output.split("\n") if f]

        # Read each file
        code_files = {}
        for file_path in files:
            try:
                content = self.proj_git.get_file_at_commit(commit_hash, file_path)
                code_files[file_path] = content
            except Exception:
                # Skip files that can't be read
                pass

        return code_files

    def get_file_at_commit(self, commit_hash: str, file_path: str) -> str:
        """Get a specific file at a commit."""
        return self.proj_git.get_file_at_commit(commit_hash, file_path)

    # =========================================================================
    # CONTEXT ASSEMBLY
    # =========================================================================

    def get_builder_context(
        self,
        current_step: BuildStep,
        previous_steps_summary: str | None = None,
        ci_feedback: str | None = None,
        broken_file_contents: dict[str, str] | None = None,
        existing_file_contents: dict[str, str] | None = None,
    ) -> BuilderContext:
        """
        Assemble context for the Builder Agent.

        Builder sees:
        - Builder Specification (read/write - can propose changes)
        - Feedback Document (read)
        - Project source code (read/write)
        - Own conversation history
        - CI failure output (on retry)
        - Contents of files causing import errors (on retry)
        - Contents of files from previous attempt (on CI retry)

        Builder CANNOT see:
        - Canonical Specification
        - Orchestrator Repository
        - Raw reviewer findings
        """
        return BuilderContext(
            specification=self.read_builder_spec(),
            feedback=self.read_feedback_doc(),
            codebase_path=self.proj_repo / "src",
            current_step=current_step,
            previous_steps_summary=previous_steps_summary,
            ci_feedback=ci_feedback,
            broken_file_contents=broken_file_contents,
            existing_file_contents=existing_file_contents,
        )

    def get_spec_reviewer_context(
        self,
        proposed_changes: list[SpecChangeProposal],
        step_id: str,
    ) -> SpecReviewerContext:
        """
        Assemble context for the Specification Reviewer.

        Spec Reviewer sees:
        - Canonical Specification (read-only)
        - Builder Specification (read-only, for drift detection)
        - Proposed spec changes

        Spec Reviewer CANNOT see:
        - Builder's reasoning or conversation history
        """
        return SpecReviewerContext(
            canonical_spec=self.read_canonical_spec(),
            builder_spec=self.read_builder_spec(),
            proposed_changes=proposed_changes,
            step_id=step_id,
        )

    def get_code_reviewer_context(
        self,
        commit_hash: str,
        ci_results: CIResults,
        step_id: str,
        base_commit: str | None = None,
        step_description: str | None = None,
        step_requirements: list[str] | None = None,
    ) -> CodeReviewerContext:
        """
        Assemble context for the Code Reviewer.

        Code Reviewer sees:
        - Canonical Specification (read-only)
        - Builder Specification (read-only, for drift detection)
        - Code diff at commit
        - CI/CD results
        - Step scope (description and requirements)

        Code Reviewer CANNOT see:
        - Builder's reasoning or conversation history
        """
        # Determine base commit for diff
        if base_commit is None:
            try:
                # Use parent commit
                base_commit = self.proj_git._run_git("rev-parse", f"{commit_hash}^")
            except Exception:
                # Root commit has no parent — show full diff with diff-tree --root
                code_diff = self.proj_git._run_git(
                    "diff-tree", "--root", "-p", commit_hash
                )
                base_commit = None

        if base_commit is not None:
            code_diff = self.get_code_diff(base_commit, commit_hash)

        return CodeReviewerContext(
            canonical_spec=self.read_canonical_spec(),
            builder_spec=self.read_builder_spec(),
            code_diff=code_diff,
            ci_results=ci_results,
            step_id=step_id,
            commit_hash=commit_hash,
            step_description=step_description,
            step_requirements=step_requirements,
        )

    def get_spec_manager_context(
        self,
        spec_eval: SpecReviewerOutput | None,
        code_eval: CodeReviewerOutput,
        step_id: str,
    ) -> SpecManagerContext:
        """
        Assemble context for the Specification Manager.

        Spec Manager sees:
        - Canonical Specification (read-only)
        - Builder Specification (read/write)
        - Reviewer evaluations
        """
        return SpecManagerContext(
            canonical_spec=self.read_canonical_spec(),
            builder_spec=self.read_builder_spec(),
            spec_eval=spec_eval,
            code_eval=code_eval,
            step_id=step_id,
        )

    def get_batch_context(
        self,
        contexts: list[CodeReviewerContext],
    ) -> CodeReviewerContext:
        """
        Combine multiple contexts for batch reviewer review.

        The batch context shares the canonical spec and includes
        per-step sections for code diff and CI results.
        """
        if not contexts:
            raise ValueError("No contexts to batch")

        # Use first context as base (canonical spec is shared)
        base = contexts[0]

        # Combine code diffs
        combined_diff_parts = []
        for ctx in contexts:
            combined_diff_parts.append(f"\n{'=' * 60}")
            combined_diff_parts.append(f"STEP: {ctx.step_id}")
            combined_diff_parts.append(f"COMMIT: {ctx.commit_hash}")
            combined_diff_parts.append(f"{'=' * 60}\n")
            combined_diff_parts.append(ctx.code_diff)

        return CodeReviewerContext(
            canonical_spec=base.canonical_spec,
            builder_spec=base.builder_spec,
            code_diff="\n".join(combined_diff_parts),
            ci_results=base.ci_results,  # Will be replaced per-step
            step_id="batch",
            commit_hash="batch",
            batch_contexts=contexts,
        )

    # =========================================================================
    # CONTEXT HEALTH
    # =========================================================================

    def estimate_tokens(self, text: str) -> int:
        """Estimate token count for text."""
        return len(text) // self.CHARS_PER_TOKEN

    def check_context_health(
        self,
        messages: list[dict[str, Any]],
        model: str = CLAUDE_OPUS_4_6,
        warning_threshold: float = 0.8,
        critical_threshold: float = 0.9,
    ) -> ContextHealth:
        """
        Check the health of context usage.

        Args:
            messages: List of message dicts with 'content' key
            model: Model name to get context limit
            warning_threshold: Percentage to trigger warning
            critical_threshold: Percentage to trigger critical

        Returns:
            ContextHealth with status and details
        """
        limit = get_model_context_limit(model)

        # Estimate total tokens
        total_tokens = sum(self.estimate_tokens(msg.get("content", "")) for msg in messages)

        usage_percent = total_tokens / limit

        if usage_percent >= critical_threshold:
            status = ContextStatus.CRITICAL
            message = f"Context usage critical: {usage_percent:.1%} of limit"
        elif usage_percent >= warning_threshold:
            status = ContextStatus.WARNING
            message = f"Context usage high: {usage_percent:.1%} of limit"
        else:
            status = ContextStatus.HEALTHY
            message = f"Context usage healthy: {usage_percent:.1%} of limit"

        return ContextHealth(
            status=status,
            total_tokens=total_tokens,
            limit=limit,
            usage_percent=usage_percent,
            message=message,
        )

    def summarize_steps(
        self,
        step_histories: list[dict[str, Any]],
        keep_recent: int = 3,
    ) -> tuple[str, list[dict[str, Any]]]:
        """
        Summarize older step histories to reduce context size.

        Args:
            step_histories: List of step history dicts
            keep_recent: Number of recent steps to keep in full

        Returns:
            Tuple of (summary_text, recent_steps)
        """
        if len(step_histories) <= keep_recent:
            return "", step_histories

        # Split into old (to summarize) and recent (to keep)
        old_steps = step_histories[:-keep_recent]
        recent_steps = step_histories[-keep_recent:]

        # Generate summary
        summary_parts = [
            "## Previous Steps Summary",
            "",
        ]

        for step in old_steps:
            step_id = step.get("step_id", "unknown")
            status = step.get("status", "unknown")
            findings = step.get("findings_count", 0)
            summary_parts.append(f"- **{step_id}**: {status}, {findings} findings")

            # Include key decisions if present
            if decisions := step.get("key_decisions"):
                for decision in decisions[:3]:  # Limit to 3 decisions
                    summary_parts.append(f"  - {decision}")

        return "\n".join(summary_parts), recent_steps

    def create_context_handoff(
        self,
        completed_steps: list[str],
        active_decisions: dict[str, str],
        pending_feedback: list[str],
        current_files: list[str],
    ) -> str:
        """
        Create a context handoff document for Builder continuity.

        Used when context needs to be reset to avoid overflow.
        """
        parts = [
            "# Context Handoff",
            "",
            "## Completed Steps",
            "",
        ]

        for step in completed_steps:
            parts.append(f"- {step}")

        parts.extend(
            [
                "",
                "## Active Decisions",
                "",
            ]
        )

        for decision, rationale in active_decisions.items():
            parts.append(f"- **{decision}**: {rationale}")

        parts.extend(
            [
                "",
                "## Pending Feedback to Address",
                "",
            ]
        )

        for feedback in pending_feedback:
            parts.append(f"- {feedback}")

        parts.extend(
            [
                "",
                "## Current Working Files",
                "",
            ]
        )

        for file_path in current_files:
            parts.append(f"- `{file_path}`")

        return "\n".join(parts)

    # =========================================================================
    # CACHE MANAGEMENT
    # =========================================================================

    def get_cache_metrics(self) -> dict[str, Any] | None:
        """
        Get cache metrics for cost optimization tracking.

        Returns:
            Cache metrics dict or None if caching disabled
        """
        if self._cache:
            return self._cache.get_metrics()
        return None

    def clear_cache(self) -> None:
        """Clear all cached context data."""
        if self._cache:
            self._cache.clear()
            self._last_canonical_spec_hash = None
            self._last_builder_spec_hash = None
