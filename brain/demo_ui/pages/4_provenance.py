"""Provenance deep dive."""

from __future__ import annotations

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

    tabs = st.tabs(["Agents", "Context", "Policies", "Human Reviewers", "Raw"])
    with tabs[0]:
        st.json(lineage.get("provenance_atoms") or [])
    with tabs[1]:
        st.json(lineage.get("context_consumed") or [])
    with tabs[2]:
        st.json(lineage.get("policies_applied") or [])
    with tabs[3]:
        st.json(lineage.get("human_reviewers") or [])
    with tabs[4]:
        st.json(lineage)
else:
    st.info("No changes found yet.")
