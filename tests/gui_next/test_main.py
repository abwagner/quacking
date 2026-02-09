"""Tests for event handler logic in main.py."""

from unittest.mock import AsyncMock, patch

import pytest

nicegui = pytest.importorskip("nicegui", reason="NiceGUI not installed")

from quacking.gui_next.client import DaemonStatus


class TestHandleDaemonEvent:
    """Tests for handle_daemon_event with correct event names."""

    @pytest.fixture(autouse=True)
    def setup_mocks(self):
        """Patch the module-level client and UI elements."""
        self.mock_client = AsyncMock()
        self.mock_client.get_progress = AsyncMock(return_value=[])
        self.mock_client.get_escalations = AsyncMock(return_value=[])
        self.mock_client.get_pending_approvals = AsyncMock(return_value=[])
        self.mock_client.get_status = AsyncMock(
            return_value=DaemonStatus(phase="idle", connected=True)
        )

        with (
            patch("quacking.gui_next.state.client", self.mock_client),
            patch("quacking.gui_next.main.status_panel") as self.mock_status_panel,
            patch("quacking.gui_next.main.worktree_panel") as self.mock_worktree_panel,
            patch("quacking.gui_next.main.escalations_panel") as self.mock_escalations_panel,
            patch("quacking.gui_next.main.approvals_panel") as self.mock_approvals_panel,
            patch("quacking.gui_next.main.state") as self.mock_state,
            patch("quacking.gui_next.main.ui") as self.mock_ui,
        ):
            yield

    async def test_step_complete_event(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "step.complete", "data": {}})

        self.mock_client.get_progress.assert_awaited_once()
        self.mock_state.update_steps.assert_called_once()
        self.mock_status_panel.refresh.assert_called_once()
        self.mock_worktree_panel.refresh.assert_called_once()

    async def test_escalation_new_event(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "escalation.new", "data": {}})

        self.mock_client.get_escalations.assert_awaited_once()
        self.mock_state.update_escalations.assert_called_once()
        self.mock_escalations_panel.refresh.assert_called_once()
        self.mock_ui.notify.assert_called_once()

    async def test_approval_needed_event(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "approval.needed", "data": {}})

        self.mock_client.get_pending_approvals.assert_awaited_once()
        self.mock_state.update_approvals.assert_called_once()
        self.mock_approvals_panel.refresh.assert_called_once()

    async def test_orchestration_complete_event(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "orchestration.complete"})

        self.mock_client.get_status.assert_awaited_once()
        self.mock_state.update_from_status.assert_called_once()
        self.mock_status_panel.refresh.assert_called_once()
        # Should notify success
        self.mock_ui.notify.assert_called_once_with("Orchestration complete", type="positive")

    async def test_orchestration_failed_event(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "orchestration.failed"})

        self.mock_client.get_status.assert_awaited_once()
        self.mock_ui.notify.assert_called_once_with("Orchestration failed", type="negative")

    async def test_unknown_event_ignored(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "foo.bar.unknown"})

        # No client methods should have been called
        self.mock_client.get_progress.assert_not_awaited()
        self.mock_client.get_escalations.assert_not_awaited()
        self.mock_client.get_pending_approvals.assert_not_awaited()
        self.mock_client.get_status.assert_not_awaited()

    async def test_phase_changed_event(self):
        from quacking.gui_next.main import handle_daemon_event

        await handle_daemon_event({"type": "event", "event": "phase.changed"})

        self.mock_client.get_status.assert_awaited_once()
        self.mock_state.update_from_status.assert_called_once()
        self.mock_status_panel.refresh.assert_called_once()
