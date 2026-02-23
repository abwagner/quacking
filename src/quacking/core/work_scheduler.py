"""
Work Scheduler for Quacking VDD Framework.

Manages build and review queues, dependency resolution, and reviewer batching.
The scheduler determines which steps are eligible for the Builder and when
reviews should be batched for cost efficiency.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from quacking.core.config import BatchingConfig
from quacking.core.models import (
    BatchStatus,
    BuildPlan,
    BuildQueueItem,
    CIResults,
    Finding,
    ReviewBatch,
    ReviewQueueItem,
    ReviewStatus,
    SpecChangeProposal,
    StepStatus,
)


class SchedulerError(Exception):
    """Raised when a scheduling operation fails."""

    pass


@dataclass
class SchedulerState:
    """Current state of the work scheduler."""

    build_queue_size: int
    review_queue_size: int
    pending_builds: int
    pending_reviews: int
    batched_reviews: int
    builder_busy: bool
    current_step: str | None
    current_batch: str | None


class WorkScheduler:
    """
    Manages build and review queues for the VDD process.

    Responsibilities:
    - Track build step dependencies and eligibility
    - Queue commits for review
    - Batch reviews for cost efficiency
    - Handle CI results and status transitions
    """

    def __init__(
        self,
        build_plan: BuildPlan,
        batching_config: BatchingConfig | None = None,
    ):
        """
        Initialize the work scheduler.

        Args:
            build_plan: The build plan defining steps and dependencies
            batching_config: Configuration for review batching
        """
        self.plan = build_plan
        self.batching_config = batching_config or BatchingConfig()

        # Queues
        self.build_queue: list[BuildQueueItem] = []
        self.review_queue: list[ReviewQueueItem] = []

        # Current state
        self.builder_busy = False
        self.current_step_id: str | None = None

        # Batching
        self.current_batch: ReviewBatch | None = None
        self.completed_batches: list[ReviewBatch] = []

        # Initialize build queue from plan
        self._initialize_build_queue()

    def _initialize_build_queue(self) -> None:
        """Initialize the build queue from the plan."""
        for step in self.plan.steps:
            self.build_queue.append(
                BuildQueueItem(
                    step_id=step.step_id,
                    component=step.component,
                    dependencies=step.dependencies.copy(),
                )
            )

    # =========================================================================
    # BUILD QUEUE MANAGEMENT
    # =========================================================================

    def get_build_item(self, step_id: str) -> BuildQueueItem:
        """Get a build queue item by step ID."""
        for item in self.build_queue:
            if item.step_id == step_id:
                return item
        raise SchedulerError(f"Step not found in build queue: {step_id}")

    def get_eligible_step(self) -> BuildQueueItem | None:
        """
        Find the next step the Builder can work on.

        A step is eligible if:
        - Builder is not busy
        - Status is PENDING
        - All dependencies have been reviewed (status REVIEWED)
        """
        if self.builder_busy:
            return None

        for item in self.build_queue:
            if item.status != StepStatus.PENDING:
                continue

            # Check all dependencies are reviewed or skipped
            deps_satisfied = all(
                self.get_step_status(dep) in (StepStatus.REVIEWED, StepStatus.SKIPPED)
                for dep in item.dependencies
            )

            if deps_satisfied:
                return item

        return None

    def get_step_status(self, step_id: str) -> StepStatus:
        """Get the status of a step."""
        return self.get_build_item(step_id).status

    def assign_to_builder(self, step_id: str) -> None:
        """Mark a step as assigned to the Builder."""
        item = self.get_build_item(step_id)
        if item.status != StepStatus.PENDING:
            raise SchedulerError(f"Cannot assign step {step_id}: status is {item.status}")

        item.status = StepStatus.IN_PROGRESS
        item.assigned_at = datetime.now()
        self.builder_busy = True
        self.current_step_id = step_id

    def on_step_committed(
        self,
        step_id: str,
        commit_hash: str,
        modified_files: list[str] | None = None,
    ) -> None:
        """
        Handle Builder committing a step.

        This moves the step to COMMITTED status. CI hooks will run
        separately and call on_ci_complete when done.
        """
        item = self.get_build_item(step_id)
        if item.status != StepStatus.IN_PROGRESS:
            raise SchedulerError(f"Cannot commit step {step_id}: status is {item.status}")

        item.status = StepStatus.COMMITTED
        item.committed_at = datetime.now()
        item.commit_hash = commit_hash
        if modified_files is not None:
            item.modified_files = modified_files

        # Builder is now free
        self.builder_busy = False
        self.current_step_id = None

    def on_ci_complete(
        self,
        step_id: str,
        ci_results: CIResults,
        spec_changes: list[SpecChangeProposal] | None = None,
    ) -> bool:
        """
        Handle CI completion for a step.

        Returns:
            True if CI passed and step is queued for review
        """
        item = self.get_build_item(step_id)
        item.ci_results = ci_results

        if ci_results.all_blocking_passed:
            item.status = StepStatus.CI_PASSED
            item.ci_feedback = None  # Clear on success
            self._queue_for_review(item, spec_changes=spec_changes)
            return True
        else:
            new_output = ci_results.runner_output or ""

            # Classify failure: own, cascade, or mixed
            failure_type = self.classify_ci_failure(step_id, new_output)

            if failure_type == "cascade":
                # All failures from other steps — skip retries immediately
                item.status = StepStatus.CI_FAILED
                item.retry_count = 100  # Force immediate escalation
                item.ci_feedback = (
                    f"[CASCADE] All test failures are from other steps' files, "
                    f"not from this step's changes.\n\n{new_output}"
                )
                return False

            if failure_type == "mixed":
                # Filter to only this step's failures for builder feedback
                new_output = self.filter_ci_output_to_own_failures(step_id, new_output)

            item.status = StepStatus.CI_FAILED
            item.retry_count += 1
            if new_output and item.ci_feedback and self._is_same_failure(
                item.ci_feedback, new_output
            ):
                # Same failure repeated — exhaust retries to force escalation
                item.retry_count = max(item.retry_count, 100)
            if new_output:
                item.ci_feedback = new_output
            return False

    def on_subtask_committed(
        self,
        step_id: str,
        subtask_id: str,
        commit_hash: str,
    ) -> None:
        """
        Record a subtask commit without freeing the builder.

        The builder stays busy and the step stays IN_PROGRESS until
        the final subtask calls on_step_committed().
        """
        item = self.get_build_item(step_id)
        if item.subtask_commits is None:
            item.subtask_commits = []
        item.subtask_commits.append(
            {
                "subtask_id": subtask_id,
                "commit_hash": commit_hash,
                "ci_results": None,
            }
        )

    def on_subtask_ci_complete(
        self,
        step_id: str,
        subtask_id: str,
        ci_results: CIResults,
        spec_changes: list[SpecChangeProposal] | None = None,
    ) -> bool:
        """
        Handle CI completion for a subtask. Queues review if CI passed.

        Returns:
            True if CI passed and subtask is queued for review
        """
        item = self.get_build_item(step_id)
        # Update the matching subtask_commits entry
        for sc in item.subtask_commits or []:
            if sc["subtask_id"] == subtask_id:
                sc["ci_results"] = ci_results
                break

        if ci_results.all_blocking_passed:
            review_item = ReviewQueueItem(
                step_id=step_id,
                commit_hash=sc["commit_hash"],
                queued_at=datetime.now(),
                ci_results=ci_results,
                subtask_id=subtask_id,
                spec_changes=spec_changes,
            )
            self.review_queue.append(review_item)
            return True
        return False

    def on_ci_failed(self, step_id: str, error: str) -> None:
        """Handle CI failure for a step."""
        item = self.get_build_item(step_id)
        item.status = StepStatus.CI_FAILED
        item.retry_count += 1

    @staticmethod
    def _is_same_failure(prev_output: str, new_output: str) -> bool:
        """Check if two CI failure outputs represent the same failure.

        Compares the *error-relevant* lines (ignoring timestamps, durations,
        and blank lines) so that superficial differences don't mask a
        genuinely identical failure pattern.
        """
        def _normalise(text: str) -> list[str]:
            lines = []
            for line in text.strip().splitlines():
                line = line.strip()
                if not line:
                    continue
                # Strip timing info like "in 1.23s" or "0.45s"
                line = re.sub(r"\b\d+\.\d+s\b", "", line)
                lines.append(line)
            return lines

        return _normalise(prev_output) == _normalise(new_output)

    def classify_ci_failure(self, step_id: str, runner_output: str) -> str:
        """Classify a CI failure as 'own', 'cascade', or 'mixed'.

        Compares failing test file paths against this step's modified_files
        to determine if failures are from this step or inherited from
        earlier broken steps.

        Returns:
            'own' — all failures are in this step's files
            'cascade' — all failures are from other steps' files
            'mixed' — some from this step, some from others
        """
        item = self.get_build_item(step_id)

        if not item.modified_files:
            return "own"

        # Extract failing test file paths from pytest output
        # Pattern: "FAILED tests/test_syllables.py::test_count_syllables"
        failing_test_files: set[str] = set()
        for match in re.finditer(r"FAILED\s+(\S+?)::", runner_output):
            failing_test_files.add(match.group(1))

        if not failing_test_files:
            # Also try coverage failures — these aren't test-specific
            return "own"

        modified_set = set(item.modified_files)
        # Build source basenames for heuristic matching (test_counter.py ↔ counter.py)
        modified_source_names: set[str] = set()
        for f in item.modified_files:
            basename = f.rsplit("/", 1)[-1]
            if basename.endswith(".py"):
                stem = basename[:-3]
                modified_source_names.add(stem)
                # Also map test files: test_counter -> counter
                if stem.startswith("test_"):
                    modified_source_names.add(stem[5:])

        own_failures: set[str] = set()
        other_failures: set[str] = set()

        for test_file in failing_test_files:
            # Check 1: test file was directly modified by this step
            if test_file in modified_set:
                own_failures.add(test_file)
                continue

            # Check 2: test file name corresponds to a modified source file
            test_basename = test_file.rsplit("/", 1)[-1]
            test_stem = test_basename[:-3] if test_basename.endswith(".py") else test_basename
            source_stem = test_stem[5:] if test_stem.startswith("test_") else test_stem

            if source_stem in modified_source_names or test_stem in modified_source_names:
                own_failures.add(test_file)
                continue

            other_failures.add(test_file)

        if not other_failures:
            return "own"
        if not own_failures:
            return "cascade"
        return "mixed"

    def filter_ci_output_to_own_failures(self, step_id: str, runner_output: str) -> str:
        """Filter CI output to only include failures from this step's files.

        Used for 'mixed' failure classification so the builder gets only
        relevant feedback instead of being distracted by cascade failures.
        """
        item = self.get_build_item(step_id)
        if not item.modified_files:
            return runner_output

        modified_source_names: set[str] = set()
        for f in item.modified_files:
            basename = f.rsplit("/", 1)[-1]
            if basename.endswith(".py"):
                stem = basename[:-3]
                modified_source_names.add(stem)
                if stem.startswith("test_"):
                    modified_source_names.add(stem[5:])

        filtered_lines = []
        for line in runner_output.split("\n"):
            if line.strip().startswith("FAILED "):
                # Check if this FAILED line references our files
                is_own = any(name in line for name in modified_source_names)
                if is_own:
                    filtered_lines.append(line)
            else:
                filtered_lines.append(line)

        return "\n".join(filtered_lines)

    def retry_step(self, step_id: str) -> None:
        """Reset a step for retry."""
        item = self.get_build_item(step_id)
        item.status = StepStatus.PENDING
        item.commit_hash = None
        item.ci_results = None

    def get_failed_steps(self, max_retries: int = 3) -> list[BuildQueueItem]:
        """Get CI_FAILED steps that haven't exceeded the retry limit."""
        return [
            item
            for item in self.build_queue
            if item.status == StepStatus.CI_FAILED and item.retry_count <= max_retries
        ]

    def get_permanently_failed_steps(self, max_retries: int = 3) -> list[BuildQueueItem]:
        """Get CI_FAILED steps that have exceeded the retry limit."""
        return [
            item
            for item in self.build_queue
            if item.status == StepStatus.CI_FAILED and item.retry_count > max_retries
        ]

    # =========================================================================
    # REVIEW QUEUE MANAGEMENT
    # =========================================================================

    def _queue_for_review(
        self,
        build_item: BuildQueueItem,
        spec_changes: list[SpecChangeProposal] | None = None,
    ) -> None:
        """Queue a build item for review."""
        if build_item.commit_hash is None or build_item.ci_results is None:
            raise SchedulerError(
                f"Cannot queue {build_item.step_id} for review: missing commit or CI results"
            )

        review_item = ReviewQueueItem(
            step_id=build_item.step_id,
            commit_hash=build_item.commit_hash,
            queued_at=datetime.now(),
            ci_results=build_item.ci_results,
            spec_changes=spec_changes,
        )

        self.review_queue.append(review_item)

    def get_review_item(self, step_id: str, subtask_id: str | None = None) -> ReviewQueueItem:
        """Get a review queue item by step ID and optional subtask ID."""
        for item in self.review_queue:
            if item.step_id == step_id:
                if subtask_id is None or item.subtask_id == subtask_id:
                    return item
        raise SchedulerError(f"Review not found: {step_id}/{subtask_id}")

    def get_next_review(self) -> ReviewQueueItem | None:
        """Get the next item ready for review."""
        for item in self.review_queue:
            if item.status == ReviewStatus.PENDING:
                return item
        return None

    def get_pending_reviews(self) -> list[ReviewQueueItem]:
        """Get all pending review items."""
        return [item for item in self.review_queue if item.status == ReviewStatus.PENDING]

    # =========================================================================
    # BATCHING
    # =========================================================================

    def should_batch(self, item: ReviewQueueItem) -> bool:
        """
        Determine if a review item should be batched.

        Batching is bypassed when:
        - Item is on critical path (blocking other steps)
        - Item is high complexity (too much context)
        - Batch would exceed context limits
        - Batch is full
        """
        config = self.batching_config

        # Bypass: Critical path
        if config.critical_path_bypass:
            if self._has_waiting_dependents(item.step_id):
                return False

        # Bypass: High complexity
        if config.high_complexity_bypass:
            if self._estimate_complexity(item) > config.high_complexity_loc_threshold:
                return False

        # Check context limits
        if self.current_batch:
            projected_tokens = self._estimate_batch_tokens(
                self.current_batch.step_ids + [item.step_id]
            )
            if projected_tokens > config.max_batch_context_tokens:
                return False

            # Check batch size
            if len(self.current_batch.step_ids) >= config.max_batch_size:
                return False

        return True

    def _has_waiting_dependents(self, step_id: str) -> bool:
        """Check if other steps are blocked waiting for this review."""
        for item in self.build_queue:
            if item.status == StepStatus.PENDING and step_id in item.dependencies:
                return True
        return False

    def _estimate_complexity(self, item: ReviewQueueItem) -> int:
        """Estimate lines of code changed for a review item."""
        # Would parse diff from ci_results in practice
        # For now, use a default estimate
        if item.ci_results:
            # Could extract from diff stat
            pass
        return 200  # Default estimate

    def _estimate_batch_tokens(self, step_ids: list[str]) -> int:
        """Estimate total tokens for a batched review."""
        # Base: system prompt + canonical spec
        base_tokens = 20000
        # Per-step: code diff + ci results + builder spec section
        per_step_tokens = 5000
        return base_tokens + (len(step_ids) * per_step_tokens)

    def add_to_batch(self, item: ReviewQueueItem) -> ReviewBatch | None:
        """
        Add an item to the current batch.

        Returns:
            The batch if it's ready to process, None otherwise
        """
        item.status = ReviewStatus.BATCHED

        if self.current_batch is None:
            self.current_batch = ReviewBatch(
                batch_id=f"batch-{uuid.uuid4().hex[:8]}",
                step_ids=[item.step_id],
                created_at=datetime.now(),
            )
            item.batch_id = self.current_batch.batch_id
        else:
            self.current_batch.step_ids.append(item.step_id)
            item.batch_id = self.current_batch.batch_id

        # Check if batch is ready (full)
        if len(self.current_batch.step_ids) >= self.batching_config.max_batch_size:
            batch = self.current_batch
            batch.status = BatchStatus.READY
            self.current_batch = None
            return batch

        return None

    def check_batch_timeout(self) -> ReviewBatch | None:
        """Check if the current batch has timed out."""
        if self.current_batch is None:
            return None

        elapsed = (datetime.now() - self.current_batch.created_at).total_seconds()
        if elapsed >= self.batching_config.batch_timeout_seconds:
            # Only process if we have enough items
            if len(self.current_batch.step_ids) >= self.batching_config.min_batch_for_savings:
                batch = self.current_batch
                batch.status = BatchStatus.READY
                self.current_batch = None
                return batch
            else:
                # Process items individually
                for step_id in self.current_batch.step_ids:
                    item = self.get_review_item(step_id)
                    item.status = ReviewStatus.PENDING
                    item.batch_id = None
                self.current_batch = None

        return None

    def get_batch_items(self, batch_id: str) -> list[ReviewQueueItem]:
        """Get all review items in a batch."""
        return [item for item in self.review_queue if item.batch_id == batch_id]

    # =========================================================================
    # REVIEW COMPLETION
    # =========================================================================

    def on_review_complete(
        self,
        step_id: str,
        findings: list[Finding],
        verdict: str,
        subtask_id: str | None = None,
    ) -> None:
        """
        Handle completion of review.

        Updates review queue item. Only marks the build queue item as REVIEWED
        when ALL subtask reviews for this step are complete.
        """
        # Update review queue
        review_item = self.get_review_item(step_id, subtask_id)
        review_item.status = ReviewStatus.COMPLETE
        review_item.findings = findings

        # Only mark build item REVIEWED when ALL reviews for this step are done
        all_reviews = [r for r in self.review_queue if r.step_id == step_id]
        if all(r.status == ReviewStatus.COMPLETE for r in all_reviews):
            build_item = self.get_build_item(step_id)
            build_item.status = StepStatus.REVIEWED

    def on_batch_complete(
        self,
        batch_id: str,
        findings_by_step: dict[str, list[Finding]],
    ) -> None:
        """Handle completion of a batched review."""
        for step_id, findings in findings_by_step.items():
            review_item = self.get_review_item(step_id)
            review_item.status = ReviewStatus.COMPLETE
            review_item.findings = findings

            build_item = self.get_build_item(step_id)
            build_item.status = StepStatus.REVIEWED

        # Archive batch
        if self.current_batch and self.current_batch.batch_id == batch_id:
            self.current_batch.status = BatchStatus.COMPLETE
            self.completed_batches.append(self.current_batch)
            self.current_batch = None

    # =========================================================================
    # STATUS AND PROGRESS
    # =========================================================================

    def skip_step(self, step_id: str) -> None:
        """Skip a step and re-evaluate dependents.

        A skipped step is treated as complete for dependency resolution,
        allowing dependent steps to proceed.
        """
        item = self.get_build_item(step_id)
        if item.status in (StepStatus.REVIEWED, StepStatus.SKIPPED):
            return  # Already done

        # If builder is working on this step, free it
        if item.status == StepStatus.IN_PROGRESS and self.current_step_id == step_id:
            self.builder_busy = False
            self.current_step_id = None

        item.status = StepStatus.SKIPPED

    def all_complete(self) -> bool:
        """Check if all steps are complete (reviewed or skipped)."""
        return all(
            item.status in (StepStatus.REVIEWED, StepStatus.SKIPPED) for item in self.build_queue
        )

    def get_progress(self) -> dict[str, int | float]:
        """Get progress summary."""
        total = len(self.build_queue)
        pending = sum(1 for i in self.build_queue if i.status == StepStatus.PENDING)
        in_progress = sum(1 for i in self.build_queue if i.status == StepStatus.IN_PROGRESS)
        committed = sum(1 for i in self.build_queue if i.status == StepStatus.COMMITTED)
        ci_passed = sum(1 for i in self.build_queue if i.status == StepStatus.CI_PASSED)
        reviewed = sum(1 for i in self.build_queue if i.status == StepStatus.REVIEWED)
        failed = sum(1 for i in self.build_queue if i.status == StepStatus.CI_FAILED)
        skipped = sum(1 for i in self.build_queue if i.status == StepStatus.SKIPPED)

        complete = reviewed + skipped
        return {
            "total": total,
            "pending": pending,
            "in_progress": in_progress,
            "committed": committed,
            "ci_passed": ci_passed,
            "reviewed": reviewed,
            "failed": failed,
            "skipped": skipped,
            "complete_percent": (complete / total * 100) if total > 0 else 0,
        }

    def get_state(self) -> SchedulerState:
        """Get current scheduler state."""
        return SchedulerState(
            build_queue_size=len(self.build_queue),
            review_queue_size=len(self.review_queue),
            pending_builds=sum(1 for i in self.build_queue if i.status == StepStatus.PENDING),
            pending_reviews=sum(1 for i in self.review_queue if i.status == ReviewStatus.PENDING),
            batched_reviews=sum(1 for i in self.review_queue if i.status == ReviewStatus.BATCHED),
            builder_busy=self.builder_busy,
            current_step=self.current_step_id,
            current_batch=self.current_batch.batch_id if self.current_batch else None,
        )

    def get_blocked_steps(self) -> list[tuple[str, list[str]]]:
        """Get steps that are blocked and what they're waiting for."""
        blocked = []
        for item in self.build_queue:
            if item.status != StepStatus.PENDING:
                continue

            missing_deps = [
                dep
                for dep in item.dependencies
                if self.get_step_status(dep) not in (StepStatus.REVIEWED, StepStatus.SKIPPED)
            ]

            if missing_deps:
                blocked.append((item.step_id, missing_deps))

        return blocked

    def get_step_timeline(self, step_id: str) -> dict[str, Any]:
        """Get timing information for a step."""
        build_item = self.get_build_item(step_id)

        timeline = {
            "step_id": step_id,
            "status": build_item.status.value,
            "assigned_at": build_item.assigned_at,
            "committed_at": build_item.committed_at,
        }

        try:
            review_item = self.get_review_item(step_id)
            timeline["queued_for_review_at"] = review_item.queued_at
            timeline["batch_id"] = review_item.batch_id
        except SchedulerError:
            pass

        return timeline
