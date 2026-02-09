"""Tests for GUI WebSocket client."""

import json
from unittest.mock import MagicMock, patch

import pytest

from quacking.gui.client import (
    DaemonStatus,
    Escalation,
    Metrics,
    QuackingDaemonClient,
    StepProgress,
)


class TestDaemonStatus:
    """Tests for DaemonStatus dataclass."""

    def test_default_values(self):
        status = DaemonStatus()
        assert status.phase == "unknown"
        assert status.current_step is None
        assert status.steps_completed == 0
        assert status.steps_total == 0
        assert status.pending_escalations == 0
        assert status.builder_busy is False
        assert status.connected is False
        assert status.error is None

    def test_custom_values(self):
        status = DaemonStatus(
            phase="building",
            current_step="step-001",
            steps_completed=5,
            steps_total=10,
            pending_escalations=2,
            builder_busy=True,
            connected=True,
            project_name="my-project",
        )
        assert status.phase == "building"
        assert status.current_step == "step-001"
        assert status.steps_completed == 5
        assert status.builder_busy is True


class TestEscalation:
    """Tests for Escalation dataclass."""

    def test_create_escalation(self):
        esc = Escalation(
            id="ESC-001",
            type="subjective_decision",
            urgency="high",
            step_id="step-001",
            question="How should we proceed?",
            context="We found ambiguity",
            options=[{"id": "opt1", "label": "Option A"}],
        )
        assert esc.id == "ESC-001"
        assert esc.urgency == "high"
        assert len(esc.options) == 1


class TestStepProgress:
    """Tests for StepProgress dataclass."""

    def test_create_step_progress(self):
        progress = StepProgress(
            step_id="step-001",
            description="Build authentication",
            status="completed",
            commit_hash="abc123",
        )
        assert progress.step_id == "step-001"
        assert progress.status == "completed"


class TestMetrics:
    """Tests for Metrics dataclass."""

    def test_default_values(self):
        metrics = Metrics()
        assert metrics.total_input_tokens == 0
        assert metrics.total_output_tokens == 0
        assert metrics.total_cost == 0.0
        assert metrics.by_agent == {}

    def test_custom_values(self):
        metrics = Metrics(
            total_input_tokens=1000,
            total_output_tokens=500,
            total_cost=0.05,
            by_agent={"builder": {"tokens": 800}},
        )
        assert metrics.total_input_tokens == 1000
        assert metrics.total_cost == 0.05


class TestQuackingDaemonClientInit:
    """Tests for QuackingDaemonClient initialization."""

    def test_default_url(self):
        client = QuackingDaemonClient()
        assert client.url == "ws://localhost:8765"

    def test_custom_url(self):
        client = QuackingDaemonClient(url="ws://localhost:9999")
        assert client.url == "ws://localhost:9999"

    def test_initial_state(self):
        client = QuackingDaemonClient()
        assert client._ws is None
        assert client._request_id == 0
        assert not client.is_connected()


