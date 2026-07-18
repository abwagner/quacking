"""Durable external work-tracker synchronization."""

from __future__ import annotations

import json
import sqlite3
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class TrackerEvent:
    """A local lifecycle event projected to an external work tracker."""

    key: str
    title: str
    description: str
    state: str = "Backlog"


class PlaneWorkTracker:
    """Synchronize idempotent work items to Plane through a SQLite outbox."""

    def __init__(
        self,
        database_path: Path,
        base_url: str,
        workspace: str,
        project_id: str,
        api_key: str,
    ) -> None:
        self.database_path = database_path
        self.base_url = base_url.rstrip("/")
        self.workspace = workspace
        self.project_id = project_id
        self.api_key = api_key
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS plane_outbox (
                key TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
                state TEXT NOT NULL, plane_issue_id TEXT, delivered INTEGER NOT NULL DEFAULT 0)"""
            )

    def _connection(self) -> sqlite3.Connection:
        return sqlite3.connect(self.database_path)

    def enqueue(self, event: TrackerEvent) -> None:
        """Persist an event before attempting any external mutation."""
        with self._connection() as conn:
            conn.execute(
                """INSERT INTO plane_outbox (key, title, description, state, delivered)
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(key) DO UPDATE SET title=excluded.title, description=excluded.description,
                state=excluded.state, delivered=0""",
                (event.key, event.title, event.description, event.state),
            )

    def flush(self) -> None:
        """Deliver queued records. Failures leave records pending for retry."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT key, title, description, state, plane_issue_id FROM plane_outbox WHERE delivered = 0"
            ).fetchall()
            for key, title, description, state, plane_issue_id in rows:
                if plane_issue_id:
                    self._request("PATCH", f"/issues/{plane_issue_id}/", {"description_html": description})
                else:
                    response = self._request(
                        "POST",
                        "/issues/",
                        {"name": title, "description_html": description},
                    )
                    plane_issue_id = response["id"]
                conn.execute(
                    "UPDATE plane_outbox SET plane_issue_id = ?, delivered = 1 WHERE key = ?",
                    (plane_issue_id, key),
                )

    def _request(self, method: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode()
        request = urllib.request.Request(
            f"{self.base_url}/api/v1/workspaces/{self.workspace}/projects/{self.project_id}{path}",
            data=body,
            method=method,
            headers={
                "X-API-Key": self.api_key,
                "Content-Type": "application/json",
                "User-Agent": "quacking",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode())
