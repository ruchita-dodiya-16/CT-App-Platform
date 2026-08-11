"""Natural language compliance query page."""

from __future__ import annotations

import streamlit as st

from lib.brain_client import render_connection_status, request


st.set_page_config(page_title="Natural Language Query", layout="wide")
render_connection_status()

st.title("Natural Language Query")
st.caption("Ask stakeholder questions against compliance evidence and provenance.")

framework = st.selectbox("Optional framework", ["", "soc2", "iso_27001", "eu_ai_act"])
question = st.text_area(
    "Question",
    value="Which agent-produced changes have evidence of human review?",
    height=120,
)

examples = [
    "Which security-related changes were reviewed by a human?",
    "What evidence supports SOC2 change management for the encryption PRs?",
    "Which policies applied to the eNote encryption changes?",
    "Were any AI actions autonomous, and what context did they consume?",
    "Where are the gaps in human oversight evidence?",
]

with st.expander("Good demo questions", expanded=False):
    for item in examples:
        st.write(f"- {item}")

if st.button("Ask Context Brain") and question:
    result = request(
        "POST",
        "/v1/compliance/ask",
        json={
            "question": question,
            "framework": framework or None,
        },
        timeout=60.0,
    )
    st.subheader("Answer")
    st.write(result.get("answer") or "No answer returned.")
    col1, col2 = st.columns(2)
    col1.metric("Result Count", result.get("result_count") or 0)
    col2.write(f"Chain hash: `{result.get('chain_hash') or 'n/a'}`")
    with st.expander("Cypher Used", expanded=False):
        st.code(result.get("cypher_used") or "", language="cypher")
