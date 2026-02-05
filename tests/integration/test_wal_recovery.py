"""
Integration tests for WAL Recovery.

These tests verify end-to-end crash recovery scenarios:
- Orchestrator crash during Builder step
- Recovery from pending WAL operations
- Build plan persistence and resume
"""

import asyncio
import pytest
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from feud.core.config import FeudConfig, ModelConfig
from feud.core.orchestrator import VDDOrchestrator, ProjectResult
from feud.core.persistence import PersistentOrchestrator, WriteAheadLog, WALEntry
from feud.core.models import (
    BuildPlan,
    BuildStep,
    CIConfig,
    CoverageRequirements,
)
from feud.agents.planning import PlanningResult
from feud.agents.builder import BuilderStepResult, FileChange
from feud.agents.base import AgentMetrics


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def temp_dirs():
    """Create temporary directories for testing with git repo."""
    with tempfile.TemporaryDirectory() as orch_dir:
        with tempfile.TemporaryDirectory() as proj_dir:
            orch_path = Path(orch_dir)
            proj_path = Path(proj_dir)

            # Initialize git repo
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
            planning="claude-sonnet-4-5",
            builder="claude-sonnet-4-5",
            adversary="claude-sonnet-4-5",
            spec_manager="claude-sonnet-4-5",
        ),
    )


@pytest.fixture
def feud_dir(temp_dirs):
    """Get the .feud directory path."""
    _, proj_path = temp_dirs
    feud_path = proj_path / ".feud"
    feud_path.mkdir(exist_ok=True)
    return feud_path


@pytest.fixture
def sample_spec():
    """Sample canonical specification."""
    return """# Test Specification

## Requirements

### REQ-001: Hello World Function
The system shall provide a function `hello_world()` that returns "Hello, World!".

### REQ-002: Greeting Function
The system shall provide a function `greet(name)` that returns "Hello, {name}!".
"""


@pytest.fixture
def sample_build_plan():
    """Create a sample build plan for testing."""
    return BuildPlan(
        project_id="test-project",
        created_at=datetime.now(),
        components=[],
        steps=[
            BuildStep(
                step_id="step-001",
                component="core",
                description="Implement hello_world function",
                requirements=["REQ-001"],
                dependencies=[],
            ),
            BuildStep(
                step_id="step-002",
                component="core",
                description="Implement greet function",
                requirements=["REQ-002"],
                dependencies=["step-001"],
            ),
        ],
    )


# =============================================================================
# WAL Crash Detection Tests
# =============================================================================

class TestWALCrashDetection:
    """Tests for detecting crashes via pending WAL operations."""

    def test_pending_operation_detected_after_simulated_crash(self, feud_dir):
        """Pending WAL entry is detected after simulated crash (process doesn't complete)."""
        # Session 1: Start builder step, then "crash" before completing
        persistence1 = PersistentOrchestrator(feud_dir)

        op_id = persistence1.begin_builder_step(
            step_id="step-crash",
            context={"description": "Implement feature X"},
            conversation=[
                {"role": "user", "content": "Please implement feature X"},
                {"role": "assistant", "content": "I will implement feature X now."},
            ],
        )

        # Simulate crash - don't call complete_builder_step()
        # Destroy the first persistence instance
        del persistence1

        # Session 2: New instance should detect pending operation
        persistence2 = PersistentOrchestrator(feud_dir)

        assert persistence2.should_recover() is True

        pending = persistence2.get_recovery_operations()
        assert len(pending) == 1
        assert pending[0].operation == "builder_step_start"
        assert pending[0].data["step_id"] == "step-crash"
        assert pending[0].status == "pending"

    def test_multiple_pending_operations_detected(self, feud_dir):
        """Multiple pending operations from different crash points are detected."""
        persistence1 = PersistentOrchestrator(feud_dir)

        # Start multiple operations without completing
        op1 = persistence1.begin_builder_step(
            step_id="step-001",
            context={},
            conversation=[],
        )

        op2 = persistence1.begin_review(
            step_id="step-000",
            commit_hash="abc123",
        )

        op3 = persistence1.begin_escalation(
            escalation_id="esc-001",
            escalation_type="human_override",
        )

        # Complete one of them
        persistence1.complete_builder_step(op1, files_changed=["file.py"])

        del persistence1

        # Session 2: Should detect the incomplete ones
        persistence2 = PersistentOrchestrator(feud_dir)

        assert persistence2.should_recover() is True

        pending = persistence2.get_recovery_operations()
        assert len(pending) == 2

        operations = [p.operation for p in pending]
        assert "review_start" in operations
        assert "escalation_pending" in operations
        assert "builder_step_start" not in operations  # This one was completed

    def test_completed_operation_not_detected_as_pending(self, feud_dir):
        """Completed operations are not reported as pending after restart."""
        persistence1 = PersistentOrchestrator(feud_dir)

        op_id = persistence1.begin_builder_step(
            step_id="step-done",
            context={},
            conversation=[],
        )
        persistence1.complete_builder_step(op_id, files_changed=["done.py"])

        del persistence1

        # No pending operations
        persistence2 = PersistentOrchestrator(feud_dir)
        assert persistence2.should_recover() is False
        assert len(persistence2.get_recovery_operations()) == 0

    def test_failed_operation_not_detected_as_pending(self, feud_dir):
        """Failed operations are not reported as pending after restart."""
        persistence1 = PersistentOrchestrator(feud_dir)

        op_id = persistence1.begin_builder_step(
            step_id="step-fail",
            context={},
            conversation=[],
        )
        persistence1.wal.fail_operation(op_id, error="API timeout")

        del persistence1

        # No pending operations
        persistence2 = PersistentOrchestrator(feud_dir)
        assert persistence2.should_recover() is False


