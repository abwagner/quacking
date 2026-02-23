"""Tests for AppState reactive state management."""

from quacking.gui_next.client import DaemonStatus, Escalation, Metrics, StepProgress
from quacking.gui_next.state import AppState, ProjectSummary, reset_state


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
        assert app_state.projects == []
        assert app_state.active_project_id is None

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


class TestMultiProjectState:
    """Tests for multi-project support in AppState."""

    def test_projects_list_default_empty(self, app_state):
        assert app_state.projects == []
        assert app_state.project_count == 0

    def test_add_project_to_list(self, app_state):
        projects = [
            ProjectSummary(project_id="proj-1", name="Project One"),
            ProjectSummary(project_id="proj-2", name="Project Two"),
        ]
        app_state.update_projects(projects)
        assert len(app_state.projects) == 2
        assert app_state.projects[0].name == "Project One"

    def test_active_project_id_default_none(self, app_state):
        assert app_state.active_project_id is None

    def test_set_active_project(self, app_state):
        app_state.set_active_project("proj-1")
        assert app_state.active_project_id == "proj-1"

    def test_project_count_property(self, app_state):
        app_state.update_projects([
            ProjectSummary(project_id="p1", name="A"),
            ProjectSummary(project_id="p2", name="B"),
            ProjectSummary(project_id="p3", name="C"),
        ])
        assert app_state.project_count == 3

    def test_has_multiple_projects_true(self, app_state):
        app_state.update_projects([
            ProjectSummary(project_id="p1", name="A"),
            ProjectSummary(project_id="p2", name="B"),
        ])
        assert app_state.has_multiple_projects is True

    def test_has_multiple_projects_false_single(self, app_state):
        app_state.update_projects([
            ProjectSummary(project_id="p1", name="A"),
        ])
        assert app_state.has_multiple_projects is False

    def test_has_multiple_projects_false_empty(self, app_state):
        assert app_state.has_multiple_projects is False

    def test_remove_project(self, app_state):
        app_state.update_projects([
            ProjectSummary(project_id="p1", name="A"),
            ProjectSummary(project_id="p2", name="B"),
        ])
        app_state.set_active_project("p1")
        app_state.remove_project("p1")
        assert app_state.project_count == 1
        assert app_state.projects[0].project_id == "p2"
        assert app_state.active_project_id is None

    def test_remove_project_not_active(self, app_state):
        app_state.update_projects([
            ProjectSummary(project_id="p1", name="A"),
            ProjectSummary(project_id="p2", name="B"),
        ])
        app_state.set_active_project("p1")
        app_state.remove_project("p2")
        assert app_state.project_count == 1
        assert app_state.active_project_id == "p1"


class TestProjectSummary:
    """Tests for ProjectSummary dataclass."""

    def test_from_dict(self):
        data = {
            "project_id": "proj-1",
            "name": "My Project",
            "status": "building",
            "phase": "build",
            "steps_completed": 5,
            "steps_total": 10,
            "total_cost": 2.50,
            "last_updated": "2024-01-01T12:00:00",
        }
        ps = ProjectSummary.from_dict(data)
        assert ps.project_id == "proj-1"
        assert ps.name == "My Project"
        assert ps.status == "building"
        assert ps.steps_completed == 5
        assert ps.total_cost == 2.50

    def test_from_dict_defaults(self):
        ps = ProjectSummary.from_dict({"project_id": "x", "name": "X"})
        assert ps.status == "unknown"
        assert ps.phase == "idle"
        assert ps.steps_completed == 0
        assert ps.total_cost == 0.0
        assert ps.last_updated is None

    def test_progress_percent(self):
        ps = ProjectSummary(project_id="p1", name="A", steps_completed=3, steps_total=10)
        assert ps.progress_percent == 30.0

    def test_progress_percent_zero(self):
        ps = ProjectSummary(project_id="p1", name="A")
        assert ps.progress_percent == 0.0

    def test_status_color_completed(self):
        ps = ProjectSummary(project_id="p1", name="A", status="completed")
        assert ps.status_color == "green"

    def test_status_color_building(self):
        ps = ProjectSummary(project_id="p1", name="A", status="building")
        assert ps.status_color == "blue"

    def test_status_color_failed(self):
        ps = ProjectSummary(project_id="p1", name="A", status="failed")
        assert ps.status_color == "red"

    def test_status_color_unknown(self):
        ps = ProjectSummary(project_id="p1", name="A", status="whatever")
        assert ps.status_color == "gray"

    def test_cost_display(self):
        from quacking.gui_next.utils.formatting import format_cost

        ps = ProjectSummary(project_id="p1", name="A", total_cost=2.50)
        assert format_cost(ps.total_cost) == "$2.50"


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
