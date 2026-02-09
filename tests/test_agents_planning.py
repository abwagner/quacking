"""Tests for Planning Agent."""

import json
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest

from quacking.agents.base import AgentError, AgentMetrics
from quacking.agents.planning import (
    PlanningAgent,
    PlanningResult,
)
from quacking.core.models import (
    BuildPlan,
    BuildStep,
    CIConfig,
    CoverageRequirements,
)


class TestPlanningResult:
    """Tests for PlanningResult dataclass."""

    def test_create_result(self):
        build_plan = BuildPlan(
            project_id="test-project",
            created_at=datetime.now(),
            components=[],
            steps=[],
        )
        ci_config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[],
            coverage_requirements=CoverageRequirements(),
        )
        metrics = AgentMetrics(agent_type="planning", model="test")

        result = PlanningResult(
            build_plan=build_plan,
            ci_config=ci_config,
            builder_spec="# Builder Spec",
            metrics=metrics,
        )

        assert result.build_plan.project_id == "test-project"
        assert result.ci_config is not None
        assert result.builder_spec == "# Builder Spec"


class TestPlanningAgent:
    """Tests for PlanningAgent class."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    def test_agent_type(self, agent):
        assert agent.agent_type == "planning"

    def test_default_system_prompt(self, agent):
        prompt = agent._default_system_prompt()
        assert "Planning Agent" in prompt
        assert "Verification-Driven Development" in prompt
        assert "Step Size" in prompt
        assert "Dependencies" in prompt
        assert "Testability" in prompt
        assert "CI/CD Infrastructure" in prompt


class TestPlanningCreatePlan:
    """Tests for create_plan method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    @pytest.mark.asyncio
    async def test_create_plan_success(self, agent):
        mock_response = json.dumps(
            {
                "build_plan": {
                    "project_id": "my-project",
                    "components": [
                        {
                            "name": "auth",
                            "description": "Authentication",
                            "steps": ["step-1"],
                            "dependencies": [],
                        },
                    ],
                    "steps": [
                        {
                            "step_id": "step-1",
                            "component": "auth",
                            "description": "Implement login",
                            "requirements": ["REQ-001"],
                            "dependencies": [],
                            "estimated_loc": 200,
                            "estimated_hours": 2.0,
                        }
                    ],
                },
                "ci_config": {
                    "pre_commit_hooks": [
                        {"name": "lint", "command": "ruff check", "blocking": True, "timeout": 30}
                    ],
                    "post_commit_runners": [
                        {
                            "name": "tests",
                            "command": "pytest",
                            "blocking": True,
                            "timeout": 300,
                            "produces_coverage": True,
                        }
                    ],
                    "coverage_requirements": {
                        "minimum_overall": 80.0,
                        "minimum_new_code": 90.0,
                        "fail_on_decrease": True,
                    },
                },
                "builder_spec": "# Builder Spec\n\nImplement authentication.",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(
                mock_response,
                AgentMetrics(
                    agent_type="planning", model="test", input_tokens=500, output_tokens=1000
                ),
            )
        )

        result = await agent.create_plan("# Canonical Spec\n\nREQ-001: User login")

        assert result.build_plan.project_id == "my-project"
        assert len(result.build_plan.components) == 1
        assert len(result.build_plan.steps) == 1
        assert result.build_plan.steps[0].step_id == "step-1"
        assert result.build_plan.total_estimated_loc == 200
        assert result.build_plan.total_estimated_hours == 2.0

        assert len(result.ci_config.pre_commit_hooks) == 1
        assert len(result.ci_config.post_commit_runners) == 1
        assert result.ci_config.coverage_requirements.minimum_overall == 80.0

        assert "Builder Spec" in result.builder_spec

    @pytest.mark.asyncio
    async def test_create_plan_with_project_context(self, agent):
        mock_response = json.dumps(
            {
                "build_plan": {"project_id": "py-project", "components": [], "steps": []},
                "ci_config": {
                    "pre_commit_hooks": [],
                    "post_commit_runners": [],
                    "coverage_requirements": {},
                },
                "builder_spec": "# Builder Spec",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="planning", model="test"))
        )

        project_context = {"language": "python", "framework": "fastapi"}
        result = await agent.create_plan("# Spec", project_context=project_context)

        # Verify the context was included in the prompt
        call_args = agent.invoke.call_args[0][0]
        assert "python" in call_args
        assert "fastapi" in call_args

    @pytest.mark.asyncio
    async def test_create_plan_parse_error(self, agent):
        agent.invoke = AsyncMock(
            return_value=(
                "invalid json response",
                AgentMetrics(agent_type="planning", model="test"),
            )
        )

        with pytest.raises(AgentError, match="Failed to parse"):
            await agent.create_plan("# Spec")


