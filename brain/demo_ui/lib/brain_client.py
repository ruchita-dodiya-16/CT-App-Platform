"""Small Brain API client used by the Streamlit demo."""

from __future__ import annotations

import os
from typing import Any

import httpx
import streamlit as st


def api_base_url() -> str:
    return os.getenv("BRAIN_API_URL", "http://localhost:18080").rstrip("/")


def org_id() -> int:
    return int(os.getenv("BRAIN_ORG_ID", "1"))


def jwt_token() -> str:
    return os.getenv("BRAIN_JWT", "")


def headers() -> dict[str, str]:
    token = jwt_token()
    result = {"Content-Type": "application/json"}
    if token:
        result["Authorization"] = f"Bearer {token}"
    return result


def request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    url = f"{api_base_url()}{path}"
    try:
        with httpx.Client(timeout=timeout, headers=headers()) as client:
            response = client.request(method, url, json=json, params=params)
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as exc:
        st.error(
            f"**{method} {path}** returned HTTP {exc.response.status_code}",
            icon="🚨",
        )
        with st.expander("Response body", expanded=False):
            st.code(exc.response.text[:2000])
    except httpx.ConnectError:
        st.error(
            f"**Connection refused** — cannot reach `{api_base_url()}`. "
            "Is the Brain API running?",
            icon="🔌",
        )
    except httpx.TimeoutException:
        st.error(
            f"**{method} {path}** timed out after {timeout}s. "
            "Try increasing the timeout or reducing the query scope.",
            icon="⏱",
        )
    except Exception as exc:
        st.error(f"**{method} {path}** failed: {type(exc).__name__}: {exc}", icon="❌")
    return {}


def structured_query(
    *,
    atom_type: str | None = None,
    change_id: str | None = None,
    source_system: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "org_id": org_id(),
        "mode": "structured",
        "filter": {"limit": limit},
    }
    if atom_type:
        body["filter"]["type"] = atom_type
    if change_id:
        body["filter"]["change_id"] = change_id
    if source_system:
        body["filter"]["source_system"] = source_system
    return request("POST", "/v1/query", json=body)


def raw_query(cypher: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    body = {
        "org_id": org_id(),
        "mode": "raw_cypher",
        "cypher": cypher,
        "params": params or {},
    }
    return request("POST", "/v1/query", json=body)


def flatten_atom_items(response: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in response.get("items", []):
        if isinstance(item, dict) and isinstance(item.get("atom"), dict):
            items.append(item["atom"])
        elif isinstance(item, dict):
            items.append(item)
    return items


def render_connection_status() -> None:
    with st.sidebar:
        st.caption("Brain API")
        st.code(api_base_url(), language=None)
        st.caption(f"Org: {org_id()}")
        if not jwt_token():
            st.warning("Set BRAIN_JWT before calling protected endpoints.")
