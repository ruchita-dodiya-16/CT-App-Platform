"""Change lifecycle timeline."""

from __future__ import annotations

import streamlit as st

from lib.brain_client import flatten_atom_items, render_connection_status, request, structured_query


st.set_page_config(page_title="Change Timeline", layout="wide")
render_connection_status()

st.title("Change Timeline")
st.caption("Tell the lifecycle story for a PR: open, discussion, policy check, review, merge.")

changes = flatten_atom_items(structured_query(atom_type="change", limit=100))
change_options = {
    (item.get("id") or item.get("atom_id")): item
    for item in changes
    if item.get("id") or item.get("atom_id")
}

selected = st.selectbox(
    "Change",
    options=list(change_options.keys()),
    format_func=lambda value: f"{value} - {change_options[value].get('title') or change_options[value].get('summary') or ''}",
)

if selected:
    timeline = request("GET", f"/v1/changes/{selected}/timeline")
    graph = request("GET", f"/v1/changes/{selected}/graph")

    current = change_options[selected]
    col1, col2, col3 = st.columns(3)
    col1.metric("Status", current.get("status") or "unknown")
    col2.metric("Readiness", current.get("readiness_band") or "n/a")
    col3.metric("Source", current.get("source_system") or "unknown")

    st.subheader("Timeline")
    events = timeline.get("items") or timeline.get("events") or []
    if events:
        for event in events:
            title = event.get("title") or event.get("summary") or event.get("type") or "event"
            timestamp = event.get("event_time") or event.get("created_at") or ""
            with st.expander(f"{timestamp} - {title}", expanded=False):
                st.json(event)
    else:
        related = flatten_atom_items(
            structured_query(change_id=selected, limit=100)
        )
        for event in related:
            title = event.get("title") or event.get("summary") or event.get("type")
            timestamp = event.get("event_time") or event.get("created_at") or ""
            with st.expander(f"{timestamp} - {title}", expanded=False):
                st.json(event)

    st.subheader("Graph Response")
    st.json(graph)
else:
    st.info("No changes found yet.")