class TestPlanningResultParsing:
    """Tests for _parse_planning_result method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    def test_parse_complete_data(self, agent):
        data = {
            "build_plan": {
                "project_id": "test",
                "components": [
                    {
                        "name": "api",
                        "description": "API layer",
                        "steps": ["step-1", "step-2"],
                        "dependencies": ["db"],
                    },
                ],
                "steps": [
                    {
                        "step_id": "step-1",
                        "component": "api",
                        "description": "Create endpoints",
                        "requirements": ["REQ-001"],
                        "dependencies": [],
                        "estimated_loc": 300,
                        "estimated_hours": 3.0,
                        "parallelizable": True,
                        "testing_requirements": ["unit tests"],
                    },
                    {
                        "step_id": "step-2",
                        "component": "api",
                        "description": "Add validation",
                        "requirements": ["REQ-002"],
                        "dependencies": ["step-1"],
                        "estimated_loc": 150,
                        "estimated_hours": 1.5,
                    },
                ],
            },
            "ci_config": {
                "pre_commit_hooks": [
                    {
                        "name": "format",
                        "command": "ruff format --check",
                        "blocking": True,
                        "timeout": 20,
                    },
                    {"name": "lint", "command": "ruff check", "blocking": True, "timeout": 30},
                ],
                "post_commit_runners": [
                    {
                        "name": "unit_tests",
                        "command": "pytest -v",
                        "blocking": True,
                        "timeout": 600,
                        "produces_coverage": True,
                    },
                ],
                "coverage_requirements": {
                    "minimum_overall": 85.0,
                    "minimum_new_code": 95.0,
                    "fail_on_decrease": False,
                },
            },
            "builder_spec": "# Builder Spec\n\nDerived from canonical.",
        }
        metrics = AgentMetrics(agent_type="planning", model="test")

        result = agent._parse_planning_result(data, metrics)

        # Check build plan
        assert result.build_plan.project_id == "test"
        assert len(result.build_plan.components) == 1
        assert result.build_plan.components[0].name == "api"
        assert len(result.build_plan.steps) == 2
        assert result.build_plan.total_estimated_loc == 450
        assert result.build_plan.total_estimated_hours == 4.5

        # Check CI config
        assert len(result.ci_config.pre_commit_hooks) == 2
        assert result.ci_config.pre_commit_hooks[0].name == "format"
        assert result.ci_config.pre_commit_hooks[1].command == "ruff check"
        assert len(result.ci_config.post_commit_runners) == 1
        assert result.ci_config.post_commit_runners[0].produces_coverage is True
        assert result.ci_config.coverage_requirements.minimum_overall == 85.0
        assert result.ci_config.coverage_requirements.fail_on_decrease is False

    def test_parse_minimal_data(self, agent):
        data = {
            "build_plan": {},
            "ci_config": {},
            "builder_spec": "",
        }
        metrics = AgentMetrics(agent_type="planning", model="test")

        result = agent._parse_planning_result(data, metrics)

        # Check defaults
        assert result.build_plan.project_id == "project"
        assert result.build_plan.components == []
        assert result.build_plan.steps == []
        assert result.ci_config.pre_commit_hooks == []
        assert result.ci_config.post_commit_runners == []
        assert result.ci_config.coverage_requirements.minimum_overall == 80.0
        assert result.builder_spec == ""

    def test_parse_step_defaults(self, agent):
        data = {
            "build_plan": {
                "steps": [{"step_id": "step-1"}],
            },
            "ci_config": {},
            "builder_spec": "",
        }
        metrics = AgentMetrics(agent_type="planning", model="test")

        result = agent._parse_planning_result(data, metrics)

        step = result.build_plan.steps[0]
        assert step.step_id == "step-1"
        assert step.component == ""
        assert step.description == ""
        assert step.requirements == []
        assert step.dependencies == []
        assert step.estimated_loc == 0
        assert step.estimated_hours == 0.0
        assert step.parallelizable is True
        assert step.testing_requirements == []


class TestDeriveBuilderSpec:
    """Tests for derive_builder_spec method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    @pytest.fixture
    def sample_build_plan(self):
        return BuildPlan(
            project_id="test",
            created_at=datetime.now(),
            components=[],
            steps=[],
        )

    def test_adds_header(self, agent, sample_build_plan):
        canonical = "# Requirements\n\nREQ-001: Basic feature"
        result = agent.derive_builder_spec(canonical, sample_build_plan)

        assert "# Builder Specification" in result
        assert "derived from the Canonical Specification" in result

    def test_removes_trap_sections(self, agent, sample_build_plan):
        canonical = """# Requirements

REQ-001: Normal requirement

### Trap: Security Test
This is a trap that should be removed.
TRAP-001-1: Hidden security requirement

## Next Section
REQ-002: Another requirement"""

        result = agent.derive_builder_spec(canonical, sample_build_plan)

        assert "REQ-001: Normal requirement" in result
        assert "REQ-002: Another requirement" in result
        assert "### Trap" not in result
        assert "TRAP-001-1" not in result
        assert "This is a trap" not in result

    def test_removes_inline_trap_markers(self, agent, sample_build_plan):
        # When a TRAP marker is found on a line, everything from that line
        # until the next header (#) is removed
        canonical = """# Requirements
REQ-001: Normal requirement
REQ-002: Another normal one TRAP-002-1
REQ-003: This gets removed too (in trap section)

# Next Section
REQ-004: Clean requirement"""

        result = agent.derive_builder_spec(canonical, sample_build_plan)

        # REQ-001 is before the trap, so it's kept
        assert "REQ-001: Normal requirement" in result
        # REQ-004 is after the next header, so it's kept
        assert "REQ-004: Clean requirement" in result
        # The TRAP line and everything after until next header is removed
        assert "TRAP-002-1" not in result
        assert "REQ-002" not in result
        assert "REQ-003" not in result

    def test_withholds_edge_cases(self, agent, sample_build_plan):
        canonical = """# Requirements
REQ-001: Main requirement
EC-1-1: Edge case 1
EC-1-2: Edge case 2
EC-1-3: Edge case 3
EC-1-4: Edge case 4
EC-1-5: Edge case 5 - this should be withheld
EC-1-6: Edge case 6
EC-1-7: Edge case 7
EC-1-8: Edge case 8
EC-1-9: Edge case 9
EC-1-10: Edge case 10 - this should be withheld"""

        result = agent.derive_builder_spec(canonical, sample_build_plan)

        # Every 5th edge case should be withheld
        assert "EC-1-1" in result
        assert "EC-1-2" in result
        assert "EC-1-3" in result
        assert "EC-1-4" in result
        assert "EC-1-5" not in result  # Withheld (5th)
        assert "EC-1-6" in result
        assert "EC-1-7" in result
        assert "EC-1-8" in result
        assert "EC-1-9" in result
        assert "EC-1-10" not in result  # Withheld (10th)

    def test_preserves_non_trap_content(self, agent, sample_build_plan):
        canonical = """# Project Specification

## Overview
This is a project for testing.

## Requirements
REQ-001: Feature A
REQ-002: Feature B

## Technical Notes
Some technical details."""

        result = agent.derive_builder_spec(canonical, sample_build_plan)

        assert "## Overview" in result
        assert "This is a project for testing" in result
        assert "REQ-001: Feature A" in result
        assert "REQ-002: Feature B" in result
        assert "## Technical Notes" in result


