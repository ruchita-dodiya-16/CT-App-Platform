"""Compliance evidence dashboard."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st
from lib.brain_client import render_connection_status, request

st.set_page_config(page_title="Compliance Dashboard", layout="wide")
render_connection_status()

st.title("Compliance Dashboard")
st.caption("Generate evidence from the graph for SOC2, ISO 27001, and EU AI Act controls.")

framework = st.selectbox("Framework", ["soc2", "iso_27001", "eu_ai_act"])
period = st.text_input("Period", value="90d")
scope = st.text_input("Optional repo scope")

col1, col2 = st.columns(2)
with col1:
    coverage = request(
        "GET",
        "/v1/compliance/coverage",
        params={
            "framework": framework,
            "since": period,
            "remediation": True,
            "executive": True,
        },
        timeout=60.0,
    )
with col2:
    evidence = request(
        "POST",
        "/v1/compliance/evidence",
        json={
            "framework": framework,
            "period": period,
            "scope": scope or None,
        },
        timeout=60.0,
    )

st.metric("Overall Coverage", f"{coverage.get('overall_coverage_pct', 0):.1f}%")
st.metric("Gaps", coverage.get("gap_count", 0))

controls = coverage.get("controls") or []
if controls:
    df = pd.DataFrame(controls)
    st.plotly_chart(
        px.bar(
            df,
            x="control_id",
            y="coverage_pct",
            color="severity",
            title="Control Coverage",
        ),
        use_container_width=True,
    )
    st.dataframe(df, use_container_width=True)

if coverage.get("executive_summary"):
    st.subheader("Executive Summary")
    st.info(coverage["executive_summary"])

if coverage.get("remediation"):
    st.subheader("Remediation Guidance")
    st.write(coverage["remediation"])

bundles = evidence.get("bundles") or []
if bundles:
    st.subheader("Evidence Bundles")
    bundle_summary = pd.DataFrame(
        [
            {
                "control_id": b.get("control_id"),
                "control_name": b.get("control_name"),
                "severity": b.get("severity"),
                "total_records": b.get("total_records", 0),
                "compliant_records": b.get("compliant_records", 0),
                "coverage_pct": b.get("coverage_pct", 0),
                "gap_count": b.get("gap_count", 0),
                "query_ms": b.get("query_elapsed_ms", 0),
            }
            for b in bundles
        ]
    )
    st.dataframe(bundle_summary, use_container_width=True)
    with st.expander("Raw Evidence Bundles", expanded=False):
        st.json(bundles)

chain_hashes = []
if coverage.get("chain_hash"):
    chain_hashes.append(("Coverage", coverage["chain_hash"]))
if evidence.get("chain_hash"):
    chain_hashes.append(("Evidence", evidence["chain_hash"]))
if chain_hashes:
    st.subheader("Audit Integrity")
    for label, h in chain_hashes:
        st.write(f"{label} chain: `{h}`")

if st.button("Export Signed Evidence Package"):
    export = request(
        "POST",
        "/v1/compliance/export",
        json={
            "framework": framework,
            "period": period,
            "scope": scope or None,
            "format": "json",
            "narratives": True,
            "remediation": True,
        },
        timeout=60.0,
    )
    st.subheader("Attestation")
    st.json(export.get("attestation") or {})
    st.download_button(
        "Download Evidence JSON",
        data=export.get("content") or "{}",
        file_name=f"{framework}_evidence.json",
        mime="application/json",
    )
