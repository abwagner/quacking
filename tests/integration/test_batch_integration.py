"""
Integration tests for Batch API.

These tests verify end-to-end batch submission, polling, recovery after
daemon restart, and timeout handling with mocked Anthropic API.
"""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from quacking.core.batch_api import (
    Batch,
    BatchAPIClient,
    BatchResult,
    BatchStatus,
)

# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def batch_storage_dir():
    """Temporary directory for batch state persistence."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def mock_anthropic_batches():
    """Mock Anthropic batch API at the client level."""
    with (
        patch("quacking.core.batch_api.anthropic.Anthropic") as mock_sync_cls,
        patch("quacking.core.batch_api.anthropic.AsyncAnthropic") as mock_async_cls,
    ):
        # Setup sync client mock
        mock_sync_client = MagicMock()
        mock_sync_cls.return_value = mock_sync_client

        # Setup async client mock
        mock_async_client = MagicMock()
        mock_async_cls.return_value = mock_async_client

        # The batches interface we'll configure in tests
        yield {
            "sync": mock_sync_client.messages.batches,
            "async": mock_async_client.messages.batches,
        }


@pytest.fixture
def batch_client(mock_anthropic_batches, batch_storage_dir):
    """BatchAPIClient with mocked Anthropic API."""
    client = BatchAPIClient(
        api_key="test-key",
        storage_dir=batch_storage_dir,
    )
    return client


# =============================================================================
# Mock Response Helpers
# =============================================================================


def mock_batch_submission(api_batch_id: str):
    """Create mock batch submission response."""
    mock = MagicMock()
    mock.id = api_batch_id
    return mock


def mock_batch_status(status: str, succeeded: int = 0, errored: int = 0, processing: int = 0):
    """Create mock batch status response."""
    mock = MagicMock()
    mock.processing_status = status
    mock.request_counts = MagicMock(
        processing=processing,
        succeeded=succeeded,
        errored=errored,
    )
    return mock


def mock_batch_result(custom_id: str, success: bool = True, error: str = None):
    """Create mock batch result item."""
    mock = MagicMock()
    mock.custom_id = custom_id
    mock.result = MagicMock()
    mock.result.type = "succeeded" if success else "errored"

    if success:
        mock.result.message = MagicMock()
        mock.result.message.content = [MagicMock(text="Test response content")]
        mock.result.message.usage = MagicMock(input_tokens=100, output_tokens=50)
        mock.result.message.stop_reason = "end_turn"
    else:
        # Error needs to be a string since batch_api.py does str(result.result.error)
        mock.result.error = error or "Request failed"

    return mock


# =============================================================================
# Integration Tests
# =============================================================================


class TestBatchEndToEnd:
    """End-to-end batch submission and polling tests."""

    @pytest.mark.asyncio
    async def test_single_request_batch_lifecycle(self, batch_client, mock_anthropic_batches):
        """Single request flows through entire batch lifecycle: queue → submit → poll → results."""
        # Queue request
        batch_client.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="You are a helpful assistant.",
            messages=[{"role": "user", "content": "Hello, world!"}],
            max_tokens=100,
        )

        assert batch_client.get_pending_count() == 1

        # Setup mock: submission returns batch ID
        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission(
            "msgbatch_test123"
        )

        # Submit batch
        batch_id = await batch_client.submit_batch(
            step_id="step-001",
            phase="execute",
            agent_type="builder",
        )

        assert batch_id is not None
        assert batch_client.get_pending_count() == 0  # Requests moved to submitted batch

        # Setup mock: polling returns in_progress then ended
        mock_anthropic_batches["sync"].retrieve.side_effect = [
            mock_batch_status("in_progress", processing=1),
            mock_batch_status("ended", succeeded=1),
        ]

        # Setup mock: results
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result("req-001", success=True),
        ]

        # Poll and get results
        results = await batch_client.wait_for_results(batch_id, poll_interval=0.1)

        # Verify results
        assert "req-001" in results
        assert results["req-001"].success
        assert results["req-001"].content == "Test response content"
        assert results["req-001"].input_tokens == 100
        assert results["req-001"].output_tokens == 50

    @pytest.mark.asyncio
    async def test_multi_request_batch(self, batch_client, mock_anthropic_batches):
        """Multiple requests in single batch."""
        # Queue multiple requests
        for i in range(3):
            batch_client.add_request(
                custom_id=f"req-{i:03d}",
                model="claude-sonnet-4-5",
                system="Test system prompt",
                messages=[{"role": "user", "content": f"Message {i}"}],
                max_tokens=100,
            )

        assert batch_client.get_pending_count() == 3

        # Setup mocks
        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission("msgbatch_multi")
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status(
            "ended", succeeded=3
        )
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result(f"req-{i:03d}", success=True) for i in range(3)
        ]

        # Submit and wait
        batch_id = await batch_client.submit_batch()
        results = await batch_client.wait_for_results(batch_id, poll_interval=0.1)

        # Verify all results present
        assert len(results) == 3
        for i in range(3):
            assert f"req-{i:03d}" in results
            assert results[f"req-{i:03d}"].success


class TestBatchRecovery:
    """Tests for batch recovery after daemon restart."""

    @pytest.mark.asyncio
    async def test_pending_batch_persisted_to_disk(self, batch_storage_dir, mock_anthropic_batches):
        """Pending batch info is saved to disk after submission."""
        # Create first client, submit batch
        client1 = BatchAPIClient(api_key="test-key", storage_dir=batch_storage_dir)

        client1.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission(
            "msgbatch_persist"
        )

        batch_id = await client1.submit_batch(
            step_id="step-001",
            phase="execute",
            agent_type="builder",
        )

        # Verify pending batch saved
        pending = client1.get_pending_batches()
        assert len(pending) == 1
        assert pending[0].step_id == "step-001"
        assert pending[0].phase == "execute"

        # Verify file exists on disk
        pending_file = batch_storage_dir / "pending_batches.json"
        assert pending_file.exists()

    @pytest.mark.asyncio
    async def test_recovery_after_restart(self, batch_storage_dir, mock_anthropic_batches):
        """Pending batch is recovered after daemon restart."""
        # Client 1: Submit batch, then "crash" (don't complete polling)
        client1 = BatchAPIClient(api_key="test-key", storage_dir=batch_storage_dir)

        client1.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission(
            "msgbatch_recover"
        )

        await client1.submit_batch(
            step_id="step-001",
            phase="execute",
            agent_type="builder",
        )

        # Verify pending batch exists
        assert len(client1.get_pending_batches()) == 1

        # "Crash" - create new client instance (simulating daemon restart)
        client2 = BatchAPIClient(api_key="test-key", storage_dir=batch_storage_dir)

        # New client should load pending batches from disk
        pending = client2.get_pending_batches()
        assert len(pending) == 1
        assert pending[0].step_id == "step-001"

        # Now batch is complete on Anthropic's side
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status(
            "ended", succeeded=1
        )
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result("req-001", success=True),
        ]

        # Recover the batch
        recovered_results = await client2.recover_batch(pending[0].api_batch_id)

        # Verify recovery
        assert recovered_results is not None
        assert "req-001" in recovered_results
        assert recovered_results["req-001"].success

    @pytest.mark.asyncio
    async def test_recovery_caches_result(self, batch_storage_dir, mock_anthropic_batches):
        """Recovered results are cached for later retrieval."""
        client = BatchAPIClient(api_key="test-key", storage_dir=batch_storage_dir)

        client.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission("msgbatch_cache")

        await client.submit_batch(
            step_id="step-001",
            phase="execute",
            agent_type="builder",
        )

        # Simulate restart
        client2 = BatchAPIClient(api_key="test-key", storage_dir=batch_storage_dir)

        # Recover batch
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status(
            "ended", succeeded=1
        )
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result("req-001", success=True),
        ]

        pending = client2.get_pending_batches()
        await client2.recover_batch(pending[0].api_batch_id)

        # Cache result for step
        client2.cache_recovered_result(
            "step-001",
            "execute",
            BatchResult(
                custom_id="req-001",
                success=True,
                content="Recovered content",
                input_tokens=100,
                output_tokens=50,
            ),
        )

        # Verify cached result retrievable
        cached = client2.get_recovered_result("step-001", "execute")
        assert cached is not None
        assert cached.success
        assert cached.content == "Recovered content"


class TestBatchTimeout:
    """Tests for batch timeout handling."""

    @pytest.mark.asyncio
    async def test_timeout_raises_error(self, batch_client, mock_anthropic_batches):
        """Timeout error raised when polling exceeds limit."""
        batch_client.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission(
            "msgbatch_timeout"
        )

        batch_id = await batch_client.submit_batch(
            step_id="step-001",
            phase="execute",
            agent_type="builder",
        )

        # Mock API always returns in_progress
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status(
            "in_progress", processing=1
        )

        # Wait with short timeout (1 second, poll every 0.2s)
        with pytest.raises(TimeoutError) as exc_info:
            await batch_client.wait_for_results(batch_id, timeout=1, poll_interval=0.2)

        # Error message contains "timed out"
        assert "timed out" in str(exc_info.value).lower()

    @pytest.mark.asyncio
    async def test_timeout_preserves_pending_status(self, batch_client, mock_anthropic_batches):
        """After timeout, batch remains pending for recovery."""
        batch_client.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission(
            "msgbatch_pending"
        )

        batch_id = await batch_client.submit_batch(
            step_id="step-001",
            phase="execute",
            agent_type="builder",
        )

        # Mock always in_progress
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status(
            "in_progress", processing=1
        )

        # Timeout
        with pytest.raises(TimeoutError):
            await batch_client.wait_for_results(batch_id, timeout=0.5, poll_interval=0.1)

        # Batch should still be pending for later recovery
        pending = batch_client.get_pending_batches()
        assert len(pending) == 1
        assert pending[0].step_id == "step-001"


class TestBatchFailedRequests:
    """Tests for handling failed requests in batch."""

    @pytest.mark.asyncio
    async def test_failed_request_has_error(self, batch_client, mock_anthropic_batches):
        """Failed requests have error flag and message."""
        batch_client.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission("msgbatch_fail")

        batch_id = await batch_client.submit_batch()

        # Mock: request failed
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status("ended", errored=1)
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result("req-001", success=False, error="Rate limit exceeded"),
        ]

        results = await batch_client.wait_for_results(batch_id, poll_interval=0.1)

        assert "req-001" in results
        assert not results["req-001"].success
        assert "Rate limit" in results["req-001"].error

    @pytest.mark.asyncio
    async def test_mixed_success_and_failure(self, batch_client, mock_anthropic_batches):
        """Batch with both successful and failed requests."""
        # Add two requests
        batch_client.add_request(
            custom_id="req-success",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Good request"}],
            max_tokens=100,
        )
        batch_client.add_request(
            custom_id="req-fail",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Bad request"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission("msgbatch_mixed")

        batch_id = await batch_client.submit_batch()

        # Mock: one success, one failure
        mock_anthropic_batches["sync"].retrieve.return_value = mock_batch_status(
            "ended", succeeded=1, errored=1
        )
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result("req-success", success=True),
            mock_batch_result("req-fail", success=False, error="Content policy violation"),
        ]

        results = await batch_client.wait_for_results(batch_id, poll_interval=0.1)

        # Verify both results present with correct status
        assert results["req-success"].success
        assert results["req-success"].content == "Test response content"

        assert not results["req-fail"].success
        assert "Content policy" in results["req-fail"].error


class TestBatchPollingProgress:
    """Tests for batch polling progress tracking."""

    @pytest.mark.asyncio
    async def test_progress_callback_invoked(self, batch_client, mock_anthropic_batches):
        """Progress callback is called during polling."""
        batch_client.add_request(
            custom_id="req-001",
            model="claude-sonnet-4-5",
            system="Test",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=100,
        )

        mock_anthropic_batches["sync"].create.return_value = mock_batch_submission(
            "msgbatch_progress"
        )

        batch_id = await batch_client.submit_batch()

        # Track progress callbacks
        progress_calls = []

        def on_progress(batch: Batch):
            progress_calls.append(batch.status)

        # Mock: in_progress twice, then ended
        mock_anthropic_batches["sync"].retrieve.side_effect = [
            mock_batch_status("in_progress", processing=1),
            mock_batch_status("in_progress", processing=1),
            mock_batch_status("ended", succeeded=1),
        ]
        mock_anthropic_batches["sync"].results.return_value = [
            mock_batch_result("req-001", success=True),
        ]

        await batch_client.wait_for_results(
            batch_id,
            poll_interval=0.1,
            on_progress=on_progress,
        )

        # Verify progress was tracked
        assert len(progress_calls) >= 2
        assert BatchStatus.SUBMITTED in progress_calls or any(
            s == BatchStatus.SUBMITTED for s in progress_calls
        )
