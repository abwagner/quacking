"""Tests for GUI settings and API key utilities."""

import json
from pathlib import Path

import pytest

from quacking.gui_next.utils.settings import GUISettings


class TestGUISettings:
    """Tests for GUISettings persistence."""

    def test_default_values(self):
        settings = GUISettings()
        assert settings.daemon_url == "ws://localhost:8765"
        assert settings.sidebar_collapsed is False
        assert settings.theme == "light"
        assert settings.auto_connect is True
        assert settings.history_page_size == 25
        assert settings.api_key_configured is False

    def test_save_and_load_roundtrip(self, tmp_path):
        path = tmp_path / "settings.json"
        settings = GUISettings(
            daemon_url="ws://custom:9999",
            sidebar_collapsed=True,
            theme="dark",
            auto_connect=False,
            history_page_size=50,
            api_key_configured=True,
        )
        settings.save(path)

        loaded = GUISettings.load(path)
        assert loaded.daemon_url == "ws://custom:9999"
        assert loaded.sidebar_collapsed is True
        assert loaded.theme == "dark"
        assert loaded.auto_connect is False
        assert loaded.history_page_size == 50
        assert loaded.api_key_configured is True

    def test_load_missing_file_returns_defaults(self, tmp_path):
        path = tmp_path / "nonexistent.json"
        settings = GUISettings.load(path)
        assert settings.daemon_url == "ws://localhost:8765"
        assert settings.api_key_configured is False

    def test_load_corrupted_file_returns_defaults(self, tmp_path):
        path = tmp_path / "corrupt.json"
        path.write_text("not json at all{{{")
        settings = GUISettings.load(path)
        assert settings.daemon_url == "ws://localhost:8765"

    def test_api_key_not_persisted_to_disk(self, tmp_path):
        """GUISettings should not contain the actual API key value."""
        path = tmp_path / "settings.json"
        settings = GUISettings(api_key_configured=True)
        settings.save(path)

        raw = json.loads(path.read_text())
        # Should have api_key_configured but not any 'api_key' or 'key' field
        assert "api_key_configured" in raw
        assert "api_key" not in raw
        assert "key" not in raw


class TestAPIKeyValidation:
    """Tests for API key validation utilities."""

    def test_valid_anthropic_key_format(self):
        from quacking.gui_next.utils.settings import validate_api_key_format

        assert validate_api_key_format("sk-ant-api03-abcdefghij1234567890") is True

    def test_invalid_key_format(self):
        from quacking.gui_next.utils.settings import validate_api_key_format

        assert validate_api_key_format("invalid-key") is False

    def test_empty_key(self):
        from quacking.gui_next.utils.settings import validate_api_key_format

        assert validate_api_key_format("") is False

    def test_key_masked_for_display(self):
        from quacking.gui_next.utils.settings import mask_api_key

        masked = mask_api_key("sk-ant-api03-abcdefghij1234567890")
        assert masked.startswith("sk-ant-")
        assert masked.endswith("7890")
        assert "..." in masked
        # Should not contain the full key
        assert "abcdefghij" not in masked

    def test_mask_short_key(self):
        from quacking.gui_next.utils.settings import mask_api_key

        masked = mask_api_key("sk-ant-short")
        assert "..." in masked

    def test_mask_empty_key(self):
        from quacking.gui_next.utils.settings import mask_api_key

        assert mask_api_key("") == ""
