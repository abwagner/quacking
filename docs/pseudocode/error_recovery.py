"""
VDD Error Recovery - Retry policies and checkpoint management.

This module provides error handling, retry logic, and checkpoint/restore
capabilities for the VDD orchestrator.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Tuple, Type, List, Callable, Optional
import asyncio


# =============================================================================
# RETRY POLICY
# =============================================================================

class APITimeoutError(Exception):
    """LLM API request timed out."""
    pass


class RateLimitError(Exception):
    """LLM API rate limit exceeded."""
    pass


class MaxRetriesExceeded(Exception):
    """Maximum retry attempts exceeded."""
    def __init__(self, last_exception: Exception):
        self.last_exception = last_exception
        super().__init__(f"Max retries exceeded. Last error: {last_exception}")


@dataclass
class RetryPolicy:
    """Configuration for automatic retry behavior."""
    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    exponential_base: float = 2.0
    retryable_exceptions: Tuple[Type[Exception], ...] = (
        APITimeoutError,
        RateLimitError,
        ConnectionError,
    )


async def with_retry(func: Callable, policy: RetryPolicy):
    """Execute function with retry logic."""
    last_exception = None
    for attempt in range(policy.max_attempts):
        try:
            return await func()
        except policy.retryable_exceptions as e:
            last_exception = e
            delay = min(
                policy.base_delay_seconds * (policy.exponential_base ** attempt),
                policy.max_delay_seconds
            )
            await asyncio.sleep(delay)
    raise MaxRetriesExceeded(last_exception)


# =============================================================================
# CHECKPOINT SYSTEM
# =============================================================================

@dataclass
class Checkpoint:
    """Snapshot of orchestrator state for recovery."""
    id: str
    created_at: datetime
    project_id: str

    # State snapshots
    build_queue_state: List["BuildQueueItem"]
    review_queue_state: List["ReviewQueueItem"]
    scheduler_state: "SchedulerState"

    # Document hashes for integrity verification
    canonical_spec_hash: str
    builder_spec_hash: str

    # Git state
    project_repo_head: str
    orchestrator_repo_head: str

    # History DAG reference
    history_dag_head: str

    # Milestone marker (for retention policy)
    is_milestone: bool = False


# Checkpoint triggers:
# | Event                    | Checkpoint Created |
# |--------------------------|-------------------|
# | Step committed           | Yes               |
# | Step reviewed            | Yes               |
# | Escalation resolved      | Yes               |
# | Before risky operation   | Yes               |
# | Periodic (configurable)  | Every N minutes   |


# Placeholder types for dataclass fields
class BuildQueueItem:
    pass

class ReviewQueueItem:
    pass

class SchedulerState:
    pass
