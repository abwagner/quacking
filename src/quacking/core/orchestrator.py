"""
VDD Orchestrator - Core orchestration loop for Quacking VDD Framework.

The orchestrator coordinates all agents and manages the build process:
1. Planning Phase: Create build plan and derive builder spec
2. Build Loop: Iterate through steps with Builder and Reviewer reviews
3. Feedback Loop: Process findings and update specifications
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from quacking.agents.base import AgentError, AgentMetrics, set_transcript_dir
from quacking.agents.builder import BuilderAgent, FileChange
from quacking.agents.code_reviewer import CodeReviewerAgent
from quacking.agents.planning import PlanningAgent, PlanningResult
from quacking.agents.prompts import load_role_prompt
from quacking.agents.runtime import AgentDefinition, AgentRuntime
from quacking.agents.spec_manager import SpecManagerAgent
from quacking.agents.spec_reviewer import SpecReviewerAgent
from quacking.core.batch_api import BatchAPIClient
from quacking.core.ci_manager import CIManager
from quacking.core.config import QuackingConfig, get_model_max_output_tokens
from quacking.core.context_manager import ContextManager
from quacking.core.decomposition import DecompositionPlan
from quacking.core.escalation_handler import EscalationHandler
from quacking.core.git_manager import GitManager
from quacking.core.history_manager import HistoryManager
from quacking.core.logging import get_logger
from quacking.core.models import (
    BuildPlan,
    BuildQueueItem,
    CIResults,
    EscalationOption,
    EscalationType,
    EscalationUrgency,
    Finding,
    HistoryNodeType,
    ProjectMetrics,
    ReviewQueueItem,
    StepStatus,
)
from quacking.core.persistence import PersistentOrchestrator, WALEntry
from quacking.core.work_scheduler import SchedulerError, WorkScheduler
from quacking.core.work_tracker import PlaneWorkTracker, TrackerEvent
from quacking.tracking.database import TrackingDatabase
from quacking.tracking.metrics import MetricsTracker


class OrchestratorError(Exception):
    """Raised when orchestration fails."""

    pass


@dataclass
class OrchestratorState:
    """Current state of the orchestrator."""

    phase: str  # "idle", "planning", "building", "reviewing", "paused", "complete"
    current_step: str | None
    steps_completed: int
    steps_total: int
    pending_escalations: int
    builder_busy: bool


@dataclass
class ProjectResult:
    """Result of a complete project run."""

    status: str  # "complete", "failed", "paused"
    metrics: ProjectMetrics
    history: dict[str, Any]
    findings: list[Finding]
    warnings: list[str] = field(default_factory=list)


class VDDOrchestrator:
    """
    Main orchestrator for Verification-Driven Development.

    Coordinates:
    - Planning Agent: Creates build plan and derives builder spec
    - Builder Agent: Implements features step by step
    - Spec Reviewer: Evaluates proposed spec changes
    - Code Reviewer: Reviews implementations
    - Spec Manager: Generates feedback documents

    Manages:
    - Work queues and scheduling
    - CI/CD integration
    - Context isolation
    - Process history
    - Escalations
    """

    def __init__(
        self,
        config: QuackingConfig,
        project_name: str | None = None,
        on_escalation: Callable[..., Any] | None = None,
        on_step_complete: Callable[..., Any] | None = None,
    ):
        """
        Initialize the orchestrator.

        Args:
            config: Quacking configuration
            project_name: Human-readable project name (used for tracking)
            on_escalation: Callback when escalation is created
            on_step_complete: Callback when a step completes
        """
        self.config = config
        self.project_name = project_name or config.project_id
        # Normalize project name for folder (lowercase, replace spaces with dashes)
        self.project_id = self.project_name.lower().replace(" ", "-")

        # Paths - project repo and its .quacking data directory
        self.orch_repo = config.orchestrator_repo  # Keep for backwards compat
        self.proj_repo = config.project_repo
        self.quacking_data_dir = self.proj_repo / ".quacking"  # Project-specific data

        # Ensure directories exist
        self.proj_repo.mkdir(parents=True, exist_ok=True)
        self.quacking_data_dir.mkdir(parents=True, exist_ok=True)

        # Initialize per-invocation transcript logging
        transcript_dir = self.quacking_data_dir / "transcripts"
        set_transcript_dir(transcript_dir)

        # Initialize tracking database (per-project, stored in project's .quacking/)
        db_path = self.quacking_data_dir / "quacking.db"
        self.tracking_db = TrackingDatabase(db_path)

        # Get or create project in database by NAME (not ID)
        # This ensures same project name always references same data
        self.db_project_id = self.tracking_db.get_or_create_project_by_name(
            name=self.project_name,
        )

        # Initialize metrics tracker
        self.metrics_tracker = MetricsTracker(self.tracking_db, self.db_project_id)

        # Initialize project repo (creates and git inits if needed)
        self.git_mgr = GitManager.init_repo(self.proj_repo)

        # Core managers - all use project's .quacking directory
        self.context_mgr = ContextManager(
            self.project_id, self.quacking_data_dir, self.proj_repo, verify_isolation=False
        )
        self.history_mgr = HistoryManager(self.quacking_data_dir, self.project_id)
        self.ci_mgr = CIManager(self.proj_repo)
        self.work_tracker: PlaneWorkTracker | None = None
        if config.plane.enabled:
            self.work_tracker = PlaneWorkTracker(
                self.quacking_data_dir / "plane-outbox.db", config.plane.base_url,
                config.plane.workspace, config.plane.project_id, config.plane.api_key,
            )
        self.escalation_handler = EscalationHandler(
            self.quacking_data_dir / "escalations", on_created=self._track_escalation
        )

        # WAL persistence for crash recovery
        self.persistence = PersistentOrchestrator(self.quacking_data_dir)
        self._logger = get_logger(__name__)

        # Scheduler (initialized after planning)
        self.scheduler: WorkScheduler | None = None

        # Build plan (set after planning)
        self.build_plan: BuildPlan | None = None

        # Decomposition plan (set if project is decomposed)
        self._decomposition_plan: DecompositionPlan | None = None

        # Agents (initialized on demand)
        self._planning_agent: PlanningAgent | None = None
        self._builder_agent: BuilderAgent | None = None
        self._cc_builder_agent: Any = None
        self._spec_reviewer: SpecReviewerAgent | None = None
        self._code_reviewer: CodeReviewerAgent | None = None
        self._spec_manager: SpecManagerAgent | None = None

        # Callbacks
        self.on_escalation = on_escalation
        self.on_step_complete = on_step_complete
        self.on_rate_limit: Callable[[dict[str, Any]], None] | None = None

        # Track which escalation IDs have already been applied
        self._applied_escalation_ids: set[str] = set()

        # Batch API support (50% cost savings)
        self.use_batch_api = config.use_batch_api
        if config.runtime.provider != "anthropic":
            self.use_batch_api = False
        self._batch_client: BatchAPIClient | None = None
        if self.use_batch_api:
            self._batch_client = BatchAPIClient(
                api_key=config.anthropic_api_key,
                storage_dir=self.quacking_data_dir / "batches",
            )

        # Track pending batch requests: custom_id -> (step_id, agent_type, context)
        self._pending_batch_requests: dict[str, tuple[str, str, Any]] = {}
        self._current_batch_id: str | None = None

        # State
        self._phase = "idle"
        self._paused = False
        self._aborted = False

        # Activity tracking for GUI
        self.current_step_id: str | None = None
        self.current_activity: str | None = None
        self.current_sub_tasks: list[dict[str, Any]] = []
        self._on_progress: Callable[[str], None] | None = None

        # Metrics (in-memory, also persisted to DB)
        self.metrics = ProjectMetrics(
            project_id=self.project_id,
            started_at=datetime.now(),
        )

    def _handle_rate_limit(self, info: dict[str, Any]) -> None:
        """Called when any agent hits a rate limit. Broadcasts to GUI."""
        self._logger.warning("rate_limit_hit_orchestrator", **info)
        if self.on_rate_limit:
            self.on_rate_limit(info)

    def abort(self) -> None:
        """Abort the current orchestration.

        Sets the abort flag which the build loop checks on each tick.
        The orchestration will stop at the next safe point.
        """
        self._aborted = True
        self._phase = "aborted"
        self._logger.info("orchestration_aborted")

    def skip_step(self, step_id: str) -> None:
        """Skip a specific step.

        Delegates to the scheduler which marks the step as SKIPPED
        and re-evaluates dependent steps.
        """
        if self.scheduler is None:
            raise OrchestratorError("Scheduler not initialized")
        self.scheduler.skip_step(step_id)
        self._logger.info("step_skipped", step_id=step_id)

    # =========================================================================
    # AGENT PROPERTIES (lazy initialization)
    # =========================================================================

    def _track_escalation(self, escalation: Any) -> None:
        """Queue external human visibility without giving agents Plane access."""
        if self.work_tracker is None:
            return
        self.work_tracker.enqueue(
            TrackerEvent(
                key=f"escalation:{escalation.id}", title=f"Quacking escalation {escalation.id}",
                description=f"## Question\n{escalation.question}\n\n## Context\n{escalation.context}",
            )
        )

    def _runtime_for(self, role: str) -> tuple[AgentRuntime | None, AgentDefinition | None]:
        """Build the selected invocation runtime and a role definition."""
        if self.config.runtime.provider == "anthropic":
            return None, None
        if self.config.runtime.provider == "claude_print":
            from quacking.agents.claude_print import ClaudePrintRuntime

            runtime = ClaudePrintRuntime(
                executable=self.config.runtime.claude_executable,
                default_timeout_seconds=self.config.runtime.timeout_seconds,
            )
            return runtime, AgentDefinition(role=role, prompt_id=role)
        if self.config.runtime.provider == "openai":
            from quacking.agents.openai_runtime import OpenAIAgentsRuntime

            runtime = OpenAIAgentsRuntime(
                api_key=self.config.runtime.openai_api_key,
                base_url=self.config.runtime.openai_base_url,
                timeout_seconds=self.config.runtime.timeout_seconds,
            )
            return runtime, AgentDefinition(role=role, prompt_id=role)
        if self.config.runtime.provider == "umans":
            from quacking.agents.openai_runtime import OpenAICompatibleRuntime

            runtime = OpenAICompatibleRuntime(
                api_key=self.config.runtime.umans_api_key,
                base_url=self.config.runtime.umans_base_url,
                timeout_seconds=self.config.runtime.timeout_seconds,
            )
            return runtime, AgentDefinition(role=role, prompt_id=role)
        raise OrchestratorError(
            f"Runtime provider '{self.config.runtime.provider}' is not implemented yet"
        )

    @property
    def planning_agent(self) -> PlanningAgent:
        if self._planning_agent is None:
            runtime, definition = self._runtime_for("planning")
            self._planning_agent = PlanningAgent(
                model=self.config.models.planning,
                api_key=self.config.anthropic_api_key,
                max_tokens=self.config.planning.max_tokens,
                temperature=self.config.planning.temperature,
                batch_client=self._batch_client,
                use_batch_api=self.use_batch_api,
                use_cc_sdk_transport=self.config.cc_sdk_transport,
                runtime=runtime,
                definition=definition,
                system_prompt=load_role_prompt("planning"),
            )
            self._planning_agent._on_rate_limit = self._handle_rate_limit
        return self._planning_agent

    @property
    def builder_agent(self) -> BuilderAgent:
        if self._builder_agent is None:
            runtime, definition = self._runtime_for("builder")
            max_tokens = self.config.builder.max_tokens_per_step
            if max_tokens is None:
                max_tokens = get_model_max_output_tokens(self.config.models.builder)
            self._builder_agent = BuilderAgent(
                model=self.config.models.builder,
                api_key=self.config.anthropic_api_key,
                max_tokens=max_tokens,
                temperature=self.config.builder.temperature,
                batch_client=self._batch_client,
                use_batch_api=self.use_batch_api,
                analysis_model=self.config.models.analysis,
                analysis_max_tokens=min(
                    4096, get_model_max_output_tokens(self.config.models.analysis)
                ),
                use_cc_sdk_transport=self.config.cc_sdk_transport,
                runtime=runtime,
                definition=definition,
                system_prompt=load_role_prompt("builder"),
            )
            self._builder_agent._on_rate_limit = self._handle_rate_limit
        return self._builder_agent

    @property
    def cc_builder_agent(self) -> Any:
        """Lazy-init Claude Code builder agent (SDK-based)."""
        if self._cc_builder_agent is None:
            from quacking.agents.cc_builder import CCBuilderAgent

            self._cc_builder_agent = CCBuilderAgent(
                config=self.config, cc_config=self.config.cc_builder
            )
        return self._cc_builder_agent

    @property
    def active_builder(self) -> Any:
        """Return the active builder agent (CC or standard based on config)."""
        if self.config.runtime.provider == "anthropic" and self.config.cc_builder.enabled:
            return self.cc_builder_agent
        return self.builder_agent

    @property
    def spec_reviewer(self) -> SpecReviewerAgent:
        # Always create fresh instance (ephemeral)
        runtime, definition = self._runtime_for("spec_reviewer")
        agent = SpecReviewerAgent(
            model=self.config.models.reviewer,
            api_key=self.config.anthropic_api_key,
            temperature=self.config.reviewer.temperature,
            max_tokens=16384,
            batch_client=self._batch_client,
            use_batch_api=self.use_batch_api,
            use_cc_sdk_transport=self.config.cc_sdk_transport,
            runtime=runtime,
            definition=definition,
            system_prompt=load_role_prompt("spec_reviewer"),
        )
        agent._on_rate_limit = self._handle_rate_limit
        return agent

    @property
    def code_reviewer(self) -> CodeReviewerAgent:
        # Always create fresh instance (ephemeral)
        runtime, definition = self._runtime_for("code_reviewer")
        agent = CodeReviewerAgent(
            model=self.config.models.reviewer,
            api_key=self.config.anthropic_api_key,
            temperature=self.config.reviewer.temperature,
            max_tokens=16384,
            batch_client=self._batch_client,
            use_batch_api=self.use_batch_api,
            use_cc_sdk_transport=self.config.cc_sdk_transport,
            runtime=runtime,
            definition=definition,
            system_prompt=load_role_prompt("code_reviewer"),
        )
        agent._on_rate_limit = self._handle_rate_limit
        return agent

    @property
    def spec_manager(self) -> SpecManagerAgent:
        if self._spec_manager is None:
            runtime, definition = self._runtime_for("spec_manager")
            self._spec_manager = SpecManagerAgent(
                model=self.config.models.spec_manager,
                api_key=self.config.anthropic_api_key,
                batch_client=self._batch_client,
                use_batch_api=self.use_batch_api,
                use_cc_sdk_transport=self.config.cc_sdk_transport,
                runtime=runtime,
                definition=definition,
                system_prompt=load_role_prompt("spec_manager"),
            )
            self._spec_manager._on_rate_limit = self._handle_rate_limit
        return self._spec_manager

    # =========================================================================
    # ACTIVITY TRACKING (for GUI progress display)
    # =========================================================================

    def _persist_activity(self) -> None:
        """Persist current activity state to a file for crash recovery."""
        activity_file = self.quacking_data_dir / "current_activity.json"
        try:
            import json

            activity_file.write_text(
                json.dumps(
                    {
                        "step_id": self.current_step_id,
                        "activity": self.current_activity,
                        "sub_tasks": self.current_sub_tasks,
                        "updated_at": datetime.now().isoformat(),
                    }
                )
            )
        except Exception as e:
            self._logger.warning("activity_persist_failed", error=str(e))

    def _clear_activity(self) -> None:
        """Clear activity tracking (when step completes or fails)."""
        self.current_step_id = None
        self.current_activity = None
        self.current_sub_tasks = []
        # Remove activity file
        activity_file = self.quacking_data_dir / "current_activity.json"
        if activity_file.exists():
            activity_file.unlink()

    def _restore_activity(self) -> None:
        """Restore activity state from file (called on resume)."""
        activity_file = self.quacking_data_dir / "current_activity.json"
        if activity_file.exists():
            try:
                import json

                data = json.loads(activity_file.read_text())
                self.current_step_id = data.get("step_id")
                self.current_activity = data.get("activity", "Recovering...")
                self.current_sub_tasks = data.get("sub_tasks", [])
                self._logger.info(
                    "activity_restored",
                    step_id=self.current_step_id,
                    activity=self.current_activity,
                )
            except Exception as e:
                self._logger.warning("activity_restore_failed", error=str(e))

    # =========================================================================
    # MAIN ORCHESTRATION
    # =========================================================================

    async def run_project(
        self, canonical_spec: str, on_progress: Callable[[str], None] | None = None
    ) -> ProjectResult:
        """
        Run the complete VDD process for a project.

        Args:
            canonical_spec: The canonical specification content
            on_progress: Optional callback for progress messages

        Returns:
            ProjectResult with status, metrics, and findings
        """
        self._on_progress = on_progress

        def log(msg: str) -> None:
            if self._on_progress:
                self._on_progress(msg)

        self._log = log  # Store for use in other methods
        self._phase = "planning"
        self.metrics.started_at = datetime.now()

        try:
            # Phase 1: Planning
            log("Starting planning phase...")
            plan_result = await self._run_planning(canonical_spec)
            self.build_plan = plan_result.build_plan
            self.metrics.total_steps = len(self.build_plan.steps)

            log(f"Planning complete: {len(self.build_plan.steps)} steps created")
            for step in self.build_plan.steps:
                deps = f" (depends on: {', '.join(step.dependencies)})" if step.dependencies else ""
                log(f"  - {step.step_id}: {step.description[:50]}...{deps}")

            # Phase 1.5: Plan Review
            self._phase = "plan_review"
            log("Reviewing plan...")
            plan_result = await self._review_plan(plan_result, canonical_spec)
            # Plan may have been revised — update build plan and scheduler
            if plan_result.build_plan is not self.build_plan:
                self.build_plan = plan_result.build_plan
                self.metrics.total_steps = len(self.build_plan.steps)
                # Re-save and re-initialize scheduler with revised plan
                build_plan_path = self._get_project_dir() / "build_plan.json"
                self.build_plan.save(build_plan_path)
                self.scheduler = WorkScheduler(
                    self.build_plan,
                    self.config.batching,
                )
                self.context_mgr.save_builder_spec(plan_result.builder_spec)
                log(f"Plan revised: now {len(self.build_plan.steps)} steps")

            # Check for project decomposition
            if self.config.decomposition_enabled and plan_result.decomposition_data:
                from quacking.core.decomposition import parse_decomposition

                decomp_plan = parse_decomposition(
                    {
                        "decomposition": plan_result.decomposition_data,
                        "build_plan": plan_result.build_plan.to_dict(),
                    },
                    threshold=self.config.decomposition_threshold,
                )
                if decomp_plan and decomp_plan.is_decomposed:
                    log(
                        f"Project decomposed into {len(decomp_plan.sub_projects)} "
                        f"sub-projects: {[sp.name for sp in decomp_plan.sub_projects]}"
                    )
                    self._decomposition_plan = decomp_plan

            # Phase 2: Build Loop
            self._phase = "building"
            log("Entering build loop...")
            tick_count = 0
            consecutive_errors = 0
            max_consecutive_errors = 3

            if self.scheduler is None:
                raise OrchestratorError("Scheduler not initialized")
            while not self.scheduler.all_complete():
                if self._aborted:
                    raise OrchestratorError("Orchestration aborted by user")

                if self._paused:
                    self._phase = "paused"
                    await asyncio.sleep(1)
                    continue

                tick_count += 1
                # Log every 300 ticks (~30 seconds since tick sleeps 0.1s)
                if tick_count % 300 == 1:
                    progress = self.scheduler.get_progress()
                    log(f"Progress: {progress['reviewed']}/{progress['total']} steps complete")

                try:
                    await self._tick()
                    consecutive_errors = 0
                except AgentError as e:
                    consecutive_errors += 1
                    log(f"Agent error (attempt {consecutive_errors}/{max_consecutive_errors}): {e}")
                    if consecutive_errors >= max_consecutive_errors:
                        raise
                    await asyncio.sleep(5)

            # Complete
            self._phase = "complete"
            self.metrics.completed_at = datetime.now()

            # Check for systemic issues
            warnings: list[str] = []
            progress = self.scheduler.get_progress()
            skipped = progress["skipped"]
            reviewed = progress["reviewed"]
            total = progress["total"]

            if skipped > 0 and reviewed == 0:
                warnings.append(
                    f"All {total} steps were skipped — no step passed CI and review. "
                    f"The generated code has not been validated."
                )
                log(f"WARNING: All {total} steps skipped, none passed CI+review")
            elif skipped > 0:
                warnings.append(
                    f"{skipped}/{total} steps were skipped due to CI failures."
                )
                log(f"WARNING: {skipped}/{total} steps skipped")

            return ProjectResult(
                status="complete",
                metrics=self.metrics,
                history=self.history_mgr.export_dag(),
                findings=self._collect_all_findings(),
                warnings=warnings,
            )

        except Exception as e:
            self._phase = "failed"
            raise OrchestratorError(f"Orchestration failed: {e}")

    def _record_agent_metrics(self, metrics: AgentMetrics, step_id: str | None = None) -> None:
        """Record agent metrics to the tracking database."""
        self.metrics_tracker.record(
            agent_type=metrics.agent_type,
            model=metrics.model,
            input_tokens=metrics.input_tokens,
            output_tokens=metrics.output_tokens,
            duration_seconds=metrics.duration_seconds,
            step_id=step_id,
        )

    async def _run_planning(self, canonical_spec: str) -> PlanningResult:
        """Run the Planning Agent to create the build plan."""
        # Save canonical spec
        self.context_mgr.save_canonical_spec(canonical_spec)

        # Prepare formula parameters if configured
        formula_name = self.config.formula.name if self.config.formula else None
        formula_variables = self.config.formula.variables if self.config.formula else None

        # Run planning (with optional formula template)
        plan_result = await self.planning_agent.create_plan(
            canonical_spec,
            project_context={"project_id": self.project_id},
            formula_name=formula_name,
            formula_variables=formula_variables,
            quacking_dir=self.quacking_data_dir,
        )

        # Record metrics to database
        self._record_agent_metrics(plan_result.metrics)

        # Save builder spec
        self.context_mgr.save_builder_spec(plan_result.builder_spec)

        # Save build plan for recovery
        build_plan_path = self._get_project_dir() / "build_plan.json"
        plan_result.build_plan.save(build_plan_path)

        # Initialize scheduler
        self.scheduler = WorkScheduler(
            plan_result.build_plan,
            self.config.batching,
        )

        # Record in history
        self.history_mgr.record_plan_created(
            {"steps": len(plan_result.build_plan.steps)},
            self.context_mgr.get_canonical_spec_hash(),
        )

        # Update in-memory metrics
        self.metrics.total_tokens += (
            plan_result.metrics.input_tokens + plan_result.metrics.output_tokens
        )

        return plan_result

    async def _review_plan(
        self, plan_result: PlanningResult, canonical_spec: str
    ) -> PlanningResult:
        """
        Review the build plan with the code reviewer before building.

        The reviewer evaluates the plan for quality issues (too many steps,
        missing dependencies, scope mismatch, etc.). If issues are found,
        the planner revises and the review loops (max 3 rounds).

        If 3 rounds are exhausted without approval, escalates to human with
        the current plan and all reviewer feedback as separate documents.

        Returns:
            Possibly revised PlanningResult
        """
        import json as json_module

        log = getattr(self, "_log", lambda x: None)
        max_rounds = 3
        all_round_feedback: list[str] = []

        for round_num in range(max_rounds):
            # Build review prompt with plan JSON, builder spec, and canonical spec
            plan_json = json_module.dumps(plan_result.build_plan.to_dict(), indent=2)
            review_prompt = (
                "Review this build plan for a VDD project. Evaluate:\n"
                "1. Are the number of steps appropriate for the spec complexity?\n"
                "2. Are dependencies correctly ordered?\n"
                "3. Does each step map to requirements in the spec?\n"
                "4. Are there redundant or overly granular steps?\n"
                "5. Is the scope correct (not too broad, not too narrow)?\n\n"
                f"## Canonical Specification\n\n{canonical_spec}\n\n"
                f"## Builder Specification\n\n{plan_result.builder_spec}\n\n"
                f"## Build Plan\n\n```json\n{plan_json}\n```\n\n"
                'Respond with JSON: {"verdict": "approve" or "revise", '
                '"issues": ["issue1", ...], "summary": "brief assessment"}'
            )

            # Use code reviewer (Opus) for plan review
            reviewer = self.code_reviewer
            reviewer.set_step_context(None, phase="plan_review", project_id=self.project_id)
            response_text, review_metrics = await reviewer.invoke(review_prompt)
            reviewer.clear_step_context()

            # Record metrics
            self._record_agent_metrics(review_metrics)
            try:
                # Extract JSON from response (may be wrapped in markdown)
                json_start = response_text.find("{")
                json_end = response_text.rfind("}") + 1
                if json_start >= 0 and json_end > json_start:
                    review_data = json_module.loads(response_text[json_start:json_end])
                else:
                    review_data = {"verdict": "approve", "summary": "Could not parse review"}
            except (json_module.JSONDecodeError, ValueError):
                review_data = {"verdict": "approve", "summary": "Could not parse review"}

            verdict = review_data.get("verdict", "approve")
            issues = review_data.get("issues", [])
            summary = review_data.get("summary", "")

            # Track feedback for escalation context
            round_feedback = [f"--- Round {round_num + 1} ---", f"Summary: {summary}"]
            for issue in issues:
                round_feedback.append(f"  - {issue}")
            all_round_feedback.append("\n".join(round_feedback))

            # Record in history
            self.history_mgr.record(
                HistoryNodeType.PLAN_REVIEWED,
                {
                    "round": round_num + 1,
                    "verdict": verdict,
                    "issues": issues,
                    "summary": summary,
                },
            )

            if verdict == "approve":
                log(f"Plan approved by reviewer: {summary}")
                return plan_result

            # Revise the plan
            log(f"Plan review round {round_num + 1}: revision needed - {summary}")
            for issue in issues:
                log(f"  - {issue}")

            plan_result = await self.planning_agent.revise_plan(plan_result, issues, canonical_spec)

            # Update build plan and scheduler
            self.build_plan = plan_result.build_plan
            build_plan_path = self._get_project_dir() / "build_plan.json"
            self.build_plan.save(build_plan_path)
            self.scheduler = WorkScheduler(self.build_plan, self.config.batching)
            self.context_mgr.save_builder_spec(plan_result.builder_spec)

            self._record_agent_metrics(plan_result.metrics)

        # Max rounds exceeded — escalate to human
        log(f"Plan review: max {max_rounds} rounds reached, escalating to human")

        plan_json = json_module.dumps(plan_result.build_plan.to_dict(), indent=2)
        escalation = self.escalation_handler.create_escalation(
            esc_type=EscalationType.REVIEW_ESCALATION,
            urgency=EscalationUrgency.HIGH,
            step_id="plan_review",
            context=(
                f"Plan review failed to reach approval after {max_rounds} rounds. "
                "Human intervention required."
            ),
            question="The build plan has not been approved after 3 review rounds. How should we proceed?",
            options=[
                EscalationOption(
                    "approve", "Approve As-Is", "Approve the current plan and proceed with building"
                ),
                EscalationOption(
                    "revise", "Revise Manually", "Provide manual revisions to the plan"
                ),
                EscalationOption(
                    "abort", "Abort", "Stop the pipeline — plan needs fundamental rework"
                ),
            ],
            recommendation="approve",
            attachments=[
                {"title": "Current Build Plan", "content": plan_json},
                {
                    "title": "Reviewer Feedback (All Rounds)",
                    "content": "\n\n".join(all_round_feedback),
                },
            ],
        )

        log(f"Created plan review escalation: {escalation.id}")
        if self.on_escalation:
            self.on_escalation(escalation)

        return plan_result

    def _get_project_dir(self) -> Path:
        """Get the project's .quacking data directory."""
        self.quacking_data_dir.mkdir(parents=True, exist_ok=True)
        return self.quacking_data_dir

    async def _tick(self) -> None:
        """Single iteration of the orchestration loop."""
        log = getattr(self, "_log", lambda x: None)

        if self.work_tracker is not None:
            try:
                await asyncio.to_thread(self.work_tracker.flush)
            except Exception as error:
                self._logger.warning("plane_tracker_sync_failed", error=str(error))

        # Check for pending escalations
        if self.escalation_handler.has_blocking_escalations():
            self._phase = "paused"
            # Poll for resolution
            self.escalation_handler.poll_for_responses()
            await asyncio.sleep(1)
            return

        # Process resolved escalations for BLOCKED steps (each only once)
        if self.scheduler is not None:
            for esc in self.escalation_handler.get_resolved_escalations():
                if esc.id in self._applied_escalation_ids:
                    continue
                if esc.step_id and esc.type == EscalationType.RESOURCE_LIMIT:
                    item = self.scheduler.get_build_item(esc.step_id)
                    if item and item.status == StepStatus.BLOCKED:
                        self._applied_escalation_ids.add(esc.id)
                        if esc.decision == "retry":
                            log(f"Escalation resolved: retrying {esc.step_id}")
                            item.status = StepStatus.PENDING
                            item.retry_count = 0
                        elif esc.decision == "skip":
                            log(f"Escalation resolved: skipping {esc.step_id}")
                            item.status = StepStatus.SKIPPED
                        elif esc.decision == "abort":
                            log("Escalation resolved: aborting project")
                            self._phase = "complete"
                            return

        # Scheduler should always be initialized before _tick is called
        if self.scheduler is None or self.build_plan is None:
            raise OrchestratorError("Scheduler or build plan not initialized")

        self._phase = "building"

        # Check if Builder can take new work
        if not self.scheduler.builder_busy:
            next_step = self.scheduler.get_eligible_step()
            if next_step:
                log(f"Assigning step to builder: {next_step.step_id}")
                await self._assign_to_builder(next_step)

        # Process review queue
        review_item = self.scheduler.get_next_review()
        if review_item:
            self._phase = "reviewing"
            subtask_label = f"/{review_item.subtask_id}" if review_item.subtask_id else ""
            log(f"Running review for: {review_item.step_id}{subtask_label}")
            await self._run_review(
                review_item.step_id, review_item.commit_hash, review_item.subtask_id
            )

        # Check for batch timeout
        batch = self.scheduler.check_batch_timeout()
        if batch:
            log(f"Processing batch: {batch.batch_id}")
            await self._process_batch(batch)

        # Retry CI-failed steps (with limit)
        max_retries = 3
        for failed_item in self.scheduler.get_failed_steps(max_retries):
            log(
                f"Retrying CI-failed step: {failed_item.step_id} "
                f"(attempt {failed_item.retry_count}/{max_retries})"
            )
            self.scheduler.retry_step(failed_item.step_id)

        # Escalate permanently failed steps
        for failed_item in self.scheduler.get_permanently_failed_steps(max_retries):
            ci_feedback = failed_item.ci_feedback or ""
            is_cascade = ci_feedback.startswith("[CASCADE]")
            actual_retries = min(failed_item.retry_count, max_retries)
            is_same_failure = failed_item.retry_count > max_retries * 2

            if is_cascade:
                reason = (
                    f"Step {failed_item.step_id} has cascading CI failures from "
                    f"earlier broken steps (not from this step's own changes)."
                )
            elif is_same_failure:
                reason = (
                    f"Step {failed_item.step_id} produced the same CI failure on "
                    f"consecutive retries (identical output detected)."
                )
            else:
                reason = (
                    f"Step {failed_item.step_id} has failed CI "
                    f"{actual_retries} times."
                )
            log(f"{reason} Escalating.")
            self.escalation_handler.create_escalation(
                esc_type=EscalationType.RESOURCE_LIMIT,
                urgency=EscalationUrgency.HIGH,
                step_id=failed_item.step_id,
                context=reason,
                question="How should we proceed?",
                options=[
                    EscalationOption(id="retry", label="Retry again", description="Reset and try once more"),
                    EscalationOption(id="skip", label="Skip this step", description="Mark as skipped and continue"),
                    EscalationOption(id="abort", label="Abort the project", description="Stop the orchestration"),
                ],
            )
            # Mark as blocked so we don't re-escalate every tick
            failed_item.status = StepStatus.BLOCKED

        # Small delay to prevent tight loop
        await asyncio.sleep(0.1)

    async def _assign_to_builder(self, item: BuildQueueItem) -> None:
        """Assign a step to the Builder Agent."""
        log = getattr(self, "_log", lambda x: None)

        # These should be initialized before _assign_to_builder is called
        if self.scheduler is None or self.build_plan is None:
            raise OrchestratorError("Scheduler or build plan not initialized")

        step_id = item.step_id
        step = self.build_plan.get_step(step_id)

        if step is None:
            raise OrchestratorError(f"Step not found: {step_id}")

        log(f"Builder starting step: {step_id} - {step.description[:60]}...")

        # Update activity tracking for GUI
        self.current_step_id = step_id
        self.current_activity = "Preparing to build..."
        self.current_sub_tasks = [
            {"description": "Analyze step requirements", "status": "pending"},
            {"description": "Implement code changes", "status": "pending"},
            {"description": "Create/update tests", "status": "pending"},
            {"description": "Commit changes", "status": "pending"},
        ]
        self._persist_activity()  # Persist for crash recovery

        # Mark as assigned
        self.scheduler.assign_to_builder(step_id)

        # Record in history
        self.history_mgr.record_step_assigned(
            step_id,
            self.context_mgr.get_builder_spec_snapshot(),
        )

        # Embed builder spec into system prompt for prompt caching
        # This pushes the system prompt above the 2048-token minimum,
        # enabling cache hits across all invocations within a step.
        builder_spec = self.context_mgr.get_builder_spec_snapshot()
        self.active_builder.set_spec_in_system_prompt(builder_spec)

        # Get context (includes CI failure output if this is a retry)
        broken_files = None
        existing_files = None
        if item.ci_feedback:
            broken_files = self._read_broken_files(item.ci_feedback)
            existing_files = self._read_existing_step_files(
                step_id,
                modified_files=item.modified_files,
                ci_feedback=item.ci_feedback,
            )
        context = self.context_mgr.get_builder_context(
            step,
            ci_feedback=item.ci_feedback,
            broken_file_contents=broken_files,
            existing_file_contents=existing_files,
        )

        # WAL: Log operation start for crash recovery
        wal_op_id = self.persistence.begin_builder_step(
            step_id=step_id,
            context={"step_description": step.description, "requirements": step.requirements},
            conversation=self.active_builder.get_conversation_history(),
        )
        self._logger.debug("wal_builder_step_start", step_id=step_id, wal_op_id=wal_op_id)

        # Set step context on builder for batch recovery tracking
        self.active_builder.set_step_context(step_id, phase="analyze", project_id=self.project_id)

        # Phase 1: Builder analyzes the step
        self.current_activity = "Analyzing step requirements..."
        self.current_sub_tasks[0]["status"] = "in_progress"
        log("Phase 1: Builder analyzing step...")
        analysis = await self.active_builder.analyze_step(context)
        proposed_files = analysis.get("proposed_files", [])
        complexity = analysis.get("complexity", "medium")
        log(f"Analysis: {len(proposed_files)} files, complexity={complexity}")

        # Record analysis metrics
        if "metrics" in analysis:
            self._record_agent_metrics(
                AgentMetrics(
                    agent_type="builder",
                    model=self.config.models.builder,
                    input_tokens=analysis["metrics"].get("input_tokens", 0),
                    output_tokens=analysis["metrics"].get("output_tokens", 0),
                    success=True,
                ),
                step_id,
            )

        # Mark analysis complete
        self.current_sub_tasks[0]["status"] = "done"

        # Phase 2: Planner creates sub-tasks if builder recommends decomposition
        sub_tasks: list[dict[str, Any]] = []
        needs_decomposition = analysis.get("needs_decomposition", False)
        decomposition_reason = analysis.get(
            "decomposition_reason", "Builder recommended decomposition"
        )

        # Fallback: also decompose if builder didn't set the flag but indicators suggest it
        if not needs_decomposition and (len(proposed_files) > 5 or complexity == "high"):
            needs_decomposition = True
            decomposition_reason = (
                f"Auto-detected: {len(proposed_files)} files, complexity={complexity}"
            )

        if needs_decomposition:
            self.current_activity = "Planning sub-tasks for complex step..."
            self.planning_agent.set_step_context(
                step_id, phase="plan_subtasks", project_id=self.project_id
            )
            log(f"Phase 2: Planner creating sub-tasks (reason: {decomposition_reason})")
            sub_tasks, planner_metrics = await self.planning_agent.create_sub_tasks(
                step, analysis, max_files_per_task=3
            )
            self.planning_agent.clear_step_context()
            self._record_agent_metrics(planner_metrics, step_id)
            if sub_tasks:
                log(f"Created {len(sub_tasks)} sub-tasks")

                # Record decomposition in history DAG
                self.history_mgr.record_step_decomposed(
                    step_id=step_id,
                    sub_task_count=len(sub_tasks),
                    reason=decomposition_reason,
                )
                # Update sub-tasks list with actual sub-tasks from planner
                self.current_sub_tasks = (
                    [
                        {"description": "Analyze step requirements", "status": "done"},
                    ]
                    + [
                        {
                            "description": st.get("description", f"Sub-task {i + 1}")[:50],
                            "status": "pending",
                        }
                        for i, st in enumerate(sub_tasks)
                    ]
                    + [
                        {"description": "Create/update tests", "status": "pending"},
                        {"description": "Commit changes", "status": "pending"},
                    ]
                )
                self._persist_activity()  # Persist updated sub-tasks

        # Phase 3: Builder executes
        self.active_builder.set_step_context(step_id, phase="execute", project_id=self.project_id)

        if sub_tasks:
            # Per-subtask execution: commit and queue review after each subtask
            log(f"Phase 3: Builder executing {len(sub_tasks)} sub-tasks (per-subtask commits)...")
            all_modified_files: list[str] = []
            last_commit_hash: str | None = None
            step_failed = False

            for i, sub_task in enumerate(sub_tasks):
                subtask_id = sub_task.get("id", f"sub-{i + 1}")
                is_last = i == len(sub_tasks) - 1

                # Update activity tracking (+1 offset for analysis entry at index 0)
                self.current_activity = (
                    f"Building subtask {i + 1}/{len(sub_tasks)}: "
                    f"{sub_task.get('description', '')[:40]}..."
                )
                self.current_sub_tasks[i + 1]["status"] = "in_progress"
                self._persist_activity()

                # Set subtask context for transcript routing
                self.active_builder.set_step_context(
                    step_id,
                    phase="execute",
                    project_id=self.project_id,
                    subtask_id=subtask_id,
                )

                # Execute single subtask
                subtask_result = await self.active_builder.execute_subtask(
                    context, sub_task, i, len(sub_tasks)
                )
                self._record_agent_metrics(subtask_result.metrics, step_id)

                if not subtask_result.success:
                    log(f"Subtask {subtask_id} failed: {subtask_result.error}")
                    step_failed = True
                    break

                log(f"Subtask {subtask_id}: {len(subtask_result.file_changes)} file changes")

                # Apply files to disk
                modified_files = self.active_builder.apply_file_changes(
                    subtask_result.file_changes, self.proj_repo
                )

                if not modified_files:
                    log(f"Subtask {subtask_id}: no files produced, skipping commit")
                    self.current_sub_tasks[i + 1]["status"] = "done"
                    continue

                # Run pre-commit hooks (lint/syntax check) before committing
                modified_files = await self._run_pre_commit_quality_gate(
                    step_id, subtask_result.file_changes, modified_files, context
                )

                all_modified_files.extend(modified_files)

                # Commit this subtask
                commit_msg = (
                    f"{step_id}/{subtask_id}: {sub_task.get('description', 'subtask')[:60]}"
                )
                commit_hash = self.git_mgr.create_commit(commit_msg, modified_files)
                last_commit_hash = commit_hash
                log(f"Subtask {subtask_id} committed: {commit_hash[:8]}")

                if is_last:
                    self.scheduler.on_step_committed(
                        step_id, commit_hash, modified_files=all_modified_files
                    )
                else:
                    self.scheduler.on_subtask_committed(step_id, subtask_id, commit_hash)

                # Run CI on this subtask's commit
                ci_results = await self.ci_mgr.run_post_commit_runners(
                    commit_hash, modified_files
                )

                # Pass spec_changes to review queue (evaluated during review)
                subtask_spec_changes = getattr(subtask_result, "spec_changes", None)
                if is_last:
                    self.scheduler.on_ci_complete(
                        step_id, ci_results, spec_changes=subtask_spec_changes
                    )
                else:
                    self.scheduler.on_subtask_ci_complete(
                        step_id, subtask_id, ci_results, spec_changes=subtask_spec_changes
                    )

                self.current_sub_tasks[i + 1]["status"] = "done"

            # Clear step context
            self.active_builder.clear_step_context()

            if step_failed or not last_commit_hash:
                error_msg = "Subtask execution failed" if step_failed else "No files produced"
                self.persistence.wal.fail_operation(wal_op_id, error_msg)
                if not step_failed:
                    self.scheduler.on_ci_failed(step_id, error_msg)
                self._clear_activity()
                return

            # Record in history
            self.history_mgr.record_step_committed(step_id, last_commit_hash, all_modified_files, 0)

            # WAL: Mark step as complete
            self.persistence.complete_builder_step(wal_op_id, all_modified_files, last_commit_hash)
            self._logger.debug(
                "wal_builder_step_complete",
                step_id=step_id,
                wal_op_id=wal_op_id,
                commit_hash=last_commit_hash,
            )

            # Clear activity tracking - step is now in review queue
            self._clear_activity()

        else:
            # Simple step execution (no sub-tasks) -- existing flow
            self.current_activity = f"Implementing code changes ({len(proposed_files)} files)..."
            self.current_sub_tasks[1]["status"] = "in_progress"
            self._persist_activity()
            log("Phase 3: Builder executing directly...")
            result = await self.active_builder.execute_step(context)

            # Clear step context
            self.active_builder.clear_step_context()

            # Record builder metrics
            self._record_agent_metrics(result.metrics, step_id)

            log(
                f"Execution result: success={result.success}, "
                f"files={len(result.file_changes)}, error={result.error}"
            )

            if result.success:
                self.current_sub_tasks[1]["status"] = "done"
                self.current_activity = "Applying file changes..."

                modified_files = self.active_builder.apply_file_changes(
                    result.file_changes, self.proj_repo
                )

                log(f"Files to commit: {modified_files}")
                log(f"Commit message: {result.commit_message[:100]}...")

                if not modified_files:
                    log("WARNING: No files to commit - builder produced no file changes")
                    self.persistence.wal.fail_operation(
                        wal_op_id, "No files produced - response may have been truncated"
                    )
                    self.scheduler.on_ci_failed(
                        step_id, "No files produced - response may have been truncated"
                    )
                    self._clear_activity()
                    return

                # Run pre-commit hooks (lint/syntax check) before committing
                modified_files = await self._run_pre_commit_quality_gate(
                    step_id, result.file_changes, modified_files, context
                )

                self.current_sub_tasks[2]["status"] = "done"
                self.current_activity = f"Committing {len(modified_files)} files..."
                self.current_sub_tasks[3]["status"] = "in_progress"

                commit_hash = self.git_mgr.create_commit(result.commit_message, modified_files)
                self.scheduler.on_step_committed(
                    step_id, commit_hash, modified_files=modified_files
                )

                self.current_sub_tasks[3]["status"] = "done"
                self.current_activity = "Running CI checks..."

                ci_results = await self.ci_mgr.run_post_commit_runners(
                    commit_hash, modified_files
                )
                # Pass spec_changes to review queue (evaluated during review, not here)
                self.scheduler.on_ci_complete(
                    step_id, ci_results, spec_changes=result.output.spec_changes or None
                )

                self.history_mgr.record_step_committed(
                    step_id,
                    commit_hash,
                    modified_files,
                    len(result.output.spec_changes),
                )

                self.persistence.complete_builder_step(wal_op_id, modified_files, commit_hash)
                self._logger.debug(
                    "wal_builder_step_complete",
                    step_id=step_id,
                    wal_op_id=wal_op_id,
                    commit_hash=commit_hash,
                )

                self._clear_activity()

            else:
                log(f"Builder failed: {result.error}")
                self.persistence.wal.fail_operation(wal_op_id, result.error or "Unknown error")
                self.scheduler.on_ci_failed(step_id, result.error or "Unknown error")
                self._clear_activity()

    async def _run_review(
        self, step_id: str, commit_hash: str, subtask_id: str | None = None
    ) -> None:
        """
        Run reviewer evaluation on a committed step or subtask.

        Supports a build→review→rebuild loop: if the review finds blocking
        issues, the builder addresses them and re-commits, then the reviewer
        re-evaluates. After 3 rounds of failure, escalates to human.
        """
        if self.scheduler is None:
            raise OrchestratorError("Scheduler not initialized")

        log = getattr(self, "_log", lambda x: None)
        max_review_rounds = 3
        build_item = self.scheduler.get_build_item(step_id)
        current_commit = commit_hash

        # Track accumulated findings across rounds for escalation context
        all_round_findings: list[str] = []

        for review_round in range(1, max_review_rounds + 1):
            log(f"Review round {review_round}/{max_review_rounds} for {step_id}")

            # WAL: Log review start for crash recovery
            wal_op_id = self.persistence.begin_review(step_id, current_commit)
            self._logger.debug(
                "wal_review_start",
                step_id=step_id,
                subtask_id=subtask_id,
                commit_hash=current_commit,
                wal_op_id=wal_op_id,
                review_round=review_round,
            )

            # Get CI results -- for subtask reviews, look up from subtask_commits
            ci_results = None
            if subtask_id and build_item.subtask_commits:
                for sc in build_item.subtask_commits:
                    if sc["subtask_id"] == subtask_id:
                        ci_results = sc.get("ci_results")
                        break
            if ci_results is None:
                ci_results = build_item.ci_results or CIResults(
                    commit_hash=current_commit, timestamp=datetime.now()
                )

            # Get review queue item (contains spec_changes from builder)
            review_item = self.scheduler.get_review_item(step_id, subtask_id)
            spec_changes = review_item.spec_changes

            # Look up step scope for the reviewer
            step_desc = None
            step_reqs = None
            if self.build_plan:
                for s in self.build_plan.steps:
                    if s.step_id == step_id:
                        step_desc = s.description
                        step_reqs = s.requirements
                        break

            # Get context and attach spec changes for code reviewer
            context = self.context_mgr.get_code_reviewer_context(
                current_commit,
                ci_results,
                step_id,
                step_description=step_desc,
                step_requirements=step_reqs,
            )
            context.spec_changes = spec_changes

            # Run Code Reviewer (set context for transcript routing)
            self.code_reviewer.set_step_context(
                step_id, phase="review", project_id=self.project_id, subtask_id=subtask_id
            )
            review_result = await self.code_reviewer.evaluate(context)
            self.code_reviewer.clear_step_context()

            # Record code reviewer metrics
            self._record_agent_metrics(review_result.metrics, step_id)

            # Record in history
            blocking_count = sum(1 for f in review_result.output.findings if f.blocking)
            self.history_mgr.record_code_evaluation(
                step_id,
                len(review_result.output.findings),
                blocking_count,
                review_result.output.verdict,
            )

            # Accumulate findings summary for escalation context
            round_findings_text = [f"--- Round {review_round} ---"]
            for f in review_result.output.findings:
                blocking_label = " [BLOCKING]" if f.blocking else ""
                round_findings_text.append(
                    f"  [{f.severity.value}] {f.category.value}{blocking_label}: {f.description}"
                )
            all_round_findings.append("\n".join(round_findings_text))

            # Evaluate spec changes alongside the code review (if any were proposed)
            spec_eval = None
            if spec_changes:
                spec_context = self.context_mgr.get_spec_reviewer_context(spec_changes, step_id)
                self.spec_reviewer.set_step_context(
                    step_id, phase="review", project_id=self.project_id, subtask_id=subtask_id
                )
                spec_result = await self.spec_reviewer.evaluate(spec_context)
                self.spec_reviewer.clear_step_context()
                spec_eval = spec_result.output

                # Record spec reviewer metrics
                self._record_agent_metrics(spec_result.metrics, step_id)

                # Record in history
                decisions_for_history: list[tuple[str, str, str | None]] = [
                    (change_id, decision.value, reason)
                    for change_id, decision, reason in spec_eval.decisions
                ]
                self.history_mgr.record_spec_evaluation(
                    step_id,
                    decisions_for_history,
                    len(spec_eval.escalations),
                )

                # Handle escalations from spec review
                for escalation in spec_eval.escalations:
                    self.escalation_handler._escalations[escalation.id] = escalation
                    self.escalation_handler._persist_escalation(escalation)
                    if self.on_escalation:
                        self.on_escalation(escalation)

            # Run Spec Manager (set context for transcript routing)
            self.spec_manager.set_step_context(
                step_id, phase="review", project_id=self.project_id, subtask_id=subtask_id
            )
            spec_mgr_context = self.context_mgr.get_spec_manager_context(
                spec_eval, review_result.output, step_id
            )
            feedback_result = await self.spec_manager.process(spec_mgr_context)
            self.spec_manager.clear_step_context()

            # Record spec manager metrics
            self._record_agent_metrics(feedback_result.metrics, step_id)

            # Save feedback document
            self.context_mgr.save_feedback_doc(feedback_result.feedback_document)

            # Record in history
            self.history_mgr.record_feedback_generated(
                step_id,
                feedback_result.output.verdict,
                feedback_result.output.proceed_to,
            )

            # WAL: Mark this review round as complete
            self.persistence.complete_review(
                wal_op_id,
                findings_count=len(review_result.output.findings),
                verdict=feedback_result.output.verdict,
            )

            # Track total findings
            self.metrics.total_findings += len(review_result.output.findings)

            # Check if review passed — if so, we're done
            has_blocking = blocking_count > 0
            if not has_blocking or feedback_result.output.verdict != "fail":
                # Review passed — complete the step
                log(f"Review passed for {step_id} (round {review_round})")
                self.scheduler.on_review_complete(
                    step_id,
                    review_result.output.findings,
                    feedback_result.output.verdict,
                    subtask_id=subtask_id,
                )

                build_item_updated = self.scheduler.get_build_item(step_id)
                if build_item_updated.status == StepStatus.REVIEWED:
                    self.metrics.completed_steps += 1

                if self.on_step_complete:
                    self.on_step_complete(step_id, feedback_result.output.verdict)
                return

            # Review failed with blocking findings — attempt rebuild if rounds remain
            build_item.review_round_count = review_round

            if review_round >= max_review_rounds:
                # Max rounds exhausted — escalate to human
                log(f"Review escalation: {step_id} failed after {max_review_rounds} rounds")
                self._escalate_review(
                    step_id=step_id,
                    commit_hash=current_commit,
                    all_round_findings=all_round_findings,
                    subtask_id=subtask_id,
                )

                # Mark review as complete with fail verdict so pipeline doesn't stall
                self.scheduler.on_review_complete(
                    step_id,
                    review_result.output.findings,
                    "escalated",
                    subtask_id=subtask_id,
                )
                return

            # Route findings back to builder for rebuild
            log(
                f"Review round {review_round} failed for {step_id} "
                f"({blocking_count} blocking findings), routing to builder for rebuild"
            )

            # Convert findings to dicts for builder
            findings_dicts = [
                {
                    "severity": f.severity.value,
                    "category": f.category.value,
                    "description": f.description,
                    "blocking": f.blocking,
                    "file_path": f.code_location.file_path if f.code_location else None,
                    "suggestion": f.evidence,
                }
                for f in review_result.output.findings
                if f.blocking
            ]

            # Get builder context for rebuild
            step = self.build_plan.get_step(step_id) if self.build_plan else None
            if step is None:
                raise OrchestratorError(f"Step not found for rebuild: {step_id}")

            builder_context = self.context_mgr.get_builder_context(step)

            # Builder addresses findings
            self.active_builder.set_step_context(
                step_id, phase="rebuild", project_id=self.project_id, subtask_id=subtask_id
            )
            rebuild_result = await self.active_builder.address_findings(
                builder_context, findings_dicts, review_round
            )
            self.active_builder.clear_step_context()

            self._record_agent_metrics(rebuild_result.metrics, step_id)

            if not rebuild_result.success or not rebuild_result.file_changes:
                log(f"Rebuild failed for {step_id}: {rebuild_result.error}")
                # Escalate since builder couldn't fix the issues
                self._escalate_review(
                    step_id=step_id,
                    commit_hash=current_commit,
                    all_round_findings=all_round_findings,
                    subtask_id=subtask_id,
                )
                self.scheduler.on_review_complete(
                    step_id,
                    review_result.output.findings,
                    "escalated",
                    subtask_id=subtask_id,
                )
                return

            # Apply rebuild changes and re-commit
            modified_files = self.active_builder.apply_file_changes(
                rebuild_result.file_changes, self.proj_repo
            )

            # Check if files actually changed (builder may return identical content)
            has_changes = bool(self.git_mgr._run_git("status", "--porcelain").strip())

            if has_changes:
                rebuild_commit_msg = (
                    f"{step_id}: Address review findings (round {review_round})"
                )
                new_commit_hash = self.git_mgr.create_commit(
                    rebuild_commit_msg, modified_files
                )
                current_commit = new_commit_hash

                # Run CI on the rebuild commit
                ci_results = await self.ci_mgr.run_post_commit_runners(
                    new_commit_hash, modified_files
                )

                # Update build item with new commit
                build_item.commit_hash = new_commit_hash
                build_item.ci_results = ci_results

                log(f"Rebuild committed: {new_commit_hash[:8]}, looping to re-review")
            else:
                log(
                    f"Rebuild produced no changes for {step_id} round {review_round}, "
                    f"re-reviewing existing commit"
                )

    def _read_broken_files(self, ci_output: str) -> dict[str, str] | None:
        """Extract file paths from ImportError / ModuleNotFoundError in CI output,
        then read their contents so the builder can fix them.

        Patterns matched:
        - "ImportError while importing test module '.../test_foo.py'"
        - "ModuleNotFoundError: No module named 'textstats.counter'"
        - "E   ImportError: cannot import name 'foo' from 'bar.baz' (/path/bar/baz.py)"
        """
        import re as _re

        broken: dict[str, str] = {}

        # Pattern 1: module-level import failure in test files
        for m in _re.finditer(
            r"importing test module '([^']+)'", ci_output
        ):
            path = m.group(1)
            full = self.proj_repo / path if not Path(path).is_absolute() else Path(path)
            if full.exists():
                try:
                    broken[str(path)] = full.read_text()
                except Exception:
                    pass

        # Pattern 2: ModuleNotFoundError with dotted module name
        for m in _re.finditer(
            r"No module named '([^']+)'", ci_output
        ):
            module = m.group(1).replace(".", "/")
            for suffix in [".py", "/__init__.py"]:
                candidate = self.proj_repo / (module + suffix)
                if candidate.exists():
                    rel = str(candidate.relative_to(self.proj_repo))
                    if rel not in broken:
                        try:
                            broken[rel] = candidate.read_text()
                        except Exception:
                            pass

        # Pattern 3: explicit path in "from 'pkg.mod' (/path/to/mod.py)"
        for m in _re.finditer(
            r"from '([^']+)' \(([^)]+\.py)\)", ci_output
        ):
            path = m.group(2)
            full = Path(path)
            if full.exists():
                try:
                    rel = str(full.relative_to(self.proj_repo))
                except ValueError:
                    rel = path
                if rel not in broken:
                    broken[rel] = full.read_text()

        return broken if broken else None

    async def _run_pre_commit_quality_gate(
        self,
        step_id: str,
        file_changes: list[FileChange],
        modified_files: list[str],
        context: Any,
    ) -> list[str]:
        """Run pre-commit hooks and attempt one fix if they fail.

        Runs the configured pre-commit hooks (lint, syntax check, etc.)
        on the applied files. If a blocking hook fails, feeds the error
        output back to the builder for a lightweight fix attempt (no full
        CI round-trip). Limited to 1 fix attempt to avoid loops.

        Args:
            step_id: Current step ID
            file_changes: The file changes that were applied
            modified_files: List of file paths that were modified
            context: BuilderContext for the current step

        Returns:
            The (possibly updated) list of modified files
        """
        try:
            hook_results = await self.ci_mgr.run_pre_commit_hooks()
        except Exception as e:
            self._logger.warning(
                "pre_commit_hooks_failed", step_id=step_id, error=str(e)
            )
            return modified_files

        if hook_results.passed:
            return modified_files

        # Hooks failed — attempt one lightweight fix
        hook_errors = "\n".join(
            f"[{name}]: {err}" for name, err in hook_results.errors.items()
        )
        self._logger.info(
            "pre_commit_hook_failure",
            step_id=step_id,
            blocking_hook=hook_results.blocking_failure,
            errors=hook_errors[:500],
        )

        # Build a lightweight fix prompt (much cheaper than full CI fix)
        fix_prompt = (
            f"# Pre-Commit Hook Failure: {step_id}\n\n"
            f"The following pre-commit check(s) failed on your code:\n\n"
            f"```\n{hook_errors}\n```\n\n"
            "Fix ONLY the issues reported above. Respond with JSON containing:\n"
            '- `files`: Array of file changes using patch format: '
            '`{"path": "file.py", "action": "patch", '
            '"patches": [{"search": "old text", "replace": "new text"}]}`\n'
            "- `commit_message`: Brief description of the fix\n\n"
            "Respond ONLY with the JSON object."
        )

        try:
            if self.config.cc_builder.enabled:
                # CC builder: invoke() writes fixes directly to disk
                _, fix_metrics = await self.active_builder.invoke(fix_prompt)
                self._record_agent_metrics(fix_metrics, step_id)
                new_modified = self.active_builder.apply_file_changes([], self.proj_repo)
                for f in new_modified:
                    if f not in modified_files:
                        modified_files.append(f)
                self._logger.info(
                    "pre_commit_fix_applied",
                    step_id=step_id,
                    fixed_files=new_modified,
                )
            else:
                # Standard builder: parse JSON response, apply file changes
                response, metrics = await self.active_builder.invoke(fix_prompt)
                self.active_builder.condense_last_exchange(
                    user_summary=f"[Pre-commit fix] {step_id}: hook '{hook_results.blocking_failure}' failed"
                )
                self._record_agent_metrics(metrics, step_id)

                # Parse and apply the fix
                result = self.builder_agent._parse_step_response(step_id, response, metrics)
                if result.success and result.file_changes:
                    new_modified = self.builder_agent.apply_file_changes(
                        result.file_changes, self.proj_repo
                    )
                    # Merge any new files into modified list
                    for f in new_modified:
                        if f not in modified_files:
                            modified_files.append(f)
                    self._logger.info(
                        "pre_commit_fix_applied",
                        step_id=step_id,
                        fixed_files=new_modified,
                    )
        except Exception as e:
            self._logger.warning(
                "pre_commit_fix_failed",
                step_id=step_id,
                error=str(e),
            )

        return modified_files

    def _read_existing_step_files(
        self,
        step_id: str,
        modified_files: list[str] | None = None,
        ci_feedback: str | None = None,
    ) -> dict[str, str] | None:
        """Read project source files for CI retry context.

        When modified_files is provided, selectively includes only relevant files:
        the step's own files, their test counterparts, config files, and any files
        mentioned in CI failure output. Falls back to reading all tracked files
        if modified_files is None (backward compatibility).

        Files are capped at 10k chars each and 50k total to avoid prompt bloat.
        """
        import re
        import subprocess

        try:
            # Read all tracked source files in the project
            result = subprocess.run(
                ["git", "ls-files", "*.py", "pyproject.toml"],
                capture_output=True,
                text=True,
                cwd=str(self.proj_repo),
                timeout=10,
            )
            if result.returncode != 0:
                return None

            all_tracked = [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]
            if not all_tracked:
                return None

            # Exclude test config / boilerplate that doesn't help the builder
            skip_patterns = {"conftest.py", "__pycache__", "setup.py"}

            # Build the set of relevant files
            if modified_files:
                relevant = set()

                # Always include config and __init__ files (small, needed for imports)
                for fpath in all_tracked:
                    if any(s in fpath for s in skip_patterns):
                        continue
                    basename = fpath.rsplit("/", 1)[-1] if "/" in fpath else fpath
                    if basename == "pyproject.toml" or basename == "__init__.py":
                        relevant.add(fpath)

                # Include the step's own modified files
                for fpath in modified_files:
                    if fpath in all_tracked:
                        relevant.add(fpath)

                # Include test counterparts (counter.py ↔ test_counter.py)
                for fpath in modified_files:
                    basename = fpath.rsplit("/", 1)[-1] if "/" in fpath else fpath
                    stem = basename.replace(".py", "")
                    for tracked in all_tracked:
                        tracked_basename = tracked.rsplit("/", 1)[-1] if "/" in tracked else tracked
                        tracked_stem = tracked_basename.replace(".py", "")
                        # Source → test: counter → test_counter
                        if not stem.startswith("test_") and tracked_stem == f"test_{stem}":
                            relevant.add(tracked)
                        # Test → source: test_counter → counter
                        if stem.startswith("test_") and tracked_stem == stem[5:]:
                            relevant.add(tracked)

                # Include files mentioned in CI failure output
                if ci_feedback:
                    # Parse patterns like "FAILED tests/test_counter.py::test_name"
                    ci_file_refs = re.findall(r"(?:FAILED|ERROR)\s+([^\s:]+\.py)", ci_feedback)
                    for ref in ci_file_refs:
                        if ref in all_tracked:
                            relevant.add(ref)

                file_paths = sorted(relevant)
                self._logger.info(
                    "selective_file_inclusion",
                    step_id=step_id,
                    modified_files=modified_files,
                    relevant_files=file_paths,
                    total_tracked=len(all_tracked),
                )
            else:
                # Fallback: read all tracked files (backward compatibility)
                file_paths = sorted(all_tracked)

            contents: dict[str, str] = {}
            total_chars = 0
            max_total = 50_000  # Total budget to avoid prompt bloat

            for fpath in file_paths:
                if any(s in fpath for s in skip_patterns):
                    continue
                full_path = self.proj_repo / fpath
                if full_path.exists() and full_path.suffix in (".py", ".toml"):
                    try:
                        text = full_path.read_text()
                        # Skip very large individual files
                        if len(text) <= 10_000 and total_chars + len(text) <= max_total:
                            contents[fpath] = text
                            total_chars += len(text)
                    except Exception:
                        pass

            return contents if contents else None

        except Exception as e:
            self._logger.warning("read_existing_files_failed", error=str(e))
            return None

    def _escalate_review(
        self,
        step_id: str,
        commit_hash: str,
        all_round_findings: list[str],
        subtask_id: str | None = None,
    ) -> None:
        """Create an escalation when review rounds are exhausted."""
        log = getattr(self, "_log", lambda x: None)

        # Get the builder's latest code as an attachment
        builder_code_summary = f"Latest commit: {commit_hash}"
        try:
            # Collect modified files from the commit for context
            commit_info = self.git_mgr.get_commit_info(commit_hash)
            modified = commit_info.files_changed
            code_parts = [f"Commit: {commit_hash}", f"Modified files: {', '.join(modified)}"]
            for fpath in modified[:10]:  # Limit to 10 files
                full_path = self.proj_repo / fpath
                if full_path.exists() and full_path.stat().st_size < 10000:
                    code_parts.append(f"\n--- {fpath} ---\n{full_path.read_text()}")
            builder_code_summary = "\n".join(code_parts)
        except Exception:
            pass  # Fall back to just the commit hash

        # Create escalation with both documents as attachments
        escalation = self.escalation_handler.create_escalation(
            esc_type=EscalationType.REVIEW_ESCALATION,
            urgency=EscalationUrgency.HIGH,
            step_id=step_id,
            context=(
                f"Code review for step {step_id} failed after 3 rounds of "
                f"build→review→rebuild. Human intervention required."
            ),
            question=(
                f"Step {step_id} has not passed code review after 3 attempts. "
                "How should we proceed?"
            ),
            options=[
                EscalationOption(
                    "accept", "Accept Current Code", "Accept the code as-is despite review findings"
                ),
                EscalationOption(
                    "guidance",
                    "Provide Manual Guidance",
                    "Provide specific guidance for the builder to follow",
                ),
                EscalationOption(
                    "skip", "Skip Step", "Skip this step and continue with the rest of the plan"
                ),
            ],
            recommendation="guidance",
            attachments=[
                {"title": "Builder's Latest Code", "content": builder_code_summary},
                {
                    "title": "Reviewer Findings (All Rounds)",
                    "content": "\n\n".join(all_round_findings),
                },
            ],
        )

        log(f"Created review escalation: {escalation.id}")

        if self.on_escalation:
            self.on_escalation(escalation)

    async def _process_batch(self, batch: Any) -> None:
        """Process a batch of reviews."""
        if self.scheduler is None:
            raise OrchestratorError("Scheduler not initialized")

        contexts = []
        for step_id in batch.step_ids:
            build_item = self.scheduler.get_build_item(step_id)
            commit_hash = build_item.commit_hash or ""
            ci_results = build_item.ci_results or CIResults(
                commit_hash=commit_hash, timestamp=datetime.now()
            )
            step_desc = None
            step_reqs = None
            if self.build_plan:
                for s in self.build_plan.steps:
                    if s.step_id == step_id:
                        step_desc = s.description
                        step_reqs = s.requirements
                        break
            context = self.context_mgr.get_code_reviewer_context(
                commit_hash, ci_results, step_id,
                step_description=step_desc,
                step_requirements=step_reqs,
            )
            contexts.append(context)

        # Batch review
        results = await self.code_reviewer.evaluate_batch(contexts)

        # Process each result
        findings_by_step = {}
        for step_id, result in results.items():
            findings_by_step[step_id] = result.output.findings

            # Record code reviewer metrics for batch item
            self._record_agent_metrics(result.metrics, step_id)

            # Record in history
            self.history_mgr.record_code_evaluation(
                step_id,
                len(result.output.findings),
                sum(1 for f in result.output.findings if f.blocking),
                result.output.verdict,
                batch_id=batch.batch_id,
            )

        # Update scheduler
        self.scheduler.on_batch_complete(batch.batch_id, findings_by_step)

    # =========================================================================
    # CONTROL
    # =========================================================================

    def pause(self) -> None:
        """Pause the orchestration."""
        self._paused = True

    def resume(self) -> None:
        """Resume the orchestration."""
        self._paused = False

    def get_state(self) -> OrchestratorState:
        """Get the current orchestrator state."""
        return OrchestratorState(
            phase=self._phase,
            current_step=self.scheduler.current_step_id if self.scheduler else None,
            steps_completed=self.metrics.completed_steps,
            steps_total=self.metrics.total_steps,
            pending_escalations=len(self.escalation_handler.get_pending_escalations()),
            builder_busy=self.scheduler.builder_busy if self.scheduler else False,
        )

    def get_progress(self) -> dict[str, Any]:
        """Get progress summary."""
        if self.scheduler is None:
            return {"phase": self._phase}

        progress: dict[str, Any] = dict(self.scheduler.get_progress())
        progress["phase"] = self._phase
        return progress

    def get_persisted_metrics(self) -> dict[str, Any]:
        """Get metrics from the persistent database."""
        summary = self.metrics_tracker.get_summary()
        result = {
            "project_name": self.project_name,
            "total_input_tokens": summary.total_input_tokens,
            "total_output_tokens": summary.total_output_tokens,
            "total_tokens": summary.total_tokens,
            "total_cost": summary.total_cost,
            "total_invocations": summary.total_invocations,
            "by_agent": {
                agent_type: {
                    "input_tokens": agent.total_input_tokens,
                    "output_tokens": agent.total_output_tokens,
                    "total_tokens": agent.total_tokens,
                    "cost": agent.total_cost,
                    "invocations": agent.invocation_count,
                }
                for agent_type, agent in summary.by_agent.items()
            },
        }

        # Add cache metrics if available
        cache_metrics = self.context_mgr.get_cache_metrics()
        if cache_metrics:
            result["cache"] = cache_metrics

        return result

    # =========================================================================
    # RECOVERY
    # =========================================================================

    def can_recover(self) -> bool:
        """Check if this project has a saved build plan that can be recovered."""
        build_plan_path = self._get_project_dir() / "build_plan.json"
        return build_plan_path.exists()

    def load_build_plan(self) -> BuildPlan | None:
        """Load a previously saved build plan."""
        build_plan_path = self._get_project_dir() / "build_plan.json"
        if build_plan_path.exists():
            return BuildPlan.load(build_plan_path)
        return None

    def get_recovery_state(self) -> dict[str, Any]:
        """Get the state needed for recovery UI."""
        project_dir = self._get_project_dir()
        state_file = project_dir / "state.json"
        build_plan_path = project_dir / "build_plan.json"

        state = {
            "project_id": self.project_id,
            "project_name": self.project_name,
            "has_build_plan": build_plan_path.exists(),
            "phase": "unknown",
            "error": None,
            "steps_total": 0,
            "steps_completed": 0,
        }

        # Load state file if it exists
        if state_file.exists():
            import json

            try:
                saved_state = json.loads(state_file.read_text())
                state["phase"] = saved_state.get("phase", "unknown")
                state["error"] = saved_state.get("error")
                state["steps_completed"] = saved_state.get("steps_completed", 0)
                state["steps_total"] = saved_state.get("steps_total", 0)
            except json.JSONDecodeError:
                pass

        # Get step count from build plan if available
        if state["has_build_plan"]:
            try:
                build_plan = BuildPlan.load(build_plan_path)
                state["steps_total"] = len(build_plan.steps)
            except Exception:
                pass

        return state

    async def _recover_pending_batches(self, log: Callable[[str], None]) -> None:
        """
        Check for and recover any pending batches from a previous run.

        This is called during resume to handle batches that were submitted
        but not completed before the daemon stopped.
        """
        if not self._batch_client:
            return

        pending_batches = self._batch_client.get_pending_batches()
        if not pending_batches:
            return

        log(f"Found {len(pending_batches)} pending batch(es) from previous run")

        for pending in pending_batches:
            log(
                f"  Checking batch {pending.api_batch_id} for step {pending.step_id} ({pending.phase})..."
            )

            try:
                # Try to recover results from Anthropic
                results = await self._batch_client.recover_batch(pending.api_batch_id)

                if results is None:
                    # Still processing - log and leave pending
                    log("    Batch still processing on Anthropic's servers")
                    log(f"    Will continue waiting (submitted {pending.submitted_at})")
                else:
                    # Batch completed! Log the recovery
                    result = results.get(pending.custom_id)
                    if result and result.success:
                        log(f"    ✓ Batch completed! Recovered result for {pending.custom_id}")
                        log(f"      Tokens: {result.input_tokens} in / {result.output_tokens} out")

                        # Cache the recovered result so the step can use it
                        self._batch_client.cache_recovered_result(
                            pending.step_id,
                            pending.phase,
                            result,
                        )
                        log(
                            f"    Cached result for {pending.step_id}/{pending.phase} - will be used when step runs"
                        )

                        # Clear the pending batch since we recovered it
                        self._batch_client.clear_pending_batch(pending.api_batch_id)
                    else:
                        error = result.error if result else "No result found"
                        log(f"    ✗ Batch failed: {error}")
                        self._batch_client.clear_pending_batch(pending.api_batch_id)

            except Exception as e:
                log(f"    ✗ Could not recover batch: {e}")
                # Clear the pending batch to avoid repeated failures
                self._batch_client.clear_pending_batch(pending.api_batch_id)

    def _restore_step_statuses_from_wal(self, log: Callable[[str], None]) -> int:
        """
        Restore scheduler step statuses from completed WAL operations.

        The WAL uses a two-entry pattern per operation:
        1. Start entry: operation="builder_step_start", status="pending", data={step_id, ...}
        2. Completion entry: operation="", status="complete", result={commit_hash, ...}
        Both entries share the same ID.

        This method correlates start and completion entries by ID to determine
        which steps have been completed.

        Args:
            log: Progress logging callback

        Returns:
            Number of steps restored
        """
        if self.scheduler is None:
            return 0

        # Read WAL entries to find completed steps
        entries = self.persistence.wal.list_entries(limit=1000)

        # Phase 1: Index start entries by ID (they carry the operation type and step_id)
        start_entries: dict[str, WALEntry] = {}
        # Phase 2: Index completion entries by ID (they carry the result)
        completion_entries: dict[str, WALEntry] = {}

        for entry in entries:
            if entry.operation and entry.status == "pending":
                start_entries[entry.id] = entry
            elif entry.status == "complete":
                completion_entries[entry.id] = entry

        # Phase 3: Correlate start + completion by ID to build step completions
        step_completions: dict[str, dict[str, Any]] = {}

        for op_id, start in start_entries.items():
            completion = completion_entries.get(op_id)
            if completion is None:
                continue  # Operation still pending

            if start.operation == "builder_step_start":
                step_id = start.data.get("step_id")
                if step_id and completion.result:
                    step_completions[step_id] = {
                        "commit_hash": completion.result.get("commit_hash"),
                        "files_changed": completion.result.get("files_changed", []),
                        "reviewed": False,
                    }

            elif start.operation == "review_start":
                step_id = start.data.get("step_id")
                if step_id and step_id in step_completions:
                    step_completions[step_id]["reviewed"] = True
                    if completion.result:
                        step_completions[step_id]["verdict"] = completion.result.get("verdict")

        # Apply to scheduler
        restored_count = 0
        for step_id, step_state in step_completions.items():
            try:
                item = self.scheduler.get_build_item(step_id)

                # Update the step status based on what was completed
                if step_state.get("reviewed"):
                    item.status = StepStatus.REVIEWED
                    log(f"  Restored {step_id}: REVIEWED")
                elif step_state.get("commit_hash"):
                    # Step was committed but not yet reviewed — queue for review
                    item.status = StepStatus.CI_PASSED
                    item.commit_hash = step_state["commit_hash"]
                    self.scheduler.review_queue.append(
                        ReviewQueueItem(
                            step_id=step_id,
                            commit_hash=step_state["commit_hash"],
                            queued_at=datetime.now(),
                        )
                    )
                    log(f"  Restored {step_id}: CI_PASSED (queued for review)")

                # Restore commit hash
                if step_state.get("commit_hash"):
                    item.commit_hash = step_state["commit_hash"]

                restored_count += 1

            except SchedulerError:
                # Step not in current plan (might have been removed)
                pass

        return restored_count

    async def resume_from_plan(
        self, on_progress: Callable[[str], None] | None = None
    ) -> ProjectResult:
        """
        Resume orchestration from a saved build plan.

        This loads the build plan and continues from where it left off.
        """
        self._on_progress = on_progress

        def log(msg: str) -> None:
            if self._on_progress:
                self._on_progress(msg)

        self._log = log

        # Load the build plan
        build_plan = self.load_build_plan()
        if not build_plan:
            raise OrchestratorError("No build plan found for recovery")

        self.build_plan = build_plan
        self.metrics.total_steps = len(build_plan.steps)

        log(f"Resuming project with {len(build_plan.steps)} steps")

        # Initialize scheduler with the loaded plan
        self.scheduler = WorkScheduler(
            build_plan,
            self.config.batching,
        )

        # Check for pending batches from previous run
        if self._batch_client:
            await self._recover_pending_batches(log)

        # Restore activity tracking from previous run (for GUI display)
        self._restore_activity()
        if self.current_step_id:
            log(f"Restored activity: {self.current_activity} (step {self.current_step_id})")

        # Restore step statuses from WAL (completed steps, reviewed steps)
        restored_count = self._restore_step_statuses_from_wal(log)
        if restored_count > 0:
            log(f"Restored {restored_count} step status(es) from previous run")
            # Update metrics to reflect restored progress
            self.metrics.completed_steps = sum(
                1 for item in self.scheduler.build_queue if item.status == StepStatus.REVIEWED
            )

        self._phase = "building"
        log("Entering build loop...")

        try:
            tick_count = 0
            consecutive_errors = 0
            max_consecutive_errors = 3

            while not self.scheduler.all_complete():
                if self._aborted:
                    raise OrchestratorError("Orchestration aborted by user")

                if self._paused:
                    self._phase = "paused"
                    await asyncio.sleep(1)
                    continue

                tick_count += 1
                # Log every 300 ticks (~30 seconds)
                if tick_count % 300 == 1:
                    progress = self.scheduler.get_progress()
                    log(f"Progress: {progress['reviewed']}/{progress['total']} steps complete")

                try:
                    await self._tick()
                    consecutive_errors = 0  # Reset on success
                except AgentError as e:
                    consecutive_errors += 1
                    log(f"Agent error (attempt {consecutive_errors}/{max_consecutive_errors}): {e}")
                    if consecutive_errors >= max_consecutive_errors:
                        raise
                    # Wait before retrying (the code reviewer is ephemeral, so retry gets a fresh instance)
                    await asyncio.sleep(5)

            self._phase = "complete"
            self.metrics.completed_at = datetime.now()

            return ProjectResult(
                status="complete",
                metrics=self.metrics,
                history=self.history_mgr.export_dag(),
                findings=self._collect_all_findings(),
            )

        except Exception as e:
            self._phase = "failed"
            raise OrchestratorError(f"Orchestration failed: {e}")

    @classmethod
    def get_recoverable_projects(cls, projects_parent: Path) -> list[dict[str, Any]]:
        """
        Get list of projects that can be recovered.

        Scans for project directories that have a .quacking/build_plan.json file.

        Args:
            projects_parent: Parent directory containing project folders

        Returns:
            List of project info dicts with recovery state
        """
        projects: list[dict[str, Any]] = []

        if not projects_parent.exists():
            return projects

        # Scan for directories with .quacking/build_plan.json
        for project_dir in projects_parent.iterdir():
            if not project_dir.is_dir():
                continue

            quacking_data_dir = project_dir / ".quacking"
            build_plan_path = quacking_data_dir / "build_plan.json"
            state_file = quacking_data_dir / "state.json"

            if not build_plan_path.exists():
                continue  # No build plan, can't recover

            project_info = {
                "project_id": project_dir.name,
                "project_path": str(project_dir),
                "has_build_plan": True,
                "phase": "unknown",
                "error": None,
            }

            if state_file.exists():
                import json

                try:
                    state = json.loads(state_file.read_text())
                    project_info["phase"] = state.get("phase", "unknown")
                    project_info["error"] = state.get("error")
                    project_info["steps_completed"] = state.get("steps_completed", 0)
                    project_info["steps_total"] = state.get("steps_total", 0)
                except json.JSONDecodeError:
                    pass

            projects.append(project_info)

        return projects

    # =========================================================================
    # HELPERS
    # =========================================================================

    def _collect_all_findings(self) -> list[Finding]:
        """Collect all findings from the review queue."""
        findings = []
        if self.scheduler:
            for item in self.scheduler.review_queue:
                if item.findings:
                    findings.extend(item.findings)
        return findings
