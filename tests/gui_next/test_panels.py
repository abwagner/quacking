"""Tests for gui_next panel helper functions."""

from quacking.gui_next.client import PendingApproval
from quacking.gui_next.components.panels import format_approval_label


class TestFormatApprovalLabel:
    """REG: Approval label must not display 'None' for missing fields."""

    def test_phase_is_none(self):
        """When phase is None, label should not contain 'None'."""
        approval = PendingApproval(id="1", agent_type="planning", phase=None, project_id=None)
        assert format_approval_label(approval) == "planning"

    def test_phase_is_missing(self):
        """When phase is not set, label should show agent only."""
        approval = PendingApproval(id="1", agent_type="planning")
        assert format_approval_label(approval) == "planning"

    def test_with_phase(self):
        """When phase is set, label includes it."""
        approval = PendingApproval(id="1", agent_type="builder", phase="build")
        assert format_approval_label(approval) == "builder - build"

    def test_with_phase_and_project(self):
        """When phase and project are set, label includes both."""
        approval = PendingApproval(
            id="1",
            agent_type="code_reviewer",
            phase="review",
            project_id="my-app",
        )
        assert format_approval_label(approval) == "code_reviewer - review - (My App)"

    def test_with_project_no_phase(self):
        """When only project is set, label shows agent and project."""
        approval = PendingApproval(id="1", agent_type="planning", phase=None, project_id="my-app")
        assert format_approval_label(approval) == "planning - (My App)"

    def test_empty_agent_type(self):
        """Empty agent_type falls back to 'Agent'."""
        approval = PendingApproval(id="1", agent_type="", phase=None)
        assert format_approval_label(approval) == "Agent"

    def test_empty_string_phase(self):
        """Empty string phase should be treated same as None."""
        approval = PendingApproval(id="1", agent_type="planning", phase="")
        assert format_approval_label(approval) == "planning"

    def test_none_not_in_label(self):
        """Regression: 'None' must never appear in any label variant."""
        cases = [
            PendingApproval(id="1", agent_type="planning", phase=None, project_id=None),
            PendingApproval(id="2", agent_type="", phase=None, project_id=None),
            PendingApproval(id="3", agent_type="builder", phase=None),
            PendingApproval(id="4", agent_type=""),
        ]
        for approval in cases:
            label = format_approval_label(approval)
            assert "None" not in label, f"'None' found in label: {label!r} for {approval}"