class TestCreateSubTasks:
    """Tests for create_sub_tasks method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    @pytest.fixture
    def step(self):
        return BuildStep(
            step_id="step-1",
            component="api",
            description="Create API endpoints",
            requirements=["REQ-001"],
            dependencies=[],
        )

    @pytest.mark.asyncio
    async def test_no_chunking_low_complexity(self, agent, step):
        builder_analysis = {
            "complexity": "low",
            "proposed_files": [
                {"path": "src/main.py", "description": "Entry point"},
            ],
        }

        sub_tasks, metrics = await agent.create_sub_tasks(step, builder_analysis)

        assert sub_tasks == []
        assert metrics.agent_type == "planning"

    @pytest.mark.asyncio
    async def test_no_chunking_few_files(self, agent, step):
        builder_analysis = {
            "complexity": "medium",
            "proposed_files": [
                {"path": "src/main.py", "description": "Entry point"},
                {"path": "src/utils.py", "description": "Utilities"},
            ],
        }

        sub_tasks, metrics = await agent.create_sub_tasks(
            step, builder_analysis, max_files_per_task=3
        )

        assert sub_tasks == []

    @pytest.mark.asyncio
    async def test_chunking_with_llm(self, agent, step):
        builder_analysis = {
            "complexity": "high",
            "understanding": "Build a REST API",
            "proposed_files": [
                {"path": "src/main.py", "description": "Entry point", "estimated_lines": 50},
                {"path": "src/api/routes.py", "description": "Routes", "estimated_lines": 100},
                {"path": "src/api/handlers.py", "description": "Handlers", "estimated_lines": 150},
                {"path": "src/models.py", "description": "Models", "estimated_lines": 80},
                {"path": "tests/test_api.py", "description": "Tests", "estimated_lines": 100},
            ],
            "dependencies": {"src/api/handlers.py": ["src/models.py"]},
        }

        mock_response = json.dumps(
            {
                "sub_tasks": [
                    {
                        "id": "sub-1",
                        "description": "Create data models",
                        "files": [
                            {"path": "src/models.py", "action": "create", "description": "Models"}
                        ],
                        "depends_on": [],
                    },
                    {
                        "id": "sub-2",
                        "description": "Create API layer",
                        "files": [
                            {
                                "path": "src/api/routes.py",
                                "action": "create",
                                "description": "Routes",
                            },
                            {
                                "path": "src/api/handlers.py",
                                "action": "create",
                                "description": "Handlers",
                            },
                        ],
                        "depends_on": ["sub-1"],
                    },
                ],
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="planning", model="test"))
        )

        sub_tasks, metrics = await agent.create_sub_tasks(
            step, builder_analysis, max_files_per_task=3
        )

        assert len(sub_tasks) == 2
        assert sub_tasks[0]["id"] == "sub-1"
        assert sub_tasks[1]["id"] == "sub-2"
        assert sub_tasks[1]["depends_on"] == ["sub-1"]

    @pytest.mark.asyncio
    async def test_fallback_chunking_on_parse_error(self, agent, step):
        builder_analysis = {
            "complexity": "high",
            "proposed_files": [
                {"path": "file1.py"},
                {"path": "file2.py"},
                {"path": "file3.py"},
                {"path": "file4.py"},
                {"path": "file5.py"},
            ],
        }

        agent.invoke = AsyncMock(
            return_value=("invalid json", AgentMetrics(agent_type="planning", model="test"))
        )

        sub_tasks, metrics = await agent.create_sub_tasks(
            step, builder_analysis, max_files_per_task=2
        )

        # Should fall back to simple chunking
        assert len(sub_tasks) == 3  # 5 files / 2 per task = 3 tasks
        assert sub_tasks[0]["id"] == "step-1-sub-1"
        assert sub_tasks[1]["id"] == "step-1-sub-2"
        assert sub_tasks[2]["id"] == "step-1-sub-3"


class TestBuildSubTaskPrompt:
    """Tests for _build_sub_task_prompt method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    @pytest.fixture
    def step(self):
        return BuildStep(
            step_id="step-1",
            component="api",
            description="Build the REST API",
            requirements=["REQ-001"],
            dependencies=[],
        )

    def test_includes_step_info(self, agent, step):
        builder_analysis = {
            "understanding": "Create a FastAPI application",
            "proposed_files": [{"path": "main.py", "description": "Entry", "estimated_lines": 50}],
        }

        prompt = agent._build_sub_task_prompt(step, builder_analysis, max_files_per_task=3)

        assert "step-1" in prompt
        assert "Build the REST API" in prompt

    def test_includes_builder_understanding(self, agent, step):
        builder_analysis = {
            "understanding": "Create a FastAPI application with OAuth2",
            "proposed_files": [],
        }

        prompt = agent._build_sub_task_prompt(step, builder_analysis, max_files_per_task=3)

        assert "Create a FastAPI application with OAuth2" in prompt

    def test_includes_file_details(self, agent, step):
        builder_analysis = {
            "proposed_files": [
                {"path": "src/api.py", "description": "API routes", "estimated_lines": 100},
                {"path": "src/models.py", "description": "Data models", "estimated_lines": 50},
            ],
        }

        prompt = agent._build_sub_task_prompt(step, builder_analysis, max_files_per_task=3)

        assert "src/api.py" in prompt
        assert "API routes" in prompt
        assert "~100 lines" in prompt
        assert "src/models.py" in prompt
        assert "Data models" in prompt

    def test_includes_dependencies(self, agent, step):
        builder_analysis = {
            "proposed_files": [],
            "dependencies": {"src/api.py": ["src/models.py", "src/utils.py"]},
        }

        prompt = agent._build_sub_task_prompt(step, builder_analysis, max_files_per_task=3)

        assert "File Dependencies" in prompt
        assert "src/api.py" in prompt
        assert "src/models.py" in prompt

    def test_includes_max_files_instruction(self, agent, step):
        builder_analysis = {"proposed_files": []}

        prompt = agent._build_sub_task_prompt(step, builder_analysis, max_files_per_task=5)

        assert "at most 5 files" in prompt


