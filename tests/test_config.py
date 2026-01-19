"""Tests for Feud configuration."""

import pytest
import tempfile
from pathlib import Path

from feud.core.config import FeudConfig, ModelConfig, BatchingConfig, load_config


class TestFeudConfig:
    """Tests for FeudConfig."""

    def test_default_config(self):
        config = FeudConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
        )

        assert config.project_id == "test-project"
        assert config.models.planning == "claude-opus-4"
        assert config.models.builder == "claude-sonnet-4"

    def test_custom_models(self):
        models = ModelConfig(
            planning="claude-sonnet-4",
            builder="claude-haiku-4",
            adversary="claude-sonnet-4",
            spec_manager="claude-haiku-4",
        )

        config = FeudConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
            models=models,
        )

        assert config.models.planning == "claude-sonnet-4"
        assert config.models.builder == "claude-haiku-4"

    def test_batching_config(self):
        batching = BatchingConfig(
            enabled=True,
            max_batch_size=10,
            timeout_seconds=600,
        )

        config = FeudConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
            batching=batching,
        )

        assert config.batching.enabled is True
        assert config.batching.max_batch_size == 10


class TestLoadConfig:
    """Tests for config loading."""

    def test_load_config_from_toml(self):
        toml_content = """
[project]
id = "my-project"
name = "My Project"

[paths]
orchestrator_repo = ".feud"
project_repo = "."

[models]
planning = "claude-opus-4"
builder = "claude-sonnet-4"
"""
        with tempfile.NamedTemporaryFile(
            mode="w", delete=False, suffix=".toml"
        ) as f:
            f.write(toml_content)
            temp_path = Path(f.name)

        try:
            # Set API key via environment
            import os
            os.environ["ANTHROPIC_API_KEY"] = "test-key"

            config = load_config(temp_path)
            assert config.project_id == "my-project"
            assert config.project_name == "My Project"
        finally:
            temp_path.unlink()
            os.environ.pop("ANTHROPIC_API_KEY", None)

    def test_load_config_missing_file(self):
        with pytest.raises(FileNotFoundError):
            load_config(Path("/nonexistent/config.toml"))
