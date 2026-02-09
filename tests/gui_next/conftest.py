"""Shared fixtures for gui_next tests."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from quacking.gui_next.client import AsyncQuackingDaemonClient
from quacking.gui_next.state import AppState


@pytest.fixture
def mock_ws():
    """Create a mock WebSocket connection."""
    ws = AsyncMock()
    ws.close = AsyncMock()
    ws.send = AsyncMock()
    # Default: no messages (empty async iterator)
    ws.__aiter__ = MagicMock(
        return_value=AsyncMock(__anext__=AsyncMock(side_effect=StopAsyncIteration))
    )
    return ws


@pytest.fixture
async def mock_client(mock_ws):
    """Create an AsyncQuackingDaemonClient with a mocked WebSocket.

    Bypasses real connect by injecting the mock ws directly.
    """
    with patch("quacking.gui_next.client.ws_connect", return_value=mock_ws):
        client = AsyncQuackingDaemonClient("ws://localhost:8765")
        # Manually set up the client as if connected, but don't start the listener
        # (it would block on the empty async iterator)
        client._ws = mock_ws
        client._running = True
        yield client
        client._running = False
        client._ws = None


@pytest.fixture
def app_state():
    """Create a fresh AppState instance."""
    return AppState()
