"""Tests for enhanced metrics formatting and data models."""

from quacking.gui_next.client import AgentMetricsSummary, Metrics, StepMetrics
from quacking.gui_next.utils.formatting import format_cost, format_duration, format_tokens


class TestFormatCost:
    """Tests for format_cost utility."""

    def test_zero(self):
        assert format_cost(0) == "$0.00"

    def test_small(self):
        assert format_cost(0.001) == "$0.001"

    def test_under_penny(self):
        assert format_cost(0.005) == "$0.005"

    def test_normal(self):
        assert format_cost(1.23) == "$1.23"

    def test_large(self):
        assert format_cost(12.50) == "$12.50"

    def test_exact_penny(self):
        assert format_cost(0.01) == "$0.01"


class TestFormatTokens:
    """Tests for format_tokens utility."""

    def test_zero(self):
        assert format_tokens(0) == "0"

    def test_small(self):
        assert format_tokens(500) == "500"

    def test_thousand(self):
        assert format_tokens(1000) == "1K"

    def test_thousands(self):
        assert format_tokens(1200) == "1.2K"

    def test_exact_thousands(self):
        assert format_tokens(5000) == "5K"

    def test_millions(self):
        assert format_tokens(3_400_000) == "3.4M"

    def test_exact_million(self):
        assert format_tokens(1_000_000) == "1M"


class TestFormatDuration:
    """Tests for format_duration utility."""

    def test_zero(self):
        assert format_duration(0) == "0s"

    def test_seconds(self):
        assert format_duration(45) == "45s"

    def test_minutes(self):
        assert format_duration(120) == "2m"

    def test_minutes_and_seconds(self):
        assert format_duration(150) == "2m 30s"

    def test_hours(self):
        assert format_duration(3600) == "1h"

    def test_hours_and_minutes(self):
        assert format_duration(3900) == "1h 5m"

    def test_negative(self):
        assert format_duration(-10) == "0s"

    def test_float(self):
        assert format_duration(90.7) == "1m 30s"


class TestStepMetrics:
    """Tests for StepMetrics dataclass."""

    def test_creation(self):
        sm = StepMetrics(
            step_id="step-01",
            agent_type="builder",
            input_tokens=10_000,
            output_tokens=3_000,
            cost=0.15,
            duration_seconds=120.0,
            model="claude-sonnet-4-6",
        )
        assert sm.step_id == "step-01"
        assert sm.cost == 0.15
        assert sm.duration_seconds == 120.0

    def test_defaults(self):
        sm = StepMetrics(step_id="step-01")
        assert sm.agent_type == ""
        assert sm.input_tokens == 0
        assert sm.cost == 0.0
        assert sm.model == ""


class TestEnhancedMetrics:
    """Tests for extended Metrics model."""

    def test_by_model_field(self):
        metrics = Metrics(
            by_model={
                "claude-sonnet-4-6": AgentMetricsSummary(
                    agent_type="claude-sonnet-4-6",
                    input_tokens=100_000,
                    cost=1.50,
                ),
            },
        )
        assert "claude-sonnet-4-6" in metrics.by_model
        assert metrics.by_model["claude-sonnet-4-6"].cost == 1.50

    def test_by_step_field(self):
        metrics = Metrics(
            by_step=[
                StepMetrics(step_id="s1", cost=0.50),
                StepMetrics(step_id="s2", cost=0.75),
            ],
        )
        assert len(metrics.by_step) == 2
        assert metrics.by_step[0].step_id == "s1"

    def test_total_duration(self):
        metrics = Metrics(total_duration_seconds=600.0)
        assert metrics.total_duration_seconds == 600.0

    def test_empty_defaults(self):
        metrics = Metrics()
        assert metrics.by_model == {}
        assert metrics.by_step == []
        assert metrics.total_duration_seconds == 0.0

    def test_avg_cost_per_step(self):
        metrics = Metrics(
            total_cost=3.00,
            by_step=[
                StepMetrics(step_id="s1", cost=1.00),
                StepMetrics(step_id="s2", cost=1.00),
                StepMetrics(step_id="s3", cost=1.00),
            ],
        )
        avg = metrics.total_cost / len(metrics.by_step) if metrics.by_step else 0
        assert avg == 1.00
