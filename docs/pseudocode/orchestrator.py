"""
VDD Orchestrator - Core orchestration loop.

This module contains the main VDDOrchestrator class that coordinates
all agents and manages the build process.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .context_manager import ContextManager
from .history_manager import HistoryManager
from .work_scheduler import BuildQueueItem, ReviewQueueItem, WorkScheduler


@dataclass
class Config:
    orchestrator_repo: str
    projects_root: str


@dataclass
class ProjectResult:
    status: str
    history: dict
    findings: dict


class VDDOrchestrator:
    def __init__(self, project_id: str, config: Config):
        self.project_id = project_id
        self.config = config

        # Paths
        self.orch_repo = Path(config.orchestrator_repo)
        self.proj_repo = Path(config.projects_root) / project_id

        # Managers
        self.context_mgr = ContextManager(project_id, self.orch_repo, self.proj_repo)
        self.history_mgr = HistoryManager(self.orch_repo, project_id)
        self.scheduler: WorkScheduler | None = None  # Initialized after planning
        self.tracker = Tracker(self.orch_repo / "projects" / project_id / "tracker")

        # Agents
        self.planning_agent = PlanningAgent(model="claude-sonnet")
        self.builder_agent = BuilderAgent(model="claude-opus")
        self.spec_manager = SpecManagerAgent(model="claude-sonnet")

    async def run_project(self, canonical_spec: str) -> ProjectResult:
        # Phase 1: Planning
        plan = await self._run_planning(canonical_spec)

        # Phase 2: Build Loop
        while not self.scheduler.all_complete():
            await self._tick()

        return ProjectResult(
            status="complete",
            history=self.history_mgr.export_dag(),
            findings=self.tracker.export_all(),
        )

    async def _run_planning(self, canonical_spec: str) -> "BuildPlan":
        """Run Planning Agent to create build plan"""
        # Save canonical spec
        self._save_canonical_spec(canonical_spec)

        # Run planning
        plan = await self.planning_agent.create_plan(canonical_spec)

        # Derive and save builder spec
        builder_spec = self.planning_agent.derive_builder_spec(canonical_spec, plan)
        self._save_builder_spec(builder_spec)

        # Initialize scheduler
        self.scheduler = WorkScheduler(plan, self.config.ci_config)

        # Record in history
        self.history_mgr.record(
            "plan_created", {"plan": asdict(plan), "steps": len(plan.steps)}, None, []
        )

        return plan

    async def _tick(self):
        """Single iteration of the orchestration loop"""

        # Check if Builder can take new work
        if not self.scheduler.builder_busy:
            next_step = self.scheduler.get_eligible_step()
            if next_step:
                await self._assign_to_builder(next_step)

        # Check for completed commits to review
        new_commits = await self._poll_for_commits()
        for commit in new_commits:
            self.scheduler.on_commit(commit.step_id, commit.hash)

        # Process review queue
        review_item = self.scheduler.get_next_review()
        if review_item:
            await self._run_review(review_item)

    async def _assign_to_builder(self, step: BuildQueueItem):
        """Assign a step to the Builder Agent"""
        self.scheduler.builder_busy = True
        step.status = "in_progress"
        step.assigned_at = datetime.now()

        self.history_mgr.record(
            "step_assigned",
            {"step_id": step.step_id},
            step.step_id,
            [self.history_mgr.current_head],
        )

        # Get context (Builder Spec + Feedback)
        context = self.context_mgr.get_builder_context(step.step_id)

        # Builder works asynchronously
        await self.builder_agent.execute_step(step, context)

    async def _run_review(self, review_item: ReviewQueueItem):
        """Run adversarial review on a committed step"""
        review_item.status = "in_progress"
        step_id = review_item.step_id
        commit_hash = review_item.commit_hash

        # Get Builder's proposed spec changes from commit
        spec_changes = self._extract_spec_changes(commit_hash)

        # 1. Spec Adversary evaluates proposed changes
        if spec_changes:
            spec_adv = SpecAdversaryAgent(model="claude-opus")
            spec_ctx = self.context_mgr.get_spec_adversary_context(spec_changes, commit_hash)
            spec_eval = await spec_adv.evaluate(spec_ctx)

            self.history_mgr.record(
                "spec_eval",
                {"evaluation": asdict(spec_eval)},
                step_id,
                [self.history_mgr.current_head],
            )

            # Handle escalations
            if spec_eval.escalations:
                decisions = await self._present_escalations(spec_eval.escalations)
                spec_eval = self._apply_human_decisions(spec_eval, decisions)
        else:
            spec_eval = None

        # 2. Code Adversary evaluates implementation
        code_adv = CodeAdversaryAgent(model="claude-opus")
        code_ctx = self.context_mgr.get_code_adversary_context(commit_hash)
        code_eval = await code_adv.evaluate(code_ctx)

        self.history_mgr.record(
            "code_eval", {"evaluation": asdict(code_eval)}, step_id, [self.history_mgr.current_head]
        )

        # 3. Record findings
        for finding in code_eval.findings:
            self.tracker.record(finding)

        # 4. Spec Manager processes everything
        spec_mgr_result = await self.spec_manager.process(
            spec_eval=spec_eval, code_eval=code_eval, step_id=step_id
        )

        # Apply approved spec changes to Builder Spec
        if spec_mgr_result.builder_spec_updates:
            self._apply_spec_updates(spec_mgr_result.builder_spec_updates)
            self.history_mgr.record(
                "spec_update",
                {"updates": spec_mgr_result.builder_spec_updates},
                step_id,
                [self.history_mgr.current_head],
            )

        # Generate feedback document
        self._save_feedback_doc(spec_mgr_result.feedback_document)
        self.history_mgr.record(
            "feedback_gen",
            {
                "feedback": spec_mgr_result.feedback_document,
                "verdict": spec_mgr_result.status.verdict,
            },
            step_id,
            [self.history_mgr.current_head],
        )

        # Mark review complete
        self.scheduler.on_review_complete(step_id, code_eval)
        self.history_mgr.record(
            "step_reviewed",
            {
                "step_id": step_id,
                "verdict": spec_mgr_result.status.verdict,
                "proceed_to": spec_mgr_result.status.proceed_to,
            },
            step_id,
            [self.history_mgr.current_head],
        )

    def _save_canonical_spec(self, spec: str):
        """Save canonical specification to orchestrator repo"""
        path = self.orch_repo / "projects" / self.project_id / "canonical-spec.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(spec)

    def _save_builder_spec(self, spec: str):
        """Save builder specification to project repo"""
        path = self.proj_repo / "docs" / "builder-spec.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(spec)

    def _save_feedback_doc(self, feedback: str):
        """Save feedback document to project repo"""
        path = self.proj_repo / ".feud" / "feedback.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(feedback)

    def _extract_spec_changes(self, commit_hash: str) -> list:
        """Extract proposed spec changes from commit"""
        # Implementation placeholder
        return []

    async def _poll_for_commits(self) -> list:
        """Poll for new commits from Builder"""
        # Implementation placeholder
        return []

    async def _present_escalations(self, escalations: list) -> list:
        """Present escalations to human for decision"""
        # Implementation placeholder
        return []

    def _apply_human_decisions(self, spec_eval, decisions):
        """Apply human decisions to spec evaluation"""
        # Implementation placeholder
        return spec_eval

    def _apply_spec_updates(self, updates: list):
        """Apply approved spec updates to builder spec"""
        # Implementation placeholder
        pass


# Placeholder agent classes
class PlanningAgent:
    def __init__(self, model: str):
        self.model = model

    async def create_plan(self, spec: str) -> "BuildPlan":
        pass

    def derive_builder_spec(self, canonical: str, plan: "BuildPlan") -> str:
        pass


class BuilderAgent:
    def __init__(self, model: str):
        self.model = model

    async def execute_step(self, step: BuildQueueItem, context):
        pass


class SpecAdversaryAgent:
    def __init__(self, model: str):
        self.model = model

    async def evaluate(self, context):
        pass


class CodeAdversaryAgent:
    def __init__(self, model: str):
        self.model = model

    async def evaluate(self, context):
        pass


class SpecManagerAgent:
    def __init__(self, model: str):
        self.model = model

    async def process(self, spec_eval, code_eval, step_id: str):
        pass


class Tracker:
    def __init__(self, path: Path):
        self.path = path

    def record(self, finding):
        pass

    def export_all(self) -> dict:
        return {}


class BuildPlan:
    steps: list
