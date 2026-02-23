"""Tests for the async WebSocket client."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from quacking.gui_next.client import (
    AsyncQuackingDaemonClient,
    DaemonEvent,
    DaemonStatus,
    ReconnectionConfig,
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

        event = DaemonEvent(event="step.complete", data={"step_id": "s1"})
        await client._dispatch_event(event)

        assert len(received) == 1
        assert received[0].event == "step.complete"

    async def test_async_event_handler(self):
        client = AsyncQuackingDaemonClient()
        received = []

        async def handler(event):
            received.append(event)

        client.on_event(handler)

        event = DaemonEvent(event="escalation.new")
        await client._dispatch_event(event)

        assert len(received) == 1

    async def test_off_event(self):
        client = AsyncQuackingDaemonClient()
        received = []

        def handler(event):
            received.append(event)

        client.on_event(handler)
        client.off_event(handler)

        await client._dispatch_event(DaemonEvent(event="test"))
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

        await client._dispatch_event(DaemonEvent(event="test"))
        # ok_handler still ran despite bad_handler crashing
        assert len(ok_received) == 1

    async def test_rate_limit_event_dispatch(self):
        """Test that rate_limit.hit events are dispatched to handlers."""
        client = AsyncQuackingDaemonClient()
        received = []

        def handler(event):
            received.append(event)

        client.on_event(handler)

        event = DaemonEvent(
            event="rate_limit.hit",
            data={
                "agent_type": "builder",
                "model": "claude-sonnet-4-5",
                "attempt": 1,
                "wait_seconds": 30,
                "step_id": "step-1",
            },
        )
        await client._dispatch_event(event)

        assert len(received) == 1
        assert received[0].event == "rate_limit.hit"
        assert received[0].data["model"] == "claude-sonnet-4-5"
        assert received[0].data["wait_seconds"] == 30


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


class TestAsyncClientReconnection:
    """Tests for the reconnection system."""

    async def test_reconnect_triggered_on_disconnect(self):
        """Verify _reconnect_loop is called when the listener encounters an error."""
        mock_ws = AsyncMock()
        mock_ws.close = AsyncMock()

        async def exploding_iterator():
            raise RuntimeError("connection died")
            yield  # noqa: RET503 -- makes this an async generator so async-for works

        mock_ws.__aiter__ = lambda self: exploding_iterator()

        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        client._ws = mock_ws
        client._running = True

        with patch.object(client, "_reconnect_loop", new_callable=AsyncMock) as mock_reconnect:
            # Run the listener -- it will hit the exception branch
            await client._listen_for_messages()

            # The exception handler calls asyncio.create_task(_reconnect_loop()),
            # but since we patched _reconnect_loop on the instance, we need to
            # check that a task was created. Give the event loop a tick.
            await asyncio.sleep(0)

            mock_reconnect.assert_awaited_once()

    async def test_backoff_delay_calculation(self):
        """Verify the exponential backoff delay formula."""
        config = ReconnectionConfig(initial_delay=1.0, backoff_factor=2.0, jitter=False)

        expected = [1.0, 2.0, 4.0, 8.0]
        for attempt, expected_delay in enumerate(expected, start=1):
            delay = min(
                config.initial_delay * (config.backoff_factor ** (attempt - 1)),
                config.max_delay,
            )
            assert delay == expected_delay, (
                f"Attempt {attempt}: expected {expected_delay}, got {delay}"
            )

    async def test_reconnect_disabled(self):
        """When reconnection is disabled, _reconnect_loop returns immediately."""
        client = AsyncQuackingDaemonClient(
            "ws://localhost:8765",
            reconnect=ReconnectionConfig(enabled=False),
        )
        assert client._reconnect_attempt == 0

        await client._reconnect_loop()

        assert client._reconnect_attempt == 0

    async def test_pending_requests_rejected_on_disconnect(self):
        """All pending futures receive ConnectionError when requests are rejected."""
        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        loop = asyncio.get_running_loop()

        futures = {}
        for i in range(3):
            req_id = f"req-{i}"
            future = loop.create_future()
            client._pending_requests[req_id] = future
            futures[req_id] = future

        client._reject_pending_requests("test")

        assert len(client._pending_requests) == 0
        for req_id, future in futures.items():
            assert future.done()
            with pytest.raises(ConnectionError, match="test"):
                future.result()

    async def test_connection_restored_event_dispatched(self):
        """When reconnection succeeds, a connection.restored event is dispatched."""
        mock_ws = AsyncMock()
        mock_ws.close = AsyncMock()

        client = AsyncQuackingDaemonClient(
            "ws://localhost:8765",
            reconnect=ReconnectionConfig(initial_delay=0.01, jitter=False, max_attempts=1),
        )
        client._running = False
        client._ws = None

        received_events = []

        async def handler(event):
            received_events.append(event)

        client.on_event(handler)

        with patch("quacking.gui_next.client.ws_connect", AsyncMock(return_value=mock_ws)):
            # Patch the new listener task so it doesn't actually run
            with patch.object(client, "_listen_for_messages", new_callable=AsyncMock):
                await client._reconnect_loop()

        assert len(received_events) == 1
        assert received_events[0].event == "connection.restored"
        assert isinstance(received_events[0], DaemonEvent)

    async def test_max_attempts_honored(self):
        """Reconnection stops after max_attempts failures."""
        client = AsyncQuackingDaemonClient(
            "ws://localhost:8765",
            reconnect=ReconnectionConfig(max_attempts=2, initial_delay=0.01, jitter=False),
        )
        client._running = False
        client._ws = None

        with patch(
            "quacking.gui_next.client.ws_connect",
            AsyncMock(side_effect=ConnectionRefusedError("refused")),
        ):
            await client._reconnect_loop()

        assert client._reconnect_attempt == 2


class TestMultiProjectClient:
    """Tests for multi-project client methods."""

    async def test_list_all_projects_returns_summaries(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "list_all_projects",
                    "request_id": req_id,
                    "data": [
                        {
                            "project_id": "proj-1",
                            "name": "Auth Service",
                            "status": "building",
                            "steps_completed": 3,
                            "steps_total": 8,
                        },
                        {
                            "project_id": "proj-2",
                            "name": "API Gateway",
                            "status": "completed",
                            "steps_completed": 5,
                            "steps_total": 5,
                        },
                    ],
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        projects = await mock_client.list_all_projects()

        assert len(projects) == 2
        assert projects[0]["project_id"] == "proj-1"
        assert projects[1]["status"] == "completed"

    async def test_list_all_projects_empty(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "list_all_projects",
                    "request_id": req_id,
                    "data": [],
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        projects = await mock_client.list_all_projects()
        assert projects == []

    async def test_list_all_projects_error_returns_empty(self, mock_client, mock_ws):
        mock_ws.send = AsyncMock(side_effect=Exception("connection lost"))
        projects = await mock_client.list_all_projects()
        assert projects == []

    async def test_get_project_details(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "project_details",
                    "request_id": req_id,
                    "data": {
                        "project_id": "proj-1",
                        "name": "Auth Service",
                        "steps": [{"step_id": "s1"}, {"step_id": "s2"}],
                    },
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        details = await mock_client.get_project_details("proj-1")

        assert details["project_id"] == "proj-1"
        assert len(details["steps"]) == 2

    async def test_get_project_details_error(self, mock_client, mock_ws):
        mock_ws.send = AsyncMock(side_effect=Exception("timeout"))
        details = await mock_client.get_project_details("proj-1")
        assert details == {}


class TestCIResultsInProgress:
    """Tests for CI results in step progress."""

    async def test_step_progress_includes_ci_status(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "progress",
                    "request_id": req_id,
                    "data": {
                        "steps": [{
                            "step_id": "step-1",
                            "description": "Build models",
                            "status": "committed",
                            "ci_passed": True,
                            "ci_details": {"tests_passed": 12, "tests_failed": 0},
                        }],
                    },
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        steps = await mock_client.get_progress()

        assert len(steps) == 1
        assert steps[0].ci_passed is True
        assert steps[0].ci_details["tests_passed"] == 12

    async def test_step_progress_ci_failed(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "progress",
                    "request_id": req_id,
                    "data": {
                        "steps": [{
                            "step_id": "step-1",
                            "description": "Build API",
                            "status": "ci_failed",
                            "ci_passed": False,
                            "ci_details": {"tests_passed": 8, "tests_failed": 3},
                        }],
                    },
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        steps = await mock_client.get_progress()

        assert steps[0].ci_passed is False
        assert steps[0].ci_details["tests_failed"] == 3

    async def test_step_progress_ci_not_available(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "progress",
                    "request_id": req_id,
                    "data": {
                        "steps": [{
                            "step_id": "step-1",
                            "description": "Planning",
                            "status": "pending",
                        }],
                    },
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        steps = await mock_client.get_progress()

        assert steps[0].ci_passed is None
        assert steps[0].ci_details == {}


class TestHistoryPagination:
    """Tests for history pagination."""

    async def test_get_history_with_offset(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            # Verify offset is passed in request
            assert data.get("offset") == 10
            assert data.get("limit") == 25
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "history",
                    "request_id": req_id,
                    "data": {"nodes": [{"id": "n1"}], "edges": []},
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        result = await mock_client.get_history(limit=25, offset=10)

        assert len(result["nodes"]) == 1

    async def test_get_history_default_offset(self, mock_client, mock_ws):
        async def fake_send(msg):
            data = json.loads(msg)
            req_id = data["request_id"]
            assert data.get("offset") == 0
            if req_id in mock_client._pending_requests:
                mock_client._pending_requests[req_id].set_result({
                    "type": "history",
                    "request_id": req_id,
                    "data": {"nodes": [], "edges": []},
                })

        mock_ws.send = AsyncMock(side_effect=fake_send)
        await mock_client.get_history()


class TestAsyncClientEdgeCases:
    """Tests for error handling edge cases."""

    async def test_malformed_json_skipped(self):
        """Non-JSON messages are logged and skipped without crashing."""
        messages = ["not-json-at-all", '{"type": "event", "event": "test.ok", "data": {}}']
        message_iter = iter(messages)

        mock_ws = AsyncMock()

        async def async_iter():
            for msg in message_iter:
                yield msg

        mock_ws.__aiter__ = lambda self: async_iter()

        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        client._ws = mock_ws
        client._running = True

        received_events = []

        async def handler(event):
            received_events.append(event)

        client.on_event(handler)

        # Run the listener -- it should skip the bad message and process the good one
        await client._listen_for_messages()

        assert len(received_events) == 1
        assert received_events[0].event == "test.ok"

    async def test_send_request_when_disconnected(self):
        """Sending a request without a connection raises ConnectionError."""
        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        assert client._ws is None

        with pytest.raises(ConnectionError, match="Not connected"):
            await client._send_request("status")

    async def test_timeout_cleans_up_pending(self):
        """After a TimeoutError, the request_id is removed from _pending_requests."""
        mock_ws = AsyncMock()
        mock_ws.send = AsyncMock()

        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        client._ws = mock_ws
        client._running = True

        with pytest.raises(TimeoutError):
            await client._send_request("status", timeout=0.05)

        # The timed-out request should have been cleaned up
        assert len(client._pending_requests) == 0
