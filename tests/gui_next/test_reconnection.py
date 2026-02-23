"""Tests for connection resilience and reconnection logic (Gap 4.1)."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from quacking.gui_next.client import (
    AsyncQuackingDaemonClient,
    AuthConfig,
    ReconnectionConfig,
)


class TestReconnectionConfig:
    """Tests for ReconnectionConfig defaults and behavior."""

    def test_defaults(self):
        cfg = ReconnectionConfig()
        assert cfg.enabled is True
        assert cfg.initial_delay == 1.0
        assert cfg.max_delay == 60.0
        assert cfg.backoff_factor == 2.0
        assert cfg.max_attempts == 0  # unlimited
        assert cfg.jitter is True

    def test_custom_config(self):
        cfg = ReconnectionConfig(
            enabled=False,
            initial_delay=0.5,
            max_delay=10.0,
            backoff_factor=1.5,
            max_attempts=3,
            jitter=False,
        )
        assert cfg.enabled is False
        assert cfg.max_attempts == 3


class TestRejectPendingRequests:
    """Tests for _reject_pending_requests on connection loss."""

    async def test_rejects_all_pending(self):
        client = AsyncQuackingDaemonClient()
        loop = asyncio.get_running_loop()

        f1 = loop.create_future()
        f2 = loop.create_future()
        client._pending_requests = {"req-1": f1, "req-2": f2}

        client._reject_pending_requests("test disconnect")

        assert len(client._pending_requests) == 0
        with pytest.raises(ConnectionError, match="test disconnect"):
            f1.result()
        with pytest.raises(ConnectionError, match="test disconnect"):
            f2.result()

    async def test_noop_when_empty(self):
        client = AsyncQuackingDaemonClient()
        client._reject_pending_requests("test")
        assert len(client._pending_requests) == 0

    async def test_skips_already_done_futures(self):
        client = AsyncQuackingDaemonClient()
        loop = asyncio.get_running_loop()

        done_future = loop.create_future()
        done_future.set_result({"ok": True})
        pending_future = loop.create_future()

        client._pending_requests = {"done": done_future, "pending": pending_future}
        client._reject_pending_requests("lost")

        assert len(client._pending_requests) == 0
        # done_future should still have its original result
        assert done_future.result() == {"ok": True}
        with pytest.raises(ConnectionError):
            pending_future.result()


class TestReconnectLoop:
    """Tests for _reconnect_loop with exponential backoff."""

    async def test_reconnect_succeeds(self):
        mock_ws = AsyncMock()
        client = AsyncQuackingDaemonClient(
            reconnect=ReconnectionConfig(initial_delay=0.01, jitter=False)
        )
        client._running = False  # Simulate disconnected state

        events_received = []

        async def capture_event(event):
            events_received.append(event)

        client.on_event(capture_event)

        with patch("quacking.gui_next.client.ws_connect", AsyncMock(return_value=mock_ws)):
            await client._reconnect_loop()

        assert client._ws is mock_ws
        assert client._running is True
        assert client._reconnect_attempt == 0
        # Should have dispatched connection.restored event
        assert any(e.event == "connection.restored" for e in events_received)

        # Cleanup
        client._running = False
        if client._listener_task:
            client._listener_task.cancel()
            try:
                await client._listener_task
            except (asyncio.CancelledError, Exception):
                pass

    async def test_reconnect_max_attempts(self):
        client = AsyncQuackingDaemonClient(
            reconnect=ReconnectionConfig(initial_delay=0.01, max_attempts=2, jitter=False)
        )

        with patch(
            "quacking.gui_next.client.ws_connect",
            AsyncMock(side_effect=ConnectionRefusedError("refused")),
        ):
            await client._reconnect_loop()

        # Should have stopped after max_attempts
        assert client._reconnect_attempt == 2
        assert client._ws is None

    async def test_reconnect_disabled(self):
        client = AsyncQuackingDaemonClient(reconnect=ReconnectionConfig(enabled=False))
        # Should return immediately without attempting
        await client._reconnect_loop()
        assert client._reconnect_attempt == 0

    async def test_reconnect_not_reentrant(self):
        client = AsyncQuackingDaemonClient(
            reconnect=ReconnectionConfig(initial_delay=0.01, max_attempts=1, jitter=False)
        )
        client._reconnecting = True

        # Should return immediately since already reconnecting
        await client._reconnect_loop()
        assert client._reconnect_attempt == 0


class TestAuthConfig:
    """Tests for authentication configuration."""

    async def test_connect_with_auth_token(self):
        mock_ws = AsyncMock()
        mock_connect = AsyncMock(return_value=mock_ws)

        client = AsyncQuackingDaemonClient(auth=AuthConfig(token="test-secret-token"))

        with patch("quacking.gui_next.client.ws_connect", mock_connect):
            result = await client.connect()

        assert result is True
        # Verify auth header was passed
        call_kwargs = mock_connect.call_args[1]
        assert call_kwargs["additional_headers"] == {"Authorization": "Bearer test-secret-token"}

        # Cleanup
        client._running = False
        if client._listener_task:
            client._listener_task.cancel()
            try:
                await client._listener_task
            except (asyncio.CancelledError, Exception):
                pass

    async def test_connect_without_auth(self):
        mock_ws = AsyncMock()
        mock_connect = AsyncMock(return_value=mock_ws)

        client = AsyncQuackingDaemonClient()

        with patch("quacking.gui_next.client.ws_connect", mock_connect):
            await client.connect()

        call_kwargs = mock_connect.call_args[1]
        assert call_kwargs.get("additional_headers") is None

        # Cleanup
        client._running = False
        if client._listener_task:
            client._listener_task.cancel()
            try:
                await client._listener_task
            except (asyncio.CancelledError, Exception):
                pass


class TestDisconnectCleansUp:
    """Tests that disconnect properly cleans up state."""

    async def test_disconnect_rejects_pending(self):
        mock_ws = AsyncMock()
        mock_connect = AsyncMock(return_value=mock_ws)

        with patch("quacking.gui_next.client.ws_connect", mock_connect):
            client = AsyncQuackingDaemonClient()
            await client.connect()

            loop = asyncio.get_running_loop()
            future = loop.create_future()
            client._pending_requests["req-1"] = future

            await client.disconnect()

        assert not client.is_connected()
        assert len(client._pending_requests) == 0
        with pytest.raises(ConnectionError):
            future.result()


class TestConnectionEdgeCases:
    """Tests for connection robustness edge cases."""

    async def test_concurrent_reconnect_deduplicated(self):
        """Multiple reconnect calls should not run concurrently."""
        client = AsyncQuackingDaemonClient(
            reconnect=ReconnectionConfig(initial_delay=0.01, max_attempts=1, jitter=False),
        )
        client._reconnecting = True  # Simulate already reconnecting

        # Second call should return immediately
        await client._reconnect_loop()
        assert client._reconnect_attempt == 0  # No new attempts

    async def test_send_request_connection_reset(self, mock_client, mock_ws):
        """ConnectionResetError during send is handled gracefully."""
        mock_ws.send = AsyncMock(side_effect=ConnectionResetError("reset"))

        with pytest.raises(ConnectionResetError):
            await mock_client._send_request("status", timeout=0.1)

    async def test_connection_timeout_handling(self):
        """Connection attempt that times out returns False."""
        with patch(
            "quacking.gui_next.client.ws_connect",
            AsyncMock(side_effect=TimeoutError("connect timeout")),
        ):
            client = AsyncQuackingDaemonClient("ws://localhost:9999")
            result = await client.connect()
            assert result is False
            assert not client.is_connected()

    async def test_state_after_multiple_failures(self):
        """After max reconnect failures, client is in clean disconnected state."""
        client = AsyncQuackingDaemonClient(
            reconnect=ReconnectionConfig(
                initial_delay=0.01, max_attempts=3, jitter=False
            ),
        )

        with patch(
            "quacking.gui_next.client.ws_connect",
            AsyncMock(side_effect=ConnectionRefusedError("refused")),
        ):
            await client._reconnect_loop()

        assert client._reconnect_attempt == 3
        assert client._ws is None
        assert not client.is_connected()
        assert client._reconnecting is False
