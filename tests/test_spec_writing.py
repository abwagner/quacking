"""
Tests for feud/skills/spec_writing.py - Specification Writing Skill.

These tests cover the SpecWriterSkill class, state management,
helper functions, and serialization.
"""

import pytest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch, AsyncMock

from feud.skills.spec_writing import (
    SpecWriterPhase,
    Requirement,
    Component,
    SpecWriterState,
    SpecWriterSkill,
    generate_spec_template,
    generate_architecture_mermaid,
    parse_conversation_to_spec,
    SPEC_GENERATION_PROMPT,
)


# =============================================================================
# Enum Tests
# =============================================================================

class TestSpecWriterPhase:
    """Tests for SpecWriterPhase enum."""

    def test_has_all_phases(self):
        """Should have all expected phases."""
        phases = [p.value for p in SpecWriterPhase]
        assert "init" in phases
        assert "conversation" in phases
        assert "generating" in phases
        assert "review" in phases
        assert "finalize" in phases

    def test_phase_values(self):
        """Each phase should have correct value."""
        assert SpecWriterPhase.INIT.value == "init"
        assert SpecWriterPhase.CONVERSATION.value == "conversation"
        assert SpecWriterPhase.GENERATING.value == "generating"
        assert SpecWriterPhase.REVIEW.value == "review"
        assert SpecWriterPhase.FINALIZE.value == "finalize"


# =============================================================================
# Dataclass Tests
# =============================================================================

class TestRequirement:
    """Tests for Requirement dataclass."""

    def test_create_minimal_requirement(self):
        """Should create requirement with minimal fields."""
        req = Requirement(
            id="REQ-001",
            title="Test Requirement",
            description="A test requirement",
        )
        assert req.id == "REQ-001"
        assert req.title == "Test Requirement"
        assert req.description == "A test requirement"
        assert req.acceptance_criteria == []
        assert req.priority == "medium"

    def test_create_full_requirement(self):
        """Should create requirement with all fields."""
        req = Requirement(
            id="REQ-002",
            title="Full Requirement",
            description="A complete requirement",
            acceptance_criteria=["Criteria 1", "Criteria 2"],
            priority="high",
        )
        assert req.id == "REQ-002"
        assert req.acceptance_criteria == ["Criteria 1", "Criteria 2"]
        assert req.priority == "high"


class TestComponent:
    """Tests for Component dataclass."""

    def test_create_minimal_component(self):
        """Should create component with minimal fields."""
        comp = Component(
            name="TestComponent",
            description="A test component",
        )
        assert comp.name == "TestComponent"
        assert comp.description == "A test component"
        assert comp.responsibilities == []
        assert comp.dependencies == []

    def test_create_full_component(self):
        """Should create component with all fields."""
        comp = Component(
            name="FullComponent",
            description="A complete component",
            responsibilities=["Handle data", "Process requests"],
            dependencies=["Database", "Cache"],
        )
        assert comp.responsibilities == ["Handle data", "Process requests"]
        assert comp.dependencies == ["Database", "Cache"]


class TestSpecWriterState:
    """Tests for SpecWriterState dataclass."""

    def test_default_state(self):
        """Should initialize with default values."""
        state = SpecWriterState()
        assert state.phase == SpecWriterPhase.INIT
        assert state.project_name == ""
        assert state.project_description == ""
        assert state.conversation_history == []
        assert state.requirements == []
        assert state.components == []
        assert state.constraints == []
        assert state.edge_cases == []
        assert state.spec_draft == ""
        assert state.output_path is None

    def test_custom_state(self):
        """Should accept custom values."""
        state = SpecWriterState(
            phase=SpecWriterPhase.REVIEW,
            project_name="Test Project",
            project_description="A test project",
        )
        assert state.phase == SpecWriterPhase.REVIEW
        assert state.project_name == "Test Project"


# =============================================================================
# Helper Function Tests
# =============================================================================

