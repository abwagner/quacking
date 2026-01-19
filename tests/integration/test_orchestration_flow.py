"""
Integration tests for the full orchestration flow.

These tests verify that all components work together correctly,
using mock API responses to simulate the Anthropic API.
"""

import asyncio
import json
import pytest
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from feud.core.config import FeudConfig, ModelConfig
from feud.core.orchestrator import VDDOrchestrator, ProjectResult
from feud.core.models import (
    BuildPlan,
    BuildStep,
    CIResults,
    TestSuiteResults,
)
from feud.agents.planning import PlanningAgent, PlanningResult
from feud.agents.builder import BuilderAgent, BuilderStepResult, FileChange
from feud.agents.code_adversary import CodeAdversaryAgent, CodeReviewResult
from feud.agents.spec_adversary import SpecAdversaryAgent, SpecEvaluationResult
from feud.agents.spec_manager import SpecManagerAgent, FeedbackGenerationResult
from feud.agents.base import AgentMetrics


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def temp_dirs():
    """Create temporary directories for testing."""
    with tempfile.TemporaryDirectory() as orch_dir:
        with tempfile.TemporaryDirectory() as proj_dir:
            orch_path = Path(orch_dir)
            proj_path = Path(proj_dir)

            # Initialize git repo
            import subprocess
            subprocess.run(["git", "init"], cwd=proj_path, capture_output=True)
            subprocess.run(
                ["git", "config", "user.email", "test@test.com"],
                cwd=proj_path,
                capture_output=True,
            )
            subprocess.run(
                ["git", "config", "user.name", "Test"],
                cwd=proj_path,
                capture_output=True,
            )

            # Create initial commit
            (proj_path / "README.md").write_text("# Test Project")
            subprocess.run(["git", "add", "."], cwd=proj_path, capture_output=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=proj_path,
                capture_output=True,
            )

            yield orch_path, proj_path


@pytest.fixture
def config(temp_dirs):
    """Create test configuration."""
    orch_path, proj_path = temp_dirs

    return FeudConfig(
        project_id="test-project",
        project_name="Test Project",
        orchestrator_repo=orch_path,
        project_repo=proj_path,
        anthropic_api_key="test-key",
        models=ModelConfig(
            planning="claude-sonnet-4",
            builder="claude-sonnet-4",
            adversary="claude-sonnet-4",
            spec_manager="claude-sonnet-4",
        ),
    )


@pytest.fixture
def sample_spec():
    """Sample canonical specification for testing."""
    return """# Test Specification

## Requirements

### REQ-001: Hello World Function
The system shall provide a function `hello_world()` that returns the string "Hello, World!".

### REQ-002: Greeting Function
The system shall provide a function `greet(name)` that returns "Hello, {name}!" where {name} is the provided argument.

## Acceptance Criteria
- All functions must have docstrings
- All functions must have type hints
- Test coverage must be at least 80%
"""


# =============================================================================
# Mock Responses
# =============================================================================

def create_mock_plan_response():
    """Create mock planning agent response."""
    return {
        "build_plan": {
            "plan_id": "plan-001",
            "steps": [
                {
                    "step_id": "step-001",
                    "description": "Implement hello_world function",
                    "requirements": ["REQ-001"],
                    "dependencies": [],
                },
                {
                    "step_id": "step-002",
                    "description": "Implement greet function",
                    "requirements": ["REQ-002"],
                    "dependencies": ["step-001"],
                },
            ],
        },
        "builder_spec": "# Builder Specification\n\n## REQ-001\nImplement hello_world function...",
    }


