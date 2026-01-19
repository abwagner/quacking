"""
VDD History Manager - Maintains a DAG of the entire build process.

This module tracks all events in the VDD process as a directed acyclic graph,
enabling full auditability and replay.
"""

from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Literal
from enum import Enum
import json


class NodeType(str, Enum):
    PLAN_CREATED = "plan_created"
    STEP_ASSIGNED = "step_assigned"
    STEP_COMMITTED = "step_committed"
    SPEC_EVAL = "spec_eval"
    CODE_EVAL = "code_eval"
    SPEC_UPDATE = "spec_update"
    FEEDBACK_GEN = "feedback_gen"
    HUMAN_DECISION = "human_decision"
    STEP_REVIEWED = "step_reviewed"


# Node type descriptions:
# | Type | Description | Stored Data |
# |------|-------------|-------------|
# | plan_created | Planning Agent completes | Build plan, derived specs |
# | step_assigned | Builder receives step | Step ID, timestamp |
# | step_committed | Builder commits | Commit hash, proposed spec changes |
# | spec_eval | Spec Adversary evaluates | Decisions, citations, escalations |
# | code_eval | Code Adversary evaluates | Findings, test results, verdict |
# | spec_update | Spec Manager applies changes | Before/after spec diff |
# | feedback_gen | Feedback document created | Full feedback document |
# | human_decision | Human resolves escalation | Decision, rationale |
# | step_reviewed | Step fully processed | Final status, findings summary |


@dataclass
class HistoryNode:
    id: str
    type: NodeType
    timestamp: datetime
    step_id: Optional[str]

    # Payloads (type-specific)
    payload: dict

    # Document snapshots at this point
    canonical_spec_hash: str
    builder_spec_snapshot: str
    commit_hash: Optional[str]

    # Graph edges
    parent_ids: List[str]


class HistoryManager:
    def __init__(self, orch_repo: Path, project_id: str):
        self.storage_path = orch_repo / "projects" / project_id / "history"
        self.dag_file = self.storage_path / "dag.json"
        self.snapshots_dir = self.storage_path / "snapshots"
        self.current_head: Optional[str] = None

        # Ensure directories exist
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)

    def record(self, node_type: NodeType, payload: dict,
               step_id: Optional[str], parents: List[str]) -> str:
        """Record a new node in the history DAG"""
        node = HistoryNode(
            id=self._generate_id(),
            type=node_type,
            timestamp=datetime.now(),
            step_id=step_id,
            payload=payload,
            canonical_spec_hash=self._hash_canonical(),
            builder_spec_snapshot=self._snapshot_builder_spec(),
            commit_hash=payload.get("commit_hash"),
            parent_ids=parents
        )

        self._persist_node(node)
        self.current_head = node.id
        return node.id

    def export_dag(self) -> dict:
        """Export for visualization"""
        nodes = self._load_all_nodes()
        return {
            "nodes": [asdict(n) for n in nodes],
            "edges": [(p, n.id) for n in nodes for p in n.parent_ids]
        }

    def _generate_id(self) -> str:
        """Generate unique node ID"""
        import uuid
        return str(uuid.uuid4())[:8]

    def _hash_canonical(self) -> str:
        """Get hash of current canonical spec"""
        # Implementation placeholder
        return ""

    def _snapshot_builder_spec(self) -> str:
        """Get snapshot of current builder spec"""
        # Implementation placeholder
        return ""

    def _persist_node(self, node: HistoryNode):
        """Save node to storage"""
        # Load existing DAG
        if self.dag_file.exists():
            dag = json.loads(self.dag_file.read_text())
        else:
            dag = {"nodes": [], "edges": []}

        # Add node
        dag["nodes"].append(asdict(node))

        # Add edges
        for parent_id in node.parent_ids:
            dag["edges"].append([parent_id, node.id])

        # Save
        self.dag_file.write_text(json.dumps(dag, indent=2, default=str))

    def _load_all_nodes(self) -> List[HistoryNode]:
        """Load all nodes from storage"""
        if not self.dag_file.exists():
            return []

        dag = json.loads(self.dag_file.read_text())
        nodes = []
        for node_data in dag["nodes"]:
            node_data["type"] = NodeType(node_data["type"])
            node_data["timestamp"] = datetime.fromisoformat(node_data["timestamp"])
            nodes.append(HistoryNode(**node_data))
        return nodes
