"""NiceGUI-independent formatting utilities for the Quacking GUI.

These functions have no dependency on NiceGUI and can be tested
in any environment.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from quacking.gui_next.client import PendingApproval


def format_approval_label(approval: PendingApproval) -> str:
    """Build a display label for a pending approval request.

    Handles None values gracefully — phase and project_id may be None
    when the approval is created before step context is set (e.g. during planning).
    """
    agent = approval.agent_type or "Agent"
    phase = approval.phase or ""
    project = approval.project_id or ""
    parts = [agent]
    if phase:
        parts.append(phase)
    if project:
        # Display slug as title case (e.g., "my-project" -> "My Project")
        parts.append(f"({project.replace('-', ' ').title()})")
    return " - ".join(parts)


def format_cost(value: float) -> str:
    """Format a dollar cost for display.

    Examples: "$0.00", "$0.001", "$1.23", "$12.50"
    """
    if value == 0:
        return "$0.00"
    if value < 0.01:
        return f"${value:.3f}"
    return f"${value:.2f}"


def format_tokens(count: int) -> str:
    """Format a token count for display.

    Examples: "0", "500", "1.2K", "3.4M"
    """
    if count == 0:
        return "0"
    if count < 1000:
        return str(count)
    if count < 1_000_000:
        value = count / 1000
        if value == int(value):
            return f"{int(value)}K"
        return f"{value:.1f}K"
    value = count / 1_000_000
    if value == int(value):
        return f"{int(value)}M"
    return f"{value:.1f}M"


def format_duration(seconds: float) -> str:
    """Format a duration in seconds for display.

    Examples: "0s", "5s", "2m 30s", "1h 5m"
    """
    if seconds < 0:
        seconds = 0
    seconds = int(seconds)
    if seconds == 0:
        return "0s"
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    remaining_seconds = seconds % 60
    if minutes < 60:
        if remaining_seconds:
            return f"{minutes}m {remaining_seconds}s"
        return f"{minutes}m"
    hours = minutes // 60
    remaining_minutes = minutes % 60
    if remaining_minutes:
        return f"{hours}h {remaining_minutes}m"
    return f"{hours}h"
