"""Interactive graph explorer - renders the full engineering brain."""

from __future__ import annotations

import html
import json
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from lib.brain_client import (
    flatten_atom_items,
    raw_query,
    render_connection_status,
    structured_query,
)

_TYPE_COLORS = {
    "change": "#4FC3F7",
    "decision": "#FFB74D",
    "discussion": "#AED581",
    "policy": "#F06292",
    "governance_trace": "#CE93D8",
    "review": "#4DB6AC",
    "merge": "#90A4AE",
    "provenance": "#7986CB",
    "verification": "#FFF176",
    "incident": "#E57373",
    "threat": "#FF8A65",
    "dependency": "#A1887F",
    "external_intel": "#26A69A",
    "known_exploited": "#D32F2F",
    "exploitability": "#F9A825",
    "cwe": "#8E24AA",
    "mitre_technique": "#3949AB",
    "mitre_capec": "#5E35B1",
    "adversarial_ai": "#00897B",
    "defensive_technique": "#43A047",
    "compliance_framework": "#6D4C41",
}

_TYPE_SIZES = {
    "change": 35,
    "decision": 28,
    "discussion": 22,
    "policy": 32,
    "provenance": 26,
    "verification": 24,
    "review": 22,
    "threat": 30,
    "incident": 30,
    "external_intel": 26,
    "known_exploited": 28,
    "exploitability": 24,
    "cwe": 24,
    "mitre_technique": 24,
    "mitre_capec": 24,
    "adversarial_ai": 24,
    "defensive_technique": 24,
    "compliance_framework": 24,
}


def _short_label(raw_node: dict[str, Any], fallback: str) -> str:
    text = raw_node.get("title") or raw_node.get("summary") or fallback
    return str(text).replace("\n", " ")[:28]


def _detail_title(raw_node: dict[str, Any], node_type: str) -> str:
    text = raw_node.get("title") or raw_node.get("summary") or raw_node.get("id")
    return f"{node_type.replace('_', ' ').title()}: {text}"


