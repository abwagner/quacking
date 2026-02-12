"""Tests for gui_next panel helper functions."""

from quacking.gui_next.components.panels import format_approval_label


class TestFormatApprovalLabel:
    """REG: Approval label must not display 'None' for missing fields."""

    def test_phase_is_none(self):
        """When phase is None, label should not contain 'None'."""
        approval = {"agent_type": "planning", "phase": None, "project_id": None}
        assert format_approval_label(approval) == "planning"

    def test_phase_is_missing(self):
        """When phase key is absent, label should show agent only."""
        approval = {"agent_type": "planning"}
        assert format_approval_label(approval) == "planning"

    def test_with_phase(self):
        """When phase is set, label includes it."""
        approval = {"agent_type": "builder", "phase": "build"}
        assert format_approval_label(approval) == "builder - build"

    def test_with_phase_and_project(self):
        """When phase and project are set, label includes both."""
        approval = {
            "agent_type": "code_reviewer",
            "phase": "review",
            "project_id": "my-app",
        }
        assert format_approval_label(approval) == "code_reviewer - review - (my-app)"

    def test_with_project_no_phase(self):
        """When only project is set, label shows agent and project."""
        approval = {"agent_type": "planning", "phase": None, "project_id": "my-app"}
        assert format_approval_label(approval) == "planning - (my-app)"

    def test_empty_dict(self):
        """Empty dict should fall back to defaults."""
        assert format_approval_label({}) == "Agent"

    def test_agent_type_is_none(self):
        """None agent_type falls back to 'Agent'."""
        approval = {"agent_type": None, "phase": None}
        assert format_approval_label(approval) == "Agent"

    def test_empty_string_phase(self):
        """Empty string phase should be treated same as None."""
        approval = {"agent_type": "planning", "phase": ""}
        assert format_approval_label(approval) == "planning"

    def test_none_not_in_label(self):
        """Regression: 'None' must never appear in any label variant."""
        cases = [
            {"agent_type": "planning", "phase": None, "project_id": None},
            {"agent_type": None, "phase": None, "project_id": None},
            {"agent_type": "builder", "phase": None},
            {},
        ]
        for approval in cases:
            label = format_approval_label(approval)
            assert "None" not in label, f"'None' found in label: {label!r} for {approval}"
