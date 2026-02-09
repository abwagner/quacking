"""
Metrics tracking for Quacking.

Provides utilities for tracking and reporting on token usage,
costs, and performance metrics.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from quacking.core.config import calculate_cost
from quacking.tracking.database import TrackingDatabase


@dataclass
class AgentMetricsSummary:
    """Summary of metrics for a single agent."""

    agent_type: str
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    total_duration_seconds: float = 0.0
    total_cost: float = 0.0
    invocation_count: int = 0

    @property
    def avg_tokens_per_call(self) -> float:
        if self.invocation_count == 0:
            return 0.0
        return self.total_tokens / self.invocation_count

    @property
    def avg_duration_per_call(self) -> float:
        if self.invocation_count == 0:
            return 0.0
        return self.total_duration_seconds / self.invocation_count


@dataclass
class ProjectMetricsSummary:
    """Summary of all metrics for a project."""

    project_id: str
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    total_duration_seconds: float = 0.0
    total_cost: float = 0.0
    total_invocations: int = 0
    by_agent: dict[str, AgentMetricsSummary] = field(default_factory=dict)
    started_at: datetime | None = None
    completed_at: datetime | None = None

    @property
    def elapsed_time(self) -> float | None:
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at).total_seconds()
        return None


class MetricsTracker:
    """
    Tracks and reports on Quacking metrics.

    Provides utilities for:
    - Recording agent invocation metrics
    - Aggregating metrics by agent type
    - Computing cost estimates
    - Generating reports
    """

    def __init__(self, db: TrackingDatabase, project_id: str):
        """
        Initialize the metrics tracker.

        Args:
            db: Tracking database instance
            project_id: Project ID to track
        """
        self.db = db
        self.project_id = project_id

    def record(
        self,
        agent_type: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        duration_seconds: float,
        step_id: str | None = None,
    ) -> float:
        """
        Record metrics for an agent invocation.

        Args:
            agent_type: Type of agent
            model: Model used
            input_tokens: Input tokens used
            output_tokens: Output tokens generated
            duration_seconds: Duration of the call
            step_id: Optional step ID

        Returns:
            Estimated cost for this invocation
        """
        cost = self._calculate_cost(model, input_tokens, output_tokens)

        self.db.record_metrics(
            project_id=self.project_id,
            agent_type=agent_type,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            duration_seconds=duration_seconds,
            cost=cost,
            step_id=step_id,
        )

        return cost

    def _calculate_cost(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
    ) -> float:
        """Calculate cost for token usage."""
        return calculate_cost(model, input_tokens, output_tokens)

    def get_summary(self) -> ProjectMetricsSummary:
        """Get a summary of all project metrics."""
        # Get overall summary
        overall = self.db.get_project_metrics_summary(self.project_id)

        summary = ProjectMetricsSummary(
            project_id=self.project_id,
            total_input_tokens=overall.get("total_input_tokens", 0) or 0,
            total_output_tokens=overall.get("total_output_tokens", 0) or 0,
            total_duration_seconds=overall.get("total_duration", 0.0) or 0.0,
            total_cost=overall.get("total_cost", 0.0) or 0.0,
            total_invocations=overall.get("total_invocations", 0) or 0,
        )

        summary.total_tokens = summary.total_input_tokens + summary.total_output_tokens

        # Get by-agent breakdown
        by_agent = self.db.get_metrics_by_agent(self.project_id)

        for agent_data in by_agent:
            agent_type = agent_data.get("agent_type", "unknown")
            input_tokens = agent_data.get("total_input_tokens", 0) or 0
            output_tokens = agent_data.get("total_output_tokens", 0) or 0

            summary.by_agent[agent_type] = AgentMetricsSummary(
                agent_type=agent_type,
                total_input_tokens=input_tokens,
                total_output_tokens=output_tokens,
                total_tokens=input_tokens + output_tokens,
                total_duration_seconds=agent_data.get("total_duration", 0.0) or 0.0,
                total_cost=agent_data.get("total_cost", 0.0) or 0.0,
                invocation_count=agent_data.get("invocation_count", 0) or 0,
            )

        return summary

    def format_report(self, summary: ProjectMetricsSummary | None = None) -> str:
        """
        Format a human-readable metrics report.

        Args:
            summary: Optional pre-computed summary

        Returns:
            Formatted report string
        """
        if summary is None:
            summary = self.get_summary()

        lines = [
            f"# Metrics Report: {summary.project_id}",
            "",
            "## Overall",
            f"- Total Tokens: {summary.total_tokens:,}",
            f"  - Input: {summary.total_input_tokens:,}",
            f"  - Output: {summary.total_output_tokens:,}",
            f"- Total Cost: ${summary.total_cost:.4f}",
            f"- Total Duration: {summary.total_duration_seconds:.1f}s",
            f"- Total Invocations: {summary.total_invocations}",
            "",
            "## By Agent",
        ]

        for agent_type, agent_summary in sorted(summary.by_agent.items()):
            lines.extend(
                [
                    "",
                    f"### {agent_type}",
                    f"- Tokens: {agent_summary.total_tokens:,}",
                    f"- Cost: ${agent_summary.total_cost:.4f}",
                    f"- Invocations: {agent_summary.invocation_count}",
                    f"- Avg tokens/call: {agent_summary.avg_tokens_per_call:.0f}",
                    f"- Avg duration/call: {agent_summary.avg_duration_per_call:.2f}s",
                ]
            )

        return "\n".join(lines)

    def record_rate_limit(
        self,
        agent_type: str,
        model: str,
        step_id: str | None,
        wait_seconds: int,
    ) -> None:
        """Record a rate limit event for trend analysis."""
        import uuid

        self.db.record_event(
            event_id=f"rl-{uuid.uuid4().hex[:8]}",
            project_id=self.project_id,
            event_type="rate_limit",
            step_id=step_id,
            data={
                "agent_type": agent_type,
                "model": model,
                "wait_seconds": wait_seconds,
                "timestamp": datetime.now().isoformat(),
            },
        )

    def get_rate_limit_events(self) -> list[dict[str, Any]]:
        """Get all rate limit events for this project."""
        return self.db.get_project_events(
            project_id=self.project_id,
            event_type="rate_limit",
        )

    def estimate_remaining_cost(
        self,
        completed_steps: int,
        total_steps: int,
    ) -> float:
        """
        Estimate remaining cost based on current metrics.

        Args:
            completed_steps: Number of steps completed
            total_steps: Total number of steps

        Returns:
            Estimated remaining cost
        """
        if completed_steps == 0:
            return 0.0

        summary = self.get_summary()
        cost_per_step = summary.total_cost / completed_steps
        remaining_steps = total_steps - completed_steps

        return cost_per_step * remaining_steps
