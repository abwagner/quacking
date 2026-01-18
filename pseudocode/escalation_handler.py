"""
VDD Escalation Handler - Manages human decision points during VDD cycle.

This module provides data structures and API schemas for handling escalations
that require human intervention.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List, Literal
from enum import Enum


class EscalationType(str, Enum):
    SPEC_CONFLICT = "spec_conflict"
    SUBJECTIVE_DECISION = "subjective_decision"
    SECURITY_CONCERN = "security_concern"
    SCOPE_CHANGE = "scope_change"
    DEADLOCK = "deadlock"
    RESOURCE_LIMIT = "resource_limit"


class Urgency(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


# =============================================================================
# API SCHEMAS
# =============================================================================

@dataclass
class EscalationOption:
    """A possible resolution option for an escalation."""
    key: str  # "approve", "reject", "modify", "defer"
    label: str
    description: str
    is_default: bool  # Applied on timeout


@dataclass
class Escalation:
    """An escalation requiring human decision."""
    id: str
    type: EscalationType
    urgency: Urgency
    created_at: datetime
    step_id: str
    context: str
    options: List[EscalationOption]
    status: Literal["pending", "resolved", "timed_out"]


@dataclass
class EscalationResolution:
    """Resolution of an escalation."""
    escalation_id: str
    decision: str  # Option key
    rationale: str
    modifications: Optional[str]
    resolved_by: str  # "human" or "timeout"
    resolved_at: datetime


# =============================================================================
# DEFAULT ACTIONS (Applied on timeout)
# =============================================================================

# Each escalation type has a default action if human doesn't respond.
# The system does not timeout - it stays in its current state.
# These defaults are applied only if explicitly configured.
DEFAULT_ACTIONS = {
    EscalationType.SPEC_CONFLICT: "defer",      # Don't make spec changes without human approval
    EscalationType.SUBJECTIVE_DECISION: "defer", # Pause work on ambiguous items
    EscalationType.SECURITY_CONCERN: "reject",   # Err on side of caution for security
    EscalationType.SCOPE_CHANGE: "reject",       # Don't expand scope without approval
    EscalationType.DEADLOCK: "defer",            # Requires human intervention
    EscalationType.RESOURCE_LIMIT: "pause_project",  # Stop before exceeding budget
}


# =============================================================================
# WEBSOCKET EVENTS
# =============================================================================

# WebSocket event types for real-time GUI notifications:
#
# New escalation created:
# {
#     "event": "escalation.created",
#     "data": { "id": "ESC-001", "type": "spec_conflict", "urgency": "high" }
# }
#
# Escalation approaching timeout (if timeout configured):
# {
#     "event": "escalation.timeout_warning",
#     "data": { "id": "ESC-001", "minutes_remaining": 30 }
# }
#
# Escalation resolved:
# {
#     "event": "escalation.resolved",
#     "data": { "id": "ESC-001", "decision": "approve", "resolved_by": "human" }
# }
