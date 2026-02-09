"""Tests for Quacking token approval system."""

import asyncio
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

from quacking.core.approval import (
    ApprovalManager,
    ApprovalMode,
    ApprovalStatus,
    PendingRequest,
    RequestHistoryEntry,
    TokenEstimate,
    get_approval_manager,
    set_approval_manager,
)


class TestTokenEstimate:
    """Tests for TokenEstimate dataclass."""

    def test_basic_token_estimate(self):
        estimate = TokenEstimate(
            input_tokens=1000,
            cached_tokens=500,
            estimated_output_tokens=2000,
            estimated_cost=0.15,
        )

        assert estimate.input_tokens == 1000
        assert estimate.cached_tokens == 500
        assert estimate.estimated_output_tokens == 2000
        assert estimate.estimated_cost == 0.15

    def test_total_input_property(self):
        estimate = TokenEstimate(
            input_tokens=1000,
            cached_tokens=500,
        )
        assert estimate.total_input == 1500

    def test_defaults(self):
        estimate = TokenEstimate(input_tokens=1000)
        assert estimate.cached_tokens == 0
        assert estimate.estimated_output_tokens == 0
        assert estimate.estimated_cost == 0.0
        assert estimate.total_input == 1000


class TestPendingRequest:
    """Tests for PendingRequest dataclass."""

    def test_pending_request_to_dict(self):
        token_estimate = TokenEstimate(
            input_tokens=1000,
            cached_tokens=200,
            estimated_output_tokens=500,
            estimated_cost=0.10,
        )
        created_at = datetime(2024, 1, 15, 10, 30, 0)

        request = PendingRequest(
            id="test-123",
            agent_type="builder",
            step_id="step-001",
            project_id="test-project",
            phase="building",
            model="claude-opus-4-5",
            system_prompt_preview="You are a helpful...",
            user_message_preview="Implement the login...",
            full_user_message="Implement the login feature with OAuth support.",
            token_estimate=token_estimate,
            messages_count=5,
            created_at=created_at,
        )

        result = request.to_dict()

        assert result["id"] == "test-123"
        assert result["agent_type"] == "builder"
        assert result["step_id"] == "step-001"
        assert result["phase"] == "building"
        assert result["model"] == "claude-opus-4-5"
        assert result["messages_count"] == 5
        assert result["status"] == "pending"
        assert result["token_estimate"]["input_tokens"] == 1000
        assert result["token_estimate"]["total_input"] == 1200

    def test_pending_request_defaults(self):
        request = PendingRequest(
            id="test-456",
            agent_type="planning",
            step_id=None,
            project_id=None,
            phase=None,
            model="claude-sonnet-4-5",
            system_prompt_preview="System...",
            user_message_preview="User...",
            full_user_message="User message here",
            token_estimate=TokenEstimate(input_tokens=500),
            messages_count=1,
            created_at=datetime.now(),
        )

        assert request.status == ApprovalStatus.PENDING
        assert request.resolved_at is None
        assert request.resolved_by is None
        assert request.rejection_reason is None


class TestRequestHistoryEntry:
    """Tests for RequestHistoryEntry dataclass."""

    def test_history_entry_to_dict(self):
        timestamp = datetime(2024, 1, 15, 11, 0, 0)

        entry = RequestHistoryEntry(
            id="hist-001",
            agent_type="builder",
            step_id="step-001",
            phase="building",
            model="claude-opus-4-5",
            input_tokens=5000,
            output_tokens=2000,
            cache_read_tokens=3000,
            cache_write_tokens=500,
            cost=0.25,
            timestamp=timestamp,
            duration_seconds=12.5,
            success=True,
            approval_id="approval-123",
        )

        result = entry.to_dict()

        assert result["id"] == "hist-001"
        assert result["agent_type"] == "builder"
        assert result["input_tokens"] == 5000
        assert result["output_tokens"] == 2000
        assert result["cache_read_tokens"] == 3000
        assert result["cache_write_tokens"] == 500
        assert result["cost"] == 0.25
        assert result["duration_seconds"] == 12.5
        assert result["success"] is True
        assert result["error"] is None
        assert result["approval_id"] == "approval-123"

    def test_history_entry_with_error(self):
        entry = RequestHistoryEntry(
            id="hist-002",
            agent_type="builder",
            step_id="step-002",
            phase="building",
            model="claude-opus-4-5",
            input_tokens=1000,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost=0.01,
            timestamp=datetime.now(),
            duration_seconds=2.0,
            success=False,
            error="Rate limit exceeded",
        )

        result = entry.to_dict()
        assert result["success"] is False
        assert result["error"] == "Rate limit exceeded"