class TestGenerateArchitectureMermaid:
    """Tests for generate_architecture_mermaid function."""

    def test_empty_components_returns_default(self):
        """Should return default diagram when no components."""
        state = SpecWriterState()
        result = generate_architecture_mermaid(state)

        assert "flowchart TB" in result
        assert "Component A" in result
        assert "Component B" in result
        assert "Component C" in result

    def test_generates_diagram_from_components(self):
        """Should generate diagram from components."""
        state = SpecWriterState()
        state.components = [
            Component(name="API", description="REST API"),
            Component(name="Database", description="Storage"),
            Component(name="Cache", description="Caching layer", dependencies=["API"]),
        ]

        result = generate_architecture_mermaid(state)

        assert "flowchart TB" in result
        assert "API[API]" in result
        assert "Database[Database]" in result
        assert "Cache[Cache]" in result
        assert "API --> Cache" in result

    def test_handles_component_names_with_spaces(self):
        """Should handle component names with spaces."""
        state = SpecWriterState()
        state.components = [
            Component(name="User Service", description="Handles users"),
            Component(name="Auth Service", description="Authentication", dependencies=["User Service"]),
        ]

        result = generate_architecture_mermaid(state)

        assert "User_Service[User Service]" in result
        assert "User_Service --> Auth_Service" in result

    def test_handles_component_names_with_hyphens(self):
        """Should handle component names with hyphens."""
        state = SpecWriterState()
        state.components = [
            Component(name="api-gateway", description="Gateway"),
        ]

        result = generate_architecture_mermaid(state)

        assert "api_gateway[api-gateway]" in result


class TestGenerateSpecTemplate:
    """Tests for generate_spec_template function."""

    def test_generates_basic_template(self):
        """Should generate template with project info."""
        state = SpecWriterState(
            project_name="Test Project",
            project_description="A test project description",
        )

        result = generate_spec_template(state)

        assert "# Test Project - Canonical Specification" in result
        assert "A test project description" in result
        assert "**Version:** 1.0" in result
        assert "## 1. Overview" in result
        assert "## 2. Requirements" in result
        assert "## 3. Architecture" in result
        assert "## 4. Constraints" in result
        assert "## 5. Edge Cases" in result

    def test_includes_requirements(self):
        """Should include requirements in template."""
        state = SpecWriterState(
            project_name="Test",
            project_description="Test",
            requirements=[
                Requirement(
                    id="REQ-001",
                    title="User Login",
                    description="Users must be able to log in",
                    acceptance_criteria=["Email/password auth works", "Session is created"],
                    priority="high",
                ),
            ],
        )

        result = generate_spec_template(state)

        assert "### REQ-001: User Login" in result
        assert "**Priority:** High" in result
        assert "Users must be able to log in" in result
        assert "Email/password auth works" in result
        assert "Session is created" in result

    def test_includes_components(self):
        """Should include components in template."""
        state = SpecWriterState(
            project_name="Test",
            project_description="Test",
            components=[
                Component(
                    name="API Server",
                    description="Handles HTTP requests",
                    responsibilities=["Route requests", "Validate input"],
                    dependencies=["Database"],
                ),
            ],
        )

        result = generate_spec_template(state)

        assert "### API Server" in result
        assert "Handles HTTP requests" in result
        assert "Route requests" in result
        assert "Validate input" in result
        assert "**Dependencies:**" in result
        assert "Database" in result

    def test_includes_constraints(self):
        """Should include constraints in template."""
        state = SpecWriterState(
            project_name="Test",
            project_description="Test",
            constraints=["Must run on Python 3.10+", "Response time < 100ms"],
        )

        result = generate_spec_template(state)

        assert "Must run on Python 3.10+" in result
        assert "Response time < 100ms" in result

    def test_includes_edge_cases(self):
        """Should include edge cases in template."""
        state = SpecWriterState(
            project_name="Test",
            project_description="Test",
            edge_cases=["Network timeout", "Invalid input"],
        )

        result = generate_spec_template(state)

        assert "Network timeout" in result
        assert "Invalid input" in result

    def test_shows_placeholder_when_empty(self):
        """Should show placeholder text when sections are empty."""
        state = SpecWriterState(
            project_name="Test",
            project_description="Test",
        )

        result = generate_spec_template(state)

        assert "_No requirements defined yet._" in result
        assert "_No components defined yet._" in result
        assert "_No constraints defined yet._" in result
        assert "_No edge cases defined yet._" in result