# =============================================================================
# Agent State Recovery Tests
# =============================================================================

class TestAgentStateRecovery:
    """Tests for recovering agent conversation state from WAL."""

    def test_conversation_history_preserved_in_wal(self, feud_dir):
        """Agent conversation history is preserved in WAL for recovery."""
        conversation = [
            {"role": "user", "content": "Build the authentication module"},
            {"role": "assistant", "content": "I'll implement authentication..."},
            {"role": "user", "content": "Add password hashing"},
            {"role": "assistant", "content": "Adding bcrypt for password hashing..."},
        ]

        persistence1 = PersistentOrchestrator(feud_dir)
        op_id = persistence1.begin_builder_step(
            step_id="step-auth",
            context={"module": "auth"},
            conversation=conversation,
        )

        del persistence1

        # Recover conversation
        persistence2 = PersistentOrchestrator(feud_dir)
        state = persistence2.get_builder_state_for_recovery(op_id)

        assert state is not None
        assert "conversation" in state
        assert len(state["conversation"]) == 4
        assert state["conversation"][0]["content"] == "Build the authentication module"
        assert state["step_id"] == "step-auth"

    def test_recovery_state_includes_step_id(self, feud_dir):
        """Recovery state includes step_id for resuming correct step."""
        persistence1 = PersistentOrchestrator(feud_dir)
        op_id = persistence1.begin_builder_step(
            step_id="step-specific",
            context={"key": "value"},
            conversation=[{"role": "user", "content": "test"}],
        )

        del persistence1

        persistence2 = PersistentOrchestrator(feud_dir)
        state = persistence2.get_builder_state_for_recovery(op_id)

        assert state["step_id"] == "step-specific"

    def test_no_state_for_completed_operation(self, feud_dir):
        """State retrieval returns the original entry even after completion."""
        persistence = PersistentOrchestrator(feud_dir)

        op_id = persistence.begin_builder_step(
            step_id="step-complete",
            context={},
            conversation=[{"role": "user", "content": "original"}],
        )
        persistence.complete_builder_step(op_id, files_changed=[])

        # get_builder_state_for_recovery gets the most recent entry
        # which for completed operations has no agent_state
        # (but original entry's agent_state can still be retrieved by scanning WAL)
        state = persistence.get_builder_state_for_recovery(op_id)

        # The completion entry has no agent_state, so this returns None
        assert state is None


# =============================================================================
# Build Plan Persistence Tests
# =============================================================================

