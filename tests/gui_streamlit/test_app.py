"""
Tests for quacking/gui/app.py - Streamlit GUI application.

Testing Streamlit apps is challenging due to their internal state management.
These tests focus on the open_folder_dialog() function which can be tested
in isolation without Streamlit, and basic verification that functions exist
and have the expected signatures.

Note: More comprehensive testing of the Streamlit UI would require
end-to-end testing with the actual Streamlit runtime.
"""

import subprocess
from unittest.mock import MagicMock, patch

import pytest

# =============================================================================
# Test Fixtures
# =============================================================================


@pytest.fixture
def app_module(install_mocks):
    """Import the app module after mocks are installed."""
    from quacking.gui import app

    return app


@pytest.fixture
def conftest_mocks(install_mocks):
    """Get the mocks from conftest after they're installed."""
    from . import conftest

    return conftest


@pytest.fixture(autouse=True)
def reset_mocks(conftest_mocks):
    """Reset all mocks before each test."""
    conftest_mocks.mock_st.reset_mock()
    conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState()
    conftest_mocks.mock_st.button.return_value = False
    conftest_mocks.mock_st.columns.return_value = [MagicMock(), MagicMock()]
    conftest_mocks.mock_st.expander.return_value.__enter__ = MagicMock(return_value=MagicMock())
    conftest_mocks.mock_st.expander.return_value.__exit__ = MagicMock(return_value=False)

    conftest_mocks.mock_client.reset_mock()
    conftest_mocks.mock_client.get_status.return_value = MagicMock(
        connected=True,
        phase="idle",
        steps_total=0,
        steps_completed=0,
        error=None,
        project_name=None,
        project_folder=None,
        current_step=None,
    )
    conftest_mocks.mock_client.get_config.return_value = {"project_id": "test"}
    conftest_mocks.mock_client.get_escalations.return_value = []
    conftest_mocks.mock_client.get_progress.return_value = []
    conftest_mocks.mock_client.get_metrics.return_value = MagicMock(
        total_input_tokens=0,
        total_output_tokens=0,
        total_cost=0.0,
        by_agent={},
    )
    conftest_mocks.mock_client.get_history.return_value = {"nodes": []}
    conftest_mocks.mock_client.get_recoverable_projects.return_value = []
    conftest_mocks.mock_client.get_project_info.return_value = {}

    conftest_mocks.mock_spec_writer.reset_mock()
    conftest_mocks.mock_spec_writer.state = MagicMock()
    conftest_mocks.mock_spec_writer.state.project_name = None
    conftest_mocks.mock_spec_writer.state.project_description = None
    conftest_mocks.mock_spec_writer.state.spec_draft = None

    yield


# =============================================================================
# open_folder_dialog() Tests - These can be tested in isolation
# =============================================================================


class TestOpenFolderDialog:
    """Tests for the native folder picker dialog function.

    Note: subprocess and sys are imported inside the function, so we patch
    them directly in the builtins/global modules.
    """

    def test_non_darwin_platform_returns_none(self, app_module):
        """On non-macOS platforms, should return None immediately."""
        with patch("sys.platform", "linux"):
            result = app_module.open_folder_dialog()
            assert result is None

    def test_darwin_successful_folder_selection(self, app_module):
        """On macOS with successful selection, returns folder path."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "/Users/test/Projects/\n"

        with patch("sys.platform", "darwin"):
            with patch("subprocess.run", return_value=mock_result) as mock_run:
                result = app_module.open_folder_dialog()

                assert result == "/Users/test/Projects"
                mock_run.assert_called_once()

    def test_darwin_cancelled_selection_returns_none(self, app_module):
        """On macOS when user cancels, returns None."""
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""

        with patch("sys.platform", "darwin"):
            with patch("subprocess.run", return_value=mock_result):
                result = app_module.open_folder_dialog()
                assert result is None

    def test_darwin_empty_stdout_returns_none(self, app_module):
        """On macOS with empty output, returns None."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = ""

        with patch("sys.platform", "darwin"):
            with patch("subprocess.run", return_value=mock_result):
                result = app_module.open_folder_dialog()
                assert result is None

    def test_darwin_exception_returns_none(self, app_module):
        """On macOS with exception, returns None."""
        with patch("sys.platform", "darwin"):
            with patch("subprocess.run", side_effect=Exception("osascript not found")):
                result = app_module.open_folder_dialog()
                assert result is None

    def test_darwin_timeout_returns_none(self, app_module):
        """On macOS with timeout, returns None."""
        with patch("sys.platform", "darwin"):
            with patch(
                "subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd="osascript", timeout=120),
            ):
                result = app_module.open_folder_dialog()
                assert result is None

    def test_strips_trailing_slash(self, app_module):
        """Should strip trailing slash from selected path."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "/Users/test/my folder/\n"

        with patch("sys.platform", "darwin"):
            with patch("subprocess.run", return_value=mock_result):
                result = app_module.open_folder_dialog()

                assert result == "/Users/test/my folder"
                assert not result.endswith("/")


# =============================================================================
# render_mermaid() Tests
# =============================================================================


class TestRenderMermaid:
    """Tests for mermaid diagram rendering."""

    def test_renders_mermaid_code_block(self, app_module, conftest_mocks):
        """Should render mermaid code in a code block."""
        app_module.render_mermaid("graph TD\nA-->B")

        conftest_mocks.mock_st.markdown.assert_called()
        call_args = conftest_mocks.mock_st.markdown.call_args[0][0]
        assert "```mermaid" in call_args
        assert "graph TD" in call_args


# =============================================================================
# render_spec_markdown() Tests
# =============================================================================


class TestRenderSpecMarkdown:
    """Tests for specification markdown rendering with mermaid support."""

    def test_renders_plain_markdown(self, app_module, conftest_mocks):
        """Should render plain markdown without mermaid."""
        conftest_mocks.mock_st.markdown.reset_mock()

        app_module.render_spec_markdown("# Title\n\nSome content")

        conftest_mocks.mock_st.markdown.assert_called()

    def test_extracts_and_renders_mermaid_blocks(self, app_module, conftest_mocks):
        """Should extract mermaid blocks and render separately."""
        conftest_mocks.mock_st.markdown.reset_mock()

        content = """# Title

