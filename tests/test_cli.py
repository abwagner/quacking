"""Tests for Quacking CLI."""

import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner

from quacking.cli import (
    _handle_daemon_message,
    _handle_escalation,
    _handle_step_complete,
    main,
)


class TestMainGroup:
    """Tests for main CLI group."""

    def test_version(self):
        runner = CliRunner()
        result = runner.invoke(main, ["--version"])
        assert result.exit_code == 0
        assert "0.1.0" in result.output

    def test_help(self):
        runner = CliRunner()
        result = runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "Verification-Driven Development" in result.output

    def test_config_option(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["--config", "custom.toml", "--help"])
            assert result.exit_code == 0


class TestInitCommand:
    """Tests for init command."""

    def test_init_creates_directories(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            # Use --log-dir to avoid creating .quacking during logging setup
            result = runner.invoke(main, ["--log-dir", "/tmp/quacking-test-logs", "init"])

            assert result.exit_code == 0
            assert Path(".quacking").is_dir()
            assert Path(".quacking/projects").is_dir()
            assert Path(".quacking/specs").is_dir()
            assert Path(".quacking/history").is_dir()
            assert Path(".quacking/escalations").is_dir()

    def test_init_creates_config(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["--log-dir", "/tmp/quacking-test-logs", "init"])

            assert result.exit_code == 0
            config_path = Path(".quacking/config.toml")
            assert config_path.exists()

            content = config_path.read_text()
            assert "[project]" in content
            assert "[paths]" in content

    def test_init_with_project_name(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["init", "my-project"])

            assert result.exit_code == 0
            assert Path("my-project/.quacking").is_dir()

    def test_init_with_spec(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            # Create a spec file
            Path("spec.md").write_text("# My Spec\n\nREQ-001: Test")

            result = runner.invoke(
                main, ["--log-dir", "/tmp/quacking-test-logs", "init", "--spec", "spec.md"]
            )

            assert result.exit_code == 0
            assert Path(".quacking/specs/canonical.md").exists()
            assert "REQ-001" in Path(".quacking/specs/canonical.md").read_text()

    def test_init_warns_on_existing(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()

            result = runner.invoke(main, ["init"], input="n\n")

            assert result.exit_code == 0
            assert "already exists" in result.output


class TestRunCommand:
    """Tests for run command."""

    def test_run_no_config(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["run"])

            assert result.exit_code == 1
            assert "Error" in result.output

    def test_run_no_api_key(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            # Create minimal config
            Path(".quacking").mkdir()
            Path(".quacking/specs").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            # Create a spec file so the API key check is reached
            Path(".quacking/specs/canonical.md").write_text("# Test Spec\n")
            # Mock get_api_key to return None (ensures no API key from ~/.quacking)
            # and ensure ANTHROPIC_API_KEY env var is empty
            with patch("quacking.core.auth.get_api_key", return_value=None):
                with patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}, clear=False):
                    result = runner.invoke(main, ["run"])

            assert result.exit_code == 1
            assert "ANTHROPIC_API_KEY" in result.output

    def test_run_no_spec(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            # Create config with fake API key
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["run"])

            assert result.exit_code == 1
            assert "specification" in result.output.lower()


class TestStatusCommand:
    """Tests for status command."""

    def test_status_no_project(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["status"])

            assert result.exit_code == 1
            assert "No Quacking project" in result.output

    def test_status_no_orchestration(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            # Create minimal config
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["status"])

            assert result.exit_code == 0
            assert "No active orchestration" in result.output

    def test_status_with_state_file(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            # Create config and state
            Path(".quacking").mkdir()
            Path(".quacking/projects/test").mkdir(parents=True)
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            Path(".quacking/projects/test/state.json").write_text(
                json.dumps(
                    {
                        "phase": "building",
                        "steps_completed": 3,
                        "steps_total": 10,
                        "current_step": "step-004",
                    }
                )
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["status"])

            assert result.exit_code == 0
            assert "BUILDING" in result.output
            assert "3/10" in result.output

    def test_status_json_output(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/projects/test").mkdir(parents=True)
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            Path(".quacking/projects/test/state.json").write_text(
                json.dumps(
                    {
                        "phase": "planning",
                    }
                )
            )

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(
                    main, ["--log-dir", "/tmp/quacking-test-logs", "status", "--json"]
                )

            assert result.exit_code == 0
            # Output contains the JSON state
            assert '"phase"' in result.output
            assert "planning" in result.output


class TestPauseResumeCommands:
    """Tests for pause and resume commands."""

    def test_pause_creates_signal_file(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["pause"])

            assert result.exit_code == 0
            assert Path(".quacking/projects/test/pause_signal").exists()

    def test_resume_removes_signal_file(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/projects/test").mkdir(parents=True)
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            # Create pause signal
            Path(".quacking/projects/test/pause_signal").write_text("paused")

            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["resume"])

            assert result.exit_code == 0
            assert not Path(".quacking/projects/test/pause_signal").exists()

    def test_resume_not_paused(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["resume"])

            assert result.exit_code == 0
            assert "not paused" in result.output


class TestEscalationsCommand:
    """Tests for escalations command."""

    def test_escalations_no_pending(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/projects/test/escalations").mkdir(parents=True)
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["escalations"])

            assert result.exit_code == 0
            assert "No pending escalations" in result.output

    def test_escalations_resolve_requires_decision(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["escalations", "--resolve", "ESC-001"])

            assert result.exit_code == 1
            assert "--decision" in result.output


class TestDoctorCommand:
    """Tests for doctor command."""

    def test_doctor_checks_python(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            result = runner.invoke(main, ["doctor"])

            # Should check Python version
            assert "Python" in result.output

    def test_doctor_checks_git(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            result = runner.invoke(main, ["doctor"])

            assert "Git" in result.output

    def test_doctor_checks_api_key(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            result = runner.invoke(main, ["doctor"])

            assert "API key" in result.output


class TestHistoryCommand:
    """Tests for history command."""

    def test_history_no_data(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                with patch("quacking.core.history_manager.HistoryManager") as mock_mgr:
                    mock_mgr.return_value.export_dag.return_value = {"nodes": [], "edges": []}
                    result = runner.invoke(
                        main, ["--log-dir", "/tmp/quacking-test-logs", "history"]
                    )

            assert result.exit_code == 0
            assert "No history" in result.output

    def test_history_json_format(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            mock_dag = {
                "nodes": [
                    {
                        "id": "node-1",
                        "type": "build",
                        "step_id": "step-1",
                        "timestamp": "2026-01-21T10:00:00",
                    },
                ],
                "edges": [],
            }
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                with patch("quacking.core.history_manager.HistoryManager") as mock_mgr:
                    mock_mgr.return_value.export_dag.return_value = mock_dag
                    result = runner.invoke(
                        main,
                        ["--log-dir", "/tmp/quacking-test-logs", "history", "--format", "json"],
                    )

            assert result.exit_code == 0
            # Output contains the JSON history
            assert '"nodes"' in result.output
            assert "node-1" in result.output


class TestMetricsCommand:
    """Tests for metrics command."""

    def test_metrics_no_data(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["metrics"])

            assert result.exit_code == 0
            assert "No tracking data" in result.output


class TestDaemonMessageHandler:
    """Tests for _handle_daemon_message function."""

    @pytest.fixture
    def config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            (tmppath / "projects" / "test-project").mkdir(parents=True)

            mock_config = MagicMock()
            mock_config.project_id = "test-project"
            mock_config.orchestrator_repo = tmppath
            mock_config.project_repo = tmppath
            mock_config.anthropic_api_key = "test-key"
            mock_config.models.builder = "claude-sonnet-4-5"
            mock_config.models.reviewer = "claude-sonnet-4-5"
            mock_config.models.planning = "claude-opus-4-5"
            mock_config.batching.max_batch_size = 5
            mock_config.batching.batch_timeout_seconds = 300
            yield mock_config

    @pytest.fixture
    def daemon_state(self):
        return {"orchestrator": None, "orchestrator_task": None}

    @pytest.mark.asyncio
    async def test_status_no_orchestrator(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "status"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "status"
        assert response["data"]["phase"] == "not_started"

    @pytest.mark.asyncio
    async def test_status_with_state_file(self, config, daemon_state):
        # Create state file
        state_file = config.orchestrator_repo / "projects" / "test-project" / "state.json"
        state_file.write_text(json.dumps({"phase": "building", "steps_completed": 2}))

        response = await _handle_daemon_message(
            {"action": "status"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "status"
        assert response["data"]["phase"] == "building"
        assert response["data"]["steps_completed"] == 2

    @pytest.mark.asyncio
    async def test_pause_action(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "pause"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "ack"
        assert response["action"] == "pause"

        # Check signal file created
        signal_file = config.orchestrator_repo / "projects" / "test-project" / "pause_signal"
        assert signal_file.exists()

    @pytest.mark.asyncio
    async def test_resume_action(self, config, daemon_state):
        # Create pause signal
        signal_file = config.orchestrator_repo / "projects" / "test-project" / "pause_signal"
        signal_file.write_text("paused")

        response = await _handle_daemon_message(
            {"action": "resume"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "ack"
        assert response["action"] == "resume"
        assert not signal_file.exists()

    @pytest.mark.asyncio
    async def test_config_action(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "config"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "config"
        assert response["data"]["project_id"] == "test-project"
        assert "models" in response["data"]
        assert "batching" in response["data"]

    @pytest.mark.asyncio
    async def test_progress_no_orchestrator(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "progress"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "progress"
        assert response["data"]["steps"] == []

    @pytest.mark.asyncio
    async def test_history_action(self, config, daemon_state):
        # Create history file
        history_file = config.orchestrator_repo / "projects" / "test-project" / "history.json"
        history_file.write_text(
            json.dumps(
                {
                    "nodes": [{"id": "n1", "type": "build"}],
                    "edges": [],
                }
            )
        )

        response = await _handle_daemon_message(
            {"action": "history"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "history"
        assert len(response["data"]["nodes"]) == 1

    @pytest.mark.asyncio
    async def test_unknown_action(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "unknown_action"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "error"
        assert "Unknown action" in response["message"]

    @pytest.mark.asyncio
    async def test_start_already_running(self, config, daemon_state):
        # Create a mock task that reports as still running (.done() returns False)
        mock_task = MagicMock()
        mock_task.done.return_value = False
        daemon_state["orchestrator_task"] = mock_task

        response = await _handle_daemon_message(
            {"action": "start", "spec_content": "# Test"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "error"
        assert "already running" in response["message"]

    @pytest.mark.asyncio
    async def test_start_no_spec(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "start"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "error"
        assert "spec" in response["message"].lower()

    @pytest.mark.asyncio
    async def test_escalations_action(self, config, daemon_state):
        with patch("quacking.cli.EscalationHandler") as mock_handler:
            mock_handler.return_value.get_pending_escalations.return_value = []

            response = await _handle_daemon_message(
                {"action": "escalations"},
                config,
                daemon_state,
                run_orchestration=AsyncMock(),
                on_escalation=MagicMock(),
                on_step_complete=MagicMock(),
                broadcast=AsyncMock(),
            )

        assert response["type"] == "escalations"
        assert response["data"] == []

    @pytest.mark.asyncio
    async def test_metrics_no_database(self, config, daemon_state):
        response = await _handle_daemon_message(
            {"action": "metrics"},
            config,
            daemon_state,
            run_orchestration=AsyncMock(),
            on_escalation=MagicMock(),
            on_step_complete=MagicMock(),
            broadcast=AsyncMock(),
        )

        assert response["type"] == "metrics"
        assert response["data"]["total_input_tokens"] == 0


class TestCallbacks:
    """Tests for callback functions."""

    def test_handle_escalation(self, capsys):
        mock_escalation = MagicMock()
        mock_escalation.question = "How should we proceed?"
        mock_escalation.type.value = "subjective_decision"
        mock_escalation.urgency.value = "high"

        _handle_escalation(mock_escalation)

        # Callback prints to console (via rich)
        # Just verify it doesn't crash

    def test_handle_step_complete_pass(self, capsys):
        _handle_step_complete("step-001", "pass")
        # Callback prints to console
        # Just verify it doesn't crash

    def test_handle_step_complete_fail(self, capsys):
        _handle_step_complete("step-001", "fail")
        # Callback prints to console
        # Just verify it doesn't crash


class TestWalCommands:
    """Tests for WAL-related commands."""

    def test_wal_list_no_file(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            Path(".quacking").mkdir()
            Path(".quacking/config.toml").write_text("""
[project]
id = "test"
name = "Test"

[paths]
orchestrator_repo = ".quacking"
project_repo = "."
""")
            with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
                result = runner.invoke(main, ["wal", "list"])

            assert result.exit_code == 0
            assert "No WAL file" in result.output


class TestCICommands:
    """Tests for CI-related commands."""

    def test_ci_pre_commit_no_project(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["ci", "pre-commit"])

            assert result.exit_code == 1
            assert "No Quacking project" in result.output

    def test_ci_post_commit_no_project(self):
        runner = CliRunner()
        with runner.isolated_filesystem():
            result = runner.invoke(main, ["ci", "post-commit", "abc123"])

            assert result.exit_code == 1
            assert "No Quacking project" in result.output