class TestParseConversationToSpec:
    """Tests for parse_conversation_to_spec function."""

    def test_creates_state_from_conversation(self):
        """Should create state from conversation text."""
        conversation = "I want to build a REST API for managing users"
        state = parse_conversation_to_spec(conversation, "User API")

        assert state.phase == SpecWriterPhase.REVIEW
        assert state.project_name == "User API"
        assert state.project_description == conversation

    def test_uses_default_project_name(self):
        """Should use default project name when not provided."""
        state = parse_conversation_to_spec("Some description")
        assert state.project_name == "Untitled"

    def test_adds_conversation_to_history(self):
        """Should add conversation to history."""
        conversation = "Build me an app"
        state = parse_conversation_to_spec(conversation)

        assert len(state.conversation_history) == 1
        assert state.conversation_history[0]["role"] == "user"
        assert state.conversation_history[0]["content"] == conversation
        assert "timestamp" in state.conversation_history[0]


# =============================================================================
# SpecWriterSkill Tests
# =============================================================================

class TestSpecWriterSkillInit:
    """Tests for SpecWriterSkill initialization."""

    def test_initial_state(self):
        """Should initialize with default state."""
        skill = SpecWriterSkill()

        assert skill.state.phase == SpecWriterPhase.INIT
        assert skill.state.project_name == ""
        assert skill._api_key is None

    def test_set_api_key(self):
        """Should store API key."""
        skill = SpecWriterSkill()
        skill.set_api_key("test-key-123")

        assert skill._api_key == "test-key-123"


class TestSpecWriterSkillStart:
    """Tests for SpecWriterSkill.start()."""

    def test_starts_new_session(self):
        """Should start a new session with project name."""
        skill = SpecWriterSkill()
        skill.start("My Project")

        assert skill.state.phase == SpecWriterPhase.CONVERSATION
        assert skill.state.project_name == "My Project"

    def test_uses_default_project_name(self):
        """Should use default project name."""
        skill = SpecWriterSkill()
        skill.start()

        assert skill.state.project_name == "Untitled Project"

    def test_resets_state(self):
        """Should reset state when starting new session."""
        skill = SpecWriterSkill()
        skill.state.requirements.append(
            Requirement(id="REQ-001", title="Old", description="Old req")
        )
        skill.start("New Project")

        assert len(skill.state.requirements) == 0


class TestSpecWriterSkillProcessInput:
    """Tests for SpecWriterSkill.process_input()."""

    def test_adds_input_to_conversation_history(self):
        """Should add user input to conversation history."""
        skill = SpecWriterSkill()
        skill.start()
        skill.process_input("Build a todo app")

        assert len(skill.state.conversation_history) == 1
        assert skill.state.conversation_history[0]["role"] == "user"
        assert skill.state.conversation_history[0]["content"] == "Build a todo app"

    def test_sets_project_description_on_first_input(self):
        """Should set project description from first input."""
        skill = SpecWriterSkill()
        skill.start()
        skill.process_input("Build a todo app with tasks and deadlines")

        assert skill.state.project_description == "Build a todo app with tasks and deadlines"

    def test_appends_to_project_description(self):
        """Should append subsequent inputs to description."""
        skill = SpecWriterSkill()
        skill.start()
        skill.process_input("Build a todo app")
        skill.process_input("It should support deadlines")

        assert "Build a todo app" in skill.state.project_description
        assert "It should support deadlines" in skill.state.project_description

    def test_transitions_to_generating_phase(self):
        """Should transition to GENERATING phase."""
        skill = SpecWriterSkill()
        skill.start()
        skill.process_input("Build something")

        assert skill.state.phase == SpecWriterPhase.GENERATING

    def test_returns_acknowledgment(self):
        """Should return acknowledgment message."""
        skill = SpecWriterSkill()
        skill.start()
        result = skill.process_input("Build a web app")

        assert "Got it" in result