class TestApprovalManager:
    """Tests for ApprovalManager class."""

    def test_init_default_mode(self):
        manager = ApprovalManager()
        assert manager.mode == ApprovalMode.THRESHOLD
        assert manager.token_threshold == 10000

    def test_init_custom_mode(self):
        manager = ApprovalManager(
            mode=ApprovalMode.ALWAYS,
            token_threshold=5000,
        )
        assert manager.mode == ApprovalMode.ALWAYS
        assert manager.token_threshold == 5000

    def test_requires_approval_never_mode(self):
        manager = ApprovalManager(mode=ApprovalMode.NEVER)
        estimate = TokenEstimate(input_tokens=100000)
        assert manager.requires_approval(estimate) is False

    def test_requires_approval_always_mode(self):
        manager = ApprovalManager(mode=ApprovalMode.ALWAYS)
        estimate = TokenEstimate(input_tokens=100)
        assert manager.requires_approval(estimate) is True

    def test_requires_approval_threshold_under(self):
        manager = ApprovalManager(
            mode=ApprovalMode.THRESHOLD,
            token_threshold=10000,
        )
        estimate = TokenEstimate(input_tokens=5000)
        assert manager.requires_approval(estimate) is False

    def test_requires_approval_threshold_over(self):
        manager = ApprovalManager(
            mode=ApprovalMode.THRESHOLD,
            token_threshold=10000,
        )
        estimate = TokenEstimate(input_tokens=15000)
        assert manager.requires_approval(estimate) is True

    def test_requires_approval_threshold_exact(self):
        manager = ApprovalManager(
            mode=ApprovalMode.THRESHOLD,
            token_threshold=10000,
        )
        estimate = TokenEstimate(input_tokens=10000)
        assert manager.requires_approval(estimate) is True

    def test_requires_approval_includes_cached(self):
        manager = ApprovalManager(
            mode=ApprovalMode.THRESHOLD,
            token_threshold=10000,
        )
        # 6000 + 5000 cached = 11000 total > 10000 threshold
        estimate = TokenEstimate(input_tokens=6000, cached_tokens=5000)
        assert manager.requires_approval(estimate) is True

    def test_estimate_tokens_basic(self):
        manager = ApprovalManager()

        system_prompt = "You are a helpful assistant." * 100  # ~2700 chars
        messages = [
            {"role": "user", "content": "Hello world" * 50},  # ~550 chars
            {"role": "assistant", "content": "Hi there" * 40},  # ~320 chars
            {"role": "user", "content": "What is 2+2?" * 30},  # ~360 chars
        ]

        estimate = manager.estimate_tokens(
            system_prompt=system_prompt,
            messages=messages,
            model="claude-opus-4-5",
            max_tokens=4096,
        )

        # Total chars ~3930, so ~983 tokens estimated
        # realistic_output = min(max(estimated_input // 2, 1000), max_tokens) = 1000
        assert estimate.input_tokens > 0
        assert estimate.estimated_output_tokens == 1000
        assert estimate.estimated_cost > 0

    def test_estimate_tokens_structured_content(self):
        """Test estimation with structured content (cache format)."""
        manager = ApprovalManager()

        system_prompt = [
            {"type": "text", "text": "You are helpful." * 50},
            {"type": "text", "text": "Be concise." * 30},
        ]

        messages = [
            {"role": "user", "content": "Hello" * 100},
        ]

        estimate = manager.estimate_tokens(
            system_prompt=system_prompt,
            messages=messages,
            model="claude-opus-4-5",
            max_tokens=1000,
        )

        assert estimate.input_tokens > 0

    def test_approve_request(self):
        manager = ApprovalManager()

        # Create a pending request manually
        request = PendingRequest(
            id="req-001",
            agent_type="builder",
            step_id="step-001",
            project_id="test-project",
            phase="building",
            model="claude-opus-4-5",
            system_prompt_preview="System...",
            user_message_preview="User...",
            full_user_message="Full message",
            token_estimate=TokenEstimate(input_tokens=1000),
            messages_count=1,
            created_at=datetime.now(),
        )
        manager._pending["req-001"] = request
        manager._pending_events["req-001"] = asyncio.Event()

        # Approve it
        result = manager.approve("req-001", resolved_by="cli")

        assert result is True
        assert request.status == ApprovalStatus.APPROVED
        assert request.resolved_by == "cli"
        assert request.resolved_at is not None

    def test_approve_nonexistent(self):
        manager = ApprovalManager()
        result = manager.approve("nonexistent-id")
        assert result is False

    def test_reject_request(self):
        manager = ApprovalManager()

        request = PendingRequest(
            id="req-002",
            agent_type="builder",
            step_id="step-001",
            project_id="test-project",
            phase="building",
            model="claude-opus-4-5",
            system_prompt_preview="System...",
            user_message_preview="User...",
            full_user_message="Full message",
            token_estimate=TokenEstimate(input_tokens=1000),
            messages_count=1,
            created_at=datetime.now(),
        )
        manager._pending["req-002"] = request
        manager._pending_events["req-002"] = asyncio.Event()

        result = manager.reject("req-002", reason="Too expensive", resolved_by="gui")

        assert result is True
        assert request.status == ApprovalStatus.REJECTED
        assert request.rejection_reason == "Too expensive"
        assert request.resolved_by == "gui"
        assert manager._rejected_requests == 1

    def test_reject_nonexistent(self):
        manager = ApprovalManager()
        result = manager.reject("nonexistent-id")
        assert result is False

    def test_get_pending(self):
        manager = ApprovalManager()

        # Add some pending requests
        for i in range(3):
            request = PendingRequest(
                id=f"req-{i}",
                agent_type="builder",
                step_id=f"step-{i}",
                project_id="test-project",
                phase="building",
                model="claude-opus-4-5",
                system_prompt_preview="System...",
                user_message_preview="User...",
                full_user_message="Full message",
                token_estimate=TokenEstimate(input_tokens=1000),
                messages_count=1,
                created_at=datetime.now(),
            )
            manager._pending[f"req-{i}"] = request

        # One is already approved
        manager._pending["req-0"].status = ApprovalStatus.APPROVED

        pending = manager.get_pending()
        assert len(pending) == 2

    def test_get_pending_by_id(self):
        manager = ApprovalManager()

        request = PendingRequest(
            id="req-find",
            agent_type="builder",
            step_id="step-001",
            project_id="test-project",
            phase="building",
            model="claude-opus-4-5",
            system_prompt_preview="System...",
            user_message_preview="User...",
            full_user_message="Full message",
            token_estimate=TokenEstimate(input_tokens=1000),
            messages_count=1,
            created_at=datetime.now(),
        )
        manager._pending["req-find"] = request

        found = manager.get_pending_by_id("req-find")
        assert found is not None
        assert found.id == "req-find"

        not_found = manager.get_pending_by_id("nonexistent")
        assert not_found is None

    def test_record_completed_request(self):
        manager = ApprovalManager()

        entry = manager.record_completed_request(
            agent_type="builder",
            model="claude-opus-4-5",
            input_tokens=5000,
            output_tokens=2000,
            cache_read_tokens=1000,
            cache_write_tokens=500,
            cost=0.25,
            duration_seconds=10.5,
            success=True,
            step_id="step-001",
            phase="building",
        )

        assert entry.agent_type == "builder"
        assert entry.input_tokens == 5000
        assert manager._total_input_tokens == 5000
        assert manager._total_output_tokens == 2000
        assert manager._total_cost == 0.25
        assert manager._total_requests == 1
        assert len(manager._history) == 1

    def test_history_limit(self):
        manager = ApprovalManager()
        manager._max_history = 10

        # Add more than max history
        for i in range(15):
            manager.record_completed_request(
                agent_type="builder",
                model="claude-opus-4-5",
                input_tokens=100,
                output_tokens=50,
                cache_read_tokens=0,
                cache_write_tokens=0,
                cost=0.01,
                duration_seconds=1.0,
                success=True,
            )

        assert len(manager._history) == 10

    def test_get_history(self):
        manager = ApprovalManager()

        for i in range(5):
            manager.record_completed_request(
                agent_type="builder",
                model="claude-opus-4-5",
                input_tokens=100,
                output_tokens=50,
                cache_read_tokens=0,
                cache_write_tokens=0,
                cost=0.01,
                duration_seconds=1.0,
                success=True,
            )

        history = manager.get_history(limit=3)
        assert len(history) == 3

        history_all = manager.get_history(limit=100)
        assert len(history_all) == 5

    def test_get_stats(self):
        manager = ApprovalManager()

        # Add some requests
        for i in range(3):
            manager.record_completed_request(
                agent_type="builder",
                model="claude-opus-4-5",
                input_tokens=1000,
                output_tokens=500,
                cache_read_tokens=0,
                cache_write_tokens=0,
                cost=0.10,
                duration_seconds=2.0,
                success=True,
            )

        # Add a rejected request
        manager._rejected_requests = 1

        stats = manager.get_stats()

        assert stats["total_requests"] == 3
        assert stats["total_input_tokens"] == 3000
        assert stats["total_output_tokens"] == 1500
        assert stats["total_cost"] == pytest.approx(0.30)
        assert stats["rejected_requests"] == 1
        assert stats["history_count"] == 3

    def test_get_token_trend(self):
        manager = ApprovalManager()

        for i in range(5):
            manager.record_completed_request(
                agent_type=f"agent-{i}",
                model="claude-opus-4-5",
                input_tokens=(i + 1) * 1000,
                output_tokens=(i + 1) * 500,
                cache_read_tokens=0,
                cache_write_tokens=0,
                cost=(i + 1) * 0.05,
                duration_seconds=1.0,
                success=True,
            )

        trend = manager.get_token_trend(last_n=3)

        assert len(trend) == 3
        # Most recent first
        assert trend[0]["input_tokens"] == 5000
        assert trend[1]["input_tokens"] == 4000
        assert trend[2]["input_tokens"] == 3000


