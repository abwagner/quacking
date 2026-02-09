"""Tests for Batch API client."""

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from quacking.core.batch_api import (
    Batch,
    BatchAPIClient,
    BatchRequest,
    BatchResult,
    BatchStatus,
    PendingBatchInfo,
)


class TestBatchRequest:
    """Tests for BatchRequest dataclass."""

    def test_create_request(self):
        request = BatchRequest(
            custom_id="test-1",
            model="claude-sonnet-4-20250514",
            max_tokens=1000,
            system="You are a helpful assistant.",
            messages=[{"role": "user", "content": "Hello"}],
        )

        assert request.custom_id == "test-1"
        assert request.model == "claude-sonnet-4-20250514"
        assert request.max_tokens == 1000
        assert request.temperature == 0.7  # default
        assert request.metadata == {}  # default

    def test_request_with_metadata(self):
        request = BatchRequest(
            custom_id="test-2",
            model="claude-sonnet-4-20250514",
            max_tokens=2000,
            system="System prompt",
            messages=[],
            temperature=0.5,
            metadata={"agent_type": "builder"},
        )

        assert request.temperature == 0.5
        assert request.metadata == {"agent_type": "builder"}


class TestBatchResult:
    """Tests for BatchResult dataclass."""

    def test_successful_result(self):
        result = BatchResult(
            custom_id="test-1",
            success=True,
            content="Generated response",
            input_tokens=100,
            output_tokens=50,
            stop_reason="end_turn",
        )

        assert result.success is True
        assert result.content == "Generated response"
        assert result.error is None

    def test_failed_result(self):
        result = BatchResult(
            custom_id="test-2",
            success=False,
            error="Rate limit exceeded",
        )

        assert result.success is False
        assert result.content is None
        assert result.error == "Rate limit exceeded"