class TestQuackingDaemonClientConnection:
    """Tests for connection lifecycle."""

    def test_connect_success(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()

        with patch("quacking.gui.client.ws_connect", return_value=mock_ws):
            result = client.connect()

        assert result is True
        assert client._ws == mock_ws
        assert client.is_connected()

    def test_connect_failure(self):
        client = QuackingDaemonClient()

        with patch("quacking.gui.client.ws_connect", side_effect=Exception("Connection refused")):
            result = client.connect()

        assert result is False
        assert client._ws is None
        assert not client.is_connected()

    def test_disconnect(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        client.disconnect()

        mock_ws.close.assert_called_once()
        assert client._ws is None

    def test_disconnect_handles_exception(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        mock_ws.close.side_effect = Exception("Error")
        client._ws = mock_ws

        # Should not raise
        client.disconnect()
        assert client._ws is None


class TestQuackingDaemonClientSendRequest:
    """Tests for _send_request method."""

    def test_send_request_success(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "status", "request_id": "req-1", "data": {"phase": "building"}}
        mock_ws.recv.return_value = json.dumps(response_data)

        response = client._send_request("status")

        assert response["data"]["phase"] == "building"
        mock_ws.send.assert_called_once()

    def test_send_request_not_connected(self):
        client = QuackingDaemonClient()

        with pytest.raises(ConnectionError, match="Not connected"):
            client._send_request("status")

    def test_send_request_timeout(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws
        mock_ws.recv.side_effect = TimeoutError("timeout")

        with pytest.raises(TimeoutError, match="Timeout waiting"):
            client._send_request("status", timeout=1.0)

    def test_send_request_error_response(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "error", "request_id": "req-1", "message": "Something went wrong"}
        mock_ws.recv.return_value = json.dumps(response_data)

        with pytest.raises(Exception, match="Something went wrong"):
            client._send_request("action")

    def test_send_request_queues_events(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        # First receive an event, then the response
        event_data = {"type": "event", "event": "step.complete"}
        response_data = {"type": "status", "request_id": "req-1", "data": {}}
        mock_ws.recv.side_effect = [
            json.dumps(event_data),
            json.dumps(response_data),
        ]

        client._send_request("status")

        # Event should be queued
        assert client._event_queue.qsize() == 1


class TestQuackingDaemonClientStatus:
    """Tests for get_status method."""

    def test_get_status_connected(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "status",
            "request_id": "req-1",
            "data": {
                "phase": "building",
                "current_step": "step-002",
                "steps_completed": 3,
                "steps_total": 10,
                "pending_escalations": 1,
                "builder_busy": True,
            },
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        status = client.get_status()

        assert status.connected is True
        assert status.phase == "building"
        assert status.current_step == "step-002"
        assert status.steps_completed == 3
        assert status.builder_busy is True

    def test_get_status_reconnects(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()

        response_data = {"type": "status", "request_id": "req-1", "data": {"phase": "idle"}}
        mock_ws.recv.return_value = json.dumps(response_data)

        with patch("quacking.gui.client.ws_connect", return_value=mock_ws):
            status = client.get_status()

        assert status.connected is True
        assert status.phase == "idle"

    def test_get_status_connection_failed(self):
        client = QuackingDaemonClient()

        with patch("quacking.gui.client.ws_connect", side_effect=Exception("refused")):
            status = client.get_status()

        assert status.connected is False
        assert "Cannot connect" in status.error

    def test_get_status_disconnects_on_error(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws
        mock_ws.recv.side_effect = Exception("Network error")

        status = client.get_status()

        assert status.connected is False
        assert client._ws is None


class TestQuackingDaemonClientProgress:
    """Tests for get_progress method."""

    def test_get_progress(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "progress",
            "request_id": "req-1",
            "data": {
                "steps": [
                    {"step_id": "step-001", "description": "Build auth", "status": "completed"},
                    {"step_id": "step-002", "description": "Build API", "status": "in_progress"},
                ],
            },
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        progress = client.get_progress()

        assert len(progress) == 2
        assert progress[0].step_id == "step-001"
        assert progress[0].status == "completed"
        assert progress[1].status == "in_progress"

    def test_get_progress_error(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws
        mock_ws.recv.side_effect = Exception("error")

        progress = client.get_progress()

        assert progress == []


class TestQuackingDaemonClientEscalations:
    """Tests for escalation methods."""

    def test_get_escalations(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "escalations",
            "request_id": "req-1",
            "data": [
                {
                    "id": "ESC-001",
                    "type": "subjective_decision",
                    "urgency": "high",
                    "step_id": "step-001",
                    "question": "How to proceed?",
                    "options": [{"id": "a", "label": "Option A"}],
                },
            ],
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        escalations = client.get_escalations()

        assert len(escalations) == 1
        assert escalations[0].id == "ESC-001"
        assert escalations[0].urgency == "high"

    def test_resolve_escalation(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "resolve"}
        mock_ws.recv.return_value = json.dumps(response_data)

        result = client.resolve_escalation("ESC-001", "opt-a", rationale="Good choice")

        assert result is True
        # Verify the request was sent with correct params
        sent = json.loads(mock_ws.send.call_args[0][0])
        assert sent["action"] == "resolve"
        assert sent["escalation_id"] == "ESC-001"
        assert sent["decision"] == "opt-a"
        assert sent["rationale"] == "Good choice"


class TestQuackingDaemonClientMetrics:
    """Tests for get_metrics method."""

    def test_get_metrics(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "metrics",
            "request_id": "req-1",
            "data": {
                "total_input_tokens": 5000,
                "total_output_tokens": 2000,
                "total_cost": 0.15,
                "by_agent": {"builder": {"tokens": 3000}},
            },
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        metrics = client.get_metrics()

        assert metrics.total_input_tokens == 5000
        assert metrics.total_output_tokens == 2000
        assert metrics.total_cost == 0.15
        assert "builder" in metrics.by_agent

    def test_get_metrics_error(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws
        mock_ws.recv.side_effect = Exception("error")

        metrics = client.get_metrics()

        assert metrics.total_input_tokens == 0


class TestQuackingDaemonClientHistory:
    """Tests for get_history method."""

    def test_get_history(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "history",
            "request_id": "req-1",
            "data": {
                "nodes": [{"id": "n1", "type": "build"}],
                "edges": [{"from": "n1", "to": "n2"}],
            },
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        history = client.get_history(limit=10)

        assert len(history["nodes"]) == 1
        assert len(history["edges"]) == 1


class TestQuackingDaemonClientPauseResume:
    """Tests for pause/resume methods."""

    def test_pause(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "pause"}
        mock_ws.recv.return_value = json.dumps(response_data)

        result = client.pause()

        assert result is True

    def test_resume(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "resume"}
        mock_ws.recv.return_value = json.dumps(response_data)

        result = client.resume()

        assert result is True


class TestQuackingDaemonClientStart:
    """Tests for start method."""

    def test_start_with_spec_content(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "start"}
        mock_ws.recv.return_value = json.dumps(response_data)

        success, error = client.start(spec_content="# My Spec", project_name="test")

        assert success is True
        assert error is None

        sent = json.loads(mock_ws.send.call_args[0][0])
        assert sent["spec_content"] == "# My Spec"
        assert sent["project_name"] == "test"

    def test_start_with_spec_path(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "start"}
        mock_ws.recv.return_value = json.dumps(response_data)

        success, error = client.start(spec_path="/path/to/spec.md")

        assert success is True
        sent = json.loads(mock_ws.send.call_args[0][0])
        assert sent["spec_path"] == "/path/to/spec.md"

    def test_start_error(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "error", "request_id": "req-1", "message": "No spec provided"}
        mock_ws.recv.return_value = json.dumps(response_data)

        success, error = client.start()

        assert success is False
        assert "No spec" in error


class TestQuackingDaemonClientConfig:
    """Tests for get_config method."""

    def test_get_config(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "config",
            "request_id": "req-1",
            "data": {
                "project_id": "test",
                "models": {"builder": "claude-sonnet-4-5"},
            },
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        config = client.get_config()

        assert config["project_id"] == "test"
        assert "models" in config


class TestQuackingDaemonClientRecovery:
    """Tests for recovery methods."""

    def test_get_recoverable_projects(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "recoverable_projects",
            "request_id": "req-1",
            "data": [{"id": "proj-1", "name": "Project 1"}],
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        projects = client.get_recoverable_projects()

        assert len(projects) == 1
        assert projects[0]["id"] == "proj-1"

    def test_resume_project(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "resume_project"}
        mock_ws.recv.return_value = json.dumps(response_data)

        success, error = client.resume_project("proj-1")

        assert success is True
        assert error is None

    def test_load_project(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "load_project"}
        mock_ws.recv.return_value = json.dumps(response_data)

        success, error = client.load_project("/path/to/project")

        assert success is True

        sent = json.loads(mock_ws.send.call_args[0][0])
        assert sent["project_path"] == "/path/to/project"


class TestQuackingDaemonClientPlanning:
    """Tests for planning methods."""

    def test_start_planning(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {"type": "ack", "request_id": "req-1", "action": "start_planning"}
        mock_ws.recv.return_value = json.dumps(response_data)

        success, error = client.start_planning()

        assert success is True

    def test_get_project_info(self):
        client = QuackingDaemonClient()
        mock_ws = MagicMock()
        client._ws = mock_ws

        response_data = {
            "type": "project_info",
            "request_id": "req-1",
            "data": {
                "loaded": True,
                "project_name": "my-project",
                "has_spec": True,
                "has_build_plan": False,
            },
        }
        mock_ws.recv.return_value = json.dumps(response_data)

        info = client.get_project_info()

        assert info["loaded"] is True
        assert info["project_name"] == "my-project"
        assert info["has_spec"] is True


class TestQuackingDaemonClientEvents:
    """Tests for event handling."""

    def test_pop_events_empty(self):
        client = QuackingDaemonClient()

        events = client.pop_events()

        assert events == []

    def test_pop_events_returns_queued(self):
        client = QuackingDaemonClient()
        client._event_queue.put({"type": "event", "event": "step.complete"})
        client._event_queue.put({"type": "event", "event": "escalation.new"})

        events = client.pop_events()

        assert len(events) == 2
        assert events[0]["event"] == "step.complete"
        assert events[1]["event"] == "escalation.new"

        # Queue should be empty now
        assert client.pop_events() == []