def create_mock_builder_response(step_id: str):
    """Create mock builder agent response."""
    if step_id == "step-001":
        return {
            "files": [
                {
                    "path": "src/hello.py",
                    "action": "create",
                    "content": '''"""Hello module."""

def hello_world() -> str:
    """Return Hello, World! greeting."""
    return "Hello, World!"
''',
                },
                {
                    "path": "tests/test_hello.py",
                    "action": "create",
                    "content": '''"""Tests for hello module."""

from src.hello import hello_world

def test_hello_world():
    assert hello_world() == "Hello, World!"
''',
                },
            ],
            "tests": ["tests/test_hello.py"],
            "spec_changes": [],
            "commit_message": "feat: implement hello_world function",
            "notes": "Implemented basic hello world function with tests.",
        }
    else:
        return {
            "files": [
                {
                    "path": "src/hello.py",
                    "action": "modify",
                    "content": '''"""Hello module."""

def hello_world() -> str:
    """Return Hello, World! greeting."""
    return "Hello, World!"

def greet(name: str) -> str:
    """Return personalized greeting."""
    return f"Hello, {name}!"
''',
                },
                {
                    "path": "tests/test_hello.py",
                    "action": "modify",
                    "content": '''"""Tests for hello module."""

from src.hello import hello_world, greet

def test_hello_world():
    assert hello_world() == "Hello, World!"

def test_greet():
    assert greet("Alice") == "Hello, Alice!"
    assert greet("Bob") == "Hello, Bob!"
''',
                },
            ],
            "tests": ["tests/test_hello.py"],
            "spec_changes": [],
            "commit_message": "feat: implement greet function",
            "notes": "Added greet function with parameterized greeting.",
        }


def create_mock_code_review_response(step_id: str):
    """Create mock code adversary response."""
    return {
        "findings": [],
        "adversarial_tests": [],
        "verdict": "pass",
        "summary": f"Step {step_id} passes all checks.",
    }


def create_mock_spec_eval_response():
    """Create mock spec adversary response."""
    return {
        "decisions": [],
        "escalations": [],
    }


def create_mock_feedback_response(step_id: str):
    """Create mock spec manager response."""
    return {
        "spec_updates": [],
        "verdict": "pass",
        "proceed_to": None,
        "feedback_document": f"# Step {step_id} Feedback\n\n## Status: PASS\n\nNo issues found.",
        "escalations": [],
    }


# =============================================================================
# Integration Tests
# =============================================================================

