"""
Pytest conftest for GUI Streamlit tests.

This file sets up the necessary mocks for testing the Streamlit app.
The mocks are only installed when tests in this directory actually run,
not during collection, to avoid affecting other tests.
"""

import sys
from unittest.mock import MagicMock

import pytest


class MockSessionState(dict):
    """Mock that acts as both dict and supports attribute access."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)

    def __setattr__(self, key, value):
        self[key] = value

    def __delattr__(self, key):
        try:
            del self[key]
        except KeyError:
            raise AttributeError(key)


def create_streamlit_mock():
    """Create a comprehensive Streamlit mock."""
    mock_st = MagicMock()
    mock_st.session_state = MockSessionState()
    mock_st.set_page_config = MagicMock()
    mock_st.markdown = MagicMock()
    mock_st.columns = MagicMock(return_value=[MagicMock(), MagicMock()])
    mock_st.button = MagicMock(return_value=False)
    mock_st.text_input = MagicMock(return_value="")
    mock_st.expander = MagicMock()
    mock_st.container = MagicMock()
    mock_st.metric = MagicMock()
    mock_st.progress = MagicMock()
    mock_st.success = MagicMock()
    mock_st.error = MagicMock()
    mock_st.warning = MagicMock()
    mock_st.info = MagicMock()
    mock_st.divider = MagicMock()
    mock_st.title = MagicMock()
    mock_st.subheader = MagicMock()
    mock_st.caption = MagicMock()
    mock_st.json = MagicMock()
    mock_st.rerun = MagicMock()
    mock_st.text = MagicMock()
    mock_st.chat_message = MagicMock(return_value=MagicMock())
    mock_st.chat_input = MagicMock(return_value=None)
    mock_st.file_uploader = MagicMock(return_value=None)
    mock_st.download_button = MagicMock()
    mock_st.radio = MagicMock(return_value="All Projects")
    mock_st.checkbox = MagicMock(return_value=False)
    mock_st.slider = MagicMock(return_value=5)
    mock_st.tabs = MagicMock(return_value=[MagicMock(), MagicMock()])
    mock_st.sidebar = MagicMock()
    mock_st.sidebar.title = MagicMock()
    mock_st.sidebar.expander = MagicMock(return_value=MagicMock())
    mock_st.sidebar.success = MagicMock()
    mock_st.sidebar.error = MagicMock()
    mock_st.sidebar.caption = MagicMock()
    mock_st.sidebar.button = MagicMock(return_value=False)
    mock_st.sidebar.divider = MagicMock()
    mock_st.sidebar.radio = MagicMock(return_value="All Projects")
    mock_st.sidebar.info = MagicMock()
    mock_st.sidebar.checkbox = MagicMock(return_value=False)
    mock_st.sidebar.slider = MagicMock(return_value=5)
    return mock_st


def create_mock_client():
    """Create a mock client with default return values."""
    mock_client = MagicMock()
    mock_client.get_status.return_value = MagicMock(
        connected=True,
        phase="idle",
        steps_total=0,
        steps_completed=0,
        error=None,
        project_name=None,
        project_folder=None,
        current_step=None,
    )
    mock_client.get_config.return_value = {"project_id": "test"}
    mock_client.get_escalations.return_value = []
    mock_client.get_progress.return_value = []
    mock_client.get_metrics.return_value = MagicMock(
        total_input_tokens=0,
        total_output_tokens=0,
        total_cost=0.0,
        by_agent={},
    )
    mock_client.get_history.return_value = {"nodes": []}
    mock_client.get_recoverable_projects.return_value = []
    mock_client.get_project_info.return_value = {}
    return mock_client


# These will be populated by the fixture
mock_st = None
mock_client = None
mock_client_module = None
mock_skills_module = None
mock_spec_writer = None
_original_modules = {}
_mocks_installed = False


@pytest.fixture(scope="module", autouse=True)
def install_mocks():
    """Install mocks before any tests in this directory run."""
    global mock_st, mock_client, mock_client_module, mock_skills_module, mock_spec_writer
    global _original_modules, _mocks_installed

    # Save original modules
    for mod_name in [
        "streamlit",
        "quacking.gui.client",
        "quacking.skills.spec_writing",
        "quacking.gui.app",
    ]:
        if mod_name in sys.modules:
            _original_modules[mod_name] = sys.modules[mod_name]

    # Create mocks
    mock_st = create_streamlit_mock()
    mock_client = create_mock_client()

    mock_client_module = MagicMock()
    mock_client_module.QuackingDaemonClient = MagicMock(return_value=mock_client)
    mock_client_module.DaemonStatus = MagicMock()

    mock_spec_writer = MagicMock()
    mock_spec_writer.state = MagicMock()
    mock_spec_writer.state.project_name = None
    mock_spec_writer.state.project_description = None
    mock_spec_writer.state.spec_draft = None

    mock_skills_module = MagicMock()
    mock_skills_module.SpecWriterSkill = MagicMock(return_value=mock_spec_writer)
    mock_skills_module.SpecWriterPhase = MagicMock()

    # Install mocks
    sys.modules["streamlit"] = mock_st
    sys.modules["quacking.gui.client"] = mock_client_module
    sys.modules["quacking.skills.spec_writing"] = mock_skills_module

    # Remove cached app module so it reimports with mocks
    if "quacking.gui.app" in sys.modules:
        del sys.modules["quacking.gui.app"]

    _mocks_installed = True

    yield

    # Restore original modules
    for mod_name, original in _original_modules.items():
        sys.modules[mod_name] = original

    # Remove mocked modules that weren't originally there
    for mod_name in [
        "streamlit",
        "quacking.gui.client",
        "quacking.skills.spec_writing",
        "quacking.gui.app",
    ]:
        if mod_name not in _original_modules and mod_name in sys.modules:
            del sys.modules[mod_name]

    _mocks_installed = False