class TestSpecWriterSkillAddRequirement:
    """Tests for SpecWriterSkill.add_requirement()."""

    def test_adds_requirement(self):
        """Should add requirement to state."""
        skill = SpecWriterSkill()
        skill.add_requirement(
            title="User Login",
            description="Users can log in",
            priority="high",
        )

        assert len(skill.state.requirements) == 1
        req = skill.state.requirements[0]
        assert req.id == "REQ-001"
        assert req.title == "User Login"
        assert req.description == "Users can log in"
        assert req.priority == "high"

    def test_auto_increments_id(self):
        """Should auto-increment requirement IDs."""
        skill = SpecWriterSkill()
        skill.add_requirement("First", "First req")
        skill.add_requirement("Second", "Second req")
        skill.add_requirement("Third", "Third req")

        assert skill.state.requirements[0].id == "REQ-001"
        assert skill.state.requirements[1].id == "REQ-002"
        assert skill.state.requirements[2].id == "REQ-003"

    def test_accepts_acceptance_criteria(self):
        """Should accept acceptance criteria list."""
        skill = SpecWriterSkill()
        skill.add_requirement(
            title="Test",
            description="Test req",
            acceptance_criteria=["AC 1", "AC 2"],
        )

        assert skill.state.requirements[0].acceptance_criteria == ["AC 1", "AC 2"]


class TestSpecWriterSkillAddComponent:
    """Tests for SpecWriterSkill.add_component()."""

    def test_adds_component(self):
        """Should add component to state."""
        skill = SpecWriterSkill()
        skill.add_component(
            name="API Server",
            description="Handles requests",
        )

        assert len(skill.state.components) == 1
        comp = skill.state.components[0]
        assert comp.name == "API Server"
        assert comp.description == "Handles requests"

    def test_accepts_responsibilities_and_dependencies(self):
        """Should accept responsibilities and dependencies."""
        skill = SpecWriterSkill()
        skill.add_component(
            name="Service",
            description="A service",
            responsibilities=["Process data", "Validate input"],
            dependencies=["Database", "Cache"],
        )

        comp = skill.state.components[0]
        assert comp.responsibilities == ["Process data", "Validate input"]
        assert comp.dependencies == ["Database", "Cache"]


class TestSpecWriterSkillAddConstraint:
    """Tests for SpecWriterSkill.add_constraint()."""

    def test_adds_constraint(self):
        """Should add constraint to state."""
        skill = SpecWriterSkill()
        skill.add_constraint("Must use Python 3.10+")

        assert len(skill.state.constraints) == 1
        assert skill.state.constraints[0] == "Must use Python 3.10+"

    def test_adds_multiple_constraints(self):
        """Should add multiple constraints."""
        skill = SpecWriterSkill()
        skill.add_constraint("Constraint 1")
        skill.add_constraint("Constraint 2")

        assert len(skill.state.constraints) == 2


class TestSpecWriterSkillAddEdgeCase:
    """Tests for SpecWriterSkill.add_edge_case()."""

    def test_adds_edge_case(self):
        """Should add edge case to state."""
        skill = SpecWriterSkill()
        skill.add_edge_case("Network timeout")

        assert len(skill.state.edge_cases) == 1
        assert skill.state.edge_cases[0] == "Network timeout"


