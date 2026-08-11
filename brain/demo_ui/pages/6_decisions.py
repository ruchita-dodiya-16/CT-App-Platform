"""Decision ledger page."""

from __future__ import annotations

import streamlit as st

from lib.brain_client import render_connection_status, request


st.set_page_config(page_title="Decision Ledger", layout="wide")
render_connection_status()

st.title("Decision Ledger")
st.caption("Show rationale, alternatives, actors, repo, and change links for engineering decisions.")

service = st.text_input("Service filter")
topic = st.text_input("Topic filter")
repo = st.text_input("Repo filter")
limit = st.slider("Limit", 10, 500, 100, step=10)

params = {"limit": limit}
if service:
    params["service"] = service
if topic:
    params["topic"] = topic
if repo:
    params["repo"] = repo

decisions = request("GET", "/v1/decisions", params=params)
items = decisions.get("items") or []

st.metric("Decisions", decisions.get("count", len(items)))

for item in items:
    title = item.get("title") or item.get("summary") or item.get("id")
    with st.expander(title, expanded=False):
        col1, col2, col3 = st.columns(3)
        col1.write(f"Actor: `{item.get('actor') or 'unknown'}`")
        col2.write(f"Repo: `{item.get('repo') or 'unknown'}`")
        col3.write(f"Change: `{item.get('change_id') or 'none'}`")
        st.write(item.get("evidence") or item.get("summary") or "")
        st.json(item)

if not items:
    st.info("No DecisionAtom records found yet. Open the PRs and wait for GitHub extraction.")
