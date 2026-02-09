"""Tests for WAL persistence system."""

import json
import tempfile
from pathlib import Path

import pytest

from quacking.core.persistence import (
    PersistentOrchestrator,
    WALEntry,
    WriteAheadLog,
)


class TestWALEntry:
    """Tests for WALEntry dataclass."""

    def test_create_entry(self):
        entry = WALEntry(
            id="op-123",
            operation="builder_step_start",
            data={"step_id": "step-1"},
            status="pending",
            timestamp="2026-01-21T10:00:00",
        )

        assert entry.id == "op-123"
        assert entry.operation == "builder_step_start"
        assert entry.status == "pending"
        assert entry.agent_state is None
        assert entry.result is None

    def test_entry_with_agent_state(self):
        entry = WALEntry(
            id="op-456",
            operation="builder_step_start",
            data={},
            status="pending",
            timestamp="2026-01-21T10:00:00",
            agent_state={"conversation": [{"role": "user", "content": "Hello"}]},
        )

        assert entry.agent_state is not None
        assert entry.agent_state["conversation"][0]["role"] == "user"

    def test_entry_to_json(self):
        entry = WALEntry(
            id="op-789",
            operation="test_op",
            data={"key": "value"},
            status="pending",
            timestamp="2026-01-21T10:00:00",
        )

        json_str = entry.to_json()
        data = json.loads(json_str)

        assert data["id"] == "op-789"
        assert data["operation"] == "test_op"
        assert data["data"]["key"] == "value"

    def test_entry_from_json(self):
        json_str = '{"id": "op-abc", "operation": "test", "data": {}, "status": "complete", "timestamp": "2026-01-21T12:00:00", "agent_state": null, "result": {"success": true}}'

        entry = WALEntry.from_json(json_str)

        assert entry.id == "op-abc"
        assert entry.status == "complete"
        assert entry.result == {"success": True}

    def test_entry_json_roundtrip(self):
        original = WALEntry(
            id="roundtrip",
            operation="test_operation",
            data={"nested": {"value": 123}},
            status="pending",
            timestamp="2026-01-21T15:30:00",
            agent_state={"messages": []},
        )

        json_str = original.to_json()
        restored = WALEntry.from_json(json_str)

        assert restored.id == original.id
        assert restored.operation == original.operation
        assert restored.data == original.data
        assert restored.status == original.status
        assert restored.agent_state == original.agent_state