class TestApprovalManagerPersistence:
    """Tests for history persistence."""

    def test_save_and_load_history(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            history_file = Path(tmpdir) / "history.json"

            # Create manager and add history
            manager1 = ApprovalManager(history_file=history_file)
            manager1.record_completed_request(
                agent_type="builder",
                model="claude-opus-4-5",
                input_tokens=5000,
                output_tokens=2000,
                cache_read_tokens=1000,
                cache_write_tokens=500,
                cost=0.25,
                duration_seconds=10.0,
                success=True,
                step_id="step-001",
            )

            # Verify file was created
            assert history_file.exists()

            # Create new manager loading from file
            manager2 = ApprovalManager(history_file=history_file)

            assert manager2._total_requests == 1
            assert manager2._total_input_tokens == 5000
            assert manager2._total_output_tokens == 2000
            assert manager2._total_cost == pytest.approx(0.25)
            assert len(manager2._history) == 1

    def test_history_file_corruption_handling(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            history_file = Path(tmpdir) / "history.json"

            # Write corrupt data
            history_file.write_text("not valid json {{{")

            # Should not raise, just start fresh
            manager = ApprovalManager(history_file=history_file)
            assert manager._total_requests == 0
            assert len(manager._history) == 0


class TestApprovalManagerAsync:
    """Tests for async approval flow."""

    @pytest.mark.asyncio
    async def test_request_approval_approved(self):
        manager = ApprovalManager(mode=ApprovalMode.ALWAYS)

        async def approve_after_delay():
            await asyncio.sleep(0.1)
            pending = manager.get_pending()
            if pending:
                manager.approve(pending[0].id, "test")

        # Start approval task
        asyncio.create_task(approve_after_delay())

        # Request approval (no timeout - waits indefinitely)
        approved, reason = await manager.request_approval(
            agent_type="builder",
            model="claude-opus-4-5",
            system_prompt="You are helpful.",
            messages=[{"role": "user", "content": "Hello"}],
            token_estimate=TokenEstimate(input_tokens=1000),
        )

        assert approved is True
        assert reason is None

    @pytest.mark.asyncio
    async def test_request_approval_rejected(self):
        manager = ApprovalManager(mode=ApprovalMode.ALWAYS)

        async def reject_after_delay():
            await asyncio.sleep(0.1)
            pending = manager.get_pending()
            if pending:
                manager.reject(pending[0].id, "Too expensive", "test")

        asyncio.create_task(reject_after_delay())

        approved, reason = await manager.request_approval(
            agent_type="builder",
            model="claude-opus-4-5",
            system_prompt="You are helpful.",
            messages=[{"role": "user", "content": "Hello"}],
            token_estimate=TokenEstimate(input_tokens=1000),
        )

        assert approved is False
        assert reason == "Too expensive"

    @pytest.mark.asyncio
    async def test_on_approval_needed_callback(self):
        callback_received = []

        def callback(request: PendingRequest):
            callback_received.append(request)

        manager = ApprovalManager(
            mode=ApprovalMode.ALWAYS,
            on_approval_needed=callback,
        )

        async def approve_immediately():
            await asyncio.sleep(0.05)
            if manager.get_pending():
                manager.approve(manager.get_pending()[0].id, "test")

        asyncio.create_task(approve_immediately())

        await manager.request_approval(
            agent_type="builder",
            model="claude-opus-4-5",
            system_prompt="System",
            messages=[{"role": "user", "content": "Hello"}],
            token_estimate=TokenEstimate(input_tokens=1000),
        )

        assert len(callback_received) == 1
        assert callback_received[0].agent_type == "builder"


class TestGlobalApprovalManager:
    """Tests for global manager functions."""

    def test_get_set_approval_manager(self):
        # Initially None
        from quacking.core import approval

        original = approval._approval_manager

        try:
            # Clear any existing
            approval._approval_manager = None
            assert get_approval_manager() is None

            # Set one
            manager = ApprovalManager()
            set_approval_manager(manager)
            assert get_approval_manager() is manager
        finally:
            # Restore original
            approval._approval_manager = original