class TestBatchAPIClient:
    """Tests for BatchAPIClient class."""

    @pytest.fixture
    def storage_dir(self):
        """Create a temporary storage directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def client(self, storage_dir):
        """Create a BatchAPIClient with mocked Anthropic client."""
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic"),
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            client = BatchAPIClient(
                api_key="test-key",
                storage_dir=storage_dir,
            )
            yield client

    def test_add_request(self, client):
        """Test adding a request to the batch."""
        client.add_request(
            custom_id="req-1",
            model="claude-sonnet-4-20250514",
            system="System prompt",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=1000,
        )

        assert client.get_pending_count() == 1

    def test_add_multiple_requests(self, client):
        """Test adding multiple requests."""
        for i in range(5):
            client.add_request(
                custom_id=f"req-{i}",
                model="claude-sonnet-4-20250514",
                system="System prompt",
                messages=[{"role": "user", "content": f"Message {i}"}],
                max_tokens=1000,
            )

        assert client.get_pending_count() == 5

    def test_add_request_with_metadata(self, client):
        """Test adding a request with metadata."""
        client.add_request(
            custom_id="req-meta",
            model="claude-sonnet-4-20250514",
            system="System",
            messages=[],
            max_tokens=500,
            temperature=0.3,
            metadata={"step_id": "step-1"},
        )

        assert client.get_pending_count() == 1
        assert client._current_requests[0].metadata == {"step_id": "step-1"}

    def test_batch_size_limit(self, client):
        """Test that batch size limit is enforced."""
        # Add max requests
        for i in range(BatchAPIClient.MAX_REQUESTS_PER_BATCH):
            client.add_request(
                custom_id=f"req-{i}",
                model="claude-sonnet-4-20250514",
                system="System",
                messages=[],
                max_tokens=100,
            )

        # Should raise on next add
        with pytest.raises(ValueError, match="Batch full"):
            client.add_request(
                custom_id="overflow",
                model="claude-sonnet-4-20250514",
                system="System",
                messages=[],
                max_tokens=100,
            )


class TestBatchSubmission:
    """Tests for batch submission."""

    @pytest.fixture
    def storage_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def client(self, storage_dir):
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic") as mock_anthropic,
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            client = BatchAPIClient(
                api_key="test-key",
                storage_dir=storage_dir,
            )
            # Setup mock for batch creation
            mock_response = MagicMock()
            mock_response.id = "msgbatch_test123"
            client.client.messages.batches.create = MagicMock(return_value=mock_response)
            yield client

    @pytest.mark.asyncio
    async def test_submit_empty_batch_raises(self, client):
        """Test that submitting empty batch raises error."""
        with pytest.raises(ValueError, match="No requests to submit"):
            await client.submit_batch()

    @pytest.mark.asyncio
    async def test_submit_batch_success(self, client):
        """Test successful batch submission."""
        client.add_request(
            custom_id="req-1",
            model="claude-sonnet-4-20250514",
            system="System",
            messages=[{"role": "user", "content": "Hello"}],
            max_tokens=1000,
        )

        batch_id = await client.submit_batch()

        assert batch_id.startswith("batch-")
        assert batch_id in client._batches
        assert client._batches[batch_id].status == BatchStatus.SUBMITTED
        assert client._batches[batch_id].api_batch_id == "msgbatch_test123"
        # Requests should be cleared after submission
        assert client.get_pending_count() == 0

    @pytest.mark.asyncio
    async def test_submit_batch_with_step_context(self, client, storage_dir):
        """Test batch submission with step tracking for recovery."""
        client.add_request(
            custom_id="builder-step1",
            model="claude-sonnet-4-20250514",
            system="System",
            messages=[],
            max_tokens=1000,
        )

        batch_id = await client.submit_batch(
            step_id="step-1",
            phase="execute",
            agent_type="builder",
        )

        # Check pending batch was saved
        assert "msgbatch_test123" in client._pending_batches
        pending = client._pending_batches["msgbatch_test123"]
        assert pending.step_id == "step-1"
        assert pending.phase == "execute"
        assert pending.agent_type == "builder"

        # Check persisted to disk
        pending_file = storage_dir / "pending_batches.json"
        assert pending_file.exists()
        with open(pending_file) as f:
            data = json.load(f)
        assert "msgbatch_test123" in data


class TestBatchPersistence:
    """Tests for batch persistence to disk."""

    @pytest.fixture
    def storage_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_save_and_load_batch(self, storage_dir):
        """Test saving and loading batch state."""
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic"),
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            # Create client and save a batch
            client1 = BatchAPIClient(api_key="test-key", storage_dir=storage_dir)

            batch = Batch(
                batch_id="batch-test123",
                api_batch_id="msgbatch_abc",
                status=BatchStatus.COMPLETED,
                requests=[],
                results={
                    "req-1": BatchResult(
                        custom_id="req-1",
                        success=True,
                        content="Response content",
                        input_tokens=100,
                        output_tokens=50,
                    )
                },
            )
            client1._batches["batch-test123"] = batch
            client1._save_batch(batch)

            # Create new client and verify batch loads
            client2 = BatchAPIClient(api_key="test-key", storage_dir=storage_dir)

            assert "batch-test123" in client2._batches
            loaded = client2._batches["batch-test123"]
            assert loaded.api_batch_id == "msgbatch_abc"
            assert loaded.status == BatchStatus.COMPLETED
            assert "req-1" in loaded.results
            assert loaded.results["req-1"].content == "Response content"

    def test_save_and_load_pending_batches(self, storage_dir):
        """Test saving and loading pending batch info."""
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic"),
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            # Create client and save pending batch
            client1 = BatchAPIClient(api_key="test-key", storage_dir=storage_dir)

            pending = PendingBatchInfo(
                api_batch_id="msgbatch_pending",
                batch_id="batch-pending",
                step_id="step-5",
                phase="review",
                agent_type="reviewer",
                custom_id="adv-1",
            )
            client1._pending_batches["msgbatch_pending"] = pending
            client1._save_pending_batch(pending)

            # Create new client and verify pending loads
            client2 = BatchAPIClient(api_key="test-key", storage_dir=storage_dir)

            assert "msgbatch_pending" in client2._pending_batches
            loaded = client2._pending_batches["msgbatch_pending"]
            assert loaded.step_id == "step-5"
            assert loaded.phase == "review"
            assert loaded.agent_type == "reviewer"


class TestPendingBatchManagement:
    """Tests for pending batch tracking and recovery."""

    @pytest.fixture
    def storage_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def client(self, storage_dir):
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic"),
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            yield BatchAPIClient(api_key="test-key", storage_dir=storage_dir)

    def test_get_pending_batches(self, client):
        """Test getting all pending batches."""
        # Add some pending batches
        for i in range(3):
            pending = PendingBatchInfo(
                api_batch_id=f"msgbatch_{i}",
                batch_id=f"batch-{i}",
                step_id=f"step-{i}",
                phase="execute",
                agent_type="builder",
                custom_id=f"req-{i}",
            )
            client._pending_batches[f"msgbatch_{i}"] = pending

        pending_list = client.get_pending_batches()
        assert len(pending_list) == 3

    def test_get_pending_batch_for_step(self, client):
        """Test finding pending batch by step ID."""
        pending = PendingBatchInfo(
            api_batch_id="msgbatch_target",
            batch_id="batch-target",
            step_id="target-step",
            phase="analyze",
            agent_type="planner",
            custom_id="plan-1",
        )
        client._pending_batches["msgbatch_target"] = pending

        found = client.get_pending_batch_for_step("target-step")
        assert found is not None
        assert found.api_batch_id == "msgbatch_target"

        not_found = client.get_pending_batch_for_step("nonexistent")
        assert not_found is None

    def test_clear_pending_batch(self, client, storage_dir):
        """Test clearing a pending batch."""
        # Add pending batch
        pending = PendingBatchInfo(
            api_batch_id="msgbatch_clear",
            batch_id="batch-clear",
            step_id="step-clear",
            phase="execute",
            agent_type="builder",
            custom_id="req-clear",
        )
        client._pending_batches["msgbatch_clear"] = pending
        client._save_pending_batch(pending)

        # Clear it
        client.clear_pending_batch("msgbatch_clear")

        assert "msgbatch_clear" not in client._pending_batches

        # Check disk
        pending_file = storage_dir / "pending_batches.json"
        with open(pending_file) as f:
            data = json.load(f)
        assert "msgbatch_clear" not in data


class TestRecoveredResultCache:
    """Tests for recovered result caching."""

    @pytest.fixture
    def client(self):
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic"),
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            yield BatchAPIClient(api_key="test-key")

    def test_cache_and_get_recovered_result(self, client):
        """Test caching and retrieving recovered results."""
        result = BatchResult(
            custom_id="recovered-1",
            success=True,
            content="Recovered content",
            input_tokens=200,
            output_tokens=100,
        )

        client.cache_recovered_result("step-1", "execute", result)

        retrieved = client.get_recovered_result("step-1", "execute")
        assert retrieved is not None
        assert retrieved.content == "Recovered content"

    def test_get_nonexistent_recovered_result(self, client):
        """Test getting non-existent recovered result returns None."""
        result = client.get_recovered_result("nonexistent", "phase")
        assert result is None

    def test_get_recovered_result_with_none_params(self, client):
        """Test that None params return None."""
        assert client.get_recovered_result(None, "phase") is None
        assert client.get_recovered_result("step", None) is None

    def test_clear_recovered_result(self, client):
        """Test clearing a recovered result."""
        result = BatchResult(
            custom_id="to-clear",
            success=True,
            content="Will be cleared",
        )
        client.cache_recovered_result("step-clear", "phase", result)

        # Verify it exists
        assert client.get_recovered_result("step-clear", "phase") is not None

        # Clear it
        client.clear_recovered_result("step-clear", "phase")

        # Verify it's gone
        assert client.get_recovered_result("step-clear", "phase") is None


class TestBatchStatusPolling:
    """Tests for batch status polling."""

    @pytest.fixture
    def storage_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def client(self, storage_dir):
        with (
            patch("quacking.core.batch_api.anthropic.Anthropic") as mock_anthropic,
            patch("quacking.core.batch_api.anthropic.AsyncAnthropic"),
        ):
            client = BatchAPIClient(api_key="test-key", storage_dir=storage_dir)
            yield client

    @pytest.mark.asyncio
    async def test_get_batch_status_unknown_batch(self, client):
        """Test getting status of unknown batch raises error."""
        with pytest.raises(ValueError, match="Unknown batch"):
            await client.get_batch_status("nonexistent-batch")

    @pytest.mark.asyncio
    async def test_get_batch_status_pending(self, client):
        """Test getting status of pending batch."""
        batch = Batch(
            batch_id="batch-pending",
            status=BatchStatus.PENDING,
            requests=[],
        )
        client._batches["batch-pending"] = batch

        result = await client.get_batch_status("batch-pending")
        assert result.status == BatchStatus.PENDING