class TestWriteAheadLog:
    """Tests for WriteAheadLog class."""

    @pytest.fixture
    def wal_dir(self):
        """Create a temporary directory for WAL."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def wal(self, wal_dir):
        """Create a WriteAheadLog instance."""
        return WriteAheadLog(wal_dir / "wal.jsonl")

    def test_init_creates_file(self, wal_dir):
        """Test that WAL file is created on init."""
        wal_path = wal_dir / "wal.jsonl"
        assert not wal_path.exists()

        wal = WriteAheadLog(wal_path)

        assert wal_path.exists()

    def test_init_creates_parent_dirs(self, wal_dir):
        """Test that parent directories are created."""
        wal_path = wal_dir / "nested" / "deep" / "wal.jsonl"

        wal = WriteAheadLog(wal_path)

        assert wal_path.exists()
        assert wal_path.parent.exists()

    def test_begin_operation(self, wal):
        """Test starting an operation."""
        op_id = wal.begin_operation(
            operation="test_op",
            data={"key": "value"},
        )

        assert op_id is not None
        assert len(op_id) == 8  # UUID hex[:8]

        # Verify entry was written
        entry = wal.get_operation(op_id)
        assert entry is not None
        assert entry.operation == "test_op"
        assert entry.status == "pending"

    def test_begin_operation_with_agent_state(self, wal):
        """Test starting operation with agent state."""
        agent_state = {
            "conversation": [
                {"role": "user", "content": "Build feature X"},
                {"role": "assistant", "content": "I will build feature X"},
            ]
        }

        op_id = wal.begin_operation(
            operation="builder_step",
            data={"step_id": "step-1"},
            agent_state=agent_state,
        )

        entry = wal.get_operation(op_id)
        assert entry.agent_state == agent_state

    def test_complete_operation(self, wal):
        """Test completing an operation."""
        op_id = wal.begin_operation("test_op", {})

        wal.complete_operation(op_id, result={"files_changed": 3})

        entry = wal.get_operation(op_id)
        assert entry.status == "complete"
        assert entry.result == {"files_changed": 3}

    def test_fail_operation(self, wal):
        """Test marking operation as failed."""
        op_id = wal.begin_operation("test_op", {})

        wal.fail_operation(op_id, "Connection timeout")

        entry = wal.get_operation(op_id)
        assert entry.status == "failed"
        assert entry.result == {"error": "Connection timeout"}

    def test_get_pending_operations(self, wal):
        """Test getting pending operations."""
        # Create mix of operations
        op1 = wal.begin_operation("op1", {})
        op2 = wal.begin_operation("op2", {})
        op3 = wal.begin_operation("op3", {})

        # Complete one, fail one
        wal.complete_operation(op1)
        wal.fail_operation(op2, "error")

        # Only op3 should be pending
        pending = wal.get_pending_operations()
        assert len(pending) == 1
        assert pending[0].id == op3

    def test_get_pending_operations_empty(self, wal):
        """Test getting pending operations when none exist."""
        pending = wal.get_pending_operations()
        assert pending == []

    def test_get_operation_not_found(self, wal):
        """Test getting non-existent operation."""
        entry = wal.get_operation("nonexistent")
        assert entry is None

    def test_list_entries(self, wal):
        """Test listing recent entries."""
        # Create some operations
        for i in range(5):
            op_id = wal.begin_operation(f"op-{i}", {"index": i})
            if i % 2 == 0:
                wal.complete_operation(op_id)

        entries = wal.list_entries(limit=10)

        # Should have 5 begin entries + completions
        assert len(entries) > 5

    def test_list_entries_limit(self, wal):
        """Test that list_entries respects limit."""
        for i in range(20):
            wal.begin_operation(f"op-{i}", {})

        entries = wal.list_entries(limit=5)
        assert len(entries) == 5

    def test_corrupted_entry_handling(self, wal, wal_dir):
        """Test that corrupted entries are skipped."""
        # Add valid entry
        op_id = wal.begin_operation("valid_op", {})

        # Manually append corrupted entry
        with open(wal.wal_path, "a") as f:
            f.write("this is not valid json\n")
            f.write('{"partial": "json"\n')  # Invalid JSON

        # Add another valid entry
        op_id2 = wal.begin_operation("another_valid", {})

        # Should still be able to get valid operations
        pending = wal.get_pending_operations()
        assert len(pending) == 2

    def test_state_transitions(self, wal):
        """Test proper state transitions through WAL."""
        # Start -> complete
        op1 = wal.begin_operation("op1", {})
        assert wal.get_operation(op1).status == "pending"
        wal.complete_operation(op1)
        assert wal.get_operation(op1).status == "complete"

        # Start -> fail
        op2 = wal.begin_operation("op2", {})
        wal.fail_operation(op2, "test error")
        assert wal.get_operation(op2).status == "failed"


class TestPersistentOrchestrator:
    """Tests for PersistentOrchestrator class."""

    @pytest.fixture
    def quacking_data_dir(self):
        """Create a temporary .quacking directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            quacking_data_dir = Path(tmpdir) / ".quacking"
            quacking_data_dir.mkdir()
            yield quacking_data_dir

    @pytest.fixture
    def persistence(self, quacking_data_dir):
        """Create a PersistentOrchestrator instance."""
        return PersistentOrchestrator(quacking_data_dir)

    def test_init_creates_wal(self, quacking_data_dir):
        """Test that WAL is created on init."""
        persistence = PersistentOrchestrator(quacking_data_dir)

        assert persistence.wal is not None
        assert (quacking_data_dir / "wal.jsonl").exists()

    def test_begin_builder_step(self, persistence):
        """Test logging start of a builder step."""
        op_id = persistence.begin_builder_step(
            step_id="step-1",
            context={"description": "Add login feature"},
            conversation=[
                {"role": "user", "content": "Build this"},
                {"role": "assistant", "content": "OK"},
            ],
        )

        assert op_id is not None

        entry = persistence.wal.get_operation(op_id)
        assert entry.operation == "builder_step_start"
        assert entry.data["step_id"] == "step-1"
        assert entry.agent_state["step_id"] == "step-1"
        assert len(entry.agent_state["conversation"]) == 2

    def test_complete_builder_step(self, persistence):
        """Test completing a builder step."""
        op_id = persistence.begin_builder_step(
            step_id="step-2",
            context={},
            conversation=[],
        )

        persistence.complete_builder_step(
            op_id,
            files_changed=["src/app.py", "tests/test_app.py"],
            commit_hash="abc123",
        )

        entry = persistence.wal.get_operation(op_id)
        assert entry.status == "complete"
        assert entry.result["files_changed"] == ["src/app.py", "tests/test_app.py"]
        assert entry.result["commit_hash"] == "abc123"

    def test_begin_review(self, persistence):
        """Test logging start of a review."""
        op_id = persistence.begin_review(
            step_id="step-1",
            commit_hash="def456",
        )

        entry = persistence.wal.get_operation(op_id)
        assert entry.operation == "review_start"
        assert entry.data["commit_hash"] == "def456"

    def test_complete_review(self, persistence):
        """Test completing a review."""
        op_id = persistence.begin_review("step-1", "abc123")

        persistence.complete_review(
            op_id,
            findings_count=3,
            verdict="pass",
        )

        entry = persistence.wal.get_operation(op_id)
        assert entry.status == "complete"
        assert entry.result["findings_count"] == 3
        assert entry.result["verdict"] == "pass"

    def test_begin_escalation(self, persistence):
        """Test logging a pending escalation."""
        op_id = persistence.begin_escalation(
            escalation_id="esc-001",
            escalation_type="spec_ambiguity",
        )

        entry = persistence.wal.get_operation(op_id)
        assert entry.operation == "escalation_pending"
        assert entry.data["escalation_id"] == "esc-001"
        assert entry.data["type"] == "spec_ambiguity"

    def test_complete_escalation(self, persistence):
        """Test resolving an escalation."""
        op_id = persistence.begin_escalation("esc-002", "human_approval")

        persistence.complete_escalation(op_id, decision="approved")

        entry = persistence.wal.get_operation(op_id)
        assert entry.status == "complete"
        assert entry.result["decision"] == "approved"

    def test_get_recovery_operations(self, persistence):
        """Test getting operations for recovery."""
        # Create some operations
        op1 = persistence.begin_builder_step("step-1", {}, [])
        op2 = persistence.begin_builder_step("step-2", {}, [])
        persistence.complete_builder_step(op1, [], None)
        op3 = persistence.begin_review("step-1", "abc")

        # op2 and op3 should be pending
        pending = persistence.get_recovery_operations()
        assert len(pending) == 2

    def test_should_recover(self, persistence):
        """Test checking if recovery is needed."""
        assert persistence.should_recover() is False

        op_id = persistence.begin_builder_step("step-1", {}, [])
        assert persistence.should_recover() is True

        persistence.complete_builder_step(op_id, [])
        assert persistence.should_recover() is False

    def test_get_builder_state_for_recovery(self, persistence):
        """Test getting builder state for recovery."""
        conversation = [
            {"role": "user", "content": "Build feature X"},
            {"role": "assistant", "content": "Starting..."},
        ]

        op_id = persistence.begin_builder_step(
            step_id="step-recover",
            context={"desc": "test"},
            conversation=conversation,
        )

        state = persistence.get_builder_state_for_recovery(op_id)

        assert state is not None
        assert state["step_id"] == "step-recover"
        assert state["conversation"] == conversation

    def test_get_builder_state_nonexistent(self, persistence):
        """Test getting state for non-existent operation."""
        state = persistence.get_builder_state_for_recovery("nonexistent")
        assert state is None


