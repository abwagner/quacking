"""Tests for Quacking configuration."""

import tempfile
from pathlib import Path

import pytest

from quacking.core.config import (
    CLAUDE_HAIKU_4_5,
    CLAUDE_OPUS_4_5,
    CLAUDE_OPUS_4_6,
    CLAUDE_SONNET_4_5,
    BatchingConfig,
    ModelConfig,
    QuackingConfig,
    calculate_cost,
    load_config,
)


class TestQuackingConfig:
    """Tests for QuackingConfig."""

    def test_default_config(self):
        config = QuackingConfig(
            project_id="test-project",
            project_name="Test Project",
            orchestrator_repo=Path("/tmp/orch"),
            project_repo=Path("/tmp/proj"),
            anthropic_api_key="test-key",
        )

        assert config.project_id == "test-project"
        # Default models per config.py ModelConfig
        assert config.models.planning == CLAUDE_OPUS_4_6
        assert config.models.builder == CLAUDE_SONNET_4_5
        assert config.models.reviewer == CLAUDE_SONNET_4_5

    def test_custom_models(self):
        models = ModelConfig(
            planning=CLAUDE_SONNET_4_5,
            builder=CLAUDE_HAIKU_4_5,
            reviewer=CLAUDE_SONNET_4_5,
            spec_manager=CLAUDE_HAIKU_4_5,
        )

        config = QuackingConfig(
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

        config = QuackingConfig(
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
        config = QuackingConfig(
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
orchestrator_repo = ".quacking"
project_repo = "."

[models]
planning = "claude-opus-4-5"
builder = "claude-sonnet-4-5"
"""
        with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".toml") as f:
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


class TestCalculateCost:
    """Tests for cost calculation with prompt caching support."""

    def test_basic_cost_calculation(self):
        """Test basic cost calculation without caching."""
        # Opus: $5/1M input, $25/1M output
        cost = calculate_cost(CLAUDE_OPUS_4_5, 1_000_000, 100_000)
        assert cost == pytest.approx(5.0 + 2.5)  # $5 input + $2.50 output

    def test_cost_with_cache_write(self):
        """Test cost calculation with cache write (1.25x for cached tokens)."""
        # 5K regular input + 5K cache write + 1K output
        cost = calculate_cost(
            CLAUDE_OPUS_4_5,
            input_tokens=5000,
            output_tokens=1000,
            cache_creation_tokens=5000,
        )
        # Regular: 5K * $5/1M = $0.025
        # Cache write: 5K * $5/1M * 1.25 = $0.03125
        # Output: 1K * $25/1M = $0.025
        expected = 0.025 + 0.03125 + 0.025
        assert cost == pytest.approx(expected)

    def test_cost_with_cache_read(self):
        """Test cost calculation with cache read (0.1x for cached tokens)."""
        # 5K regular input + 5K cache read + 1K output
        cost = calculate_cost(
            CLAUDE_OPUS_4_5,
            input_tokens=5000,
            output_tokens=1000,
            cache_read_tokens=5000,
        )
        # Regular: 5K * $5/1M = $0.025
        # Cache read: 5K * $5/1M * 0.1 = $0.0025
        # Output: 1K * $25/1M = $0.025
        expected = 0.025 + 0.0025 + 0.025
        assert cost == pytest.approx(expected)

    def test_cache_read_savings(self):
        """Test that cache reads provide ~90% savings on cached tokens."""
        input_tokens = 30000
        output_tokens = 1000

        # Without caching
        cost_no_cache = calculate_cost(CLAUDE_OPUS_4_5, input_tokens, output_tokens)

        # All input from cache
        cost_with_cache = calculate_cost(
            CLAUDE_OPUS_4_5,
            input_tokens=0,
            output_tokens=output_tokens,
            cache_read_tokens=input_tokens,
        )

        # Cache should save ~90% on input tokens
        # Input cost without cache: 30K * $5/1M = $0.15
        # Input cost with cache: 30K * $5/1M * 0.1 = $0.015
        # Savings on input: 90%
        input_savings = 1 - (cost_with_cache - output_tokens / 1_000_000 * 25) / (
            input_tokens / 1_000_000 * 5
        )
        assert input_savings == pytest.approx(0.9)

    def test_full_caching_scenario(self):
        """Test realistic scenario: first request caches, subsequent reads."""
        # First request: cache write
        first_cost = calculate_cost(
            CLAUDE_OPUS_4_5,
            input_tokens=2000,  # New prompt
            output_tokens=1500,
            cache_creation_tokens=3000,  # System + context cached
        )

        # Second request: cache read
        second_cost = calculate_cost(
            CLAUDE_OPUS_4_5,
            input_tokens=2000,  # New prompt
            output_tokens=1500,
            cache_read_tokens=3000,  # System + context from cache
        )

        # Second request should be significantly cheaper
        assert second_cost < first_cost
        # Cache read vs write difference: 0.1x vs 1.25x = 12.5x cheaper for cached portion
        cached_portion_first = 3000 / 1_000_000 * 5 * 1.25
        cached_portion_second = 3000 / 1_000_000 * 5 * 0.1
        assert cached_portion_second == pytest.approx(cached_portion_first / 12.5)

    def test_sonnet_pricing(self):
        """Test caching with Sonnet pricing."""
        # Sonnet: $3/1M input, $15/1M output
        cost = calculate_cost(
            CLAUDE_SONNET_4_5,
            input_tokens=10000,
            output_tokens=5000,
            cache_read_tokens=20000,
        )
        # Regular: 10K * $3/1M = $0.03
        # Cache read: 20K * $3/1M * 0.1 = $0.006
        # Output: 5K * $15/1M = $0.075
        expected = 0.03 + 0.006 + 0.075
        assert cost == pytest.approx(expected)

    def test_zero_tokens(self):
        """Test with zero tokens."""
        cost = calculate_cost(CLAUDE_OPUS_4_5, 0, 0)
        assert cost == 0.0

    def test_only_cache_tokens(self):
        """Test with only cached tokens (no regular input)."""
        cost = calculate_cost(
            CLAUDE_OPUS_4_5,
            input_tokens=0,
            output_tokens=1000,
            cache_read_tokens=10000,
        )
        # Cache read: 10K * $5/1M * 0.1 = $0.005
        # Output: 1K * $25/1M = $0.025
        expected = 0.005 + 0.025
        assert cost == pytest.approx(expected)
