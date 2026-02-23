"""
Core data models for Quacking VDD Framework.

These models define the data structures used throughout the system for:
- Build planning and step management
- Agent outputs and findings
- CI/CD results
- Queue management
- Metrics tracking
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

# =============================================================================
# ENUMS
# =============================================================================


class StepStatus(str, Enum):
    """Status of a build step."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMMITTED = "committed"
    CI_PASSED = "ci_passed"
    CI_FAILED = "ci_failed"
    REVIEWED = "reviewed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


class ReviewStatus(str, Enum):
    """Status of a review queue item."""

    PENDING = "pending"
    BATCHED = "batched"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"


class BatchStatus(str, Enum):
    """Status of a review batch."""

    ACCUMULATING = "accumulating"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"


class FindingSeverity(str, Enum):
    """Severity level of reviewer findings."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class FindingCategory(str, Enum):
    """Category of reviewer findings."""

    SPEC_VIOLATION = "spec_violation"
    SPEC_DRIFT = "spec_drift"
    LOGIC_GAP = "logic_gap"
    EDGE_CASE = "edge_case"
    SECURITY = "security"
    PERFORMANCE = "performance"
    TEST_FAILURE = "test_failure"


class SpecChangeDecision(str, Enum):
    """Decision on a proposed spec change."""

    APPROVE = "approve"
    REJECT = "reject"
    ESCALATE = "escalate"


class EscalationType(str, Enum):
    """Types of human escalations."""

    SPEC_CONFLICT = "spec_conflict"
    SUBJECTIVE_DECISION = "subjective_decision"
    SECURITY_CONCERN = "security_concern"
    SCOPE_CHANGE = "scope_change"
    DEADLOCK = "deadlock"
    RESOURCE_LIMIT = "resource_limit"
    REVIEW_ESCALATION = "review_escalation"


class EscalationUrgency(str, Enum):
    """Urgency level for escalations."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class HistoryNodeType(str, Enum):
    """Types of nodes in the process history DAG."""

    PLAN_CREATED = "plan_created"
    PLAN_REVIEWED = "plan_reviewed"
    STEP_ASSIGNED = "step_assigned"
    STEP_COMMITTED = "step_committed"
    SPEC_EVAL = "spec_eval"
    CODE_EVAL = "code_eval"
    SPEC_UPDATE = "spec_update"
    FEEDBACK_GEN = "feedback_gen"
    HUMAN_DECISION = "human_decision"
    STEP_REVIEWED = "step_reviewed"
    STEP_DECOMPOSED = "step_decomposed"
    CONTEXT_RESET = "context_reset"


# =============================================================================
# BUILD PLANNING
# =============================================================================


@dataclass
class BuildStep:
    """A single step in the build plan."""

    step_id: str
    component: str
    description: str
    requirements: list[str]  # Requirement IDs this step addresses
    dependencies: list[str]  # Step IDs that must complete first
    estimated_loc: int = 0
    estimated_hours: float = 0.0
    parallelizable: bool = True
    testing_requirements: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "step_id": self.step_id,
            "component": self.component,
            "description": self.description,
            "requirements": self.requirements,
            "dependencies": self.dependencies,
            "estimated_loc": self.estimated_loc,
            "estimated_hours": self.estimated_hours,
            "parallelizable": self.parallelizable,
            "testing_requirements": self.testing_requirements,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BuildStep":
        """Deserialize from dictionary."""
        return cls(
            step_id=data["step_id"],
            component=data["component"],
            description=data["description"],
            requirements=data.get("requirements", []),
            dependencies=data.get("dependencies", []),
            estimated_loc=data.get("estimated_loc", 0),
            estimated_hours=data.get("estimated_hours", 0.0),
            parallelizable=data.get("parallelizable", True),
            testing_requirements=data.get("testing_requirements", []),
        )


@dataclass
class ComponentPlan:
    """Plan for a single component."""

    name: str
    description: str
    steps: list[str]  # Step IDs in order
    dependencies: list[str]  # Other component names this depends on

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "name": self.name,
            "description": self.description,
            "steps": self.steps,
            "dependencies": self.dependencies,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ComponentPlan":
        """Deserialize from dictionary."""
        return cls(
            name=data["name"],
            description=data["description"],
            steps=data.get("steps", []),
            dependencies=data.get("dependencies", []),
        )


