"""Tests for gui_next dialog utilities."""

from unittest.mock import patch

from quacking.gui_next.utils.dialogs import open_file_dialog, open_folder_dialog


class TestOpenFolderDialog:
    """Tests for open_folder_dialog."""

    @patch("quacking.gui_next.utils.dialogs.platform")
    @patch("quacking.gui_next.utils.dialogs.subprocess")
    def test_returns_none_on_cancel(self, mock_subprocess, mock_platform):
        """When user cancels dialog, returns None."""
        mock_platform.system.return_value = "Linux"
        mock_subprocess.run.return_value = type(
            "Result", (), {"returncode": 1, "stdout": ""}
        )()
        assert open_folder_dialog() is None

    @patch("quacking.gui_next.utils.dialogs.platform")
    @patch("quacking.gui_next.utils.dialogs.subprocess")
    @patch("quacking.gui_next.utils.dialogs.logger")
    def test_logs_on_subprocess_error(self, mock_logger, mock_subprocess, mock_platform):
        """When subprocess raises, error is logged."""
        mock_platform.system.return_value = "Linux"
        mock_subprocess.run.side_effect = OSError("zenity not found")
        result = open_folder_dialog()
        assert result is None
        mock_logger.warning.assert_called_once()
        call_args = mock_logger.warning.call_args
        assert "folder_dialog_error" in call_args[0]

    @patch("quacking.gui_next.utils.dialogs.platform")
    @patch("quacking.gui_next.utils.dialogs.subprocess")
    def test_returns_path_on_success(self, mock_subprocess, mock_platform):
        """When user selects folder, returns the path."""
        mock_platform.system.return_value = "Linux"
        mock_subprocess.run.return_value = type(
            "Result", (), {"returncode": 0, "stdout": "/home/user/project\n"}
        )()
        assert open_folder_dialog() == "/home/user/project"


class TestOpenFileDialog:
    """Tests for open_file_dialog."""

    @patch("quacking.gui_next.utils.dialogs.platform")
    @patch("quacking.gui_next.utils.dialogs.subprocess")
    @patch("quacking.gui_next.utils.dialogs.logger")
    def test_logs_on_subprocess_error(self, mock_logger, mock_subprocess, mock_platform):
        """When subprocess raises, error is logged."""
        mock_platform.system.return_value = "Linux"
        mock_subprocess.run.side_effect = FileNotFoundError("zenity not found")
        result = open_file_dialog()
        assert result is None
        mock_logger.warning.assert_called_once()
        call_args = mock_logger.warning.call_args
        assert "file_dialog_error" in call_args[0]

    @patch("quacking.gui_next.utils.dialogs.platform")
    @patch("quacking.gui_next.utils.dialogs.subprocess")
    def test_returns_path_on_success(self, mock_subprocess, mock_platform):
        """When user selects file, returns the path."""
        mock_platform.system.return_value = "Linux"
        mock_subprocess.run.return_value = type(
            "Result", (), {"returncode": 0, "stdout": "/home/user/spec.md\n"}
        )()
        assert open_file_dialog() == "/home/user/spec.md"