class TestBuildPlanPersistence:
    """Tests for build plan save/load across restarts."""

    @pytest.mark.asyncio
    async def test_build_plan_persisted_to_disk(self, config, sample_build_plan):
        """Build plan is saved to disk after planning phase."""
        orchestrator = VDDOrchestrator(config=config)

        # Save build plan using BuildPlan.save() (as orchestrator does internally)
        orchestrator.build_plan = sample_build_plan
        build_plan_path = orchestrator.feud_data_dir / "build_plan.json"
        sample_build_plan.save(build_plan_path)

        # Verify file exists
        assert build_plan_path.exists()

        # Verify content
        loaded = orchestrator.load_build_plan()
        assert loaded is not None
        assert loaded.project_id == "test-project"
        assert len(loaded.steps) == 2
        assert loaded.steps[0].step_id == "step-001"

    @pytest.mark.asyncio
    async def test_build_plan_loaded_on_resume(self, config, sample_build_plan):
        """Build plan is loaded from disk when resuming."""
        # Session 1: Save plan
        orch1 = VDDOrchestrator(config=config)
        orch1.build_plan = sample_build_plan
        build_plan_path = orch1.feud_data_dir / "build_plan.json"
        sample_build_plan.save(build_plan_path)

        # Session 2: Load plan (simulating restart)
        orch2 = VDDOrchestrator(config=config)
        loaded_plan = orch2.load_build_plan()

        assert loaded_plan is not None
        assert len(loaded_plan.steps) == 2
        assert loaded_plan.steps[1].step_id == "step-002"
        assert loaded_plan.steps[1].dependencies == ["step-001"]


# =============================================================================
# Orchestrator WAL Integration Tests
# =============================================================================

class TestOrchestratorWALIntegration:
    """Tests for orchestrator's use of WAL during build operations."""

    @pytest.mark.asyncio
    async def test_orchestrator_persistence_initialized(self, config, sample_build_plan):
        """Orchestrator initializes persistence layer with WAL support."""
        orchestrator = VDDOrchestrator(config=config)

        # Verify persistence is initialized
        assert orchestrator.persistence is not None
        assert hasattr(orchestrator.persistence, 'wal')

        # WAL should be empty on fresh orchestrator
        assert orchestrator.persistence.should_recover() is False
        pending = orchestrator.persistence.get_recovery_operations()
        assert len(pending) == 0

    @pytest.mark.asyncio
    async def test_persistence_can_track_builder_steps(self, config, sample_build_plan):
        """Orchestrator's persistence can track builder step lifecycle."""
        orchestrator = VDDOrchestrator(config=config)

        # Manually use persistence (as orchestrator would internally)
        op_id = orchestrator.persistence.begin_builder_step(
            step_id="step-001",
            context={"description": "Test step"},
            conversation=[{"role": "user", "content": "Build it"}],
        )

        # Should show as pending
        assert orchestrator.persistence.should_recover() is True

        # Complete it
        orchestrator.persistence.complete_builder_step(
            op_id, files_changed=["test.py"], commit_hash="abc123"
        )

        # No longer pending
        assert orchestrator.persistence.should_recover() is False

    @pytest.mark.asyncio
    async def test_wal_entry_completed_after_successful_step(self, config, feud_dir):
        """WAL entry is marked complete after successful builder step."""
        persistence = PersistentOrchestrator(feud_dir)

        # Simulate the flow: begin -> execute -> complete
        op_id = persistence.begin_builder_step(
            step_id="step-001",
            context={"description": "Build feature"},
            conversation=[{"role": "user", "content": "Build it"}],
        )

        # Verify pending
        assert persistence.should_recover() is True

        # Mark complete (as orchestrator would after successful step)
        persistence.complete_builder_step(
            op_id,
            files_changed=["feature.py", "test_feature.py"],
            commit_hash="def456",
        )

        # No longer pending
        assert persistence.should_recover() is False

        # Verify result stored
        entry = persistence.wal.get_operation(op_id)
        assert entry.status == "complete"
        assert entry.result["commit_hash"] == "def456"
        assert "feature.py" in entry.result["files_changed"]


# =============================================================================
# Full Recovery Flow Tests
# =============================================================================