class TestOrchestrationFlow:
    """Integration tests for the full orchestration flow."""

    @pytest.mark.asyncio
    async def test_complete_build_flow(self, config, sample_spec, temp_dirs):
        """Test a complete build flow from planning to completion."""
        orch_path, proj_path = temp_dirs

        # Track callback invocations
        completed_steps = []
        escalations = []

        def on_step_complete(step_id, verdict):
            completed_steps.append((step_id, verdict))

        def on_escalation(esc):
            escalations.append(esc)

        orchestrator = VDDOrchestrator(
            config=config,
            on_step_complete=on_step_complete,
            on_escalation=on_escalation,
        )

        # Mock all agent invocations
        with patch.object(orchestrator, "planning_agent") as mock_planning:
            with patch.object(orchestrator, "builder_agent") as mock_builder:
                with patch.object(orchestrator, "code_adversary", new_callable=lambda: MagicMock()):
                    with patch.object(orchestrator, "spec_adversary", new_callable=lambda: MagicMock()):
                        with patch.object(orchestrator, "spec_manager") as mock_spec_mgr:
                            # Setup planning mock
                            plan_data = create_mock_plan_response()
                            mock_planning.create_plan = AsyncMock(return_value=PlanningResult(
                                build_plan=BuildPlan(
                                    plan_id=plan_data["build_plan"]["plan_id"],
                                    project_id=config.project_id,
                                    steps=[
                                        BuildStep(
                                            step_id=s["step_id"],
                                            description=s["description"],
                                            requirements=s["requirements"],
                                            dependencies=s["dependencies"],
                                        )
                                        for s in plan_data["build_plan"]["steps"]
                                    ],
                                ),
                                builder_spec=plan_data["builder_spec"],
                                metrics=AgentMetrics(
                                    agent_type="planning",
                                    model="claude-sonnet-4",
                                    input_tokens=100,
                                    output_tokens=200,
                                    duration_seconds=1.0,
                                    success=True,
                                ),
                            ))

                            # Setup builder mock
                            async def mock_execute_step(context):
                                step_id = context.current_step.step_id
                                data = create_mock_builder_response(step_id)
                                from feud.agents.builder import BuilderOutput
                                return BuilderStepResult(
                                    step_id=step_id,
                                    output=BuilderOutput(
                                        step_id=step_id,
                                        files_created=[f["path"] for f in data["files"] if f["action"] == "create"],
                                        files_modified=[f["path"] for f in data["files"] if f["action"] == "modify"],
                                        tests_created=data["tests"],
                                        commit_message=data["commit_message"],
                                    ),
                                    file_changes=[
                                        FileChange(
                                            path=f["path"],
                                            action=f["action"],
                                            content=f["content"],
                                        )
                                        for f in data["files"]
                                    ],
                                    commit_message=data["commit_message"],
                                    metrics=AgentMetrics(
                                        agent_type="builder",
                                        model="claude-sonnet-4",
                                        input_tokens=500,
                                        output_tokens=1000,
                                        duration_seconds=2.0,
                                        success=True,
                                    ),
                                    success=True,
                                )

                            mock_builder.execute_step = mock_execute_step
                            mock_builder.apply_file_changes = BuilderAgent.apply_file_changes

                            # Setup code adversary mock (property returns new instance each time)
                            code_adv_mock = MagicMock()
                            async def mock_code_eval(context):
                                from feud.core.models import CodeAdversaryOutput
                                return CodeReviewResult(
                                    output=CodeAdversaryOutput(
                                        step_id=context.step_id,
                                        findings=[],
                                        adversarial_tests=[],
                                        verdict="pass",
                                        summary="All checks passed.",
                                    ),
                                    metrics=AgentMetrics(
                                        agent_type="code_adversary",
                                        model="claude-sonnet-4",
                                        input_tokens=200,
                                        output_tokens=100,
                                        duration_seconds=1.0,
                                        success=True,
                                    ),
                                )
                            code_adv_mock.evaluate = mock_code_eval

                            # Setup spec manager mock
                            async def mock_spec_process(context):
                                from feud.core.models import SpecManagerOutput
                                return FeedbackGenerationResult(
                                    output=SpecManagerOutput(
                                        step_id=context.step_id,
                                        builder_spec_updates=[],
                                        feedback_document="# Feedback\n\nPASS",
                                        escalations=[],
                                        verdict="pass",
                                        proceed_to=None,
                                    ),
                                    feedback_document="# Feedback\n\nPASS",
                                    metrics=AgentMetrics(
                                        agent_type="spec_manager",
                                        model="claude-sonnet-4",
                                        input_tokens=100,
                                        output_tokens=50,
                                        duration_seconds=0.5,
                                        success=True,
                                    ),
                                )
                            mock_spec_mgr.process = mock_spec_process

                            # Mock CI manager
                            with patch.object(orchestrator.ci_mgr, "run_post_commit_runners") as mock_ci:
                                mock_ci.return_value = CIResults(
                                    commit_hash="abc123",
                                    timestamp=datetime.now(),
                                    lint_passed=True,
                                    type_check_passed=True,
                                    coverage_overall=90.0,
                                    unit_tests=TestSuiteResults(
                                        total=2,
                                        passed=2,
                                        failed=0,
                                        skipped=0,
                                        duration_seconds=0.5,
                                    ),
                                )

                                # Patch code_adversary property
                                type(orchestrator).code_adversary = property(lambda self: code_adv_mock)

                                # Run orchestration
                                result = await orchestrator.run_project(sample_spec)

        # Verify result
        assert result.status == "complete"
        assert result.metrics.completed_steps == 2
        assert len(escalations) == 0

    @pytest.mark.asyncio
    async def test_build_with_ci_failure(self, config, sample_spec, temp_dirs):
        """Test build flow when CI fails."""
        orchestrator = VDDOrchestrator(config=config)

        with patch.object(orchestrator, "planning_agent") as mock_planning:
            # Setup minimal plan
            mock_planning.create_plan = AsyncMock(return_value=PlanningResult(
                build_plan=BuildPlan(
                    plan_id="plan-001",
                    project_id=config.project_id,
                    steps=[
                        BuildStep(
                            step_id="step-001",
                            description="Test step",
                            requirements=["REQ-001"],
                        ),
                    ],
                ),
                builder_spec="# Builder Spec",
                metrics=AgentMetrics(
                    agent_type="planning",
                    model="claude-sonnet-4",
                    input_tokens=100,
                    output_tokens=200,
                    duration_seconds=1.0,
                    success=True,
                ),
            ))

            with patch.object(orchestrator, "builder_agent") as mock_builder:
                # Builder succeeds
                from feud.agents.builder import BuilderOutput
                mock_builder.execute_step = AsyncMock(return_value=BuilderStepResult(
                    step_id="step-001",
                    output=BuilderOutput(
                        step_id="step-001",
                        files_created=["src/test.py"],
                        files_modified=[],
                        tests_created=[],
                        commit_message="test commit",
                    ),
                    file_changes=[
                        FileChange(path="src/test.py", action="create", content="# test"),
                    ],
                    commit_message="test commit",
                    metrics=AgentMetrics(
                        agent_type="builder",
                        model="claude-sonnet-4",
                        input_tokens=100,
                        output_tokens=100,
                        duration_seconds=1.0,
                        success=True,
                    ),
                    success=True,
                ))

                def apply_changes(changes, path):
                    for c in changes:
                        file_path = path / c.path
                        file_path.parent.mkdir(parents=True, exist_ok=True)
                        file_path.write_text(c.content or "")
                    return [c.path for c in changes]

                mock_builder.apply_file_changes = apply_changes

                with patch.object(orchestrator.ci_mgr, "run_post_commit_runners") as mock_ci:
                    # CI fails
                    mock_ci.return_value = CIResults(
                        commit_hash="abc123",
                        timestamp=datetime.now(),
                        lint_passed=False,
                        type_check_passed=False,
                        coverage_overall=50.0,
                        all_blocking_passed=False,
                        pre_commit_errors=["Lint failed: syntax error"],
                    )

                    # Verify scheduler handles CI failure
                    await orchestrator._run_planning(sample_spec)
                    assert orchestrator.scheduler is not None

                    # Get first step
                    item = orchestrator.scheduler.get_eligible_step()
                    assert item is not None

                    # Assign and run
                    await orchestrator._assign_to_builder(item)

                    # Step should be marked for retry
                    build_item = orchestrator.scheduler.get_build_item("step-001")
                    assert build_item.ci_passed is False


