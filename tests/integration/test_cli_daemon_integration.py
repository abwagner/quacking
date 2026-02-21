"""
Integration tests for CLI-to-Daemon communication.

These tests verify end-to-end flows:
- `quacking run` starting daemon and orchestration
- `quacking status` querying running daemon state
- `quacking escalations` resolving blocking escalations
"""

import json
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner

from quacking.cli import _handle_daemon_message, main
from quacking.core.escalation_handler import EscalationHandler
from quacking.core.models import (
    EscalationOption,
    EscalationType,
    EscalationUrgency,
)

# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def sample_spec():
    """Sample canonical specification."""
    return """# Test Specification

## Requirements

### REQ-001: Hello World
The system shall provide a hello_world() function.

### REQ-002: Greeting
The system shall provide a greet(name) function.
"""


@pytest.fixture
def mock_config():
    """Create mock config for daemon tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmppath = Path(tmpdir)
        (tmppath / "projects" / "test-project" / "escalations").mkdir(parents=True)

        config = MagicMock()
        config.project_id = "test-project"
        config.orchestrator_repo = tmppath
        config.project_repo = tmppath
        config.anthropic_api_key = "test-key"
        config.models.builder = "claude-sonnet-4-5"
        config.models.reviewer = "claude-sonnet-4-5"
        config.models.planning = "claude-opus-4-5"
        config.batching.max_batch_size = 5
        config.batching.batch_timeout_seconds = 300
        yield config


@pytest.fixture
def daemon_state():
    """Fresh daemon state."""
    return {"orchestrator": None, "orchestrator_task": None}


def setup_quacking_project(spec_content: str | None = None) -> None:
    """Helper to set up a quacking project in current directory."""
    Path(".quacking").mkdir()
    Path(".quacking/projects/test-project").mkdir(parents=True)
    Path(".quacking/projects/test-project/escalations").mkdir(parents=True)
    Path(".quacking/specs").mkdir()
    Path(".quacking/history").mkdir()
    Path(".quacking/escalations").mkdir()

    Path(".quacking/config.toml").write_text("""
[project]
id = "test-project"
name = "Test Project"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")

    if spec_content:
        Path(".quacking/specs/canonical.md").write_text(spec_content)


# =============================================================================
# CLI Status Command Integration Tests
# =============================================================================