class TestSpecWriterSkillGenerateSpec:
    """Tests for SpecWriterSkill.generate_spec()."""

    def test_generates_spec(self):
        """Should generate specification markdown."""
        skill = SpecWriterSkill()
        skill.start("Test Project")
        skill.process_input("Build a simple app")

        result = skill.generate_spec()

        assert "# Test Project - Canonical Specification" in result
        assert "Build a simple app" in result

    def test_transitions_to_review_phase(self):
        """Should transition to REVIEW phase."""
        skill = SpecWriterSkill()
        skill.start("Test")
        skill.generate_spec()

        assert skill.state.phase == SpecWriterPhase.REVIEW

    def test_stores_spec_draft(self):
        """Should store generated spec in state."""
        skill = SpecWriterSkill()
        skill.start("Test")

        result = skill.generate_spec()

        assert skill.state.spec_draft == result


class TestSpecWriterSkillGenerateSpecWithLLM:
    """Tests for SpecWriterSkill.generate_spec_with_llm()."""

    @pytest.mark.asyncio
    async def test_falls_back_without_api_key(self):
        """Should fall back to template when no API key."""
        skill = SpecWriterSkill()
        skill.start("Test")
        skill.process_input("Build something")

        result = await skill.generate_spec_with_llm()

        # Falls back to template-based generation
        assert "# Test - Canonical Specification" in result

    @pytest.mark.asyncio
    async def test_uses_llm_with_api_key(self):
        """Should use LLM when API key is set."""
        skill = SpecWriterSkill()
        skill.set_api_key("test-api-key")
        skill.start("Test")
        skill.process_input("Build a web app")

        mock_message = MagicMock()
        mock_message.content = [MagicMock(text="# Generated Spec\n\nContent")]

        with patch("anthropic.Anthropic") as mock_anthropic:
            mock_client = MagicMock()
            mock_client.messages.create.return_value = mock_message
            mock_anthropic.return_value = mock_client

            result = await skill.generate_spec_with_llm()

            assert result == "# Generated Spec\n\nContent"
            mock_client.messages.create.assert_called_once()

    @pytest.mark.asyncio
    async def test_falls_back_on_llm_error(self):
        """Should fall back to template on LLM error."""
        skill = SpecWriterSkill()
        skill.set_api_key("test-api-key")
        skill.start("Test")
        skill.process_input("Build something")

        with patch("anthropic.Anthropic") as mock_anthropic:
            mock_anthropic.side_effect = Exception("API Error")

            result = await skill.generate_spec_with_llm()

            # Should fall back to template
            assert "# Test - Canonical Specification" in result


class TestSpecWriterSkillSaveSpec:
    """Tests for SpecWriterSkill.save_spec()."""

    def test_saves_spec_to_file(self, tmp_path):
        """Should save spec to specified path."""
        skill = SpecWriterSkill()
        skill.start("Test")
        skill.process_input("Build an app")

        output_path = tmp_path / "specs" / "spec.md"
        result = skill.save_spec(output_path)

        assert result == output_path
        assert output_path.exists()
        content = output_path.read_text()
        assert "# Test - Canonical Specification" in content

    def test_creates_parent_directories(self, tmp_path):
        """Should create parent directories if needed."""
        skill = SpecWriterSkill()
        skill.start("Test")

        output_path = tmp_path / "nested" / "dir" / "spec.md"
        skill.save_spec(output_path)

        assert output_path.exists()

    def test_generates_spec_if_not_exists(self, tmp_path):
        """Should generate spec if not already generated."""
        skill = SpecWriterSkill()
        skill.start("Test")
        skill.state.project_description = "A project"
        # Don't call generate_spec()

        output_path = tmp_path / "spec.md"
        skill.save_spec(output_path)

        assert skill.state.spec_draft != ""
        assert output_path.exists()

    def test_transitions_to_finalize_phase(self, tmp_path):
        """Should transition to FINALIZE phase."""
        skill = SpecWriterSkill()
        skill.start("Test")

        output_path = tmp_path / "spec.md"
        skill.save_spec(output_path)

        assert skill.state.phase == SpecWriterPhase.FINALIZE

    def test_stores_output_path(self, tmp_path):
        """Should store output path in state."""
        skill = SpecWriterSkill()
        skill.start("Test")

        output_path = tmp_path / "spec.md"
        skill.save_spec(output_path)

        assert skill.state.output_path == output_path


