"""Tests for project detail state and data preparation."""

from quacking.gui_next.client import GUIFinding, StepMetrics
from quacking.gui_next.state import ProjectSummary
from quacking.gui_next.utils.formatting import format_cost, format_duration, format_tokens


class TestProjectDetailState:
    """Tests for project detail data preparation."""

    def test_project_summary_has_all_fields(self):
        ps = ProjectSummary(
            project_id="proj-1",
            name="Auth Service",
            status="building",
            phase="build",
            steps_completed=5,
            steps_total=10,
            total_cost=2.50,
            last_updated="2024-01-01T12:00:00",
        )
        assert ps.project_id == "proj-1"
        assert ps.name == "Auth Service"
        assert ps.progress_percent == 50.0

    def test_project_metrics_display(self):
        ps = ProjectSummary(
            project_id="p1",
            name="Test",
            total_cost=1.23,
            steps_completed=3,
            steps_total=10,
        )
        assert format_cost(ps.total_cost) == "$1.23"
        assert ps.progress_percent == 30.0

    def test_step_metrics_display(self):
        sm = StepMetrics(
            step_id="step-01",
            cost=0.15,
            duration_seconds=120,
            input_tokens=10_000,
            output_tokens=3_000,
        )
        assert format_cost(sm.cost) == "$0.15"
        assert format_duration(sm.duration_seconds) == "2m"
        assert format_tokens(sm.input_tokens) == "10K"

    def test_findings_summary_by_severity(self):
        findings = [
            GUIFinding(id="1", step_id="s1", severity="high"),
            GUIFinding(id="2", step_id="s1", severity="high"),
            GUIFinding(id="3", step_id="s1", severity="low"),
            GUIFinding(id="4", step_id="s2", severity="medium"),
        ]
        severity_counts: dict[str, int] = {}
        for f in findings:
            severity_counts[f.severity] = severity_counts.get(f.severity, 0) + 1
        assert severity_counts == {"high": 2, "low": 1, "medium": 1}

    def test_status_badge_colors_all_phases(self):
        phases = {
            "completed": "green",
            "building": "blue",
            "planning": "indigo",
            "reviewing": "purple",
            "failed": "red",
            "idle": "gray",
        }
        for status, expected_color in phases.items():
            ps = ProjectSummary(project_id="p", name="P", status=status)
            assert ps.status_color == expected_color, f"Status {status} should be {expected_color}"

    def test_progress_percentage_display(self):
        ps = ProjectSummary(project_id="p", name="P", steps_completed=7, steps_total=10)
        assert ps.progress_percent == 70.0

    def test_project_with_zero_steps(self):
        ps = ProjectSummary(project_id="p", name="P")
        assert ps.progress_percent == 0.0
        assert ps.status_color == "gray"

    def test_cost_format_zero(self):
        ps = ProjectSummary(project_id="p", name="P", total_cost=0.0)
        assert format_cost(ps.total_cost) == "$0.00"
