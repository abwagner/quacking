"""Tests for Feud configuration."""

import pytest
import tempfile
from pathlib import Path

from feud.core.config import (
    FeudConfig,
    ModelConfig,
    BatchingConfig,
    load_config,
    CLAUDE_OPUS_4_5,
    CLAUDE_SONNET_4_5,
    CLAUDE_HAIKU_4_5,
)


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
        # Default models per config.py ModelConfig
        assert config.models.planning == CLAUDE_OPUS_4_5
        assert config.models.builder == CLAUDE_OPUS_4_5
        assert config.models.adversary == CLAUDE_SONNET_4_5

    def test_custom_models(self):
        models = ModelConfig(
            planning=CLAUDE_SONNET_4_5,
            builder=CLAUDE_HAIKU_4_5,
            adversary=CLAUDE_SONNET_4_5,
            spec_manager=CLAUDE_HAIKU_4_5,
        )

        config = FeudConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
            models=models,
        )

        assert config.models.planning == CLAUDE_SONNET_4_5
        assert config.models.builder == CLAUDE_HAIKU_4_5

    def test_batching_config(self):
        batching = BatchingConfig(
            max_batch_size=10,
            batch_timeout_seconds=600,
            min_batch_for_savings=3,
        )

        config = FeudConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
            batching=batching,
        )

        assert config.batching.max_batch_size == 10
        assert config.batching.batch_timeout_seconds == 600

    def test_batching_defaults(self):
        config = FeudConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
        )

        # Check default batching values
        assert config.batching.max_batch_size == 5
        assert config.batching.batch_timeout_seconds == 300
        assert config.batching.critical_path_bypass is True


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
planning = "claude-opus-4-5"
builder = "claude-sonnet-4-5"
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
