"""
VDD Metrics - Tracking schemas and KPI definitions.

This module defines the data structures for tracking efficiency and
effectiveness metrics throughout the VDD process.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List


# =============================================================================
# STEP METRICS (GUI Section 9.2.2)
# =============================================================================

@dataclass
class StepMetrics:
    """Per-step metrics for tracking and refinement"""
    step_id: str
    component: str

    # Timing
    started_at: datetime
    build_completed_at: Optional[datetime]
    review_completed_at: Optional[datetime]
    total_duration_seconds: Optional[int]

    # Token usage (critical for refinement)
    builder_input_tokens: int
    builder_output_tokens: int
    spec_adversary_input_tokens: int
    spec_adversary_output_tokens: int
    code_adversary_input_tokens: int
    code_adversary_output_tokens: int
    spec_manager_input_tokens: int
    spec_manager_output_tokens: int
    total_tokens: int

    # Cost
    builder_cost: float
    adversary_cost: float
    total_cost: float

    # Quality indicators
    ci_pass_first_attempt: bool
    findings_count: int
    blocking_findings_count: int
    spec_changes_proposed: int
    spec_changes_approved: int
    spec_changes_rejected: int

    # Code metrics
    lines_added: int
    lines_modified: int
    test_coverage_percent: float
    tests_written: int
    tests_passed: int
    tests_failed: int

    # Batch info (for cost analysis)
    was_batched: bool
    batch_id: Optional[str]
    batch_size: Optional[int]


# =============================================================================
# PROJECT METRICS (Section 10.1)
# =============================================================================

@dataclass
class ProjectMetrics:
    """Aggregate metrics for entire project"""
    project_id: str

    # Totals
    total_steps: int
    total_tokens: int
    total_cost: float
    total_duration_seconds: int

    # Code metrics
    total_lines_of_code: int
    average_test_coverage: float

    # Efficiency
    tokens_per_loc: float
    cost_per_step: float

    # Quality
    finding_rate: float  # steps_with_findings / total_steps
    spec_approval_rate: float  # approved / proposed


@dataclass
class AgentMetrics:
    """Per-agent token and cost tracking"""
    agent_type: str  # "builder" | "spec_adversary" | "code_adversary" | "spec_manager"
    model: str

    # Token usage
    input_tokens: int
    output_tokens: int
    total_tokens: int

    # Cost
    cost: float

    # Timing
    total_api_time_seconds: float
    average_response_time_seconds: float


@dataclass
class StepTrackingRecord:
    """Full tracking record for a step (Section 10.1)"""
    step_id: str
    component: str
    started_at: datetime
    completed_at: Optional[datetime]

    # Builder metrics
    builder_input_tokens: int
    builder_output_tokens: int
    builder_cost: float

    # Adversary metrics
    adversary_input_tokens: int
    adversary_output_tokens: int
    adversary_cost: float

    # CI results
    ci_pass_first_attempt: bool
    test_coverage: float

    # Findings
    findings_count: int
    blocking_findings: int

    # Spec changes
    spec_changes_proposed: int
    spec_changes_approved: int

    # Batching info
    was_batched: bool
    batch_wait_time: int  # Time spent waiting for batch
    batch_size: int


# =============================================================================
# GIT METRICS STORE (Section 9.2.3)
# =============================================================================

class GitMetricsStore:
    """Store VDD metrics in git for versioning and analysis"""

    def __init__(self, repo_path: "Path", project_id: str):
        import git
        self.repo = git.Repo(repo_path)
        self.project_id = project_id
        self.metrics_branch = f"vdd/{project_id}/metrics"

    def record_step_metrics(self, metrics: StepMetrics):
        """Commit step metrics to the metrics branch"""
        import json
        from dataclasses import asdict
        from pathlib import Path

        # Checkout metrics branch
        self.repo.git.checkout(self.metrics_branch)

        # Write metrics file
        metrics_file = Path(f"steps/{metrics.step_id}.json")
        metrics_file.parent.mkdir(parents=True, exist_ok=True)
        metrics_file.write_text(json.dumps(asdict(metrics), indent=2, default=str))

        # Commit
        self.repo.index.add([str(metrics_file)])
        self.repo.index.commit(
            f"metrics: step {metrics.step_id} - {metrics.total_tokens} tokens, ${metrics.total_cost:.4f}"
        )

        # Return to main
        self.repo.git.checkout("main")

    def get_project_metrics(self) -> List[StepMetrics]:
        """Load all metrics for analysis"""
        import json
        from pathlib import Path

        self.repo.git.checkout(self.metrics_branch)

        metrics = []
        for f in Path("steps").glob("*.json"):
            data = json.loads(f.read_text())
            metrics.append(StepMetrics(**data))

        self.repo.git.checkout("main")
        return metrics

    def compare_runs(self, run1_id: str, run2_id: str) -> "ComparisonReport":
        """Compare metrics between two runs for benchmarking"""
        # Use git tags or branches for different runs
        pass


# =============================================================================
# KEY PERFORMANCE INDICATORS
# =============================================================================

# Efficiency KPIs (Section 10.2.1)
# | KPI | Formula | Target | Description |
# |-----|---------|--------|-------------|
# | Tokens per LOC | total_tokens / lines_of_code | <100 | Lower is more efficient |
# | Cost per Step | total_cost / steps | <$1.00 | Direct cost efficiency |
# | First-Pass CI Rate | ci_passes / commits | >90% | Builder code quality |
# | Batching Efficiency | tokens_saved / tokens_without_batch | >30% | Batch optimization |
# | Builder Utilization | building_time / (building + waiting) | >70% | Parallel efficiency |
# | Human Wait Ratio | human_wait / total_time | <10% | Automation level |

# Effectiveness KPIs (Section 10.2.2)
# | KPI | Formula | Target | Description |
# |-----|---------|--------|-------------|
# | Finding Rate | steps_with_findings / total_steps | TBD | Adversary catching issues |
# | Spec Approval Rate | approved / proposed | TBD | Builder understanding spec |
# | Test Coverage | covered_lines / total_lines | TBD | Code quality |
# | Security Finding Rate | security_findings / steps | TBD | Security posture |
# | Escalation Rate | escalations / total_decisions | TBD | Automation boundary |

# Note: Effectiveness KPI targets are left blank until benchmark results
# establish baseline values. See Section 11 for benchmarking process.


@dataclass
class ComparisonReport:
    """Report comparing multiple benchmark runs"""
    runs: List["BenchmarkRun"]
    cost_ranking: List["BenchmarkRun"]
    quality_ranking: List["BenchmarkRun"]
    speed_ranking: List["BenchmarkRun"]
    efficiency_ranking: List["BenchmarkRun"]
    recommendation: str


class BenchmarkRun:
    """Placeholder for benchmark run data"""
    pass