class TestCLIStatusIntegration:
    """Integration tests for `quacking status` command."""

    def test_status_shows_building_phase(self):
        """Status command shows current phase from state file."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            # Write state file
            Path(".quacking/projects/test-project/state.json").write_text(
                json.dumps(
                    {
                        "phase": "building",
                        "steps_completed": 3,
                        "steps_total": 10,
                        "current_step": "step-004",
                        "pending_escalations": 0,
                    }
                )
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["status"])

            assert result.exit_code == 0
            assert "BUILDING" in result.output or "building" in result.output.lower()
            assert "3" in result.output
            assert "10" in result.output

    def test_status_shows_pending_escalations(self):
        """Status command shows pending escalation count."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            # Write state with escalations
            Path(".quacking/projects/test-project/state.json").write_text(
                json.dumps(
                    {
                        "phase": "paused",
                        "steps_completed": 5,
                        "steps_total": 10,
                        "pending_escalations": 2,
                    }
                )
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["status"])

            assert result.exit_code == 0
            assert "paused" in result.output.lower() or "2" in result.output

    def test_status_json_output_format(self):
        """Status --json outputs machine-readable format."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            Path(".quacking/projects/test-project/state.json").write_text(
                json.dumps(
                    {
                        "phase": "reviewing",
                        "steps_completed": 7,
                        "steps_total": 10,
                    }
                )
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(
                    main, ["--log-dir", "/tmp/quacking-test-logs", "status", "--json"]
                )

            assert result.exit_code == 0
            assert '"phase"' in result.output
            assert "reviewing" in result.output

    def test_status_reflects_state_changes(self):
        """Status command reflects changes in state file."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            # Initial state: planning
            Path(".quacking/projects/test-project/state.json").write_text(
                json.dumps({"phase": "planning", "steps_completed": 0})
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result1 = runner.invoke(main, ["status"])
                assert result1.exit_code == 0
                assert "planning" in result1.output.lower()

                # Update state: building
                Path(".quacking/projects/test-project/state.json").write_text(
                    json.dumps(
                        {
                            "phase": "building",
                            "steps_completed": 3,
                            "steps_total": 10,
                        }
                    )
                )

                result2 = runner.invoke(main, ["status"])
                assert result2.exit_code == 0
                assert "building" in result2.output.lower()

                # Update state: complete
                Path(".quacking/projects/test-project/state.json").write_text(
                    json.dumps(
                        {
                            "phase": "complete",
                            "steps_completed": 10,
                            "steps_total": 10,
                        }
                    )
                )

                result3 = runner.invoke(main, ["status"])
                assert result3.exit_code == 0
                assert "complete" in result3.output.lower()


# =============================================================================
# CLI Escalations Command Integration Tests
# =============================================================================


class TestCLIEscalationsIntegration:
    """Integration tests for `quacking escalations` command."""

    def test_escalations_lists_pending(self):
        """Escalations command lists pending escalations."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            # Create an escalation file
            escalation_data = {
                "id": "ESC-12345678",
                "type": "security_concern",
                "urgency": "high",
                "step_id": "step-003",
                "created_at": datetime.now().isoformat(),
                "context": "Security issue in authentication",
                "question": "How should we handle this security concern?",
                "options": [
                    {"id": "block", "label": "Block", "description": "Block the step"},
                    {"id": "accept", "label": "Accept Risk", "description": "Accept the risk"},
                ],
                "recommendation": "block",
                "resolved_at": None,
                "decision": None,
                "rationale": None,
                "resolved_by": None,
            }
            Path(".quacking/escalations/ESC-12345678.json").write_text(
                json.dumps(escalation_data)
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["escalations"])

            assert result.exit_code == 0
            assert "ESC-12345678" in result.output
            assert "security" in result.output.lower()

    def test_escalations_resolve_with_decision(self):
        """Escalations --resolve resolves an escalation."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            # Create an escalation file
            escalation_data = {
                "id": "ESC-RESOLVE1",
                "type": "spec_conflict",
                "urgency": "medium",
                "step_id": "step-001",
                "created_at": datetime.now().isoformat(),
                "context": "Spec conflict detected",
                "question": "How to proceed?",
                "options": [
                    {"id": "approve", "label": "Approve", "description": "Accept the change"},
                    {"id": "reject", "label": "Reject", "description": "Reject the change"},
                ],
                "recommendation": None,
                "resolved_at": None,
                "decision": None,
                "rationale": None,
                "resolved_by": None,
            }
            esc_path = Path(".quacking/escalations/ESC-RESOLVE1.json")
            esc_path.write_text(json.dumps(escalation_data))

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                # CLI uses 1-based indexing: decision "1" = first option
                result = runner.invoke(
                    main,
                    ["escalations", "--resolve", "ESC-RESOLVE1", "--decision", "1"],
                )

            assert result.exit_code == 0

            # Verify a response file was written for the orchestrator to poll
            response_path = Path(".quacking/escalations/ESC-RESOLVE1.response.json")
            assert response_path.exists()
            response_data = json.loads(response_path.read_text())
            assert response_data["decision"] == "reject"

    def test_escalations_resolve_invalid_decision(self):
        """Escalations --resolve with invalid decision shows error."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            escalation_data = {
                "id": "ESC-INVALID1",
                "type": "scope_change",
                "urgency": "low",
                "step_id": "step-002",
                "created_at": datetime.now().isoformat(),
                "context": "Scope change proposed",
                "question": "Allow scope change?",
                "options": [
                    {"id": "allow", "label": "Allow", "description": "Allow change"},
                    {"id": "deny", "label": "Deny", "description": "Deny change"},
                ],
                "recommendation": None,
                "resolved_at": None,
                "decision": None,
                "rationale": None,
                "resolved_by": None,
            }
            Path(".quacking/escalations/ESC-INVALID1.json").write_text(
                json.dumps(escalation_data)
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                # Decision 99 is out of range (only 2 options)
                result = runner.invoke(
                    main,
                    ["escalations", "--resolve", "ESC-INVALID1", "--decision", "99"],
                )

            # Should fail or show error
            assert (
                result.exit_code != 0
                or "invalid" in result.output.lower()
                or "error" in result.output.lower()
            )


# =============================================================================
# Daemon Message Handler Integration Tests
# =============================================================================


class TestDaemonMessageHandlerIntegration:
    """Integration tests for daemon message handling."""

    @pytest.mark.asyncio
    async def test_start_begins_orchestration(self, mock_config, daemon_state):
        """Start action creates orchestrator and begins work."""
        run_orchestration = AsyncMock()

        response = await _handle_daemon_message(
            {
                "action": "start",
                "spec_content": "# Test Spec\n\n## REQ-001: Test",
                "project_name": "test-project",
                "project_folder": str(mock_config.project_repo),
            },
            mock_config,
            daemon_state,
            run_orchestration=run_orchestration,
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "ack"
        assert response["action"] == "start"

    @pytest.mark.asyncio
    async def test_escalations_returns_pending_list(self, mock_config, daemon_state):
        """Escalations action returns list of pending escalations."""
        # Create real escalation
        esc_dir = mock_config.orchestrator_repo / "projects" / "test-project" / "escalations"
        handler = EscalationHandler(esc_dir)
        esc = handler.create_escalation(
            esc_type=EscalationType.SECURITY_CONCERN,
            urgency=EscalationUrgency.HIGH,
            step_id="step-001",
            context="Test security issue",
            question="How to proceed?",
            options=[
                EscalationOption(id="block", label="Block", description="Block step"),
                EscalationOption(id="accept", label="Accept", description="Accept risk"),
            ],
        )

        response = await _handle_daemon_message(
            {"action": "escalations"},
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "escalations"
        assert len(response["data"]) == 1
        assert response["data"][0]["id"] == esc.id
        assert response["data"][0]["urgency"] == "high"

    @pytest.mark.asyncio
    async def test_resolve_resolves_escalation(self, mock_config, daemon_state):
        """Resolve action resolves an escalation."""
        # Create escalation
        esc_dir = mock_config.orchestrator_repo / "projects" / "test-project" / "escalations"
        handler = EscalationHandler(esc_dir)
        esc = handler.create_escalation(
            esc_type=EscalationType.SPEC_CONFLICT,
            urgency=EscalationUrgency.MEDIUM,
            step_id="step-002",
            context="Conflict",
            question="Resolve?",
            options=[
                EscalationOption(id="yes", label="Yes", description="Approve"),
                EscalationOption(id="no", label="No", description="Reject"),
            ],
        )

        response = await _handle_daemon_message(
            {
                "action": "resolve",
                "escalation_id": esc.id,
                "decision": "yes",
                "rationale": "Approved via daemon",
            },
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "ack"
        assert response["action"] == "resolve"

        # Verify resolved
        handler2 = EscalationHandler(esc_dir)
        assert not handler2.has_pending_escalations()

    @pytest.mark.asyncio
    async def test_status_with_running_orchestrator(self, mock_config, daemon_state):
        """Status action returns live state from running orchestrator."""
        # Mock orchestrator with get_state method
        mock_orch = MagicMock()
        mock_orch.get_state.return_value = MagicMock(
            phase="building",
            current_step="step-005",
            steps_completed=4,
            steps_total=10,
            builder_busy=True,
        )
        daemon_state["orchestrator"] = mock_orch

        response = await _handle_daemon_message(
            {"action": "status"},
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "status"
        assert response["data"]["phase"] == "building"
        assert response["data"]["current_step"] == "step-005"

    @pytest.mark.asyncio
    async def test_progress_shows_step_details(self, mock_config, daemon_state):
        """Progress action returns detailed step information."""
        # Create build plan file
        plan_file = mock_config.orchestrator_repo / "projects" / "test-project" / "build_plan.json"
        plan_data = {
            "project_id": "test-project",
            "created_at": datetime.now().isoformat(),
            "components": [],
            "steps": [
                {
                    "step_id": "step-001",
                    "component": "core",
                    "description": "First step",
                    "requirements": ["REQ-001"],
                    "dependencies": [],
                },
                {
                    "step_id": "step-002",
                    "component": "core",
                    "description": "Second step",
                    "requirements": ["REQ-002"],
                    "dependencies": ["step-001"],
                },
            ],
        }
        plan_file.write_text(json.dumps(plan_data))

        response = await _handle_daemon_message(
            {"action": "progress"},
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "progress"
        assert "steps" in response["data"]


# =============================================================================
# End-to-End Flow Tests
# =============================================================================


class TestEndToEndFlows:
    """End-to-end integration tests for complete workflows."""

    def test_escalation_blocks_then_unblocks_flow(self):
        """Create escalation, verify blocked, resolve, verify unblocked."""
        runner = CliRunner()

        with runner.isolated_filesystem():
            setup_quacking_project()

            # Create handler and blocking escalation
            esc_dir = Path(".quacking/escalations")
            handler = EscalationHandler(esc_dir)
            esc = handler.create_escalation(
                esc_type=EscalationType.SECURITY_CONCERN,
                urgency=EscalationUrgency.HIGH,
                step_id="step-001",
                context="Critical security issue",
                question="Block or proceed?",
                options=[
                    EscalationOption(id="block", label="Block", description="Stop"),
                    EscalationOption(id="proceed", label="Proceed", description="Continue"),
                ],
            )

            # Verify blocked
            assert handler.has_blocking_escalations()

            # Resolve via CLI (writes a .response.json file)
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(
                    main,
                    ["escalations", "--resolve", esc.id, "--decision", "1"],
                )

            assert result.exit_code == 0

            # Verify unblocked (reload handler, poll for response file)
            handler2 = EscalationHandler(esc_dir)
            handler2.poll_for_responses()
            assert not handler2.has_blocking_escalations()

    @pytest.mark.asyncio
    async def test_daemon_escalation_lifecycle(self, mock_config, daemon_state):
        """Full escalation lifecycle through daemon messages."""
        esc_dir = mock_config.orchestrator_repo / "projects" / "test-project" / "escalations"

        # 1. Start with no escalations
        response = await _handle_daemon_message(
            {"action": "escalations"},
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )
        assert response["data"] == []

        # 2. Create escalation
        handler = EscalationHandler(esc_dir)
        esc = handler.create_escalation(
            esc_type=EscalationType.SCOPE_CHANGE,
            urgency=EscalationUrgency.HIGH,
            step_id="step-001",
            context="Scope expansion requested",
            question="Allow?",
            options=[
                EscalationOption(id="allow", label="Allow", description="Allow change"),
                EscalationOption(id="deny", label="Deny", description="Deny change"),
            ],
        )

        # 3. Query escalations
        response = await _handle_daemon_message(
            {"action": "escalations"},
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )
        assert len(response["data"]) == 1
        assert response["data"][0]["id"] == esc.id

        # 4. Resolve
        response = await _handle_daemon_message(
            {
                "action": "resolve",
                "escalation_id": esc.id,
                "decision": "allow",
                "rationale": "Approved by user",
            },
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )
        assert response["type"] == "ack"

        # 5. Verify no more pending
        response = await _handle_daemon_message(
            {"action": "escalations"},
            mock_config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )
        assert response["data"] == []
