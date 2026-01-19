"""
VDD Work Scheduler - Queue structures and scheduling algorithm.

This module defines the data structures and logic for managing build and review
queues, CI/CD integration, and adversary batching.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List, Literal, Any


# =============================================================================
# QUEUE STRUCTURES
# =============================================================================

@dataclass
class BuildQueueItem:
    step_id: str
    component: str
    dependencies: List[str]  # Step IDs that must complete review first
    status: Literal["pending", "in_progress", "committed", "ci_passed", "reviewed"]
    assigned_at: Optional[datetime]
    commit_hash: Optional[str]
    ci_results: Optional["CIResults"]  # Results from hooks/runners


@dataclass
class ReviewQueueItem:
    step_id: str
    commit_hash: str
    queued_at: datetime
    status: Literal["pending", "batched", "in_progress", "complete"]
    ci_results: "CIResults"  # Must have CI results before review
    findings: Optional["AdversaryFindings"]
    batch_id: Optional[str]  # If part of a batch


@dataclass
class ReviewBatch:
    """Batch of steps to review together for cost efficiency"""
    batch_id: str
    step_ids: List[str]
    created_at: datetime
    status: Literal["accumulating", "ready", "in_progress", "complete"]
    combined_context: Optional[str]  # Merged context for batch review


# =============================================================================
# CI/CD RESULTS
# =============================================================================

@dataclass
class CIResults:
    """Results from commit hooks and test runners"""
    commit_hash: str
    timestamp: datetime

    # Pre-commit hook results
    lint_passed: bool
    type_check_passed: bool
    format_passed: bool
    pre_commit_errors: List[str]

    # Post-commit runner results
    unit_tests: "TestResults"
    integration_tests: "TestResults"
    security_scan: Optional["SecurityResults"]

    # Coverage
    coverage_overall: float
    coverage_new_code: float
    coverage_diff: float  # vs previous commit

    # Overall status
    all_blocking_passed: bool


@dataclass
class PreCommitResults:
    passed: bool
    blocking_failure: Optional[str]
    results: dict


# =============================================================================
# CI MANAGER
# =============================================================================

class CIManager:
    """Manages CI/CD hooks and collects results"""

    def __init__(self, ci_config: "CIConfig"):
        self.config = ci_config
        self.hook_timeout = 30  # seconds for pre-commit
        self.runner_timeout = 600  # seconds for post-commit

    async def run_pre_commit_hooks(self, commit_hash: str) -> PreCommitResults:
        """Run pre-commit hooks; reject commit if any blocking hook fails"""
        results = {}

        for hook in self.config.pre_commit_hooks:
            try:
                result = await self._run_hook(hook, commit_hash, self.hook_timeout)
                results[hook.name] = result

                if hook.blocking and not result.passed:
                    return PreCommitResults(
                        passed=False,
                        blocking_failure=hook.name,
                        results=results
                    )
            except TimeoutError:
                if hook.blocking:
                    return PreCommitResults(
                        passed=False,
                        blocking_failure=f"{hook.name} (timeout)",
                        results=results
                    )

        return PreCommitResults(passed=True, blocking_failure=None, results=results)

    async def run_post_commit_runners(self, commit_hash: str) -> CIResults:
        """Run post-commit runners and collect all results"""
        results = CIResults(commit_hash=commit_hash, timestamp=datetime.now())

        # Run all runners (can parallelize non-dependent ones)
        for runner in self.config.post_commit_runners:
            try:
                output = await self._run_runner(runner, commit_hash, self.runner_timeout)
                self._parse_runner_output(results, runner.name, output)
            except TimeoutError:
                results.all_blocking_passed = False
                # Continue to collect other results

        # Check coverage requirements
        if self.config.coverage_requirements:
            results.all_blocking_passed &= self._check_coverage(results)

        return results

    def _check_coverage(self, results: CIResults) -> bool:
        """Verify coverage meets requirements"""
        req = self.config.coverage_requirements

        if results.coverage_overall < req.minimum_overall:
            return False
        if results.coverage_new_code < req.minimum_new_code:
            return False
        if req.fail_on_decrease and results.coverage_diff < 0:
            return False

        return True

    async def _run_hook(self, hook, commit_hash: str, timeout: int):
        """Execute a pre-commit hook"""
        # Implementation placeholder
        pass

    async def _run_runner(self, runner, commit_hash: str, timeout: int):
        """Execute a post-commit runner"""
        # Implementation placeholder
        pass

    def _parse_runner_output(self, results: CIResults, name: str, output: Any):
        """Parse runner output into results structure"""
        # Implementation placeholder
        pass


# =============================================================================
# WORK SCHEDULER
# =============================================================================

class WorkScheduler:
    def __init__(self, build_plan: "BuildPlan", ci_config: "CIConfig"):
        self.plan = build_plan
        self.build_queue: List[BuildQueueItem] = []
        self.review_queue: List[ReviewQueueItem] = []
        self.builder_busy = False
        self.ci_manager = CIManager(ci_config)
        self.batcher = AdversaryBatcher(build_plan)

    async def on_commit(self, step_id: str, commit_hash: str):
        """Called when Builder commits a step"""
        # Run pre-commit hooks
        pre_results = await self.ci_manager.run_pre_commit_hooks(commit_hash)

        if not pre_results.passed:
            # Reject commit, notify Builder via feedback
            await self._handle_pre_commit_failure(step_id, pre_results)
            return

        # Update build queue
        item = self.get_build_item(step_id)
        item.status = "committed"
        item.commit_hash = commit_hash

        # Run post-commit runners (async)
        ci_results = await self.ci_manager.run_post_commit_runners(commit_hash)
        item.ci_results = ci_results

        if ci_results.all_blocking_passed:
            item.status = "ci_passed"
            # Add to review queue with CI results
            self.review_queue.append(ReviewQueueItem(
                step_id=step_id,
                commit_hash=commit_hash,
                queued_at=datetime.now(),
                status="pending",
                ci_results=ci_results,
                findings=None,
                batch_id=None
            ))
        else:
            # CI failed - generate feedback, don't queue for review
            await self._handle_ci_failure(step_id, ci_results)

        self.builder_busy = False

    async def process_review_queue(self):
        """Process items in review queue, with batching"""
        for item in self.review_queue:
            if item.status != "pending":
                continue

            if self.batcher.should_batch(item):
                batch = self.batcher.add_to_batch(item)
                item.status = "batched"

                if batch:
                    await self._process_batch(batch)
            else:
                await self._process_immediate(item)

        # Check for batch timeout
        timeout_batch = self.batcher.check_timeout()
        if timeout_batch:
            await self._process_batch(timeout_batch)

    async def _process_batch(self, batch: ReviewBatch):
        """Process a batch of reviews with single Adversary call"""
        items = [self.get_review_item(sid) for sid in batch.step_ids]
        context = self.batcher.prepare_batch_context(batch, items)

        # Single Adversary call for all items in batch
        adversary = CodeAdversaryAgent(model="claude-opus")
        batch_findings = await adversary.evaluate_batch(context)

        # Distribute findings to individual items
        for step_id, findings in batch_findings.items():
            item = self.get_review_item(step_id)
            item.findings = findings
            item.status = "complete"
            await self._process_findings(step_id, findings)

    def get_eligible_step(self) -> Optional[BuildQueueItem]:
        """Find next step the Builder can work on"""
        for item in self.build_queue:
            if item.status != "pending":
                continue

            # Check all dependencies are reviewed
            deps_satisfied = all(
                self.get_step_status(dep) == "reviewed"
                for dep in item.dependencies
            )

            if deps_satisfied:
                return item

        return None

    def on_review_complete(self, step_id: str, findings: "AdversaryFindings"):
        """Called when Adversary completes review"""
        # Update review queue
        review_item = self.get_review_item(step_id)
        review_item.status = "complete"
        review_item.findings = findings

        # Update build queue
        build_item = self.get_build_item(step_id)
        build_item.status = "reviewed"

        # Findings become feedback for subsequent steps
        # (handled by Spec Manager)

    def all_complete(self) -> bool:
        """Check if all steps are complete"""
        return all(item.status == "reviewed" for item in self.build_queue)

    def get_build_item(self, step_id: str) -> BuildQueueItem:
        """Get build queue item by step ID"""
        for item in self.build_queue:
            if item.step_id == step_id:
                return item
        raise ValueError(f"Step {step_id} not found in build queue")

    def get_review_item(self, step_id: str) -> ReviewQueueItem:
        """Get review queue item by step ID"""
        for item in self.review_queue:
            if item.step_id == step_id:
                return item
        raise ValueError(f"Step {step_id} not found in review queue")

    def get_step_status(self, step_id: str) -> str:
        """Get status of a step"""
        return self.get_build_item(step_id).status

    def get_next_review(self) -> Optional[ReviewQueueItem]:
        """Get next item ready for review"""
        for item in self.review_queue:
            if item.status == "pending":
                return item
        return None

    async def _handle_pre_commit_failure(self, step_id: str, results: PreCommitResults):
        """Handle pre-commit hook failure"""
        # Implementation placeholder
        pass

    async def _handle_ci_failure(self, step_id: str, results: CIResults):
        """Handle CI failure"""
        # Implementation placeholder
        pass

    async def _process_immediate(self, item: ReviewQueueItem):
        """Process a single review item immediately"""
        # Implementation placeholder
        pass

    async def _process_findings(self, step_id: str, findings: Any):
        """Process findings from adversary"""
        # Implementation placeholder
        pass


@dataclass
class BatchingConfig:
    """Configuration for adversary review batching"""
    # Core parameters
    max_batch_size: int = 3          # Conservative: start small
    batch_timeout_seconds: int = 300  # 5 minutes before forcing batch
    min_batch_for_savings: int = 2    # Need at least 2 items to batch

    # Bypass conditions
    critical_path_bypass: bool = True   # Don't batch if blocking dependencies
    high_complexity_bypass: bool = True # Don't batch steps with >500 LOC
    different_component_bypass: bool = False  # Can batch across components

    # Context limits
    max_batch_context_tokens: int = 150000  # Leave headroom in 200K context


class AdversaryBatcher:
    """Manages batching of adversary reviews for cost efficiency"""

    def __init__(self, build_plan: "BuildPlan", config: Optional[BatchingConfig] = None):
        self.build_plan = build_plan
        self.config = config or BatchingConfig()
        self.current_batch: Optional[ReviewBatch] = None
        self.build_queue: List[BuildQueueItem] = []  # Reference to build queue

    def should_batch(self, item: ReviewQueueItem) -> bool:
        """Determine if item should be batched based on configured rules"""
        # Bypass: Don't batch if blocking other steps
        if self.config.critical_path_bypass:
            if self._has_waiting_dependents(item.step_id):
                return False  # Process immediately to unblock Builder

        # Bypass: Don't batch complex steps
        if self.config.high_complexity_bypass:
            if self._estimate_complexity(item) > 500:  # LOC threshold
                return False  # Complex steps get individual attention

        # Check if batching would exceed context limits
        if self.current_batch:
            projected_tokens = self._estimate_batch_tokens(
                self.current_batch.step_ids + [item.step_id]
            )
            if projected_tokens > self.config.max_batch_context_tokens:
                return False  # Would overflow, process current batch first

        # Check if batch is full
        if self.current_batch:
            if len(self.current_batch.step_ids) >= self.config.max_batch_size:
                return False  # Batch full

        return True  # Add to batch

    def _has_waiting_dependents(self, step_id: str) -> bool:
        """Check if other steps are blocked waiting for this review"""
        for item in self.build_queue:
            if item.status == "pending" and step_id in item.dependencies:
                return True
        return False

    def _estimate_complexity(self, item: ReviewQueueItem) -> int:
        """Estimate lines of code changed in this step"""
        # Would parse diff from ci_results
        return 100  # Placeholder

    def _estimate_batch_tokens(self, step_ids: List[str]) -> int:
        """Estimate total tokens for batched review"""
        # Base: system prompt + canonical spec
        base_tokens = 20000
        # Per-step: code diff + ci results + builder spec section
        per_step_tokens = 5000
        return base_tokens + (len(step_ids) * per_step_tokens)

    def add_to_batch(self, item: ReviewQueueItem) -> Optional[ReviewBatch]:
        """Add item to batch, return batch if ready to process"""
        if self.current_batch is None:
            self.current_batch = ReviewBatch(
                batch_id=f"batch-{datetime.now().isoformat()}",
                step_ids=[item.step_id],
                created_at=datetime.now(),
                status="accumulating",
                combined_context=None
            )
        else:
            self.current_batch.step_ids.append(item.step_id)

        # Check if batch is ready
        if len(self.current_batch.step_ids) >= self.config.max_batch_size:
            batch = self.current_batch
            batch.status = "ready"
            self.current_batch = None
            return batch

        return None

    def check_timeout(self) -> Optional[ReviewBatch]:
        """Check if current batch has timed out"""
        if self.current_batch is None:
            return None

        elapsed = (datetime.now() - self.current_batch.created_at).total_seconds()
        if elapsed >= self.config.batch_timeout_seconds:
            if len(self.current_batch.step_ids) >= self.config.min_batch_for_savings:
                batch = self.current_batch
                batch.status = "ready"
                self.current_batch = None
                return batch

        return None

    def prepare_batch_context(self, batch: ReviewBatch, items: List[ReviewQueueItem]) -> str:
        """Prepare combined context for batch review"""
        context_parts = []

        # Shared canonical spec (included once)
        context_parts.append("# Canonical Specification\n[CANONICAL_SPEC]")

        # Per-step sections
        for item in items:
            context_parts.append(f"\n## Step: {item.step_id}\n")
            context_parts.append(f"### Code Diff\n[DIFF_{item.step_id}]")
            context_parts.append(f"### CI Results\n[CI_{item.step_id}]")
            context_parts.append(f"### Builder Spec Section\n[BUILDER_SPEC_{item.step_id}]")

        batch.combined_context = "\n".join(context_parts)
        return batch.combined_context


# Placeholder classes for type hints
class BuildPlan:
    pass

class CIConfig:
    pre_commit_hooks: List[Any]
    post_commit_runners: List[Any]
    coverage_requirements: Any

class AdversaryFindings:
    pass

class CodeAdversaryAgent:
    def __init__(self, model: str):
        self.model = model

    async def evaluate_batch(self, context: str) -> dict:
        pass

class TestResults:
    pass

class SecurityResults:
    pass
