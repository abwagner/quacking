"""Tests for error handling edge cases (Gap 4.2)."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from quacking.gui_next.client import (
    AsyncQuackingDaemonClient,
    DaemonEvent,
    DaemonStatus,
    Metrics,
    PendingApproval,
)
from quacking.gui_next.state import AppState, RateLimitRecord


class TestClientErrorHandling:
    """Edge case tests for the async client."""

    async def test_get_status_when_disconnected(self):
        """get_status should return disconnected status when no connection."""
        client = AsyncQuackingDaemonClient()
        # Patch connect to fail
        with patch.object(client, "connect", AsyncMock(return_value=False)):
            status = await client.get_status()

        assert status.connected is False
        assert "Cannot connect" in (status.error or "")

    async def test_get_status_error_disconnects(self):
        """get_status should disconnect on unexpected error."""
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("boom"))):
            status = await client.get_status()

        assert status.connected is False
        assert "boom" in (status.error or "")

    async def test_get_progress_returns_empty_on_error(self):
        """get_progress should return empty list on error."""
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            steps = await client.get_progress()

        assert steps == []

    async def test_get_escalations_returns_empty_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            result = await client.get_escalations()

        assert result == []

    async def test_get_metrics_returns_default_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            metrics = await client.get_metrics()

        assert isinstance(metrics, Metrics)
        assert metrics.total_cost == 0.0

    async def test_get_pending_approvals_returns_empty_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            result = await client.get_pending_approvals()

        assert result == []

    async def test_pause_returns_false_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            assert await client.pause() is False

    async def test_resume_returns_false_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            assert await client.resume() is False

    async def test_abort_returns_false_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            assert await client.abort() is False

    async def test_skip_step_returns_false_on_error(self):
        client = AsyncQuackingDaemonClient()
        client._ws = AsyncMock()
        client._running = True

        with patch.object(client, "_send_request", AsyncMock(side_effect=Exception("fail"))):
            assert await client.skip_step("step-1") is False

    async def test_send_request_not_connected(self):
        client = AsyncQuackingDaemonClient()
        with pytest.raises(ConnectionError, match="Not connected"):
            await client._send_request("test")

    async def test_send_request_error_response(self, mock_client, mock_ws):
        """Error responses should raise exceptions."""

        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {"type": "error", "request_id": req_id, "message": "Not found"}
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        with pytest.raises(Exception, match="Not found"):
            await mock_client._send_request("bad_action")


class TestDaemonEventFromDict:
    """Tests for DaemonEvent.from_dict parsing."""

    def test_full_event(self):
        raw = {"type": "event", "event": "step.complete", "data": {"step_id": "s1"}}
        event = DaemonEvent.from_dict(raw)
        assert event.type == "event"
        assert event.event == "step.complete"
        assert event.data == {"step_id": "s1"}

    def test_minimal_dict(self):
        event = DaemonEvent.from_dict({})
        assert event.type == "event"
        assert event.event == ""
        assert event.data == {}

    def test_extra_keys_ignored(self):
        raw = {"type": "event", "event": "test", "data": {}, "extra": "ignored"}
        event = DaemonEvent.from_dict(raw)
        assert event.event == "test"


class TestPendingApprovalFromDict:
    """Tests for PendingApproval.from_dict parsing."""

    def test_full_approval(self):
        raw = {
            "id": "a1",
            "agent_type": "builder",
            "step_id": "s1",
            "project_id": "proj",
            "phase": "build",
            "model": "claude-sonnet-4-5",
            "token_estimate": {
                "input_tokens": 5000,
                "cached_tokens": 1000,
                "estimated_output_tokens": 2000,
                "estimated_cost": 0.05,
                "total_input": 6000,
            },
            "messages_count": 3,
            "created_at": "2026-02-12T10:00:00",
            "status": "pending",
        }
        approval = PendingApproval.from_dict(raw)
        assert approval.id == "a1"
        assert approval.agent_type == "builder"
        assert approval.token_estimate.total_input == 6000
        assert approval.token_estimate.estimated_cost == 0.05

    def test_minimal_approval(self):
        raw = {"id": "a2", "agent_type": "planning"}
        approval = PendingApproval.from_dict(raw)
        assert approval.id == "a2"
        assert approval.phase is None
        assert approval.token_estimate.total_input == 0


class TestAppStateEdgeCases:
    """Edge case tests for AppState."""

    def test_progress_percent_zero_steps(self):
        state = AppState()
        assert state.progress_percent == 0.0

    def test_progress_percent_with_steps(self):
        state = AppState(steps_completed=5, steps_total=10)
        assert state.progress_percent == 50.0

    def test_is_running_phases(self):
        for phase in ("planning", "building", "reviewing"):
            state = AppState(phase=phase)
            assert state.is_running is True

        for phase in ("idle", "complete", "failed", "paused"):
            state = AppState(phase=phase)
            assert state.is_running is False

    def test_update_from_status_preserves_daemon_url(self):
        state = AppState(daemon_url="ws://custom:9999")
        state.update_from_status(DaemonStatus(phase="building", connected=True))
        assert state.daemon_url == "ws://custom:9999"

    def test_rate_limit_record(self):
        record = RateLimitRecord(
            agent_type="builder",
            model="claude-sonnet-4-5",
            wait_seconds=30,
            step_id="step-1",
            timestamp="2026-02-12T10:00:00",
        )
        assert record.agent_type == "builder"
        assert record.wait_seconds == 30