```mermaid
graph TD
A-->B
```

More text"""
        app_module.render_spec_markdown(content)

        # Should have multiple markdown calls (text + mermaid)
        assert conftest_mocks.mock_st.markdown.call_count >= 2


# =============================================================================
# Session state helpers Tests
# =============================================================================


class TestGetClient:
    """Tests for daemon client initialization."""

    def test_creates_new_client_when_not_in_session(self, app_module, conftest_mocks):
        """Should create new client when not in session state."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState()
        conftest_mocks.mock_client_module.QuackingDaemonClient.reset_mock()

        result = app_module.get_client()

        conftest_mocks.mock_client_module.QuackingDaemonClient.assert_called_once_with(
            "ws://localhost:8765"
        )

    def test_returns_existing_client_from_session(self, app_module, conftest_mocks):
        """Should return existing client from session state."""
        existing_client = MagicMock()
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": existing_client}
        )

        result = app_module.get_client()

        assert result == existing_client

    def test_uses_custom_daemon_url(self, app_module, conftest_mocks):
        """Should use custom daemon URL from session state."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"daemon_url": "ws://custom:9999"}
        )
        conftest_mocks.mock_client_module.QuackingDaemonClient.reset_mock()

        result = app_module.get_client()

        conftest_mocks.mock_client_module.QuackingDaemonClient.assert_called_once_with(
            "ws://custom:9999"
        )


class TestGetSpecWriter:
    """Tests for spec writer initialization."""

    def test_creates_new_spec_writer_when_not_in_session(self, app_module, conftest_mocks):
        """Should create new spec writer when not in session state."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState()
        conftest_mocks.mock_skills_module.SpecWriterSkill.reset_mock()

        result = app_module.get_spec_writer()

        conftest_mocks.mock_skills_module.SpecWriterSkill.assert_called_once()

    def test_returns_existing_spec_writer_from_session(self, app_module, conftest_mocks):
        """Should return existing spec writer from session state."""
        existing_writer = MagicMock()
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"spec_writer": existing_writer}
        )

        result = app_module.get_spec_writer()

        assert result == existing_writer


