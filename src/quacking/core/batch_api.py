"""
Batch API client for Anthropic's Message Batches API.

Provides 50% cost savings by submitting requests in batches
and polling for results asynchronously.

See: https://docs.anthropic.com/en/docs/build-with-claude/batch-processing
"""

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

import anthropic

from quacking.core.logging import get_logger

logger = get_logger(__name__)


class BatchStatus(str, Enum):
    """Status of a batch."""

    PENDING = "pending"  # Not yet submitted
    SUBMITTED = "submitted"  # Submitted to API, processing
    COMPLETED = "completed"  # All requests completed
    FAILED = "failed"  # Batch failed
    EXPIRED = "expired"  # Batch expired (24h limit)


@dataclass
class BatchRequest:
    """A single request in a batch."""

    custom_id: str
    model: str
    max_tokens: int
    system: str
    messages: list[dict[str, Any]]
    temperature: float = 0.7
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class BatchResult:
    """Result of a single request in a batch."""

    custom_id: str
    success: bool
    content: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    stop_reason: str | None = None


@dataclass
class Batch:
    """A batch of requests."""

    batch_id: str
    status: BatchStatus
    requests: list[BatchRequest]
    results: dict[str, BatchResult] = field(default_factory=dict)
    api_batch_id: str | None = None  # Anthropic's batch ID
    created_at: datetime = field(default_factory=datetime.now)
    completed_at: datetime | None = None
    error: str | None = None


@dataclass
class PendingBatchInfo:
    """
    Information about a pending batch for recovery purposes.

    Stored when a batch is submitted so it can be recovered if the daemon
    restarts before the batch completes.
    """

    api_batch_id: str  # Anthropic's batch ID (e.g., 'msgbatch_...')
    batch_id: str  # Our internal batch ID
    step_id: str  # The step this batch is for
    phase: str  # Phase: 'analyze', 'execute', 'review', etc.
    agent_type: str  # Agent that submitted: 'builder', 'planner', 'reviewer'
    custom_id: str  # The custom_id used in the request
    submitted_at: datetime = field(default_factory=datetime.now)