def _standalone_graph_html(
    *,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> str:
    """Build a full-page graph view that can be opened in a new tab."""
    network_nodes = []
    for node in nodes:
        node_type = node.get("type") or "unknown"
        node_id = str(node.get("id") or "")
        network_nodes.append(
            {
                "id": node_id,
                "label": _short_label(node, node_type),
                "title": _detail_title(node, node_type),
                "group": node_type,
                "color": _TYPE_COLORS.get(node_type, "#B0BEC5"),
                "value": _TYPE_SIZES.get(node_type, 20),
            }
        )

    network_edges = [
        {
            "from": edge["source"],
            "to": edge["target"],
            "label": edge.get("type") or "",
            "arrows": "to",
            "color": {"color": "#607D8B", "opacity": 0.55},
            "font": {"size": 9, "align": "middle", "color": "#455A64"},
        }
        for edge in edges
        if edge.get("source") and edge.get("target")
    ]

    legend = "".join(
        f'<span class="legend-item"><span style="color:{color};">●</span> '
        f"{html.escape(label.replace('_', ' ').title())}</span>"
        for label, color in _TYPE_COLORS.items()
    )
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>Context Brain Graph</title>
  <script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
  <style>
    html, body, #graph {{
      width: 100%;
      height: 100%;
      margin: 0;
      background: #f8fafc;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    .toolbar {{
      position: fixed;
      z-index: 10;
      top: 12px;
      left: 12px;
      right: 12px;
      padding: 10px 12px;
      border: 1px solid #d8e0e8;
      border-radius: 12px;
      background: rgba(255,255,255,0.94);
      box-shadow: 0 8px 28px rgba(15,23,42,0.12);
    }}
    .title {{
      font-weight: 700;
      margin-right: 16px;
    }}
    .legend-item {{
      display: inline-block;
      margin-right: 10px;
      font-size: 12px;
      color: #334155;
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <span class="title">Context Brain</span>
    {legend}
  </div>
  <div id="graph"></div>
  <script>
    const nodes = new vis.DataSet({json.dumps(network_nodes)});
    const edges = new vis.DataSet({json.dumps(network_edges)});
    const container = document.getElementById("graph");
    const options = {{
      autoResize: true,
      interaction: {{ hover: true, tooltipDelay: 80, navigationButtons: true, keyboard: true }},
      nodes: {{
        shape: "dot",
        scaling: {{ min: 18, max: 44, label: {{ enabled: true, min: 11, max: 18 }} }},
        font: {{ size: 13, face: "Inter, Arial", color: "#1e293b", strokeWidth: 4, strokeColor: "#ffffff" }},
        borderWidth: 2,
        shadow: {{ enabled: true, size: 8, x: 1, y: 2 }}
      }},
      edges: {{
        smooth: {{ enabled: true, type: "dynamic", roundness: 0.45 }},
        width: 1.2,
        length: 260
      }},
      physics: {{
        enabled: true,
        solver: "forceAtlas2Based",
        forceAtlas2Based: {{
          gravitationalConstant: -95,
          centralGravity: 0.012,
          springLength: 260,
          springConstant: 0.045,
          damping: 0.72,
          avoidOverlap: 1.0
        }},
        stabilization: {{ enabled: true, iterations: 900, fit: true }}
      }}
    }};
    new vis.Network(container, {{nodes, edges}}, options);
  </script>
</body>
</html>"""


st.set_page_config(page_title="Graph Explorer", layout="wide")
render_connection_status()

st.title("Knowledge Graph Explorer")
st.caption("Your engineering team's collective memory - every action, decision, conversation, and policy connected in real time.")

col_filter1, col_filter2 = st.columns([2, 1])
with col_filter1:
    show_all = st.checkbox("Show full brain (all entity types)", value=True)
    include_external_catalog = st.checkbox(
        "Include full external threat catalog",
        value=False,
        help=(
            "Off keeps the graph focused on this org's PRs, Slack, policies, "
            "decisions, threats, and dependencies, while still showing external "
            "intel that is connected to them. Turn on to browse the full shared "
            "CVE/MITRE/OWASP/NIST catalog."
        ),
    )
    atom_type = st.selectbox(
        "Focus on entity type",
        [
            "change",
            "decision",
            "discussion",
            "policy",
            "governance_trace",
            "review",
            "merge",
            "provenance",
            "verification",
            "incident",
            "threat",
            "dependency",
            "external_intel",
            "known_exploited",
            "exploitability",
            "cwe",
            "mitre_technique",
            "mitre_capec",
            "adversarial_ai",
            "defensive_technique",
            "compliance_framework",
        ],
        disabled=show_all,
    )
with col_filter2:
    limit = st.slider("Density", min_value=25, max_value=500, value=150, step=25)
    change_id = st.text_input("Optional change filter")

if show_all:
    items = []
    core_types = [
        "change",
        "decision",
        "discussion",
        "policy",
        "provenance",
        "verification",
        "review",
        "threat",
        "dependency",
    ]
    external_types = [
        "external_intel",
        "known_exploited",
        "exploitability",
        "cwe",
        "mitre_technique",
        "mitre_capec",
        "adversarial_ai",
        "defensive_technique",
        "compliance_framework",
    ]
    for t in core_types + (external_types if include_external_catalog else []):
        items.extend(flatten_atom_items(structured_query(atom_type=t, change_id=change_id or None, limit=limit)))
else:
    items = flatten_atom_items(
        structured_query(atom_type=atom_type, change_id=change_id or None, limit=limit)
    )

with st.expander(f"Data Points ({len(items)} entities captured)", expanded=False):
    st.dataframe(
        [
            {
                "id": item.get("id") or item.get("atom_id"),
                "type": item.get("type"),
                "title": item.get("title") or item.get("summary"),
                "source": item.get("source_system"),
                "change_id": item.get("change_id"),
            }
            for item in items
        ],
        use_container_width=True,
    )

st.subheader("The Brain")

cypher_all = """
MATCH (n:Atom)
WHERE n.org_id = $org_id
  AND n.superseded_by IS NULL
WITH n ORDER BY n.event_time DESC LIMIT $limit
OPTIONAL MATCH (n)-[r]-(m:Atom)
WHERE (m.org_id = $org_id OR m.org_id = 0) AND m.superseded_by IS NULL
RETURN
  collect(DISTINCT n {.id, .type, .title, .summary}) AS seed_nodes,
  collect(DISTINCT m {.id, .type, .title, .summary}) AS neighbors,
  collect(DISTINCT {source: startNode(r).id, target: endNode(r).id, type: type(r)}) AS edges
"""

cypher_all_with_external_catalog = """
MATCH (n:Atom)
WHERE (n.org_id = $org_id OR n.org_id = 0)
  AND n.superseded_by IS NULL
WITH n ORDER BY n.event_time DESC LIMIT $limit
OPTIONAL MATCH (n)-[r]-(m:Atom)
WHERE (m.org_id = $org_id OR m.org_id = 0) AND m.superseded_by IS NULL
RETURN
  collect(DISTINCT n {.id, .type, .title, .summary}) AS seed_nodes,
  collect(DISTINCT m {.id, .type, .title, .summary}) AS neighbors,
  collect(DISTINCT {source: startNode(r).id, target: endNode(r).id, type: type(r)}) AS edges
"""

cypher_filtered = """
MATCH (n:Atom)
WHERE (n.org_id = $org_id OR n.org_id = 0)
  AND n.superseded_by IS NULL
  AND ($atom_type IS NULL OR n.type = $atom_type)
  AND ($change_id IS NULL OR n.change_id = $change_id OR n.id = $change_id)
WITH n ORDER BY n.event_time DESC LIMIT $limit
OPTIONAL MATCH (n)-[r]-(m:Atom)
WHERE (m.org_id = $org_id OR m.org_id = 0)
RETURN
  collect(DISTINCT n {.id, .type, .title, .summary}) AS seed_nodes,
  collect(DISTINCT m {.id, .type, .title, .summary}) AS neighbors,
  collect(DISTINCT {source: startNode(r).id, target: endNode(r).id, type: type(r)}) AS edges
"""

if show_all:
    graph = raw_query(
        cypher_all_with_external_catalog if include_external_catalog else cypher_all,
        {"limit": limit},
    )
else:
    graph = raw_query(
        cypher_filtered,
        {"atom_type": atom_type, "change_id": change_id or None, "limit": limit},
    )

row: dict[str, Any] = (graph.get("items") or [{}])[0] if graph else {}

try:
    from streamlit_agraph import Config, Edge, Node, agraph

    raw_nodes_by_id: dict[str, dict[str, Any]] = {}
    nodes_by_id: dict[str, Node] = {}
    for raw_node in (row.get("seed_nodes") or []) + (row.get("neighbors") or []):
        if not raw_node or not raw_node.get("id"):
            continue
        node_id = raw_node["id"]
        node_type = raw_node.get("type") or "unknown"
        raw_nodes_by_id[node_id] = raw_node
        nodes_by_id[node_id] = Node(
            id=node_id,
            label=_short_label(raw_node, node_type),
            title=_detail_title(raw_node, node_type),
            size=_TYPE_SIZES.get(node_type, 20),
            color=_TYPE_COLORS.get(node_type, "#B0BEC5"),
        )
    edges = [
        Edge(
            source=edge["source"],
            target=edge["target"],
            label=edge.get("type") or "",
            color="#546E7A",
        )
        for edge in row.get("edges") or []
        if edge.get("source") and edge.get("target")
    ]
    if nodes_by_id:
        st.caption(f"{len(nodes_by_id)} entities | {len(edges)} connections")
        standalone_html = _standalone_graph_html(
            nodes=list(raw_nodes_by_id.values()),
            edges=[edge for edge in row.get("edges") or [] if edge.get("source") and edge.get("target")],
        )
        html_blob = json.dumps(standalone_html).replace("</script>", "<\\/script>")
        components.html(
            f"""
            <button id="open-graph"
              style="display:inline-block;margin:0 0 12px 0;padding:9px 14px;border:0;border-radius:8px;
                     background:#0f766e;color:white;text-decoration:none;font-weight:600;cursor:pointer;">
              Open large graph in new tab
            </button>
            <script>
              const html = {html_blob};
              const button = document.getElementById("open-graph");
              button.addEventListener("click", () => {{
                const blob = new Blob([html], {{ type: "text/html" }});
                const url = URL.createObjectURL(blob);
                const win = window.open(url, "_blank", "noopener,noreferrer");
                if (!win) {{
                  button.textContent = "Popup blocked - allow popups and click again";
                  button.style.background = "#b45309";
                }}
                setTimeout(() => URL.revokeObjectURL(url), 60000);
              }});
            </script>
            """,
            height=54,
        )
        agraph(
            nodes=list(nodes_by_id.values()),
            edges=edges,
            config=Config(
                width="100%",
                height=820,
                directed=True,
                nodeHighlightBehavior=True,
                highlightColor="#FFEB3B",
                collapsible=False,
                physics=True,
                hierarchical=False,
                solver="forceAtlas2Based",
                minVelocity=0.35,
                maxVelocity=35,
                stabilization=True,
                fit=True,
                timestep=0.35,
                nodeSpacing=280,
                treeSpacing=360,
            ),
        )
        legend_cols = st.columns(len(_TYPE_COLORS))
        for i, (t, c) in enumerate(_TYPE_COLORS.items()):
            legend_cols[i % len(legend_cols)].markdown(
                f'<span style="color:{c};">&#11044;</span> {t.replace("_", " ").title()}',
                unsafe_allow_html=True,
            )
    else:
        st.info("No graph data returned. Ensure the Brain stack is running and data has been ingested.")
except Exception:
    st.info("Install streamlit-agraph for interactive graph rendering: pip install streamlit-agraph")
    st.json(json.loads(json.dumps(row, default=str)))
