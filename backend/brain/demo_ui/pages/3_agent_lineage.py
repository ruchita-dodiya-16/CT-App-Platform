"""Agent lineage view."""

from __future__ import annotations

import streamlit as st
from lib.brain_client import flatten_atom_items, render_connection_status, request, structured_query

st.set_page_config(page_title="Agent Lineage", layout="wide")
render_connection_status()

st.title("Agent Lineage")
st.caption("Show each agent action, output, consumed context, applied policy, and human oversight.")

agent_actions = flatten_atom_items(structured_query(atom_type="provenance", limit=200))
agent_ids = sorted(
    {
        item.get("agent_id") or (item.get("payload") or {}).get("agent_id")
        for item in agent_actions
        if item.get("agent_id") or (item.get("payload") or {}).get("agent_id")
    }
)

selected_agent = st.selectbox("Agent ID", options=agent_ids)
since = st.text_input("Since", value="90d")
limit = st.slider("Limit", 10, 500, 100, step=10)

if selected_agent:
    lineage = request(
        "GET",
        f"/v1/agent-actions/{selected_agent}/lineage",
        params={"since": since, "limit": limit},
    )
    st.metric("Lineage Items", lineage.get("count", 0))

    for item in lineage.get("items", []):
        prov = item.get("provenance") or {}
        label = prov.get("output_summary") or prov.get("output_kind") or prov.get("atom_id")
        with st.expander(f"{prov.get('created_at', '')} - {label}", expanded=False):
            col1, col2, col3 = st.columns(3)
            col1.write(f"Model: `{prov.get('model_id') or 'unknown'}`")
            col2.write(f"Outcome: `{prov.get('outcome') or 'pending'}`")
            col3.write(f"Oversight: `{prov.get('oversight_model') or 'unknown'}`")
            st.write("Outputs")
            st.json(item.get("outputs") or [])
            st.write("Context Consumed")
            st.json(item.get("context_consumed") or [])
            st.write("Policies Applied")
            st.json(item.get("policies_applied") or [])
else:
    st.info("No ProvenanceAtom records with agent_id found yet.")
