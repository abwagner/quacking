"""Tests for AppState reactive state management."""

from quacking.gui_next.client import DaemonStatus, Escalation, Metrics, StepProgress
from quacking.gui_next.state import AppState, reset_state


class TestAppState:
    """Tests for AppState data updates."""

    def test_default_values(self, app_state):
        assert app_state.connected is False
        assert app_state.phase == "idle"
        assert app_state.project_name is None
        assert app_state.steps_completed == 0
        assert app_state.steps_total == 0
        assert app_state.builder_busy is False
        assert app_state.steps == []
        assert app_state.escalations == []
        assert app_state.pending_approvals == []

    def test_update_from_status(self, app_state):
        status = DaemonStatus(
            phase="building",
            current_step="step-3",
            steps_completed=3,
            steps_total=10,
            builder_busy=True,
            connected=True,
            error=None,
            project_name="my-project",
            project_folder="/tmp/my-project",
        )
        app_state.update_from_status(status)

        assert app_state.connected is True
        assert app_state.phase == "building"
        assert app_state.current_step == "step-3"
        assert app_state.steps_completed == 3
        assert app_state.steps_total == 10
        assert app_state.builder_busy is True
        assert app_state.project_name == "my-project"
        assert app_state.project_folder == "/tmp/my-project"
        assert app_state.error is None

    def test_update_steps(self, app_state):
        steps = [
            StepProgress(step_id="s1", description="Step 1", status="committed"),
            StepProgress(step_id="s2", description="Step 2", status="in_progress"),
        ]
        app_state.update_steps(steps)

        assert len(app_state.steps) == 2
        assert app_state.steps[0].step_id == "s1"
        assert app_state.steps[1].status == "in_progress"

    def test_update_escalations(self, app_state):
        escalations = [
            Escalation(id="e1", type="design", urgency="high", step_id="s1", question="How?"),
        ]
        app_state.update_escalations(escalations)

        assert len(app_state.escalations) == 1
        assert app_state.escalations[0].id == "e1"

    def test_update_approvals(self, app_state):
        approvals = [
            {
                "id": "a1",
                "agent_type": "builder",
                "phase": "build",
                "token_estimate": {"total_input": 5000},
            },
        ]
        app_state.update_approvals(approvals)

        assert len(app_state.pending_approvals) == 1
        assert app_state.pending_approvals[0]["id"] == "a1"

    def test_update_metrics(self, app_state):
        metrics = Metrics(total_input_tokens=10000, total_output_tokens=5000, total_cost=1.50)
        app_state.update_metrics(metrics)

        assert app_state.metrics.total_input_tokens == 10000
        assert app_state.metrics.total_cost == 1.50

    def test_progress_percent(self, app_state):
        app_state.steps_completed = 3
        app_state.steps_total = 10
        assert app_state.progress_percent == 30.0

    def test_progress_percent_zero_total(self, app_state):
        app_state.steps_completed = 0
        app_state.steps_total = 0
        assert app_state.progress_percent == 0.0


class TestAppStateProperties:
    """Tests for computed properties."""

    def test_has_project_true(self, app_state):
        app_state.project_name = "my-project"
        assert app_state.has_project is True

    def test_has_project_false(self, app_state):
        assert app_state.has_project is False

    def test_is_running_building(self, app_state):
        app_state.phase = "building"
        assert app_state.is_running is True

    def test_is_running_planning(self, app_state):
        app_state.phase = "planning"
        assert app_state.is_running is True

    def test_is_running_idle(self, app_state):
        app_state.phase = "idle"
        assert app_state.is_running is False

    def test_pending_escalation_count(self, app_state):
        app_state.escalations = [
            Escalation(id="e1", type="design", urgency="high", step_id="s1", question="Q1"),
            Escalation(id="e2", type="design", urgency="low", step_id="s2", question="Q2"),
        ]
        assert app_state.pending_escalation_count == 2

    def test_pending_approval_count(self, app_state):
        app_state.pending_approvals = [{"id": "a1"}, {"id": "a2"}, {"id": "a3"}]
        assert app_state.pending_approval_count == 3


class TestResetState:
    """Tests for global state reset."""

    def test_reset_preserves_daemon_url(self):
        import quacking.gui_next.state as state_module

        state_module.state.daemon_url = "ws://custom:9999"
        state_module.state.project_name = "some-project"

        reset_state()

        assert state_module.state.daemon_url == "ws://custom:9999"
        assert state_module.state.project_name is None

        # Restore default
        state_module.state = AppState()

    def test_reset_clears_data(self):
        import quacking.gui_next.state as state_module

        state_module.state.project_name = "test"
        state_module.state.phase = "building"
        state_module.state.connected = True
        state_module.state.steps_completed = 5

        reset_state()

        assert state_module.state.project_name is None
        assert state_module.state.phase == "idle"
        assert state_module.state.connected is False
        assert state_module.state.steps_completed == 0

        # Restore default
        state_module.state = AppState()