class BatchAPIClient:
    """
    Client for Anthropic's Message Batches API.

    Batches requests and submits them for async processing at 50% discount.

    Usage:
        client = BatchAPIClient(api_key)

        # Add requests to batch
        client.add_request(
            custom_id="planning-1",
            model="claude-sonnet-4-5-20250929",
            system="You are a planning agent...",
            messages=[{"role": "user", "content": "Plan this..."}],
            max_tokens=16000,
        )

        # Submit batch
        batch_id = await client.submit_batch()

        # Poll for results
        results = await client.wait_for_results(batch_id)
    """

    # Batch limits
    MAX_REQUESTS_PER_BATCH = 10000
    BATCH_EXPIRY_HOURS = 24

    def __init__(
        self,
        api_key: str | None = None,
        storage_dir: Path | None = None,
    ):
        """
        Initialize the batch API client.

        Args:
            api_key: Anthropic API key (or from environment)
            storage_dir: Directory to store batch state for recovery
        """
        self.client = anthropic.Anthropic(api_key=api_key)
        self.async_client = anthropic.AsyncAnthropic(api_key=api_key)
        self.storage_dir = storage_dir

        # Current batch being built
        self._current_requests: list[BatchRequest] = []

        # Active batches
        self._batches: dict[str, Batch] = {}

        # Pending batch tracking for recovery
        self._pending_batches: dict[str, PendingBatchInfo] = {}

        # Recovered results cache: (step_id, phase) -> BatchResult
        # Used to avoid re-running batches that completed while daemon was down
        self._recovered_results: dict[tuple[str, str], BatchResult] = {}

        # Load any persisted batches and pending info
        if storage_dir:
            self._load_batches()
            self._load_pending_batches()

    def add_request(
        self,
        custom_id: str,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        temperature: float = 0.7,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """
        Add a request to the current batch.

        Args:
            custom_id: Unique identifier for this request (for matching results)
            model: Model to use
            system: System prompt
            messages: Conversation messages
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            metadata: Optional metadata to store with request
        """
        if len(self._current_requests) >= self.MAX_REQUESTS_PER_BATCH:
            raise ValueError(f"Batch full (max {self.MAX_REQUESTS_PER_BATCH} requests)")

        request = BatchRequest(
            custom_id=custom_id,
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            temperature=temperature,
            metadata=metadata or {},
        )
        self._current_requests.append(request)

    def get_pending_count(self) -> int:
        """Get the number of requests pending in the current batch."""
        return len(self._current_requests)

    async def submit_batch(
        self,
        step_id: str | None = None,
        phase: str | None = None,
        agent_type: str | None = None,
    ) -> str:
        """
        Submit the current batch of requests.

        Args:
            step_id: Optional step ID for recovery tracking
            phase: Optional phase name ('analyze', 'execute', 'review')
            agent_type: Optional agent type ('builder', 'planner', 'reviewer')

        Returns:
            Batch ID for tracking
        """
        if not self._current_requests:
            raise ValueError("No requests to submit")

        batch_id = f"batch-{uuid4().hex[:12]}"

        # Create batch object
        batch = Batch(
            batch_id=batch_id,
            status=BatchStatus.PENDING,
            requests=self._current_requests.copy(),
        )

        # Format requests for Anthropic API
        api_requests: list[dict[str, Any]] = []
        for req in self._current_requests:
            api_requests.append(
                {
                    "custom_id": req.custom_id,
                    "params": {
                        "model": req.model,
                        "max_tokens": req.max_tokens,
                        "temperature": req.temperature,
                        "system": req.system,
                        "messages": req.messages,
                    },
                }
            )

        # Get custom_id from first request for tracking
        custom_id = self._current_requests[0].custom_id if self._current_requests else ""

        try:
            # Submit to Anthropic Message Batches API
            # Note: batches is under client.messages.batches
            response = self.client.messages.batches.create(requests=api_requests)  # type: ignore[arg-type]

            batch.api_batch_id = response.id
            batch.status = BatchStatus.SUBMITTED

            # Track pending batch for recovery if step context provided
            if step_id and phase and agent_type:
                pending_info = PendingBatchInfo(
                    api_batch_id=response.id,
                    batch_id=batch_id,
                    step_id=step_id,
                    phase=phase,
                    agent_type=agent_type,
                    custom_id=custom_id,
                )
                self._pending_batches[response.id] = pending_info
                self._save_pending_batch(pending_info)

        except Exception as e:
            batch.status = BatchStatus.FAILED
            batch.error = str(e)
            raise

        finally:
            # Store batch and clear current requests
            self._batches[batch_id] = batch
            self._current_requests = []

            # Persist if storage configured
            if self.storage_dir:
                self._save_batch(batch)

        return batch_id

    async def get_batch_status(self, batch_id: str) -> Batch:
        """
        Get the current status of a batch.

        Args:
            batch_id: The batch ID returned from submit_batch

        Returns:
            Batch object with current status
        """
        batch = self._batches.get(batch_id)
        if not batch:
            raise ValueError(f"Unknown batch: {batch_id}")

        if batch.status not in [BatchStatus.SUBMITTED]:
            return batch

        # Poll Anthropic API for status
        if batch.api_batch_id is None:
            return batch

        try:
            response = self.client.messages.batches.retrieve(batch.api_batch_id)

            if response.processing_status == "ended":
                # Batch completed - fetch results
                await self._fetch_results(batch)
                batch.status = BatchStatus.COMPLETED
                batch.completed_at = datetime.now()

            # Note: processing_status is one of "in_progress", "canceling", or "ended"
            # Individual request failures are in results, not batch status

        except Exception:
            # Don't fail on status check errors
            pass

        return batch

    async def wait_for_results(
        self,
        batch_id: str,
        poll_interval: float = 30.0,
        timeout: float = 86400.0,  # 24 hours (Anthropic batch limit)
        on_progress: Callable[[Batch], None] | None = None,
    ) -> dict[str, BatchResult]:
        """
        Wait for batch to complete and return results.

        Args:
            batch_id: The batch ID
            poll_interval: Seconds between status checks
            timeout: Maximum seconds to wait
            on_progress: Optional callback for progress updates

        Returns:
            Dict mapping custom_id to BatchResult
        """
        start_time = time.time()

        while True:
            batch = await self.get_batch_status(batch_id)

            if on_progress:
                on_progress(batch)

            if batch.status == BatchStatus.COMPLETED:
                return batch.results

            if batch.status in [BatchStatus.FAILED, BatchStatus.EXPIRED]:
                raise Exception(f"Batch {batch_id} {batch.status.value}: {batch.error}")

            # Check timeout
            elapsed = time.time() - start_time
            if elapsed > timeout:
                raise TimeoutError(f"Batch {batch_id} timed out after {timeout}s")

            # Wait before next poll
            await asyncio.sleep(poll_interval)

    async def _fetch_results(self, batch: Batch) -> None:
        """Fetch results for a completed batch."""
        if batch.api_batch_id is None:
            raise ValueError("Cannot fetch results: batch has no API batch ID")

        try:
            # Stream results from the API
            results_stream = self.client.messages.batches.results(batch.api_batch_id)

            for result in results_stream:
                custom_id = result.custom_id

                if result.result.type == "succeeded":
                    message = result.result.message
                    content = ""
                    for block in message.content:
                        if hasattr(block, "text"):
                            content += block.text

                    batch.results[custom_id] = BatchResult(
                        custom_id=custom_id,
                        success=True,
                        content=content,
                        input_tokens=message.usage.input_tokens,
                        output_tokens=message.usage.output_tokens,
                        stop_reason=message.stop_reason,
                    )
                else:
                    batch.results[custom_id] = BatchResult(
                        custom_id=custom_id,
                        success=False,
                        error=str(result.result.error)
                        if hasattr(result.result, "error")
                        else "Unknown error",
                    )

        except Exception as e:
            batch.error = f"Failed to fetch results: {e}"
            raise

    def _save_batch(self, batch: Batch) -> None:
        """Persist batch state to disk."""
        if not self.storage_dir:
            return

        self.storage_dir.mkdir(parents=True, exist_ok=True)
        batch_file = self.storage_dir / f"{batch.batch_id}.json"

        data = {
            "batch_id": batch.batch_id,
            "api_batch_id": batch.api_batch_id,
            "status": batch.status.value,
            "created_at": batch.created_at.isoformat(),
            "completed_at": batch.completed_at.isoformat() if batch.completed_at else None,
            "error": batch.error,
            "requests": [
                {
                    "custom_id": r.custom_id,
                    "model": r.model,
                    "max_tokens": r.max_tokens,
                    "temperature": r.temperature,
                    "metadata": r.metadata,
                }
                for r in batch.requests
            ],
            "results": {
                k: {
                    "custom_id": v.custom_id,
                    "success": v.success,
                    "content": v.content,
                    "input_tokens": v.input_tokens,
                    "output_tokens": v.output_tokens,
                    "error": v.error,
                }
                for k, v in batch.results.items()
            },
        }

        with open(batch_file, "w") as f:
            json.dump(data, f, indent=2)

    def _load_batches(self) -> None:
        """Load persisted batches from disk."""
        if not self.storage_dir or not self.storage_dir.exists():
            return

        for batch_file in self.storage_dir.glob("batch-*.json"):
            try:
                with open(batch_file) as f:
                    data = json.load(f)

                batch = Batch(
                    batch_id=data["batch_id"],
                    api_batch_id=data.get("api_batch_id"),
                    status=BatchStatus(data["status"]),
                    requests=[],  # Don't reload full requests
                    created_at=datetime.fromisoformat(data["created_at"]),
                    completed_at=datetime.fromisoformat(data["completed_at"])
                    if data.get("completed_at")
                    else None,
                    error=data.get("error"),
                )

                # Reload results
                for k, v in data.get("results", {}).items():
                    batch.results[k] = BatchResult(
                        custom_id=v["custom_id"],
                        success=v["success"],
                        content=v.get("content"),
                        input_tokens=v.get("input_tokens", 0),
                        output_tokens=v.get("output_tokens", 0),
                        error=v.get("error"),
                    )

                self._batches[batch.batch_id] = batch

            except Exception:
                # Skip corrupted batch files
                pass

    async def recover_batch(self, api_batch_id: str) -> dict[str, BatchResult] | None:
        """
        Recover results from an Anthropic batch by its API batch ID.

        Use this to retrieve results when the daemon was offline when a batch completed,
        or to check on a batch that may have finished.

        Args:
            api_batch_id: The Anthropic batch ID (e.g., 'msgbatch_...')

        Returns:
            Dict of results if batch is complete, None if still processing

        Raises:
            Exception if batch failed or expired
        """
        try:
            # Get batch status from Anthropic
            response = self.client.messages.batches.retrieve(api_batch_id)

            if response.processing_status == "in_progress":
                logger.info("batch_recovery_in_progress", api_batch_id=api_batch_id)
                return None

            if response.processing_status == "ended":
                # Fetch results
                logger.info("batch_recovery_complete", api_batch_id=api_batch_id)
                results: dict[str, BatchResult] = {}

                results_stream = self.client.messages.batches.results(api_batch_id)
                for result in results_stream:
                    custom_id = result.custom_id

                    if result.result.type == "succeeded":
                        message = result.result.message
                        content = ""
                        for block in message.content:
                            if hasattr(block, "text"):
                                content += block.text

                        results[custom_id] = BatchResult(
                            custom_id=custom_id,
                            success=True,
                            content=content,
                            input_tokens=message.usage.input_tokens,
                            output_tokens=message.usage.output_tokens,
                            stop_reason=message.stop_reason,
                        )
                    else:
                        results[custom_id] = BatchResult(
                            custom_id=custom_id,
                            success=False,
                            error=str(result.result.error)
                            if hasattr(result.result, "error")
                            else "Unknown error",
                        )

                return results

            # Handle failed/cancelled/expired status
            raise Exception(f"Batch {api_batch_id} status: {response.processing_status}")

        except anthropic.NotFoundError:
            raise Exception(f"Batch {api_batch_id} not found (may have expired)")

    def list_api_batches(self, limit: int = 20) -> list[dict[str, Any]]:
        """
        List recent batches from the Anthropic API.

        Useful for finding batches that may have completed while the daemon was offline.

        Args:
            limit: Maximum number of batches to retrieve

        Returns:
            List of batch info dicts with id, status, created_at, etc.
        """
        batches = []
        for batch in self.client.messages.batches.list(limit=limit):
            batches.append(
                {
                    "id": batch.id,
                    "processing_status": batch.processing_status,
                    "created_at": batch.created_at.isoformat() if batch.created_at else None,
                    "ended_at": batch.ended_at.isoformat() if batch.ended_at else None,
                    "request_counts": {
                        "processing": batch.request_counts.processing,
                        "succeeded": batch.request_counts.succeeded,
                        "errored": batch.request_counts.errored,
                        "canceled": batch.request_counts.canceled,
                        "expired": batch.request_counts.expired,
                    }
                    if batch.request_counts
                    else None,
                }
            )
        return batches

    # =========================================================================
    # PENDING BATCH TRACKING FOR RECOVERY
    # =========================================================================

    def _save_pending_batch(self, info: PendingBatchInfo) -> None:
        """Persist pending batch info to disk."""
        if not self.storage_dir:
            return

        self.storage_dir.mkdir(parents=True, exist_ok=True)
        pending_file = self.storage_dir / "pending_batches.json"

        # Load existing pending batches
        pending_data = {}
        if pending_file.exists():
            try:
                with open(pending_file) as f:
                    pending_data = json.load(f)
            except Exception:
                pending_data = {}

        # Add/update this batch
        pending_data[info.api_batch_id] = {
            "api_batch_id": info.api_batch_id,
            "batch_id": info.batch_id,
            "step_id": info.step_id,
            "phase": info.phase,
            "agent_type": info.agent_type,
            "custom_id": info.custom_id,
            "submitted_at": info.submitted_at.isoformat(),
        }

        with open(pending_file, "w") as f:
            json.dump(pending_data, f, indent=2)

    def _load_pending_batches(self) -> None:
        """Load pending batch info from disk."""
        if not self.storage_dir:
            return

        pending_file = self.storage_dir / "pending_batches.json"
        if not pending_file.exists():
            return

        try:
            with open(pending_file) as f:
                pending_data = json.load(f)

            for api_batch_id, data in pending_data.items():
                self._pending_batches[api_batch_id] = PendingBatchInfo(
                    api_batch_id=data["api_batch_id"],
                    batch_id=data["batch_id"],
                    step_id=data["step_id"],
                    phase=data["phase"],
                    agent_type=data["agent_type"],
                    custom_id=data["custom_id"],
                    submitted_at=datetime.fromisoformat(data["submitted_at"]),
                )
        except Exception:
            # Skip corrupted pending file
            pass

    def clear_pending_batch(self, api_batch_id: str) -> None:
        """
        Clear a pending batch after it has been recovered or completed.

        Args:
            api_batch_id: The Anthropic batch ID to clear
        """
        # Remove from memory
        self._pending_batches.pop(api_batch_id, None)

        # Remove from disk
        if not self.storage_dir:
            return

        pending_file = self.storage_dir / "pending_batches.json"
        if not pending_file.exists():
            return

        try:
            with open(pending_file) as f:
                pending_data = json.load(f)

            pending_data.pop(api_batch_id, None)

            with open(pending_file, "w") as f:
                json.dump(pending_data, f, indent=2)
        except Exception:
            pass

    def get_pending_batches(self) -> list[PendingBatchInfo]:
        """
        Get all pending batches that may need recovery.

        Returns:
            List of PendingBatchInfo for batches that haven't been completed
        """
        return list(self._pending_batches.values())

    def get_pending_batch_for_step(self, step_id: str) -> PendingBatchInfo | None:
        """
        Get pending batch info for a specific step.

        Args:
            step_id: The step ID to look up

        Returns:
            PendingBatchInfo if there's a pending batch for this step, None otherwise
        """
        for info in self._pending_batches.values():
            if info.step_id == step_id:
                return info
        return None

    def cache_recovered_result(
        self,
        step_id: str,
        phase: str,
        result: BatchResult,
    ) -> None:
        """
        Cache a recovered batch result for later use.

        When a batch completes while the daemon is down, we recover the result
        and cache it here so the step doesn't need to be re-run.

        Args:
            step_id: The step this result is for
            phase: The phase ('analyze', 'execute', etc.)
            result: The recovered BatchResult
        """
        key = (step_id, phase)
        self._recovered_results[key] = result
        logger.info("batch_result_cached", step_id=step_id, phase=phase)

    def get_recovered_result(
        self,
        step_id: str | None,
        phase: str | None,
    ) -> BatchResult | None:
        """
        Get a cached recovered result if available.

        Args:
            step_id: The step ID
            phase: The phase name

        Returns:
            BatchResult if we have a cached result, None otherwise
        """
        if not step_id or not phase:
            return None
        key = (step_id, phase)
        return self._recovered_results.get(key)

    def clear_recovered_result(self, step_id: str, phase: str) -> None:
        """Clear a cached recovered result after it's been used."""
        key = (step_id, phase)
        self._recovered_results.pop(key, None)