class TestWALRecoveryScenarios:
    """Integration tests for WAL recovery scenarios."""

    @pytest.fixture
    def quacking_data_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            quacking_data_dir = Path(tmpdir) / ".quacking"
            quacking_data_dir.mkdir()
            yield quacking_data_dir

    def test_recovery_after_crash_during_builder_step(self, quacking_data_dir):
        """Simulate crash during builder step and recovery."""
        # Session 1: Start builder step, then "crash"
        persistence1 = PersistentOrchestrator(quacking_data_dir)
        op_id = persistence1.begin_builder_step(
            step_id="step-crash",
            context={"important": "data"},
            conversation=[{"role": "user", "content": "Critical work"}],
        )

        # Simulate crash (don't complete the operation)
        del persistence1

        # Session 2: Recover
        persistence2 = PersistentOrchestrator(quacking_data_dir)

        assert persistence2.should_recover() is True

        pending = persistence2.get_recovery_operations()
        assert len(pending) == 1
        assert pending[0].data["step_id"] == "step-crash"

        # Get state for recovery
        state = persistence2.get_builder_state_for_recovery(op_id)
        assert state is not None
        assert state["conversation"][0]["content"] == "Critical work"

    def test_recovery_multiple_pending_operations(self, quacking_data_dir):
        """Test recovering multiple pending operations."""
        persistence1 = PersistentOrchestrator(quacking_data_dir)

        # Start multiple operations without completing
        persistence1.begin_builder_step("step-1", {}, [])
        persistence1.begin_review("step-0", "abc")
        persistence1.begin_escalation("esc-1", "human")

        del persistence1

        # Recover
        persistence2 = PersistentOrchestrator(quacking_data_dir)

        pending = persistence2.get_recovery_operations()
        operations = [p.operation for p in pending]

        assert "builder_step_start" in operations
        assert "review_start" in operations
        assert "escalation_pending" in operations