@dataclass
class BuildPlan:
    """Complete build plan from Planning Agent."""

    project_id: str
    created_at: datetime
    components: list[ComponentPlan]
    steps: list[BuildStep]
    total_estimated_loc: int = 0
    total_estimated_hours: float = 0.0

    def get_step(self, step_id: str) -> BuildStep | None:
        """Get a step by ID."""
        for step in self.steps:
            if step.step_id == step_id:
                return step
        return None

    def get_dependent_steps(self, step_id: str) -> list[str]:
        """Get IDs of steps that depend on the given step."""
        return [s.step_id for s in self.steps if step_id in s.dependencies]

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary for JSON storage."""
        return {
            "project_id": self.project_id,
            "created_at": self.created_at.isoformat(),
            "components": [c.to_dict() for c in self.components],
            "steps": [s.to_dict() for s in self.steps],
            "total_estimated_loc": self.total_estimated_loc,
            "total_estimated_hours": self.total_estimated_hours,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BuildPlan":
        """Deserialize from dictionary."""
        return cls(
            project_id=data["project_id"],
            created_at=datetime.fromisoformat(data["created_at"]),
            components=[ComponentPlan.from_dict(c) for c in data.get("components", [])],
            steps=[BuildStep.from_dict(s) for s in data.get("steps", [])],
            total_estimated_loc=data.get("total_estimated_loc", 0),
            total_estimated_hours=data.get("total_estimated_hours", 0.0),
        )

    def save(self, path: Path) -> None:
        """Save build plan to JSON file."""
        import json

        with open(path, "w") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load(cls, path: Path) -> "BuildPlan":
        """Load build plan from JSON file."""
        import json

        with open(path) as f:
            return cls.from_dict(json.load(f))


# =============================================================================
# CI/CD
# =============================================================================


@dataclass
class HookConfig:
    """Configuration for a pre-commit hook."""

    name: str
    command: str
    blocking: bool = True
    timeout_seconds: int = 30
    args: list[str] = field(default_factory=list)


@dataclass
class RunnerConfig:
    """Configuration for a post-commit runner."""

    name: str
    command: str
    blocking: bool = False
    timeout_seconds: int = 300
    args: list[str] = field(default_factory=list)
    produces_coverage: bool = False


@dataclass
class CoverageRequirements:
    """Coverage requirements for the project."""

    minimum_overall: float = 80.0
    minimum_new_code: float = 90.0
    fail_on_decrease: bool = True


@dataclass
class CIConfig:
    """Complete CI/CD configuration."""

    pre_commit_hooks: list[HookConfig]
    post_commit_runners: list[RunnerConfig]
    coverage_requirements: CoverageRequirements


@dataclass
class TestResult:
    """Result of a test run."""

    name: str
    passed: bool
    duration_seconds: float
    error_message: str | None = None
    stdout: str | None = None
    stderr: str | None = None


@dataclass
class SuiteResults:
    """Results from a test suite."""

    total: int
    passed: int
    failed: int
    skipped: int
    duration_seconds: float
    results: list[TestResult] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return self.failed == 0


@dataclass
class SecurityScanResults:
    """Results from a security scan."""

    scanner: str
    findings: list[dict[str, Any]]
    severity_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class PreCommitResults:
    """Results from pre-commit hooks."""

    passed: bool
    blocking_failure: str | None = None
    results: dict[str, bool] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


@dataclass
class CIResults:
    """Complete CI results for a commit."""

    commit_hash: str
    timestamp: datetime

    # Pre-commit results
    lint_passed: bool = True
    type_check_passed: bool = True
    format_passed: bool = True
    pre_commit_errors: list[str] = field(default_factory=list)

    # Post-commit results
    unit_tests: SuiteResults | None = None
    integration_tests: SuiteResults | None = None
    security_scan: SecurityScanResults | None = None

    # Coverage
    coverage_overall: float = 0.0
    coverage_new_code: float = 0.0
    coverage_diff: float = 0.0
    coverage_per_file: dict[str, float] = field(default_factory=dict)  # file -> coverage%

    # Overall
    all_blocking_passed: bool = True
    runner_output: str = ""  # Raw output from failed CI runners (pytest stdout/stderr)

    def to_summary(self) -> str:
        """Generate a human-readable summary."""
        lines = [
            f"CI Results for {self.commit_hash[:8]}",
            f"Pre-commit: {'✓' if self.lint_passed and self.type_check_passed else '✗'}",
        ]
        if self.unit_tests:
            lines.append(f"Unit Tests: {self.unit_tests.passed}/{self.unit_tests.total}")
        if self.integration_tests:
            lines.append(
                f"Integration: {self.integration_tests.passed}/{self.integration_tests.total}"
            )
        lines.append(f"Coverage: {self.coverage_overall:.1f}%")
        return "\n".join(lines)


# =============================================================================
# QUEUE ITEMS
# =============================================================================


@dataclass
class BuildQueueItem:
    """An item in the build queue."""

    step_id: str
    component: str
    dependencies: list[str]
    status: StepStatus = StepStatus.PENDING
    assigned_at: datetime | None = None
    committed_at: datetime | None = None
    commit_hash: str | None = None
    ci_results: CIResults | None = None
    retry_count: int = 0
    review_round_count: int = 0
    ci_feedback: str | None = None  # CI failure output for builder retry
    subtask_commits: list[dict[str, Any]] | None = None
    modified_files: list[str] | None = None  # Files committed by this step (for cascade detection)


@dataclass
class ReviewQueueItem:
    """An item in the review queue."""

    step_id: str
    commit_hash: str
    queued_at: datetime
    status: ReviewStatus = ReviewStatus.PENDING
    ci_results: CIResults | None = None
    findings: list["Finding"] | None = None
    batch_id: str | None = None
    subtask_id: str | None = None
    spec_changes: list["SpecChangeProposal"] | None = None


@dataclass
class ReviewBatch:
    """A batch of review items for cost-efficient reviewer processing."""

    batch_id: str
    step_ids: list[str]
    created_at: datetime
    status: BatchStatus = BatchStatus.ACCUMULATING
    combined_context: str | None = None
    processed_at: datetime | None = None


# =============================================================================
# REVIEWER FINDINGS
# =============================================================================


@dataclass
class CodeLocation:
    """Location of code in a file."""

    file_path: str
    line_start: int
    line_end: int | None = None
    column_start: int | None = None
    column_end: int | None = None

    def __str__(self) -> str:
        loc = f"{self.file_path}:{self.line_start}"
        if self.line_end and self.line_end != self.line_start:
            loc += f"-{self.line_end}"
        return loc


@dataclass
class Finding:
    """A finding from a reviewer evaluation."""

    id: str
    step_id: str
    commit_hash: str
    category: FindingCategory
    severity: FindingSeverity
    description: str
    blocking: bool = False
    code_location: CodeLocation | None = None
    evidence: str | None = None
    canonical_citations: list[str] = field(default_factory=list)
    confidence: float = 1.0
    status: str = "open"
    created_at: datetime = field(default_factory=datetime.now)
    resolved_at: datetime | None = None
    resolution_step: str | None = None

    # For cross-step findings
    affected_steps: list[str] = field(default_factory=list)

    # Review dimension (spec_compliance, code_quality, goal_alignment)
    dimension: str | None = None


@dataclass
class ReviewTestCase:
    """A test case generated by the reviewer."""

    name: str
    description: str
    test_code: str
    target_requirement: str | None = None
    expected_to_fail: bool = True


@dataclass
class SpecChangeProposal:
    """A proposed change to the specification from the Builder."""

    id: str
    step_id: str
    change_type: str  # "expansion", "clarification", "correction"
    section: str  # Which section of the spec
    proposed_text: str
    rationale: str | None = None

    # Set after evaluation
    decision: SpecChangeDecision | None = None
    evaluator: str | None = None
    canonical_citations: list[str] = field(default_factory=list)
    rejection_reason: str | None = None


# =============================================================================
# AGENT OUTPUTS
# =============================================================================


@dataclass
class BuilderOutput:
    """Output from the Builder Agent for a step."""

    step_id: str
    files_created: list[str]
    files_modified: list[str]
    tests_created: list[str]
    commit_message: str
    spec_changes: list[SpecChangeProposal] = field(default_factory=list)
    notes: str | None = None

    # Token tracking
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class SpecReviewerOutput:
    """Output from the Specification Reviewer."""

    step_id: str
    decisions: list[tuple[str, SpecChangeDecision, str | None]]  # (change_id, decision, reason)
    escalations: list["Escalation"] = field(default_factory=list)

    # Token tracking
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class CodeReviewerOutput:
    """Output from the Code Reviewer."""

    step_id: str
    findings: list[Finding]
    review_tests: list[ReviewTestCase] = field(default_factory=list)
    test_results: list[TestResult] = field(default_factory=list)
    verdict: str = "pass"  # "pass", "fail", "needs_review"
    summary: str | None = None

    # For batched reviews
    cross_step_findings: list[Finding] = field(default_factory=list)

    # Review dimension coverage tracking
    dimension_coverage: dict[str, str] = field(default_factory=dict)

    # Token tracking
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class SpecManagerOutput:
    """Output from the Specification Manager."""

    step_id: str
    builder_spec_updates: list[str]  # Applied changes
    feedback_document: str
    escalations: list["Escalation"] = field(default_factory=list)

    # Status
    verdict: str = "pass"  # "pass", "fail"
    proceed_to: str | None = None  # Next step ID

    # Token tracking
    input_tokens: int = 0
    output_tokens: int = 0


# =============================================================================
# ESCALATIONS
# =============================================================================


@dataclass
class EscalationOption:
    """An option for resolving an escalation."""

    id: str
    label: str
    description: str


@dataclass
class Escalation:
    """A decision requiring human input."""

    id: str
    type: EscalationType
    urgency: EscalationUrgency
    step_id: str
    created_at: datetime

    # Context
    context: str
    question: str
    options: list[EscalationOption]
    recommendation: str | None = None
    attachments: list[dict[str, str]] | None = None  # [{title, content}, ...]

    # Resolution
    resolved_at: datetime | None = None
    decision: str | None = None
    rationale: str | None = None
    resolved_by: str | None = None


# =============================================================================
# HISTORY
# =============================================================================


@dataclass
class HistoryNode:
    """A node in the process history DAG."""

    id: str
    type: HistoryNodeType
    step_id: str | None
    timestamp: datetime
    parent_ids: list[str]
    data: dict[str, Any]

    # Snapshots for integrity
    canonical_spec_hash: str | None = None
    builder_spec_snapshot: str | None = None


# =============================================================================
# METRICS
# =============================================================================


@dataclass
class AgentMetrics:
    """Metrics for a single agent invocation."""

    agent_type: str
    model: str
    input_tokens: int
    output_tokens: int
    duration_seconds: float
    cost: float


@dataclass
class StepMetrics:
    """Metrics for a single build step."""

    step_id: str
    component: str
    started_at: datetime
    committed_at: datetime | None = None
    reviewed_at: datetime | None = None

    # Code metrics
    lines_added: int = 0
    lines_removed: int = 0
    files_changed: int = 0
    test_coverage: float = 0.0

    # Token usage
    builder_tokens: int = 0
    spec_reviewer_tokens: int = 0
    code_reviewer_tokens: int = 0
    spec_manager_tokens: int = 0

    # Cost
    total_cost: float = 0.0

    # Quality
    findings_count: int = 0
    blocking_findings_count: int = 0
    ci_first_pass: bool = True

    # Batching
    was_batched: bool = False
    batch_id: str | None = None
    batch_size: int = 0


@dataclass
class ProjectMetrics:
    """Aggregate metrics for a project run."""

    project_id: str
    started_at: datetime
    completed_at: datetime | None = None

    # Volume
    total_steps: int = 0
    completed_steps: int = 0
    total_loc: int = 0

    # Tokens
    total_tokens: int = 0
    builder_tokens: int = 0
    reviewer_tokens: int = 0

    # Cost
    total_cost: float = 0.0

    # Quality
    total_findings: int = 0
    resolved_findings: int = 0
    escalations: int = 0

    # Efficiency KPIs
    tokens_per_loc: float = 0.0
    cost_per_step: float = 0.0
    first_pass_rate: float = 0.0
    batching_efficiency: float = 0.0

    # Step metrics
    step_metrics: list[StepMetrics] = field(default_factory=list)


# =============================================================================
# CONTEXT
# =============================================================================


@dataclass
class BuilderContext:
    """Context provided to the Builder Agent."""

    specification: str  # Builder Specification content
    feedback: str  # Current feedback document
    codebase_path: Path  # Path to source code
    current_step: BuildStep
    previous_steps_summary: str | None = None
    ci_feedback: str | None = None  # CI failure output from previous attempt
    broken_file_contents: dict[str, str] | None = None  # path -> content for import errors
    existing_file_contents: dict[str, str] | None = None  # path -> content for CI retry fix mode


@dataclass
class SpecReviewerContext:
    """Context provided to the Specification Reviewer."""

    canonical_spec: str
    builder_spec: str
    proposed_changes: list[SpecChangeProposal]
    step_id: str


@dataclass
class CodeReviewerContext:
    """Context provided to the Code Reviewer."""

    canonical_spec: str
    builder_spec: str  # For drift detection
    code_diff: str
    ci_results: CIResults
    step_id: str
    commit_hash: str

    # Step scope — tells the reviewer what this step is supposed to do
    step_description: str | None = None
    step_requirements: list[str] | None = None

    # For batched reviews
    batch_contexts: list["CodeReviewerContext"] | None = None

    # Spec changes proposed by Builder (evaluated during review)
    spec_changes: list[SpecChangeProposal] | None = None


@dataclass
class SpecManagerContext:
    """Context provided to the Specification Manager."""

    canonical_spec: str
    builder_spec: str
    spec_eval: SpecReviewerOutput | None
    code_eval: CodeReviewerOutput
    step_id: str
