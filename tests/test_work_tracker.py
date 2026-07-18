"""Tests for durable Plane work-tracker delivery."""

from unittest.mock import patch

from quacking.core.work_tracker import PlaneWorkTracker, TrackerEvent


def test_plane_tracker_retries_and_updates_existing_item(tmp_path) -> None:
    tracker = PlaneWorkTracker(
        tmp_path / "outbox.db", "https://plane.example", "workspace", "project", "key"
    )
    tracker.enqueue(TrackerEvent("escalation:1", "Escalation", "First description"))

    with patch.object(tracker, "_request", return_value={"id": "issue-1"}) as request:
        tracker.flush()

    request.assert_called_once_with(
        "POST", "/issues/", {"name": "Escalation", "description_html": "First description"}
    )

    tracker.enqueue(TrackerEvent("escalation:1", "Escalation", "Updated description"))
    with patch.object(tracker, "_request", return_value={}) as request:
        tracker.flush()

    request.assert_called_once_with(
        "PATCH", "/issues/issue-1/", {"description_html": "Updated description"}
    )
