"""DAG visualization for build history using NetworkX + Plotly."""

from typing import Any

import networkx as nx
import plotly.graph_objects as go
from nicegui import ui

# Node type → color mapping (matches HistoryNodeType enum values)
NODE_COLORS: dict[str, str] = {
    "plan_created": "#9b59b6",
    "plan_reviewed": "#8e44ad",
    "step_assigned": "#3498db",
    "step_committed": "#27ae60",
    "step_reviewed": "#2ecc71",
    "spec_eval": "#9b59b6",
    "code_eval": "#e67e22",
    "spec_update": "#3498db",
    "feedback_gen": "#f1c40f",
    "human_decision": "#1abc9c",
    "context_reset": "#95a5a6",
}


def build_networkx_graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> nx.DiGraph:
    """Build a NetworkX DiGraph from history nodes and edges."""
    graph = nx.DiGraph()

    for node in nodes:
        node_id = node.get("id", "")
        graph.add_node(
            node_id,
            type=node.get("type", "unknown"),
            step_id=node.get("step_id", ""),
            timestamp=node.get("timestamp", ""),
            data=node.get("data", {}),
        )

    for edge in edges:
        src = edge.get("source", edge.get("from", ""))
        tgt = edge.get("target", edge.get("to", ""))
        if src and tgt:
            graph.add_edge(src, tgt)

    return graph


def _compute_layout(graph: nx.DiGraph) -> dict[str, tuple[float, float]]:
    """Compute node positions, preferring graphviz layout if available."""
    if len(graph) == 0:
        return {}

    layout: dict[str, tuple[float, float]]
    try:
        layout = nx.nx_agraph.graphviz_layout(graph, prog="dot")
    except Exception:
        try:
            layout = nx.spring_layout(graph, seed=42)
        except Exception:
            # Fallback to simple linear layout
            layout = {node: (float(i), 0.0) for i, node in enumerate(graph.nodes())}
    return layout


def render_dag_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    height: int = 600,
) -> None:
    """Render a DAG visualization inside a NiceGUI context.

    Uses NetworkX for layout and Plotly for rendering.
    """
    if not nodes:
        ui.label("No history data for DAG visualization").classes("text-gray-500 italic")
        return

    graph = build_networkx_graph(nodes, edges)
    pos = _compute_layout(graph)

    if not pos:
        ui.label("Could not compute graph layout").classes("text-gray-500 italic")
        return

    # Extract edge coordinates
    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    for src, tgt in graph.edges():
        if src in pos and tgt in pos:
            x0, y0 = pos[src]
            x1, y1 = pos[tgt]
            edge_x.extend([x0, x1, None])
            edge_y.extend([y0, y1, None])

    edge_trace = go.Scatter(
        x=edge_x,
        y=edge_y,
        line={"width": 1, "color": "#888"},
        hoverinfo="none",
        mode="lines",
    )

    # Extract node coordinates, colors, and labels
    node_x = []
    node_y = []
    node_colors = []
    node_text = []
    node_hover = []

    for node_id in graph.nodes():
        if node_id not in pos:
            continue
        x, y = pos[node_id]
        node_x.append(x)
        node_y.append(y)

        attrs = graph.nodes[node_id]
        node_type = attrs.get("type", "unknown")
        step_id = attrs.get("step_id", "")
        timestamp = attrs.get("timestamp", "")

        node_colors.append(NODE_COLORS.get(node_type, "#95a5a6"))
        node_text.append(node_type.replace("_", " ").title()[:15])

        hover_parts = [f"<b>{node_type.replace('_', ' ').title()}</b>"]
        if step_id:
            hover_parts.append(f"Step: {step_id}")
        if timestamp:
            time_part = timestamp.split("T")[-1][:8] if "T" in timestamp else timestamp
            hover_parts.append(f"Time: {time_part}")
        node_hover.append("<br>".join(hover_parts))

    node_trace = go.Scatter(
        x=node_x,
        y=node_y,
        mode="markers+text",
        hoverinfo="text",
        hovertext=node_hover,
        text=node_text,
        textposition="top center",
        textfont={"size": 8},
        marker={
            "size": 12,
            "color": node_colors,
            "line": {"width": 1, "color": "white"},
        },
    )

    fig = go.Figure(
        data=[edge_trace, node_trace],
        layout=go.Layout(
            showlegend=False,
            hovermode="closest",
            margin={"b": 10, "l": 10, "r": 10, "t": 10},
            xaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
            yaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
            plot_bgcolor="white",
            height=height,
        ),
    )

    ui.plotly(fig).classes("w-full")