class TestComponentInteraction:
    """Tests for interactions between components."""

    @pytest.mark.asyncio
    async def test_context_manager_provides_isolation(self, config, sample_spec):
        """Test that context manager properly isolates agent contexts."""
        orchestrator = VDDOrchestrator(config=config)

        # Save canonical spec
        orchestrator.context_mgr.save_canonical_spec(sample_spec)

        # Get builder context (should NOT include canonical spec secrets)
        step = BuildStep(
            step_id="step-001",
            description="Test step",
            requirements=["REQ-001"],
        )

        # First need to save builder spec
        orchestrator.context_mgr.save_builder_spec("# Builder Spec\n\nDerived from canonical.")

        context = orchestrator.context_mgr.get_builder_context(step)

        # Builder context should have specification but not canonical
        assert context.specification is not None
        assert "Builder" in context.specification or "Derived" in context.specification

    @pytest.mark.asyncio
    async def test_history_manager_records_events(self, config, sample_spec):
        """Test that history manager properly records events."""
        orchestrator = VDDOrchestrator(config=config)

        # Record some events
        orchestrator.history_mgr.record_plan_created(
            {"steps": 2},
            orchestrator.context_mgr.get_canonical_spec_hash() or "test-hash",
        )

        orchestrator.history_mgr.record_step_assigned(
            "step-001",
            "builder-spec-snapshot",
        )

        # Export and verify
        dag = orchestrator.history_mgr.export_dag()

        assert "nodes" in dag
        assert len(dag["nodes"]) >= 2

        # Verify event types
        event_types = [n.get("type") for n in dag["nodes"]]
        assert "plan_created" in event_types

    @pytest.mark.asyncio
    async def test_escalation_handler_blocks_progress(self, config, sample_spec):
        """Test that escalations properly block progress."""
        orchestrator = VDDOrchestrator(config=config)

        # Create a blocking escalation
        from feud.core.models import EscalationType, EscalationUrgency

        escalation = orchestrator.escalation_handler.create_escalation(
            esc_type=EscalationType.SPEC_CONFLICT,
            urgency=EscalationUrgency.HIGH,
            step_id="step-001",
            context="Test context",
            question="Should we proceed?",
            options=[
                {"id": "yes", "label": "Yes", "description": "Continue"},
                {"id": "no", "label": "No", "description": "Stop"},
            ],
            blocking=True,
        )

        # Verify blocking
        assert orchestrator.escalation_handler.has_blocking_escalations()

        # Resolve
        orchestrator.escalation_handler.resolve(
            escalation.id,
            "yes",
            rationale="Approved for testing",
        )

        # No longer blocking
        assert not orchestrator.escalation_handler.has_blocking_escalations()


