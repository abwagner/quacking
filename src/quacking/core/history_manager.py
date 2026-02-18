"""
History Manager for Quacking VDD Framework.

Maintains a DAG (Directed Acyclic Graph) of the entire build process
for auditability, debugging, and potential replay.

Each node in the DAG represents an event in the build process:
- Plan creation
- Step assignment
- Commits
- Evaluations
- Feedback generation
- Human decisions
"""

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from quacking.core.models import HistoryNode, HistoryNodeType


class HistoryManager:
    """
    Manages the process history DAG.

    The DAG is persisted to disk as JSON files, with each node
    stored as a separate file for easy inspection and recovery.
    """

    def __init__(self, quacking_data_dir: Path, project_id: str):
        """
        Initialize the history manager.

        Args:
            quacking_data_dir: Path to the project's .quacking data directory
            project_id: Project identifier
        """
        self.quacking_data_dir = quacking_data_dir
        self.project_id = project_id
        self.history_dir = quacking_data_dir / "history"
        self.history_dir.mkdir(parents=True, exist_ok=True)

        # In-memory cache of nodes
        self._nodes: dict[str, HistoryNode] = {}

        # Current head (most recent node)
        self._head: str | None = None

        # Load existing nodes
        self._load_all_nodes()

    def _load_all_nodes(self) -> None:
        """Load all history nodes from disk."""
        for node_file in self.history_dir.glob("*.json"):
            try:
                with open(node_file) as f:
                    data = json.load(f)
                node = self._dict_to_node(data)
                self._nodes[node.id] = node

                # Update head to most recent
                if self._head is None or node.timestamp > self._nodes[self._head].timestamp:
                    self._head = node.id
            except Exception:
                # Skip corrupt files
                pass

    def _persist_node(self, node: HistoryNode) -> None:
        """Persist a node to disk."""
        node_path = self.history_dir / f"{node.id}.json"
        with open(node_path, "w") as f:
            json.dump(self._node_to_dict(node), f, indent=2, default=str)

    def _node_to_dict(self, node: HistoryNode) -> dict[str, Any]:
        """Convert a node to a dictionary."""
        return {
            "id": node.id,
            "type": node.type.value,
            "step_id": node.step_id,
            "timestamp": node.timestamp.isoformat(),
            "parent_ids": node.parent_ids,
            "data": node.data,
            "canonical_spec_hash": node.canonical_spec_hash,
            "builder_spec_snapshot": node.builder_spec_snapshot,
        }

    def _dict_to_node(self, data: dict[str, Any]) -> HistoryNode:
        """Convert a dictionary to a node."""
        return HistoryNode(
            id=data["id"],
            type=HistoryNodeType(data["type"]),
            step_id=data.get("step_id"),
            timestamp=datetime.fromisoformat(data["timestamp"]),
            parent_ids=data.get("parent_ids", []),
            data=data.get("data", {}),
            canonical_spec_hash=data.get("canonical_spec_hash"),
            builder_spec_snapshot=data.get("builder_spec_snapshot"),
        )

    @property
    def current_head(self) -> str | None:
        """Get the current head node ID."""
        return self._head

    def record(
        self,
        event_type: HistoryNodeType,
        data: dict[str, Any],
        step_id: str | None = None,
        parent_ids: list[str] | None = None,
        canonical_spec_hash: str | None = None,
        builder_spec_snapshot: str | None = None,
    ) -> str:
        """
        Record an event in the history.

        Args:
            event_type: Type of the event
            data: Event-specific data
            step_id: Associated step ID (if applicable)
            parent_ids: Parent node IDs (default: current head)
            canonical_spec_hash: Hash of canonical spec at this point
            builder_spec_snapshot: Snapshot of builder spec

        Returns:
            The new node ID
        """
        # Generate node ID
        node_id = str(uuid.uuid4())[:8]

        # Default parent to current head
        if parent_ids is None:
            parent_ids = [self._head] if self._head else []

        # Create node
        node = HistoryNode(
            id=node_id,
            type=event_type,
            step_id=step_id,
            timestamp=datetime.now(),
            parent_ids=parent_ids,
            data=data,
            canonical_spec_hash=canonical_spec_hash,
            builder_spec_snapshot=builder_spec_snapshot,
        )

        # Store and persist
        self._nodes[node_id] = node
        self._persist_node(node)
        self._head = node_id

        return node_id

    def get_node(self, node_id: str) -> HistoryNode | None:
        """Get a node by ID."""
        return self._nodes.get(node_id)

    def get_children(self, node_id: str) -> list[HistoryNode]:
        """Get all children of a node."""
        return [node for node in self._nodes.values() if node_id in node.parent_ids]

    def get_ancestors(self, node_id: str) -> list[HistoryNode]:
        """Get all ancestors of a node (parents, grandparents, etc.)."""
        ancestors = []
        visited = set()

        def traverse(nid: str) -> None:
            if nid in visited:
                return
            visited.add(nid)

            node = self._nodes.get(nid)
            if node is None:
                return

            for parent_id in node.parent_ids:
                if parent_id not in visited:
                    parent = self._nodes.get(parent_id)
                    if parent:
                        ancestors.append(parent)
                        traverse(parent_id)

        traverse(node_id)
        return ancestors

    def get_step_history(self, step_id: str) -> list[HistoryNode]:
        """Get all history nodes for a specific step."""
        nodes = [node for node in self._nodes.values() if node.step_id == step_id]
        return sorted(nodes, key=lambda n: n.timestamp)

    def get_nodes_by_type(self, event_type: HistoryNodeType) -> list[HistoryNode]:
        """Get all nodes of a specific type."""
        return [node for node in self._nodes.values() if node.type == event_type]

    def get_path_to_root(self, node_id: str) -> list[HistoryNode]:
        """Get the path from a node to the root (first node)."""
        path: list[HistoryNode] = []
        current_id: str | None = node_id

        while current_id:
            node = self._nodes.get(current_id)
            if node is None:
                break
            path.append(node)

            # Get first parent (main path)
            if node.parent_ids:
                current_id = node.parent_ids[0]
            else:
                current_id = None

        return path

    def get_timeline(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[HistoryNode]:
        """
        Get nodes in chronological order within a time range.

        Args:
            start: Start time (inclusive)
            end: End time (inclusive)

        Returns:
            Sorted list of nodes
        """
        nodes = list(self._nodes.values())

        if start:
            nodes = [n for n in nodes if n.timestamp >= start]
        if end:
            nodes = [n for n in nodes if n.timestamp <= end]

        return sorted(nodes, key=lambda n: n.timestamp)

    def export_dag(self) -> dict[str, Any]:
        """
        Export the entire DAG as a dictionary.

        Useful for visualization and analysis.
        """
        return {
            "project_id": self.project_id,
            "nodes": [self._node_to_dict(n) for n in self._nodes.values()],
            "head": self._head,
            "total_nodes": len(self._nodes),
        }

    def export_for_visualization(self) -> dict[str, Any]:
        """
        Export DAG in a format suitable for visualization tools.

        Returns nodes and edges for tools like D3.js or Graphviz.
        """
        nodes = []
        edges = []

        for node in self._nodes.values():
            nodes.append(
                {
                    "id": node.id,
                    "type": node.type.value,
                    "step_id": node.step_id,
                    "timestamp": node.timestamp.isoformat(),
                    "label": f"{node.type.value}{'/' + node.step_id if node.step_id else ''}",
                }
            )

            for parent_id in node.parent_ids:
                edges.append(
                    {
                        "source": parent_id,
                        "target": node.id,
                    }
                )

        return {"nodes": nodes, "edges": edges}

    def find_fork_points(self) -> list[HistoryNode]:
        """Find nodes that have multiple children (fork points)."""
        child_counts: dict[str, int] = {}
        for node in self._nodes.values():
            for parent_id in node.parent_ids:
                child_counts[parent_id] = child_counts.get(parent_id, 0) + 1

        return [
            self._nodes[node_id]
            for node_id, count in child_counts.items()
            if count > 1 and node_id in self._nodes
        ]

    def find_merge_points(self) -> list[HistoryNode]:
        """Find nodes that have multiple parents (merge points)."""
        return [node for node in self._nodes.values() if len(node.parent_ids) > 1]

    # =========================================================================
    # CONVENIENCE METHODS FOR COMMON EVENTS
    # =========================================================================

    def record_plan_created(
        self,
        plan_data: dict[str, Any],
        canonical_spec_hash: str,
    ) -> str:
        """Record plan creation event."""
        return self.record(
            HistoryNodeType.PLAN_CREATED,
            {"plan": plan_data},
            canonical_spec_hash=canonical_spec_hash,
        )

    def record_step_assigned(
        self,
        step_id: str,
        builder_spec_snapshot: str,
    ) -> str:
        """Record step assignment to Builder."""
        return self.record(
            HistoryNodeType.STEP_ASSIGNED,
            {"step_id": step_id},
            step_id=step_id,
            builder_spec_snapshot=builder_spec_snapshot,
        )

    def record_step_committed(
        self,
        step_id: str,
        commit_hash: str,
        files_changed: list[str],
        spec_changes_proposed: int,
    ) -> str:
        """Record Builder committing a step."""
        return self.record(
            HistoryNodeType.STEP_COMMITTED,
            {
                "commit_hash": commit_hash,
                "files_changed": files_changed,
                "spec_changes_proposed": spec_changes_proposed,
            },
            step_id=step_id,
        )

    def record_spec_evaluation(
        self,
        step_id: str,
        decisions: list[tuple[str, str, str | None]],
        escalations_count: int,
    ) -> str:
        """Record Specification Reviewer evaluation."""
        return self.record(
            HistoryNodeType.SPEC_EVAL,
            {
                "decisions": [
                    {"change_id": d[0], "decision": d[1], "reason": d[2]} for d in decisions
                ],
                "escalations_count": escalations_count,
            },
            step_id=step_id,
        )

    def record_code_evaluation(
        self,
        step_id: str,
        findings_count: int,
        blocking_count: int,
        verdict: str,
        batch_id: str | None = None,
    ) -> str:
        """Record Code Reviewer evaluation."""
        return self.record(
            HistoryNodeType.CODE_EVAL,
            {
                "findings_count": findings_count,
                "blocking_count": blocking_count,
                "verdict": verdict,
                "batch_id": batch_id,
            },
            step_id=step_id,
        )

    def record_spec_update(
        self,
        step_id: str,
        updates_applied: list[str],
        builder_spec_snapshot: str,
    ) -> str:
        """Record specification updates applied."""
        return self.record(
            HistoryNodeType.SPEC_UPDATE,
            {"updates_applied": updates_applied},
            step_id=step_id,
            builder_spec_snapshot=builder_spec_snapshot,
        )

    def record_feedback_generated(
        self,
        step_id: str,
        verdict: str,
        proceed_to: str | None,
    ) -> str:
        """Record feedback document generation."""
        return self.record(
            HistoryNodeType.FEEDBACK_GEN,
            {
                "verdict": verdict,
                "proceed_to": proceed_to,
            },
            step_id=step_id,
        )

    def record_human_decision(
        self,
        step_id: str,
        escalation_id: str,
        decision: str,
        rationale: str | None,
    ) -> str:
        """Record human decision on escalation."""
        return self.record(
            HistoryNodeType.HUMAN_DECISION,
            {
                "escalation_id": escalation_id,
                "decision": decision,
                "rationale": rationale,
            },
            step_id=step_id,
        )

    def record_step_reviewed(
        self,
        step_id: str,
        verdict: str,
        findings_resolved: int,
        findings_remaining: int,
    ) -> str:
        """Record step review completion."""
        return self.record(
            HistoryNodeType.STEP_REVIEWED,
            {
                "verdict": verdict,
                "findings_resolved": findings_resolved,
                "findings_remaining": findings_remaining,
            },
            step_id=step_id,
        )

    def record_step_decomposed(
        self,
        step_id: str,
        sub_task_count: int,
        reason: str,
    ) -> str:
        """Record that a step was decomposed into sub-tasks by the planner."""
        return self.record(
            HistoryNodeType.STEP_DECOMPOSED,
            {
                "sub_task_count": sub_task_count,
                "reason": reason,
            },
            step_id=step_id,
        )

    def record_context_reset(
        self,
        step_id: str,
        reason: str,
        tokens_before: int,
        tokens_after: int,
    ) -> str:
        """Record Builder context reset."""
        return self.record(
            HistoryNodeType.CONTEXT_RESET,
            {
                "reason": reason,
                "tokens_before": tokens_before,
                "tokens_after": tokens_after,
            },
            step_id=step_id,
        )

    # =========================================================================
    # ANALYSIS
    # =========================================================================

    def get_step_summary(self, step_id: str) -> dict[str, Any]:
        """Get a summary of a step's history."""
        nodes = self.get_step_history(step_id)

        summary: dict[str, Any] = {
            "step_id": step_id,
            "events": len(nodes),
            "start_time": None,
            "end_time": None,
            "committed": False,
            "reviewed": False,
            "findings_count": 0,
            "spec_changes": 0,
            "human_decisions": 0,
        }

        for node in nodes:
            if summary["start_time"] is None:
                summary["start_time"] = node.timestamp
            summary["end_time"] = node.timestamp

            if node.type == HistoryNodeType.STEP_COMMITTED:
                summary["committed"] = True
                summary["spec_changes"] = node.data.get("spec_changes_proposed", 0)

            if node.type == HistoryNodeType.CODE_EVAL:
                summary["findings_count"] = node.data.get("findings_count", 0)

            if node.type == HistoryNodeType.STEP_REVIEWED:
                summary["reviewed"] = True

            if node.type == HistoryNodeType.HUMAN_DECISION:
                summary["human_decisions"] += 1

        return summary

    def get_project_summary(self) -> dict[str, Any]:
        """Get a summary of the entire project history."""
        nodes = list(self._nodes.values())
        if not nodes:
            return {"total_nodes": 0}

        nodes_by_type: dict[str, int] = {}
        for node in nodes:
            type_name = node.type.value
            nodes_by_type[type_name] = nodes_by_type.get(type_name, 0) + 1

        # Get unique steps
        steps = set(n.step_id for n in nodes if n.step_id)

        return {
            "project_id": self.project_id,
            "total_nodes": len(nodes),
            "nodes_by_type": nodes_by_type,
            "total_steps": len(steps),
            "start_time": min(n.timestamp for n in nodes),
            "last_activity": max(n.timestamp for n in nodes),
            "head": self._head,
        }
