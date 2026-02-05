"""Tests for Feud tracking module."""

import tempfile
from pathlib import Path

import pytest

from feud.tracking.database import TrackingDatabase
from feud.tracking.metrics import MetricsTracker


class TestTrackingDatabase:
    """Tests for TrackingDatabase."""

    @pytest.fixture
    def db(self):
        """Create a temporary database for testing."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
            db_path = Path(f.name)

        db = TrackingDatabase(db_path)
        yield db

        # Cleanup
        db_path.unlink()

    def test_create_project(self, db):
        db.create_project(
            project_id="test-proj",
            name="Test Project",
            canonical_spec_hash="abc123",
        )

        project = db.get_project("test-proj")
        assert project is not None
        assert project["name"] == "Test Project"
        assert project["status"] == "created"

    def test_update_project_status(self, db):
        db.create_project(
            project_id="test-proj",
            name="Test Project",
            canonical_spec_hash="abc123",
        )

        db.update_project_status("test-proj", "building")

        project = db.get_project("test-proj")
        assert project["status"] == "building"

    def test_create_and_get_step(self, db):
        db.create_project("test-proj", "Test", "hash")
        db.create_step(
            step_id="step-001",
            project_id="test-proj",
            step_number=1,
            description="First step",
        )

        step = db.get_step("step-001")
        assert step is not None
        assert step["description"] == "First step"
        assert step["status"] == "pending"

    def test_update_step(self, db):
        db.create_project("test-proj", "Test", "hash")
        db.create_step("step-001", "test-proj", 1, "First step")

        db.update_step(
            "step-001",
            status="completed",
            commit_hash="def456",
        )

        step = db.get_step("step-001")
        assert step["status"] == "completed"
        assert step["commit_hash"] == "def456"

    def test_create_finding(self, db):
        db.create_project("test-proj", "Test", "hash")
        db.create_step("step-001", "test-proj", 1, "First step")

        db.create_finding(
            finding_id="F-001",
            project_id="test-proj",
            step_id="step-001",
            commit_hash="abc123",
            category="spec_violation",
            severity="high",
            description="Missing validation",
            blocking=True,
        )

        findings = db.get_step_findings("step-001")
        assert len(findings) == 1
        assert findings[0]["description"] == "Missing validation"

    def test_record_metrics(self, db):
        db.create_project("test-proj", "Test", "hash")

        db.record_metrics(
            project_id="test-proj",
            agent_type="builder",
            model="claude-sonnet-4-5",
            input_tokens=1000,
            output_tokens=500,
            duration_seconds=2.5,
            cost=0.05,
        )

        summary = db.get_project_metrics_summary("test-proj")
        assert summary["total_input_tokens"] == 1000
        assert summary["total_output_tokens"] == 500

    def test_record_event(self, db):
        db.create_project("test-proj", "Test", "hash")

        db.record_event(
            event_id="evt-001",
            project_id="test-proj",
            event_type="step_started",
            data={"step_id": "step-001"},
            step_id="step-001",
        )

        events = db.get_project_events("test-proj")
        assert len(events) == 1
        assert events[0]["event_type"] == "step_started"

    def test_escalations(self, db):
        db.create_project("test-proj", "Test", "hash")

        db.create_escalation(
            escalation_id="ESC-001",
            project_id="test-proj",
            step_id="step-001",
            esc_type="subjective_decision",
            urgency="high",
            question="Should we use JWT or session auth?",
            context="Authentication implementation",
            options=[
                {"id": "opt-0", "label": "JWT"},
                {"id": "opt-1", "label": "Sessions"},
            ],
        )

        pending = db.get_pending_escalations("test-proj")
        assert len(pending) == 1
        assert pending[0]["question"] == "Should we use JWT or session auth?"

        db.resolve_escalation("ESC-001", "opt-0", "JWT is more scalable")

        pending = db.get_pending_escalations("test-proj")
        assert len(pending) == 0


class TestMetricsTracker:
    """Tests for MetricsTracker."""

    @pytest.fixture
    def tracker(self):
        """Create a metrics tracker with temporary database."""
        with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as f:
            db_path = Path(f.name)

        db = TrackingDatabase(db_path)
        db.create_project("test-proj", "Test", "hash")

        tracker = MetricsTracker(db, "test-proj")
        yield tracker

        db_path.unlink()

    def test_record_and_get_summary(self, tracker):
        # Record some metrics
        tracker.record(
            agent_type="builder",
            model="claude-sonnet-4-5",
            input_tokens=1000,
            output_tokens=500,
            duration_seconds=2.0,
        )

        tracker.record(
            agent_type="code_adversary",
            model="claude-opus-4-5",
            input_tokens=2000,
            output_tokens=1000,
            duration_seconds=3.0,
        )

        summary = tracker.get_summary()
        assert summary.total_input_tokens == 3000
        assert summary.total_output_tokens == 1500
        assert summary.total_invocations == 2
        assert "builder" in summary.by_agent
        assert "code_adversary" in summary.by_agent

    def test_format_report(self, tracker):
        tracker.record(
            agent_type="builder",
            model="claude-sonnet-4-5",
            input_tokens=1000,
            output_tokens=500,
            duration_seconds=2.0,
        )

        report = tracker.format_report()
        assert "Metrics Report" in report
        assert "builder" in report

    def test_estimate_remaining_cost(self, tracker):
        # Record metrics for 2 steps
        for _ in range(2):
            tracker.record(
                agent_type="builder",
                model="claude-sonnet-4-5",
                input_tokens=1000,
                output_tokens=500,
                duration_seconds=2.0,
            )

        remaining = tracker.estimate_remaining_cost(completed_steps=2, total_steps=10)
        assert remaining > 0