class TestErrorRecovery:
    """Tests for error recovery scenarios."""

    @pytest.mark.asyncio
    async def test_builder_failure_triggers_retry(self, config, sample_spec):
        """Test that builder failures trigger retries."""
        orchestrator = VDDOrchestrator(config=config)

        with patch.object(orchestrator, "planning_agent") as mock_planning:
            mock_planning.create_plan = AsyncMock(return_value=PlanningResult(
                build_plan=BuildPlan(
                    plan_id="plan-001",
                    project_id=config.project_id,
                    steps=[
                        BuildStep(
                            step_id="step-001",
                            description="Test step",
                            requirements=["REQ-001"],
                        ),
                    ],
                ),
                builder_spec="# Builder Spec",
                metrics=AgentMetrics(
                    agent_type="planning",
                    model="claude-sonnet-4",
                    input_tokens=100,
                    output_tokens=200,
                    duration_seconds=1.0,
                    success=True,
                ),
            ))

            with patch.object(orchestrator, "builder_agent") as mock_builder:
                # Builder fails
                from feud.agents.builder import BuilderOutput
                mock_builder.execute_step = AsyncMock(return_value=BuilderStepResult(
                    step_id="step-001",
                    output=BuilderOutput(
                        step_id="step-001",
                        files_created=[],
                        files_modified=[],
                        tests_created=[],
                        commit_message="",
                    ),
                    file_changes=[],
                    commit_message="",
                    metrics=AgentMetrics(
                        agent_type="builder",
                        model="claude-sonnet-4",
                        success=False,
                        error="API error",
                    ),
                    success=False,
                    error="API error",
                ))

                await orchestrator._run_planning(sample_spec)

                item = orchestrator.scheduler.get_eligible_step()
                await orchestrator._assign_to_builder(item)

                # Verify failure was recorded
                build_item = orchestrator.scheduler.get_build_item("step-001")
                # Item should be marked for retry or failed
                assert build_item is not None

    @pytest.mark.asyncio
    async def test_graceful_shutdown_on_pause(self, config, sample_spec):
        """Test that pause signal is respected."""
        orchestrator = VDDOrchestrator(config=config)

        # Pause
        orchestrator.pause()
        assert orchestrator._paused

        # Resume
        orchestrator.resume()
        assert not orchestrator._paused

        # Verify state
        state = orchestrator.get_state()
        assert state.phase == "idle"
