"""Tests for the async WebSocket client."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from quacking.gui_next.client import (
    AsyncQuackingDaemonClient,
    DaemonStatus,
    StepProgress,
)


class TestAsyncClientConnection:
    """Tests for connection lifecycle."""

    async def test_connect_success(self):
        mock_ws = AsyncMock()
        mock_connect = AsyncMock(return_value=mock_ws)
        with patch("quacking.gui_next.client.ws_connect", mock_connect):
            client = AsyncQuackingDaemonClient("ws://localhost:8765")
            result = await client.connect()

            assert result is True
            assert client.is_connected()
            mock_connect.assert_awaited_once()
            # Listener task should be created
            assert client._listener_task is not None

            # Cleanup
            client._running = False
            client._listener_task.cancel()
            try:
                await client._listener_task
            except asyncio.CancelledError:
                pass

    async def test_connect_failure(self):
        with patch(
            "quacking.gui_next.client.ws_connect",
            AsyncMock(side_effect=Exception("Connection refused")),
        ):
            client = AsyncQuackingDaemonClient("ws://localhost:9999")
            result = await client.connect()

            assert result is False
            assert not client.is_connected()
            assert client._ws is None

    async def test_disconnect(self, mock_client, mock_ws):
        await mock_client.disconnect()

        mock_ws.close.assert_awaited_once()
        assert not mock_client.is_connected()
        assert mock_client._ws is None

    async def test_disconnect_when_not_connected(self):
        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        # Should not raise
        await client.disconnect()
        assert not client.is_connected()


class TestAsyncClientRequests:
    """Tests for request/response pattern."""

    async def test_send_request(self, mock_client, mock_ws):
        # Set up: when send is called, resolve the pending future
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {"type": "status", "request_id": req_id, "data": {"phase": "idle"}}
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        response = await mock_client._send_request("status")

        assert response["type"] == "status"
        # Verify the sent JSON
        sent_msg = mock_ws.send.call_args[0][0]
        sent_data = json.loads(sent_msg)
        assert sent_data["action"] == "status"
        assert "request_id" in sent_data

    async def test_send_request_timeout(self, mock_client, mock_ws):
        # send succeeds but no response arrives → timeout
        mock_ws.send = AsyncMock()

        with pytest.raises(TimeoutError):
            await mock_client._send_request("status", timeout=0.1)

    async def test_get_status(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {
                        "type": "status",
                        "request_id": req_id,
                        "data": {
                            "phase": "building",
                            "current_step": "step-1",
                            "steps_completed": 3,
                            "steps_total": 10,
                            "builder_busy": True,
                            "project_name": "test-project",
                        },
                    }
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        status = await mock_client.get_status()

        assert isinstance(status, DaemonStatus)
        assert status.phase == "building"
        assert status.current_step == "step-1"
        assert status.steps_completed == 3
        assert status.steps_total == 10
        assert status.connected is True

    async def test_get_progress(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {
                        "type": "progress",
                        "request_id": req_id,
                        "data": {
                            "steps": [
                                {
                                    "step_id": "step-1",
                                    "description": "Setup project",
                                    "status": "committed",
                                },
                                {
                                    "step_id": "step-2",
                                    "description": "Add feature",
                                    "status": "in_progress",
                                },
                            ]
                        },
                    }
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        steps = await mock_client.get_progress()

        assert len(steps) == 2
        assert isinstance(steps[0], StepProgress)
        assert steps[0].step_id == "step-1"
        assert steps[0].status == "committed"
        assert steps[1].step_id == "step-2"


class TestAsyncClientEvents:
    """Tests for event dispatch."""

    async def test_event_dispatch(self):
        client = AsyncQuackingDaemonClient()
        received = []

        def handler(event):
            received.append(event)

        client.on_event(handler)

        event = {"type": "event", "event": "step.complete", "data": {"step_id": "s1"}}
        await client._dispatch_event(event)

        assert len(received) == 1
        assert received[0]["event"] == "step.complete"

    async def test_async_event_handler(self):
        client = AsyncQuackingDaemonClient()
        received = []

        async def handler(event):
            received.append(event)

        client.on_event(handler)

        event = {"type": "event", "event": "escalation.new"}
        await client._dispatch_event(event)

        assert len(received) == 1

    async def test_off_event(self):
        client = AsyncQuackingDaemonClient()
        received = []

        def handler(event):
            received.append(event)

        client.on_event(handler)
        client.off_event(handler)

        await client._dispatch_event({"type": "event", "event": "test"})
        assert len(received) == 0

    async def test_handler_error_does_not_crash(self):
        client = AsyncQuackingDaemonClient()
        ok_received = []

        def bad_handler(event):
            raise ValueError("boom")

        def ok_handler(event):
            ok_received.append(event)

        client.on_event(bad_handler)
        client.on_event(ok_handler)

        await client._dispatch_event({"type": "event", "event": "test"})
        # ok_handler still ran despite bad_handler crashing
        assert len(ok_received) == 1

    async def test_rate_limit_event_dispatch(self):
        """Test that rate_limit.hit events are dispatched to handlers."""
        client = AsyncQuackingDaemonClient()
        received = []

        def handler(event):
            received.append(event)

        client.on_event(handler)

        event = {
            "type": "event",
            "event": "rate_limit.hit",
            "data": {
                "agent_type": "builder",
                "model": "claude-sonnet-4-5",
                "attempt": 1,
                "wait_seconds": 30,
                "step_id": "step-1",
            },
        }
        await client._dispatch_event(event)

        assert len(received) == 1
        assert received[0]["event"] == "rate_limit.hit"
        assert received[0]["data"]["model"] == "claude-sonnet-4-5"
        assert received[0]["data"]["wait_seconds"] == 30


class TestAsyncClientControl:
    """Tests for control methods."""

    async def test_pause(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {
                        "type": "ack",
                        "request_id": req_id,
                        "status": "ok",
                    }
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        result = await mock_client.pause()
        assert result is True

    async def test_resume(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {
                        "type": "ack",
                        "request_id": req_id,
                        "status": "ok",
                    }
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        result = await mock_client.resume()
        assert result is True

    async def test_start_sends_params(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result(
                    {
                        "type": "ack",
                        "request_id": req_id,
                        "status": "ok",
                    }
                )

        mock_ws.send = AsyncMock(side_effect=fake_send)

        success, error = await mock_client.start(
            spec_content="# My Spec",
            project_name="test-proj",
            project_folder="/tmp/test",
        )

        assert success is True
        # Verify the sent parameters
        sent_msg = mock_ws.send.call_args[0][0]
        sent_data = json.loads(sent_msg)
        assert sent_data["spec_content"] == "# My Spec"
        assert sent_data["project_name"] == "test-proj"
        assert sent_data["project_folder"] == "/tmp/test"
