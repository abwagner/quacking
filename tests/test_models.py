"""Tests for Quacking data models."""

from datetime import datetime

from quacking.core.models import (
    BuildPlan,
    BuildStep,
    CIResults,
    CodeReviewerContext,
    ComponentPlan,
    Finding,
    FindingCategory,
    FindingSeverity,
    HistoryNodeType,
    ReviewQueueItem,
    SpecChangeProposal,
    SuiteResults,
)


class TestBuildStep:
    """Tests for BuildStep model."""

    def test_create_step(self):
        step = BuildStep(
            step_id="step-001",
            component="auth",
            description="Implement authentication",
            requirements=["REQ-001", "REQ-002"],
            dependencies=[],
        )

        assert step.step_id == "step-001"
        assert step.component == "auth"
        assert len(step.requirements) == 2
        assert step.dependencies == []

    def test_step_with_dependencies(self):
        step = BuildStep(
            step_id="step-002",
            component="auth",
            description="Implement login flow",
            requirements=["REQ-003"],
            dependencies=["step-001"],
        )

        assert step.dependencies == ["step-001"]

    def test_step_defaults(self):
        step = BuildStep(
            step_id="step-003",
            component="api",
            description="Create API endpoint",
            requirements=["REQ-004"],
            dependencies=[],
        )

        assert step.estimated_loc == 0
        assert step.estimated_hours == 0.0
        assert step.parallelizable is True
        assert step.testing_requirements == []


class TestBuildPlan:
    """Tests for BuildPlan model."""

    def test_create_plan(self):
        steps = [
            BuildStep(
                step_id="step-001",
                component="setup",
                description="Setup",
                requirements=["REQ-001"],
                dependencies=[],
            ),
            BuildStep(
                step_id="step-002",
                component="core",
                description="Implement",
                requirements=["REQ-002"],
                dependencies=["step-001"],
            ),
        ]

        components = [
            ComponentPlan(
                name="setup",
                description="Project setup",
                steps=["step-001"],
                dependencies=[],
            ),
            ComponentPlan(
                name="core",
                description="Core functionality",
                steps=["step-002"],
                dependencies=["setup"],
            ),
        ]

        plan = BuildPlan(
            project_id="test-project",
            created_at=datetime.now(),
            components=components,
            steps=steps,
        )

        assert plan.project_id == "test-project"
        assert len(plan.steps) == 2
        assert len(plan.components) == 2

    def test_get_step(self):
        steps = [
            BuildStep(
                step_id="step-001",
                component="setup",
                description="Setup",
                requirements=["REQ-001"],
                dependencies=[],
            ),
            BuildStep(
                step_id="step-002",
                component="core",
                description="Implement",
                requirements=["REQ-002"],
                dependencies=[],
            ),
        ]

        plan = BuildPlan(
            project_id="test-project",
            created_at=datetime.now(),
            components=[],
            steps=steps,
        )

        step = plan.get_step("step-001")
        assert step is not None
        assert step.description == "Setup"

        missing = plan.get_step("step-999")
        assert missing is None

    def test_get_dependent_steps(self):
        steps = [
            BuildStep(
                step_id="step-001",
                component="setup",
                description="Setup",
                requirements=["REQ-001"],
                dependencies=[],
            ),
            BuildStep(
                step_id="step-002",
                component="core",
                description="Feature A",
                requirements=["REQ-002"],
                dependencies=["step-001"],
            ),
            BuildStep(
                step_id="step-003",
                component="core",
                description="Feature B",
                requirements=["REQ-003"],
                dependencies=["step-001"],
            ),
        ]

        plan = BuildPlan(
            project_id="test-project",
            created_at=datetime.now(),
            components=[],
            steps=steps,
        )

        dependents = plan.get_dependent_steps("step-001")
        assert len(dependents) == 2
        assert "step-002" in dependents
        assert "step-003" in dependents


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
        test_results = SuiteResults(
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


class TestReviewQueueItemSpecChanges:
    """Tests for spec_changes field on ReviewQueueItem."""

    def test_review_queue_item_default_none(self):
        item = ReviewQueueItem(
            step_id="step-1",
            commit_hash="abc123",
            queued_at=datetime.now(),
        )
        assert item.spec_changes is None

    def test_review_queue_item_with_spec_changes(self):
        changes = [
            SpecChangeProposal(
                id="SC-001",
                step_id="step-1",
                change_type="clarification",
                section="## API",
                proposed_text="Add rate limiting",
            ),
        ]
        item = ReviewQueueItem(
            step_id="step-1",
            commit_hash="abc123",
            queued_at=datetime.now(),
            spec_changes=changes,
        )
        assert item.spec_changes is not None
        assert len(item.spec_changes) == 1
        assert item.spec_changes[0].id == "SC-001"


class TestCodeReviewerContextSpecChanges:
    """Tests for spec_changes field on CodeReviewerContext."""

    def test_context_default_none(self):
        context = CodeReviewerContext(
            canonical_spec="# Spec",
            builder_spec="# Builder",
            code_diff="+code",
            ci_results=None,
            step_id="step-1",
            commit_hash="abc123",
        )
        assert context.spec_changes is None

    def test_context_with_spec_changes(self):
        changes = [
            SpecChangeProposal(
                id="SC-002",
                step_id="step-1",
                change_type="expansion",
                section="## Features",
                proposed_text="Add caching layer",
                rationale="Performance requirement",
            ),
        ]
        context = CodeReviewerContext(
            canonical_spec="# Spec",
            builder_spec="# Builder",
            code_diff="+code",
            ci_results=None,
            step_id="step-1",
            commit_hash="abc123",
            spec_changes=changes,
        )
        assert len(context.spec_changes) == 1
        assert context.spec_changes[0].change_type == "expansion"


class TestHistoryNodeTypePlanReviewed:
    """Tests for PLAN_REVIEWED history node type."""

    def test_plan_reviewed_enum_exists(self):
        assert hasattr(HistoryNodeType, "PLAN_REVIEWED")
        assert HistoryNodeType.PLAN_REVIEWED.value == "plan_reviewed"