class TestSimpleChunkFiles:
    """Tests for _simple_chunk_files method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    def test_chunks_files_correctly(self, agent):
        proposed_files = [
            {"path": "file1.py"},
            {"path": "file2.py"},
            {"path": "file3.py"},
            {"path": "file4.py"},
            {"path": "file5.py"},
        ]

        sub_tasks = agent._simple_chunk_files(
            proposed_files, max_files_per_task=2, step_id="step-1"
        )

        assert len(sub_tasks) == 3
        assert len(sub_tasks[0]["files"]) == 2
        assert len(sub_tasks[1]["files"]) == 2
        assert len(sub_tasks[2]["files"]) == 1

    def test_generates_correct_ids(self, agent):
        proposed_files = [{"path": f"file{i}.py"} for i in range(4)]

        sub_tasks = agent._simple_chunk_files(
            proposed_files, max_files_per_task=2, step_id="my-step"
        )

        assert sub_tasks[0]["id"] == "my-step-sub-1"
        assert sub_tasks[1]["id"] == "my-step-sub-2"

    def test_sets_dependencies(self, agent):
        proposed_files = [{"path": f"file{i}.py"} for i in range(6)]

        sub_tasks = agent._simple_chunk_files(
            proposed_files, max_files_per_task=2, step_id="step-1"
        )

        assert sub_tasks[0]["depends_on"] == []
        assert sub_tasks[1]["depends_on"] == ["step-1-sub-1"]
        assert sub_tasks[2]["depends_on"] == ["step-1-sub-2"]

    def test_empty_files_list(self, agent):
        sub_tasks = agent._simple_chunk_files([], max_files_per_task=2, step_id="step-1")
        assert sub_tasks == []

    def test_files_less_than_max(self, agent):
        proposed_files = [{"path": "file1.py"}, {"path": "file2.py"}]

        sub_tasks = agent._simple_chunk_files(
            proposed_files, max_files_per_task=5, step_id="step-1"
        )

        assert len(sub_tasks) == 1
        assert len(sub_tasks[0]["files"]) == 2


class TestSuggestFormulas:
    """Tests for formula auto-suggestion."""

    @pytest.fixture
    def agent(self):
        return PlanningAgent(model="test-model", api_key="test-key")

    @pytest.fixture
    def quacking_dir(self, tmp_path):
        """Create a temp quacking dir with formula paths."""
        quacking_dir = tmp_path / ".quacking"
        quacking_dir.mkdir()
        (quacking_dir / "formulas").mkdir()
        return quacking_dir

    def test_suggest_python_formula(self, agent, quacking_dir):
        """Spec mentioning Python keywords should suggest python-ci."""
        spec = """
        # My Python Project

        This project uses Python and pytest for testing.
        We use ruff for linting and mypy for type checking.
        """

        suggestions = agent.suggest_formulas(spec, quacking_dir)

        assert len(suggestions) > 0
        assert suggestions[0].name == "python-ci"
        assert suggestions[0].score > 0.3

    def test_suggest_node_formula(self, agent, quacking_dir):
        """Spec mentioning Node keywords should suggest node-ci."""
        spec = """
        # My Node.js Project

        This is a TypeScript application using npm.
        We use jest for testing and eslint for linting.
        """

        suggestions = agent.suggest_formulas(spec, quacking_dir)

        assert len(suggestions) > 0
        assert suggestions[0].name == "node-ci"
        assert suggestions[0].score > 0.3

    def test_suggest_auth_formula(self, agent, quacking_dir):
        """Spec mentioning auth keywords should suggest auth-jwt."""
        spec = """
        # Authentication Service

        This service handles JWT authentication and login.
        Users authenticate with username and password.
        Tokens are issued and validated.
        """

        suggestions = agent.suggest_formulas(spec, quacking_dir)

        assert len(suggestions) > 0
        # auth-jwt should be in top suggestions
        auth_suggestions = [s for s in suggestions if s.name == "auth-jwt"]
        assert len(auth_suggestions) > 0
        assert auth_suggestions[0].score > 0.3

    def test_suggest_rest_api_formula(self, agent, quacking_dir):
        """Spec mentioning REST API keywords should suggest rest-api."""
        spec = """
        # REST API Service

        ## Endpoints

        - GET /users - List all users
        - POST /users - Create a user
        - GET /users/{id} - Get user by ID

        All endpoints return JSON responses.
        """

        suggestions = agent.suggest_formulas(spec, quacking_dir)

        assert len(suggestions) > 0
        # rest-api should be in top suggestions
        rest_suggestions = [s for s in suggestions if s.name == "rest-api"]
        assert len(rest_suggestions) > 0
        assert rest_suggestions[0].score > 0.3

    def test_suggest_no_matches(self, agent, quacking_dir):
        """Spec with no relevant keywords should return empty suggestions."""
        spec = """
        # Abstract Document

        This document discusses philosophy and art.
        No technical content here.
        """

        suggestions = agent.suggest_formulas(spec, quacking_dir)

        # Should have no high-confidence suggestions
        high_confidence = [s for s in suggestions if s.score >= 0.3]
        assert len(high_confidence) == 0

    def test_auto_select_high_confidence(self, agent, quacking_dir):
        """High confidence suggestions should auto-select."""
        spec = """
        # Python API

        A FastAPI application with pytest tests.
        Uses ruff and mypy for code quality.
        Pydantic models for validation.
        """

        formula, suggestions = agent._get_auto_formula(spec, quacking_dir, confidence_threshold=0.3)

        assert formula is not None
        assert formula.name == "python-ci"
        assert len(suggestions) > 0

    def test_no_auto_select_low_confidence(self, agent, quacking_dir):
        """Low confidence should not auto-select."""
        spec = """
        # Generic Project

        This is a simple project with basic functionality.
        """

        formula, suggestions = agent._get_auto_formula(spec, quacking_dir, confidence_threshold=0.5)

        # Should not auto-select due to low confidence
        assert formula is None


class TestRevisePlan:
    """Tests for revise_plan method."""

    @pytest.fixture
    def agent(self):
        with patch("quacking.agents.base.anthropic.AsyncAnthropic"):
            yield PlanningAgent(model="test-model")

    @pytest.fixture
    def plan_result(self):
        build_plan = BuildPlan(
            project_id="test-project",
            created_at=datetime.now(),
            components=[],
            steps=[
                BuildStep(
                    step_id="step-1",
                    component="api",
                    description="Create API",
                    requirements=["REQ-001"],
                    dependencies=[],
                ),
            ],
        )
        ci_config = CIConfig(
            pre_commit_hooks=[],
            post_commit_runners=[],
            coverage_requirements=CoverageRequirements(),
        )
        return PlanningResult(
            build_plan=build_plan,
            ci_config=ci_config,
            builder_spec="# Builder Spec",
            metrics=AgentMetrics(agent_type="planning", model="test"),
        )

    @pytest.mark.asyncio
    async def test_revise_plan_success(self, agent, plan_result):
        """Test that revise_plan returns an updated PlanningResult."""
        mock_response = json.dumps(
            {
                "build_plan": {
                    "project_id": "test-project",
                    "components": [],
                    "steps": [
                        {
                            "step_id": "step-1",
                            "component": "api",
                            "description": "Create API (revised)",
                            "requirements": ["REQ-001"],
                            "dependencies": [],
                        },
                        {
                            "step_id": "step-2",
                            "component": "api",
                            "description": "Add validation",
                            "requirements": ["REQ-002"],
                            "dependencies": ["step-1"],
                        },
                    ],
                },
                "ci_config": {
                    "pre_commit_hooks": [],
                    "post_commit_runners": [],
                    "coverage_requirements": {},
                },
                "builder_spec": "# Revised Builder Spec",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="planning", model="test"))
        )

        result = await agent.revise_plan(
            plan_result,
            issues=["Step 1 is too large", "Missing validation step"],
            canonical_spec="# Canonical Spec",
        )

        assert isinstance(result, PlanningResult)
        assert len(result.build_plan.steps) == 2
        assert result.build_plan.steps[0].description == "Create API (revised)"
        assert result.builder_spec == "# Revised Builder Spec"

    @pytest.mark.asyncio
    async def test_revise_plan_includes_issues_in_prompt(self, agent, plan_result):
        """Test that review feedback is included in the prompt."""
        mock_response = json.dumps(
            {
                "build_plan": {"project_id": "test", "components": [], "steps": []},
                "ci_config": {
                    "pre_commit_hooks": [],
                    "post_commit_runners": [],
                    "coverage_requirements": {},
                },
                "builder_spec": "",
            }
        )
        agent.invoke = AsyncMock(
            return_value=(mock_response, AgentMetrics(agent_type="planning", model="test"))
        )

        await agent.revise_plan(
            plan_result,
            issues=["Too many steps", "Missing CI config"],
            canonical_spec="# Spec",
        )

        # Verify the prompt contained the issues
        call_args = agent.invoke.call_args[0][0]
        assert "Too many steps" in call_args
        assert "Missing CI config" in call_args