class TestSpecWriterSkillGetProgress:
    """Tests for SpecWriterSkill.get_progress()."""

    def test_returns_progress_dict(self):
        """Should return progress dictionary."""
        skill = SpecWriterSkill()
        skill.start("Test Project")
        skill.add_requirement("Req", "Req desc")
        skill.add_component("Comp", "Comp desc")
        skill.add_constraint("Constraint")
        skill.add_edge_case("Edge case")

        progress = skill.get_progress()

        assert progress["phase"] == "conversation"
        assert progress["project_name"] == "Test Project"
        assert progress["requirements_count"] == 1
        assert progress["components_count"] == 1
        assert progress["constraints_count"] == 1
        assert progress["edge_cases_count"] == 1
        assert progress["has_draft"] is False

    def test_has_draft_is_true_after_generation(self):
        """Should report has_draft after generation."""
        skill = SpecWriterSkill()
        skill.start("Test")
        skill.generate_spec()

        progress = skill.get_progress()

        assert progress["has_draft"] is True


class TestSpecWriterSkillSerialization:
    """Tests for SpecWriterSkill state serialization."""

    def test_get_state_dict(self):
        """Should serialize state to dictionary."""
        skill = SpecWriterSkill()
        skill.start("Test Project")
        skill.process_input("Build an app")
        skill.add_requirement("Req 1", "Req desc", ["AC1"], "high")
        skill.add_component("Comp 1", "Comp desc", ["Resp1"], ["Dep1"])
        skill.add_constraint("Constraint 1")
        skill.add_edge_case("Edge 1")
        skill.generate_spec()

        data = skill.get_state_dict()

        assert data["phase"] == "review"
        assert data["project_name"] == "Test Project"
        assert data["project_description"] == "Build an app"
        assert len(data["conversation_history"]) == 1
        assert len(data["requirements"]) == 1
        assert data["requirements"][0]["title"] == "Req 1"
        assert data["requirements"][0]["priority"] == "high"
        assert len(data["components"]) == 1
        assert data["components"][0]["name"] == "Comp 1"
        assert data["constraints"] == ["Constraint 1"]
        assert data["edge_cases"] == ["Edge 1"]
        assert "spec_draft" in data

    def test_load_state_dict(self):
        """Should deserialize state from dictionary."""
        skill = SpecWriterSkill()

        data = {
            "phase": "review",
            "project_name": "Loaded Project",
            "project_description": "Loaded description",
            "conversation_history": [
                {"role": "user", "content": "Test", "timestamp": "2024-01-01"}
            ],
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Loaded Req",
                    "description": "Loaded desc",
                    "acceptance_criteria": ["AC1"],
                    "priority": "high",
                }
            ],
            "components": [
                {
                    "name": "Loaded Comp",
                    "description": "Comp desc",
                    "responsibilities": ["Resp"],
                    "dependencies": ["Dep"],
                }
            ],
            "constraints": ["Loaded constraint"],
            "edge_cases": ["Loaded edge case"],
            "spec_draft": "# Loaded Spec",
        }

        skill.load_state_dict(data)

        assert skill.state.phase == SpecWriterPhase.REVIEW
        assert skill.state.project_name == "Loaded Project"
        assert skill.state.project_description == "Loaded description"
        assert len(skill.state.conversation_history) == 1
        assert len(skill.state.requirements) == 1
        assert skill.state.requirements[0].title == "Loaded Req"
        assert len(skill.state.components) == 1
        assert skill.state.components[0].name == "Loaded Comp"
        assert skill.state.constraints == ["Loaded constraint"]
        assert skill.state.edge_cases == ["Loaded edge case"]
        assert skill.state.spec_draft == "# Loaded Spec"

    def test_round_trip_serialization(self):
        """Should preserve state through round-trip serialization."""
        skill1 = SpecWriterSkill()
        skill1.start("Round Trip Test")
        skill1.process_input("Build a system")
        skill1.add_requirement("Feature 1", "Description 1", ["AC1", "AC2"], "high")
        skill1.add_component("Service A", "Main service", ["Handle requests"], ["DB"])
        skill1.add_constraint("Must be fast")
        skill1.add_edge_case("Timeout handling")
        skill1.generate_spec()

        # Serialize
        data = skill1.get_state_dict()

        # Deserialize into new instance
        skill2 = SpecWriterSkill()
        skill2.load_state_dict(data)

        # Verify
        assert skill2.state.phase == skill1.state.phase
        assert skill2.state.project_name == skill1.state.project_name
        assert skill2.state.project_description == skill1.state.project_description
        assert len(skill2.state.requirements) == len(skill1.state.requirements)
        assert len(skill2.state.components) == len(skill1.state.components)
        assert skill2.state.constraints == skill1.state.constraints
        assert skill2.state.edge_cases == skill1.state.edge_cases

    def test_load_with_missing_fields(self):
        """Should handle missing fields with defaults."""
        skill = SpecWriterSkill()

        data = {
            "phase": "init",
            "project_name": "Minimal",
        }

        skill.load_state_dict(data)

        assert skill.state.phase == SpecWriterPhase.INIT
        assert skill.state.project_name == "Minimal"
        assert skill.state.project_description == ""
        assert skill.state.conversation_history == []
        assert skill.state.requirements == []


