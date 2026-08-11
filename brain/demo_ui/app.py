"""Context Brain demo UI for stakeholder walkthroughs."""

from __future__ import annotations

import streamlit as st

from lib.brain_client import (
    flatten_atom_items,
    render_connection_status,
    structured_query,
)


st.set_page_config(
    page_title="Context Brain Demo",
    page_icon="CB",
    layout="wide",
)

render_connection_status()

st.title("Context Brain Demo")
st.caption(
    "Real GitHub PRs, Slack discussions, governance policies, provenance, "
    "and compliance evidence in one graph-backed view."
)

col1, col2, col3, col4 = st.columns(4)

with st.spinner("Loading graph summary..."):
    changes = flatten_atom_items(structured_query(atom_type="change", limit=50))
    decisions = flatten_atom_items(structured_query(atom_type="decision", limit=50))
    policies = flatten_atom_items(structured_query(atom_type="policy", limit=50))
    provenance = flatten_atom_items(structured_query(atom_type="provenance", limit=50))

col1.metric("Changes", len(changes))
col2.metric("Decisions", len(decisions))
col3.metric("Policies", len(policies))
col4.metric("Agent Actions", len(provenance))

st.subheader("Demo Flow")
st.markdown(
    """
1. Open **Knowledge Graph Explorer** to show how PRs, Slack messages, policies, and reviews connect.
2. Use **Change Timeline** to tell the story of a specific PR from open to review and merge.
3. Use **Agent Lineage** and **Provenance Deep Dive** to answer who acted, what context was used, and what policies applied.
4. Use **Compliance Dashboard** to produce SOC2 / ISO 27001 / EU AI Act evidence from the same graph.
5. Close with **Natural Language Query** for stakeholder Q&A.
"""
)

if changes:
    st.subheader("Recent Changes")
    st.dataframe(
        [
            {
                "id": item.get("id") or item.get("atom_id"),
                "title": item.get("title") or item.get("summary"),
                "status": item.get("status"),
                "readiness": item.get("readiness_band"),
                "repo": item.get("repo"),
            }
            for item in changes[:10]
        ],
        use_container_width=True,
    )
else:
    st.info(
        "No ChangeAtom records found yet. Open the GitHub PRs and ensure the "
        "Brain extractor/linker stack is running."
    )
