"""
VDD Tracking Schema - Dataclass definitions for project and step metrics.

These schemas define the structure for tracking efficiency and effectiveness
metrics throughout the VDD process.
"""

from dataclasses import dataclass


@dataclass
class ProjectMetrics:
    """Aggregate metrics for an entire VDD project run"""

    project_id: str
    run_id: str  # For A/B comparisons

    # Configuration (for benchmarking)
    builder_model: str
    adversary_model: str
    spec_manager_model: str
    batching_enabled: bool
    batch_config: dict

    # Timing
    total_duration_seconds: int
    planning_duration_seconds: int
    building_duration_seconds: int
    review_duration_seconds: int
    human_wait_seconds: int  # Time waiting for human input

    # Volume
    total_steps: int
    total_commits: int
    total_lines_of_code: int
    total_test_count: int

    # Token usage
    total_tokens: int
    builder_tokens: int
    adversary_tokens: int
    spec_manager_tokens: int
    planning_tokens: int
    tokens_per_loc: float  # Tokens per line of code

    # Cost
    total_cost: float
    cost_per_step: float
    cost_per_loc: float
    batching_savings: float

    # Quality - Retries & Failures
    ci_failures: int
    ci_failure_rate: float  # ci_failures / total_commits
    adversary_blocking_findings: int
    steps_with_findings: int
    finding_rate: float  # steps_with_findings / total_steps

    # Quality - Specifications
    spec_changes_proposed: int
    spec_changes_approved: int
    spec_changes_rejected: int
    spec_changes_escalated: int
    spec_approval_rate: float

    # Quality - Code
    average_test_coverage: float
    tests_per_function: float
    security_findings: int

    # Efficiency
    parallelization_ratio: float  # Actual parallel time / sequential time
    builder_utilization: float  # Time building / total time
    adversary_utilization: float
    human_intervention_count: int
    avg_human_response_time: float


@dataclass
class StepEfficiencyMetrics:
    """Per-step metrics for granular analysis"""

    step_id: str

    # Retry tracking
    build_attempts: int  # Should be 1 in forward-only model
    ci_attempts: int  # Pre-commit hook retries

    # Token efficiency
    tokens_used: int
    tokens_per_loc: float
    context_size_at_start: int  # Builder's context window usage

    # Time efficiency
    build_time_seconds: int
    review_time_seconds: int
    wait_time_seconds: int  # Waiting for dependencies

    # Quality indicators
    first_attempt_ci_pass: bool
    findings_count: int
    blocking_findings: int
    required_human_input: bool

    # Batching
    was_batched: bool
    batch_wait_time: int  # Time spent waiting for batch
    batch_size: int
