"""Tests for Feud data models."""

import pytest
from datetime import datetime

from feud.core.models import (
    BuildPlan,
    BuildStep,
    Finding,
    FindingCategory,
    FindingSeverity,
    StepStatus,
    CIResults,
    TestSuiteResults,
)


class TestBuildStep:
    """Tests for BuildStep model."""

    def test_create_step(self):
        step = BuildStep(
            step_id="step-001",
            description="Implement authentication",
            requirements=["REQ-001", "REQ-002"],
        )

        assert step.step_id == "step-001"
        assert step.status == StepStatus.PENDING
        assert len(step.requirements) == 2

    def test_step_with_dependencies(self):
        step = BuildStep(
            step_id="step-002",
            description="Implement login flow",
            requirements=["REQ-003"],
            dependencies=["step-001"],
        )

        assert step.dependencies == ["step-001"]


class TestBuildPlan:
    """Tests for BuildPlan model."""

    def test_create_plan(self):
        steps = [
            BuildStep(step_id="step-001", description="Setup", requirements=["REQ-001"]),
            BuildStep(step_id="step-002", description="Implement", requirements=["REQ-002"]),
        ]

        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test-project",
            steps=steps,
        )

        assert plan.plan_id == "plan-001"
        assert len(plan.steps) == 2

    def test_get_step(self):
        steps = [
            BuildStep(step_id="step-001", description="Setup", requirements=["REQ-001"]),
            BuildStep(step_id="step-002", description="Implement", requirements=["REQ-002"]),
        ]

        plan = BuildPlan(
            plan_id="plan-001",
            project_id="test-project",
            steps=steps,
        )

        step = plan.get_step("step-001")
        assert step is not None
        assert step.description == "Setup"

        missing = plan.get_step("step-999")
        assert missing is None


class TestFinding:
    """Tests for Finding model."""

    def test_create_finding(self):
        finding = Finding(
            id="F-001",
            step_id="step-001",
            commit_hash="abc123",
            category=FindingCategory.SPEC_VIOLATION,
            severity=FindingSeverity.HIGH,
            description="Missing input validation",
            blocking=True,
        )

        assert finding.id == "F-001"
        assert finding.category == FindingCategory.SPEC_VIOLATION
        assert finding.blocking is True

    def test_finding_with_citations(self):
        finding = Finding(
            id="F-002",
            step_id="step-001",
            commit_hash="abc123",
            category=FindingCategory.SECURITY,
            severity=FindingSeverity.CRITICAL,
            description="SQL injection vulnerability",
            evidence="User input passed directly to query",
            canonical_citations=["REQ-SEC-001", "REQ-SEC-002"],
        )

        assert len(finding.canonical_citations) == 2


class TestCIResults:
    """Tests for CIResults model."""

    def test_create_ci_results(self):
        results = CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            lint_passed=True,
            type_check_passed=True,
            coverage_overall=85.5,
        )

        assert results.lint_passed is True
        assert results.coverage_overall == 85.5

    def test_ci_results_with_tests(self):
        test_results = TestSuiteResults(
            total=10,
            passed=9,
            failed=1,
            skipped=0,
            duration_seconds=5.2,
        )

        results = CIResults(
            commit_hash="abc123",
            timestamp=datetime.now(),
            unit_tests=test_results,
        )

        assert results.unit_tests.total == 10
        assert results.unit_tests.passed == 9