# =============================================================================
# Integration Tests
# =============================================================================

class TestSpecWriterWorkflow:
    """Integration tests for complete spec writing workflows."""

    def test_complete_workflow(self, tmp_path):
        """Should complete entire workflow from start to save."""
        skill = SpecWriterSkill()

        # Start session
        skill.start("Todo App")
        assert skill.state.phase == SpecWriterPhase.CONVERSATION

        # Add description
        skill.process_input("Build a todo app with tasks and deadlines")
        assert skill.state.phase == SpecWriterPhase.GENERATING

        # Add structured elements
        skill.add_requirement(
            "Task Creation",
            "Users can create tasks",
            ["Has title field", "Has description field"],
            "high",
        )
        skill.add_component(
            "Task Service",
            "Manages task CRUD",
            ["Create tasks", "Update tasks", "Delete tasks"],
            ["Database"],
        )
        skill.add_constraint("Must work offline")
        skill.add_edge_case("Concurrent task updates")

        # Generate spec
        spec = skill.generate_spec()
        assert skill.state.phase == SpecWriterPhase.REVIEW
        assert "# Todo App - Canonical Specification" in spec
        assert "Task Creation" in spec
        assert "Task Service" in spec
        assert "Must work offline" in spec

        # Save
        output = tmp_path / "todo_spec.md"
        skill.save_spec(output)
        assert skill.state.phase == SpecWriterPhase.FINALIZE
        assert output.exists()

        # Verify progress
        progress = skill.get_progress()
        assert progress["requirements_count"] == 1
        assert progress["components_count"] == 1
        assert progress["has_draft"] is True

    def test_multiple_conversations(self):
        """Should handle multiple conversation inputs."""
        skill = SpecWriterSkill()
        skill.start("API Project")

        skill.process_input("I need a REST API")
        skill.process_input("It should have authentication")
        skill.process_input("And support rate limiting")

        assert len(skill.state.conversation_history) == 3
        assert "REST API" in skill.state.project_description
        assert "authentication" in skill.state.project_description
        assert "rate limiting" in skill.state.project_description
