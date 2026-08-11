"""Provenance deep dive."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib.brain_client import flatten_atom_items, render_connection_status, request, structured_query

st.set_page_config(page_title="Provenance", layout="wide")
render_connection_status()

st.title("Provenance Deep Dive")
st.caption("Answer who acted, what context was consumed, what policies applied, and who reviewed.")

changes = flatten_atom_items(structured_query(atom_type="change", limit=100))
change_ids = [item.get("id") or item.get("atom_id") for item in changes]
change_ids = [item for item in change_ids if item]

selected = st.selectbox("Change", options=change_ids)
explain = st.toggle("Ask assembler for auditor narrative", value=True)

if selected:
    lineage = request(
        "GET",
        f"/v1/changes/{selected}/provenance",
        params={"explain": explain},
        timeout=45.0,
    )
    change = lineage.get("change") or {}

    st.subheader(change.get("title") or selected)
    st.write(change.get("summary") or "")

    if lineage.get("explain_narrative"):
        st.info(lineage["explain_narrative"])

    col1, col2, col3 = st.columns(3)
    col1.metric("Provenance Atoms", len(lineage.get("provenance_atoms") or []))
    col2.metric("Context Atoms", len(lineage.get("context_consumed") or []))
    col3.metric("Policies", len(lineage.get("policies_applied") or []))

    if lineage.get("chain_hash"):
        st.write(f"Audit chain: `{lineage['chain_hash']}`")

    prov_atoms = lineage.get("provenance_atoms") or []
    if prov_atoms:
        perf_data = []
        for pa in prov_atoms:
            if any(pa.get(k) for k in ("latency_ms", "input_tokens", "output_tokens", "cost_usd")):
                perf_data.append(
                    {
                        "agent_id": pa.get("agent_id") or "unknown",
                        "model_id": pa.get("model_id") or "unknown",
                        "latency_ms": pa.get("latency_ms") or 0,
                        "input_tokens": pa.get("input_tokens") or 0,
                        "output_tokens": pa.get("output_tokens") or 0,
                        "cost_usd": pa.get("cost_usd") or 0.0,
                    }
                )
        if perf_data:
            st.subheader("Agent Performance")
            st.dataframe(pd.DataFrame(perf_data), use_container_width=True)

    tab_names = ["Agents", "Context", "Policies", "Human Reviewers", "Triggered By", "Raw"]
    tabs = st.tabs(tab_names)
    with tabs[0]:
        st.json(lineage.get("provenance_atoms") or [])
    with tabs[1]:
        st.json(lineage.get("context_consumed") or [])
    with tabs[2]:
        st.json(lineage.get("policies_applied") or [])
    with tabs[3]:
        st.json(lineage.get("human_reviewers") or [])
    with tabs[4]:
        st.json(lineage.get("triggered_by") or [])
    with tabs[5]:
        st.json(lineage)
else:
    st.info("No changes found yet.")
