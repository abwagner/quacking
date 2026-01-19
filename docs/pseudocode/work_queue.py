"""
VDD Work Queue Structures - Queue items for build and review scheduling.

These dataclasses define the structure of items in the build and review queues,
as well as CI/CD results that flow through the system.
"""

from dataclasses import dataclass
from typing import List, Optional, Literal
from datetime import datetime


@dataclass
class BuildQueueItem:
    """Item in the build queue awaiting Builder processing"""
    step_id: str
    component: str
    dependencies: List[str]  # Step IDs that must complete review first
    status: Literal["pending", "in_progress", "committed", "ci_passed", "reviewed"]
    assigned_at: Optional[datetime]
    commit_hash: Optional[str]
    ci_results: Optional["CIResults"]  # Results from hooks/runners


@dataclass
class ReviewQueueItem:
    """Item in the review queue awaiting adversarial review"""
    step_id: str
    commit_hash: str
    queued_at: datetime
    status: Literal["pending", "batched", "in_progress", "complete"]
    ci_results: "CIResults"  # Must have CI results before review
    findings: Optional["AdversaryFindings"]
    batch_id: Optional[str]  # If part of a batch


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
class ReviewBatch:
    """Batch of steps to review together for cost efficiency"""
    batch_id: str
    step_ids: List[str]
    created_at: datetime
    status: Literal["accumulating", "ready", "in_progress", "complete"]
    combined_context: Optional[str]  # Merged context for batch review


@dataclass
class TestResults:
    """Results from a test suite execution"""
    passed: int
    failed: int
    skipped: int
    errors: List[str]
    duration_seconds: float


@dataclass
class SecurityResults:
    """Results from security scanning"""
    findings: List[dict]
    severity_counts: dict  # {"critical": 0, "high": 1, ...}


@dataclass
class AdversaryFindings:
    """Findings from adversarial review"""
    step_id: str
    findings: List[dict]
    blocking_count: int
    verdict: Literal["pass", "fail"]


@dataclass
class PreCommitResults:
    """Results from pre-commit hooks"""
    passed: bool
    blocking_failure: Optional[str]
    results: dict
