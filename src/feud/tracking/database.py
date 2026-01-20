"""
SQLite database for Feud tracking.

Provides persistent storage for project state, metrics, and history.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Generator, Optional


class TrackingDatabase:
    """
    SQLite database for tracking Feud project state and metrics.

    Schema:
    - projects: Project metadata
    - steps: Build step tracking
    - findings: Review findings
    - metrics: Token usage and timing metrics
    - events: History events for DAG reconstruction
    """

    SCHEMA_VERSION = 1

    def __init__(self, db_path: Path):
        """
        Initialize the tracking database.

        Args:
            db_path: Path to the SQLite database file
        """
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)

        self._init_schema()

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Get a database connection with row factory."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        """Initialize the database schema."""
        with self._connection() as conn:
            cursor = conn.cursor()

            # Check schema version
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY
                )
            """)

            cursor.execute("SELECT version FROM schema_version LIMIT 1")
            row = cursor.fetchone()

            if row is None:
                # Fresh database, create schema
                self._create_tables(cursor)
                cursor.execute(
                    "INSERT INTO schema_version (version) VALUES (?)",
                    (self.SCHEMA_VERSION,),
                )
            elif row[0] < self.SCHEMA_VERSION:
                # Need migration
                self._migrate_schema(cursor, row[0])

    def _create_tables(self, cursor: sqlite3.Cursor) -> None:
        """Create all database tables."""
        # Projects table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT,
                canonical_spec_hash TEXT,
                builder_spec_hash TEXT,
                status TEXT DEFAULT 'created',
                created_at TEXT,
                updated_at TEXT,
                config_json TEXT
            )
        """)

        # Steps table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS steps (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                step_number INTEGER,
                description TEXT,
                status TEXT DEFAULT 'pending',
                commit_hash TEXT,
                started_at TEXT,
                completed_at TEXT,
                retry_count INTEGER DEFAULT 0,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            )
        """)

        # Findings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS findings (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                step_id TEXT NOT NULL,
                commit_hash TEXT,
                category TEXT,
                severity TEXT,
                description TEXT,
                evidence TEXT,
                code_location_json TEXT,
                canonical_citations_json TEXT,
                blocking INTEGER DEFAULT 0,
                resolved INTEGER DEFAULT 0,
                created_at TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(id),
                FOREIGN KEY (step_id) REFERENCES steps(id)
            )
        """)

        # Metrics table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                step_id TEXT,
                agent_type TEXT,
                model TEXT,
                input_tokens INTEGER,
                output_tokens INTEGER,
                duration_seconds REAL,
                cost REAL,
                timestamp TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            )
        """)

        # Events table (for DAG history)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                step_id TEXT,
                parent_ids_json TEXT,
                data_json TEXT,
                timestamp TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            )
        """)

        # Escalations table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS escalations (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                step_id TEXT,
                type TEXT,
                urgency TEXT,
                question TEXT,
                context TEXT,
                options_json TEXT,
                status TEXT DEFAULT 'pending',
                decision TEXT,
                rationale TEXT,
                resolved_by TEXT,
                created_at TEXT,
                resolved_at TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            )
        """)

        # Create indexes
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_steps_project ON steps(project_id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_findings_project ON findings(project_id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_findings_step ON findings(step_id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_metrics_project ON metrics(project_id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_project ON events(project_id)"
        )

    def _migrate_schema(self, cursor: sqlite3.Cursor, from_version: int) -> None:
        """Migrate schema from older version."""
        # Add migrations as needed
        pass

    # =========================================================================
    # Project operations
    # =========================================================================

    def get_or_create_project_by_name(
        self,
        name: str,
        canonical_spec_hash: Optional[str] = None,
        config: Optional[dict] = None,
    ) -> str:
        """
        Get existing project by name or create a new one.

        This ensures the same project name always references the same data,
        accumulating metrics across runs.

        Args:
            name: Project name (used as lookup key)
            canonical_spec_hash: Hash of the spec (updated if provided)
            config: Config to store (updated if provided)

        Returns:
            The project ID (which equals the name for consistency)
        """
        now = datetime.now().isoformat()
        # Use name as the project_id for simplicity
        project_id = name

        with self._connection() as conn:
            # Check if project exists
            cursor = conn.execute(
                "SELECT id FROM projects WHERE name = ?", (name,)
            )
            row = cursor.fetchone()

            if row:
                # Update existing project
                updates = ["updated_at = ?"]
                values = [now]

                if canonical_spec_hash:
                    updates.append("canonical_spec_hash = ?")
                    values.append(canonical_spec_hash)
                if config:
                    updates.append("config_json = ?")
                    values.append(json.dumps(config))

                values.append(row[0])
                conn.execute(
                    f"UPDATE projects SET {', '.join(updates)} WHERE id = ?",
                    values,
                )
                return row[0]
            else:
                # Create new project
                conn.execute(
                    """
                    INSERT INTO projects (id, name, canonical_spec_hash, created_at, updated_at, config_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id,
                        name,
                        canonical_spec_hash or "",
                        now,
                        now,
                        json.dumps(config) if config else None,
                    ),
                )
                return project_id

    def create_project(
        self,
        project_id: str,
        name: str,
        canonical_spec_hash: str,
        config: Optional[dict] = None,
    ) -> None:
        """Create a new project record."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO projects (id, name, canonical_spec_hash, created_at, updated_at, config_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    name,
                    canonical_spec_hash,
                    now,
                    now,
                    json.dumps(config) if config else None,
                ),
            )

    def get_project(self, project_id: str) -> Optional[dict]:
        """Get a project by ID."""
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM projects WHERE id = ?", (project_id,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_project_by_name(self, name: str) -> Optional[dict]:
        """Get a project by name."""
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM projects WHERE name = ?", (name,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_all_projects(self) -> list[dict]:
        """Get all projects with their metrics summaries."""
        with self._connection() as conn:
            cursor = conn.execute(
                """
                SELECT
                    p.*,
                    COALESCE(SUM(m.input_tokens), 0) as total_input_tokens,
                    COALESCE(SUM(m.output_tokens), 0) as total_output_tokens,
                    COALESCE(SUM(m.cost), 0) as total_cost,
                    COUNT(m.id) as total_invocations
                FROM projects p
                LEFT JOIN metrics m ON p.id = m.project_id
                GROUP BY p.id
                ORDER BY p.updated_at DESC
                """
            )
            return [dict(row) for row in cursor.fetchall()]

    def update_project_status(self, project_id: str, status: str) -> None:
        """Update project status."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                "UPDATE projects SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, project_id),
            )

    # =========================================================================
    # Step operations
    # =========================================================================

    def create_step(
        self,
        step_id: str,
        project_id: str,
        step_number: int,
        description: str,
    ) -> None:
        """Create a new step record."""
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO steps (id, project_id, step_number, description)
                VALUES (?, ?, ?, ?)
                """,
                (step_id, project_id, step_number, description),
            )

    def update_step(
        self,
        step_id: str,
        status: Optional[str] = None,
        commit_hash: Optional[str] = None,
        started_at: Optional[str] = None,
        completed_at: Optional[str] = None,
    ) -> None:
        """Update step fields."""
        updates = []
        values = []

        if status is not None:
            updates.append("status = ?")
            values.append(status)
        if commit_hash is not None:
            updates.append("commit_hash = ?")
            values.append(commit_hash)
        if started_at is not None:
            updates.append("started_at = ?")
            values.append(started_at)
        if completed_at is not None:
            updates.append("completed_at = ?")
            values.append(completed_at)

        if not updates:
            return

        values.append(step_id)

        with self._connection() as conn:
            conn.execute(
                f"UPDATE steps SET {', '.join(updates)} WHERE id = ?",
                values,
            )

    def increment_step_retry(self, step_id: str) -> int:
        """Increment and return the retry count for a step."""
        with self._connection() as conn:
            conn.execute(
                "UPDATE steps SET retry_count = retry_count + 1 WHERE id = ?",
                (step_id,),
            )
            cursor = conn.execute(
                "SELECT retry_count FROM steps WHERE id = ?", (step_id,)
            )
            row = cursor.fetchone()
            return row[0] if row else 0

    def get_step(self, step_id: str) -> Optional[dict]:
        """Get a step by ID."""
        with self._connection() as conn:
            cursor = conn.execute("SELECT * FROM steps WHERE id = ?", (step_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_project_steps(self, project_id: str) -> list[dict]:
        """Get all steps for a project."""
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM steps WHERE project_id = ? ORDER BY step_number",
                (project_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    # =========================================================================
    # Finding operations
    # =========================================================================

    def create_finding(
        self,
        finding_id: str,
        project_id: str,
        step_id: str,
        commit_hash: str,
        category: str,
        severity: str,
        description: str,
        evidence: Optional[str] = None,
        code_location: Optional[dict] = None,
        canonical_citations: Optional[list] = None,
        blocking: bool = False,
    ) -> None:
        """Create a new finding record."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO findings
                (id, project_id, step_id, commit_hash, category, severity, description,
                 evidence, code_location_json, canonical_citations_json, blocking, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    finding_id,
                    project_id,
                    step_id,
                    commit_hash,
                    category,
                    severity,
                    description,
                    evidence,
                    json.dumps(code_location) if code_location else None,
                    json.dumps(canonical_citations) if canonical_citations else None,
                    1 if blocking else 0,
                    now,
                ),
            )

    def get_step_findings(self, step_id: str) -> list[dict]:
        """Get all findings for a step."""
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM findings WHERE step_id = ?", (step_id,)
            )
            findings = []
            for row in cursor.fetchall():
                f = dict(row)
                if f.get("code_location_json"):
                    f["code_location"] = json.loads(f["code_location_json"])
                if f.get("canonical_citations_json"):
                    f["canonical_citations"] = json.loads(
                        f["canonical_citations_json"]
                    )
                findings.append(f)
            return findings

    # =========================================================================
    # Metrics operations
    # =========================================================================

    def record_metrics(
        self,
        project_id: str,
        agent_type: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        duration_seconds: float,
        cost: float,
        step_id: Optional[str] = None,
    ) -> None:
        """Record agent metrics."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO metrics
                (project_id, step_id, agent_type, model, input_tokens, output_tokens,
                 duration_seconds, cost, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    step_id,
                    agent_type,
                    model,
                    input_tokens,
                    output_tokens,
                    duration_seconds,
                    cost,
                    now,
                ),
            )

    def get_project_metrics_summary(self, project_id: str) -> dict:
        """Get aggregated metrics for a project."""
        with self._connection() as conn:
            cursor = conn.execute(
                """
                SELECT
                    SUM(input_tokens) as total_input_tokens,
                    SUM(output_tokens) as total_output_tokens,
                    SUM(duration_seconds) as total_duration,
                    SUM(cost) as total_cost,
                    COUNT(*) as total_invocations
                FROM metrics
                WHERE project_id = ?
                """,
                (project_id,),
            )
            row = cursor.fetchone()
            return dict(row) if row else {}

    def get_metrics_by_agent(self, project_id: str) -> list[dict]:
        """Get metrics broken down by agent type."""
        with self._connection() as conn:
            cursor = conn.execute(
                """
                SELECT
                    agent_type,
                    SUM(input_tokens) as total_input_tokens,
                    SUM(output_tokens) as total_output_tokens,
                    SUM(duration_seconds) as total_duration,
                    SUM(cost) as total_cost,
                    COUNT(*) as invocation_count
                FROM metrics
                WHERE project_id = ?
                GROUP BY agent_type
                """,
                (project_id,),
            )
            return [dict(row) for row in cursor.fetchall()]

    # =========================================================================
    # Event operations (for history DAG)
    # =========================================================================

    def record_event(
        self,
        event_id: str,
        project_id: str,
        event_type: str,
        data: dict,
        step_id: Optional[str] = None,
        parent_ids: Optional[list[str]] = None,
    ) -> None:
        """Record a history event."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO events (id, project_id, event_type, step_id, parent_ids_json, data_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    project_id,
                    event_type,
                    step_id,
                    json.dumps(parent_ids) if parent_ids else None,
                    json.dumps(data),
                    now,
                ),
            )

    def get_project_events(
        self,
        project_id: str,
        event_type: Optional[str] = None,
    ) -> list[dict]:
        """Get events for a project."""
        with self._connection() as conn:
            if event_type:
                cursor = conn.execute(
                    "SELECT * FROM events WHERE project_id = ? AND event_type = ? ORDER BY timestamp",
                    (project_id, event_type),
                )
            else:
                cursor = conn.execute(
                    "SELECT * FROM events WHERE project_id = ? ORDER BY timestamp",
                    (project_id,),
                )

            events = []
            for row in cursor.fetchall():
                e = dict(row)
                if e.get("parent_ids_json"):
                    e["parent_ids"] = json.loads(e["parent_ids_json"])
                if e.get("data_json"):
                    e["data"] = json.loads(e["data_json"])
                events.append(e)
            return events

    # =========================================================================
    # Escalation operations
    # =========================================================================

    def create_escalation(
        self,
        escalation_id: str,
        project_id: str,
        step_id: str,
        esc_type: str,
        urgency: str,
        question: str,
        context: str,
        options: list[dict],
    ) -> None:
        """Create a new escalation record."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO escalations
                (id, project_id, step_id, type, urgency, question, context, options_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    escalation_id,
                    project_id,
                    step_id,
                    esc_type,
                    urgency,
                    question,
                    context,
                    json.dumps(options),
                    now,
                ),
            )

    def resolve_escalation(
        self,
        escalation_id: str,
        decision: str,
        rationale: Optional[str] = None,
        resolved_by: str = "human",
    ) -> None:
        """Resolve an escalation."""
        now = datetime.now().isoformat()

        with self._connection() as conn:
            conn.execute(
                """
                UPDATE escalations
                SET status = 'resolved', decision = ?, rationale = ?, resolved_by = ?, resolved_at = ?
                WHERE id = ?
                """,
                (decision, rationale, resolved_by, now, escalation_id),
            )

    def get_pending_escalations(self, project_id: str) -> list[dict]:
        """Get pending escalations for a project."""
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT * FROM escalations WHERE project_id = ? AND status = 'pending' ORDER BY created_at",
                (project_id,),
            )
            escalations = []
            for row in cursor.fetchall():
                e = dict(row)
                if e.get("options_json"):
                    e["options"] = json.loads(e["options_json"])
                escalations.append(e)
            return escalations