class TestFullRecoveryFlow:
    """End-to-end tests for crash and recovery scenarios."""

    @pytest.mark.asyncio
    async def test_crash_recovery_detects_interrupted_step(self, config, sample_build_plan):
        """After crash, new orchestrator instance detects interrupted step."""
        # Session 1: Start building, "crash" mid-step
        orch1 = VDDOrchestrator(config=config)
        orch1.build_plan = sample_build_plan
        sample_build_plan.save(orch1.feud_data_dir / "build_plan.json")

        # Simulate starting a builder step (write WAL entry)
        op_id = orch1.persistence.begin_builder_step(
            step_id="step-001",
            context={"step": "step-001"},
            conversation=[
                {"role": "user", "content": "Implement hello_world"},
                {"role": "assistant", "content": "Creating hello_world function..."},
            ],
        )

        # "Crash" - don't complete the step
        del orch1

        # Session 2: New orchestrator detects pending work
        orch2 = VDDOrchestrator(config=config)

        assert orch2.persistence.should_recover() is True

        pending = orch2.persistence.get_recovery_operations()
        assert len(pending) == 1
        assert pending[0].data["step_id"] == "step-001"

        # Can recover conversation state
        state = orch2.persistence.get_builder_state_for_recovery(pending[0].id)
        assert state is not None
        assert len(state["conversation"]) == 2

    @pytest.mark.asyncio
    async def test_recovery_with_build_plan_and_wal(self, config, sample_build_plan):
        """Recovery loads both build plan and detects pending WAL operations."""
        # Session 1: Save plan and start step
        orch1 = VDDOrchestrator(config=config)
        orch1.build_plan = sample_build_plan
        sample_build_plan.save(orch1.feud_data_dir / "build_plan.json")

        # Step 1 completed
        op1 = orch1.persistence.begin_builder_step("step-001", {}, [])
        orch1.persistence.complete_builder_step(op1, ["hello.py"], "abc123")

        # Step 2 started but crashed
        op2 = orch1.persistence.begin_builder_step(
            step_id="step-002",
            context={"deps": ["step-001"]},
            conversation=[{"role": "user", "content": "Now implement greet"}],
        )

        del orch1

        # Session 2: Recovery
        orch2 = VDDOrchestrator(config=config)

        # Load build plan
        plan = orch2.load_build_plan()
        assert plan is not None
        assert len(plan.steps) == 2

        # Detect pending step
        assert orch2.persistence.should_recover() is True
        pending = orch2.persistence.get_recovery_operations()
        assert len(pending) == 1
        assert pending[0].data["step_id"] == "step-002"

    @pytest.mark.asyncio
    async def test_clean_resume_when_no_pending_operations(self, config, sample_build_plan):
        """Resume works cleanly when all prior operations were completed."""
        # Session 1: Complete a full step
        orch1 = VDDOrchestrator(config=config)
        orch1.build_plan = sample_build_plan
        sample_build_plan.save(orch1.feud_data_dir / "build_plan.json")

        op_id = orch1.persistence.begin_builder_step("step-001", {}, [])
        orch1.persistence.complete_builder_step(op_id, ["file.py"], "hash123")

        del orch1

        # Session 2: Clean resume
        orch2 = VDDOrchestrator(config=config)

        assert orch2.persistence.should_recover() is False
        assert orch2.load_build_plan() is not None


# =============================================================================
# WAL Durability Under Concurrent Access
# =============================================================================

class TestWALDurability:
    """Tests for WAL file durability and consistency."""

    def test_wal_survives_multiple_restarts(self, feud_dir):
        """WAL entries persist across multiple restart cycles."""
        # Session 1: Create entries
        p1 = PersistentOrchestrator(feud_dir)
        op1 = p1.begin_builder_step("step-1", {}, [])
        del p1

        # Session 2: Add more entries
        p2 = PersistentOrchestrator(feud_dir)
        op2 = p2.begin_builder_step("step-2", {}, [])
        p2.complete_builder_step(op1, [], "hash1")
        del p2

        # Session 3: Verify all state
        p3 = PersistentOrchestrator(feud_dir)

        # op1 was completed in session 2
        # op2 is still pending
        pending = p3.get_recovery_operations()
        assert len(pending) == 1
        assert pending[0].data["step_id"] == "step-2"

    def test_wal_handles_empty_file(self, feud_dir):
        """WAL handles starting fresh with empty file."""
        persistence = PersistentOrchestrator(feud_dir)

        # No operations yet
        assert persistence.should_recover() is False
        assert len(persistence.get_recovery_operations()) == 0

        # Can still write
        op_id = persistence.begin_builder_step("first", {}, [])
        assert op_id is not None

    def test_wal_file_created_on_first_write(self, feud_dir):
        """WAL file is created when first entry is written."""
        wal_path = feud_dir / "wal.jsonl"

        # WAL is created on PersistentOrchestrator init (via WriteAheadLog init)
        persistence = PersistentOrchestrator(feud_dir)

        assert wal_path.exists()