class TestResetSpecWriter:
    """Tests for spec writer reset functionality."""

    def test_resets_spec_writer_state(self, app_module, conftest_mocks):
        """Should reset all spec writer related session state."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {
                "spec_writer": MagicMock(),
                "spec_conversation": [{"role": "user", "content": "test"}],
                "spec_preview": "# Old spec",
            }
        )

        app_module.reset_spec_writer()

        assert conftest_mocks.mock_st.session_state["spec_conversation"] == []
        assert conftest_mocks.mock_st.session_state["spec_preview"] is None


# =============================================================================
# get_projects_list() Tests
# =============================================================================


class TestGetProjectsList:
    """Tests for the project list helper function."""

    def test_returns_empty_when_no_work(self, app_module, conftest_mocks):
        """Returns empty list when no active work."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.get_status.return_value = MagicMock(
            steps_total=0,
            steps_completed=0,
            phase="idle",
            project_name=None,
        )

        result = app_module.get_projects_list()

        assert result == []

    def test_returns_project_when_steps_exist(self, app_module, conftest_mocks):
        """Returns project when there are steps."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.get_status.return_value = MagicMock(
            steps_total=5,
            steps_completed=2,
            phase="building",
            project_name="My Project",
        )
        conftest_mocks.mock_client.get_config.return_value = {"project_id": "my-project"}

        result = app_module.get_projects_list()

        assert len(result) == 1
        assert result[0]["id"] == "my-project"
        assert result[0]["name"] == "My Project"
        assert result[0]["phase"] == "building"
        assert result[0]["progress"] == "2/5"

    def test_returns_project_in_active_phase_without_steps(self, app_module, conftest_mocks):
        """Returns project in active phase even without steps."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.get_status.return_value = MagicMock(
            steps_total=0,
            steps_completed=0,
            phase="building",
            project_name="Active Project",
        )
        conftest_mocks.mock_client.get_config.return_value = {"project_id": "active"}

        result = app_module.get_projects_list()

        assert len(result) == 1
        assert result[0]["phase"] == "building"

    def test_uses_project_id_fallback_when_no_name(self, app_module, conftest_mocks):
        """Uses project_id when project_name is not set."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.get_status.return_value = MagicMock(
            steps_total=3,
            steps_completed=1,
            phase="building",
            project_name=None,
        )
        conftest_mocks.mock_client.get_config.return_value = {"project_id": "fallback-id"}

        result = app_module.get_projects_list()

        assert result[0]["name"] == "fallback-id"


# =============================================================================
# start_project_with_spec() Tests
# =============================================================================


class TestStartProjectWithSpec:
    """Tests for project creation with spec."""

    def test_successful_creation_tuple_response(self, app_module, conftest_mocks):
        """Should handle tuple (success, error) response."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.start.return_value = (True, None)

        with patch.object(app_module, "time"):
            app_module.start_project_with_spec("# Spec", "my-project", "/path/to/folder")

        conftest_mocks.mock_client.start.assert_called_once_with(
            spec_content="# Spec",
            project_name="my-project",
            project_folder="/path/to/folder",
        )
        conftest_mocks.mock_st.success.assert_called()

    def test_successful_creation_boolean_response(self, app_module, conftest_mocks):
        """Should handle boolean-only response."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.start.return_value = True

        with patch.object(app_module, "time"):
            app_module.start_project_with_spec("# Spec", "test", "/path")

        conftest_mocks.mock_st.success.assert_called()

    def test_failed_creation_shows_error(self, app_module, conftest_mocks):
        """Should show error message on failure."""
        conftest_mocks.mock_st.session_state = conftest_mocks.MockSessionState(
            {"client": conftest_mocks.mock_client}
        )
        conftest_mocks.mock_client.start.return_value = (False, "Connection failed")

        app_module.start_project_with_spec("# Spec", "test", "/path")

        conftest_mocks.mock_st.error.assert_called()
        error_msg = conftest_mocks.mock_st.error.call_args[0][0]
        assert "Connection failed" in error_msg


# =============================================================================
# Module Structure Tests - Verify expected functions exist
# =============================================================================


class TestModuleStructure:
    """Tests to verify the app module has expected structure."""

    def test_has_main_function(self, app_module):
        """App module should have a main() function."""
        assert hasattr(app_module, "main")
        assert callable(app_module.main)

    def test_has_render_functions(self, app_module):
        """App module should have render functions."""
        render_functions = [
            "render_sidebar",
            "render_home",
            "render_project_dashboard",
            "render_project_card",
            "render_escalations_summary",
            "render_work_tree_summary",
            "render_agent_activity_summary",
            "render_metrics_summary",
            "render_project_controls",
            "render_all_escalations",
            "render_all_metrics",
            "render_settings",
            "render_mermaid",
            "render_spec_markdown",
        ]

        for func_name in render_functions:
            assert hasattr(app_module, func_name), f"Missing function: {func_name}"
            assert callable(getattr(app_module, func_name)), f"Not callable: {func_name}"

    def test_has_helper_functions(self, app_module):
        """App module should have helper functions."""
        helper_functions = [
            "open_folder_dialog",
            "get_client",
            "get_spec_writer",
            "reset_spec_writer",
            "get_projects_list",
            "start_project_with_spec",
        ]

        for func_name in helper_functions:
            assert hasattr(app_module, func_name), f"Missing function: {func_name}"
            assert callable(getattr(app_module, func_name)), f"Not callable: {func_name}"
