"""Integration tests using a real WebSocket server and AsyncQuackingDaemonClient."""

import json
from typing import Any

import pytest
import websockets
from websockets.asyncio.server import ServerConnection

from quacking.gui_next.client import (
    AsyncQuackingDaemonClient,
    DaemonStatus,
    Metrics,
    ReconnectionConfig,
)

# =============================================================================
# Mock Daemon Server
# =============================================================================


class MockDaemonServer:
    """A lightweight WebSocket server that mimics the Quacking daemon protocol.

    Accepts JSON messages with an ``action`` field and responds with canned
    data keyed by that action.  The ``request_id`` from the incoming message
    is echoed back so the client can correlate responses.
    """

    # Pre-canned responses keyed by action name.
    RESPONSES: dict[str, dict[str, Any]] = {
        "status": {
            "type": "status",
            "data": {
                "phase": "idle",
                "connected": True,
                "steps_completed": 0,
                "steps_total": 5,
            },
        },
        "metrics": {
            "type": "metrics",
            "data": {
                "total_input_tokens": 1000,
                "total_output_tokens": 500,
                "total_cost": 0.05,
            },
        },
        "progress": {
            "type": "progress",
            "data": {
                "steps": [
                    {
                        "step_id": "step-1",
                        "description": "Test step",
                        "status": "pending",
                    }
                ]
            },
        },
        "list_all_projects": {
            "type": "list_all_projects",
            "data": [
                {
                    "project_id": "proj-1",
                    "name": "Auth Service",
                    "status": "building",
                    "steps_completed": 3,
                    "steps_total": 8,
                    "total_cost": 1.50,
                },
                {
                    "project_id": "proj-2",
                    "name": "API Gateway",
                    "status": "completed",
                    "steps_completed": 5,
                    "steps_total": 5,
                    "total_cost": 0.80,
                },
            ],
        },
        "project_details": {
            "type": "project_details",
            "data": {
                "project_id": "proj-1",
                "name": "Auth Service",
                "status": "building",
                "steps": [
                    {"step_id": "s1", "status": "completed"},
                    {"step_id": "s2", "status": "in_progress"},
                ],
            },
        },
    }

    def __init__(self) -> None:
        self._server: Any = None
        self.host: str = "127.0.0.1"
        self.port: int = 0  # determined after start

    async def _handler(self, websocket: ServerConnection) -> None:
        """Handle a single WebSocket connection."""
        async for raw_message in websocket:
            try:
                message = json.loads(raw_message)
            except json.JSONDecodeError:
                await websocket.send(json.dumps({"type": "error", "message": "Invalid JSON"}))
                continue

            action = message.get("action", "")
            request_id = message.get("request_id")

            if action in self.RESPONSES:
                response = dict(self.RESPONSES[action])  # shallow copy
            else:
                # Default: acknowledge unknown actions
                response = {"type": "ack", "status": "ok"}

            if request_id is not None:
                response["request_id"] = request_id

            await websocket.send(json.dumps(response))

    async def start(self) -> None:
        """Start the mock server on a random available port."""
        self._server = await websockets.serve(
            self._handler,
            self.host,
            0,  # OS picks a free port
        )
        # Retrieve the actual port that was assigned.
        sock = self._server.sockets[0]
        self.port = sock.getsockname()[1]

    async def stop(self) -> None:
        """Gracefully shut down the server."""
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    @property
    def url(self) -> str:
        """WebSocket URL for clients to connect to."""
        return f"ws://{self.host}:{self.port}"


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
async def mock_server():
    """Start a MockDaemonServer for the duration of a test."""
    server = MockDaemonServer()
    await server.start()
    yield server
    await server.stop()


# =============================================================================
# Integration Tests
# =============================================================================


class TestIntegration:
    """Integration tests that exercise a real WebSocket round-trip."""

    async def test_connect_and_get_status(self, mock_server: MockDaemonServer) -> None:
        """Connect a real client to the mock server and verify get_status()."""
        client = AsyncQuackingDaemonClient(
            url=mock_server.url,
            reconnect=ReconnectionConfig(enabled=False),
        )
        try:
            connected = await client.connect()
            assert connected is True
            assert client.is_connected()

            status = await client.get_status()

            assert isinstance(status, DaemonStatus)
            assert status.phase == "idle"
            assert status.connected is True
            assert status.steps_completed == 0
            assert status.steps_total == 5
        finally:
            await client.disconnect()

        assert not client.is_connected()

    async def test_full_lifecycle(self, mock_server: MockDaemonServer) -> None:
        """Walk through connect -> status -> pause -> status -> disconnect."""
        client = AsyncQuackingDaemonClient(
            url=mock_server.url,
            reconnect=ReconnectionConfig(enabled=False),
        )
        try:
            # --- connect ---
            connected = await client.connect()
            assert connected is True

            # --- first status check ---
            status = await client.get_status()
            assert status.connected is True
            assert status.phase == "idle"

            # --- pause (server responds with ack for unknown actions) ---
            paused = await client.pause()
            assert paused is True

            # --- second status check (still idle from canned data) ---
            status2 = await client.get_status()
            assert status2.connected is True
            assert status2.phase == "idle"
        finally:
            # --- disconnect ---
            await client.disconnect()

        assert not client.is_connected()

    async def test_metrics_roundtrip(self, mock_server: MockDaemonServer) -> None:
        """Verify that get_metrics() returns a correctly populated Metrics dataclass."""
        client = AsyncQuackingDaemonClient(
            url=mock_server.url,
            reconnect=ReconnectionConfig(enabled=False),
        )
        try:
            connected = await client.connect()
            assert connected is True

            metrics = await client.get_metrics()

            assert isinstance(metrics, Metrics)
            assert metrics.total_input_tokens == 1000
            assert metrics.total_output_tokens == 500
            assert metrics.total_cost == pytest.approx(0.05)
            assert metrics.by_agent == {}  # mock doesn't send by_agent
        finally:
            await client.disconnect()


class TestMultiProjectIntegration:
    """Integration tests for multi-project API round-trips."""

    async def test_list_all_projects_roundtrip(self, mock_server: MockDaemonServer) -> None:
        """Verify list_all_projects() works via real WebSocket."""
        client = AsyncQuackingDaemonClient(
            url=mock_server.url,
            reconnect=ReconnectionConfig(enabled=False),
        )
        try:
            connected = await client.connect()
            assert connected is True

            projects = await client.list_all_projects()

            assert len(projects) == 2
            assert projects[0]["project_id"] == "proj-1"
            assert projects[0]["name"] == "Auth Service"
            assert projects[1]["status"] == "completed"
        finally:
            await client.disconnect()

    async def test_get_project_details_roundtrip(self, mock_server: MockDaemonServer) -> None:
        """Verify get_project_details() works via real WebSocket."""
        client = AsyncQuackingDaemonClient(
            url=mock_server.url,
            reconnect=ReconnectionConfig(enabled=False),
        )
        try:
            connected = await client.connect()
            assert connected is True

            details = await client.get_project_details("proj-1")

            assert details["project_id"] == "proj-1"
            assert len(details["steps"]) == 2
        finally:
            await client.disconnect()
