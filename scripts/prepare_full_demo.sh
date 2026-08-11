#!/usr/bin/env bash
set -euo pipefail

# One-shot multi-industry demo preparation.
#
# Assumptions:
# - Docker containers are running.
# - The same shared external apps/accounts are already connected at least once
#   in plugin_configs, or credentials are present in backend/demo_seed/secrets.demo.yaml.
# - The repository source is available on the host running this script.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_CONTAINER="${BACKEND_CONTAINER:-backend}"
BRAIN_CONTAINER="${BRAIN_CONTAINER:-brain-api}"

PACKS=(
  "1 fintech"
  "2 healthcare"
  "3 ecommerce"
  "4 saas"
  "5 insurance"
  "6 govpublic"
  "7 manufacturing"
  "8 media"
)

echo "Preparing full multi-industry demo..."

if ! docker ps >/dev/null 2>&1; then
  echo "Docker is not available. Start Docker Desktop and re-run this script." >&2
  exit 1
fi

echo "Deploying governance route patch into ${BACKEND_CONTAINER}..."
docker cp "${ROOT_DIR}/backend/api/v1/routes/governance_changes.py" \
  "${BACKEND_CONTAINER}:/app/api/v1/routes/governance_changes.py"
docker cp "${ROOT_DIR}/backend/api/v1/routes/plugins.py" \
  "${BACKEND_CONTAINER}:/app/api/v1/routes/plugins.py"
docker cp "${ROOT_DIR}/backend/brain/api/brain_api/compliance/control_map.py" \
  "${BRAIN_CONTAINER}:/app/brain_api/compliance/control_map.py"
docker cp "${ROOT_DIR}/backend/demo_seed/seed_demo.py" \
  "${BACKEND_CONTAINER}:/app/demo_seed/seed_demo.py"
docker cp "${ROOT_DIR}/backend/demo_seed/lib" \
  "${BACKEND_CONTAINER}:/app/demo_seed/"
docker cp "${ROOT_DIR}/backend/demo_seed/full_demo_surface_seed.py" \
  "${BACKEND_CONTAINER}:/tmp/full_demo_surface_seed.py"

echo "Seeding Postgres industry packs..."
for item in "${PACKS[@]}"; do
  read -r org_id pack <<<"${item}"
  docker exec -i "${BACKEND_CONTAINER}" python -m demo_seed.seed_demo \
    --org-id "${org_id}" \
    --pack "${pack}" \
    --days 90 \
    --reset
done

echo "Syncing shared plugin connections and company repo allowlists..."
docker exec -i "${BACKEND_CONTAINER}" python - <<'PY'
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import text

from demo_seed.lib.db import get_session

PACKS = {
    1: "fintech",
    2: "healthcare",
    3: "ecommerce",
    4: "saas",
    5: "insurance",
    6: "govpublic",
    7: "manufacturing",
    8: "media",
}
CATEGORIES = {
    "github": "version_control",
    "slack": "chat",
    "notion": "knowledge_base",
    "linear": "ticket_orchestration",
    "atlassian_forge": "ticket_orchestration",
    "atlassian_forge_jira": "ticket_orchestration",
    "atlassian_forge_confluence": "knowledge_base",
    "cursor": "ide",
}
ROOT = Path("/app/demo_seed/industries")


def _jsonish(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except Exception:
            return default
    return value


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text()) or {}


def _repos_for_pack(pack: str) -> list[str]:
    data = _load_yaml(ROOT / pack / "repos.yaml")
    return [f"jimil-ct/{pack}-{repo['name']}" for repo in data.get("repos", [])]


def _source_rows(db) -> dict[str, dict[str, Any]]:
    rows = db.execute(
        text(
            """
            SELECT *
            FROM plugin_configs
            WHERE status = 'connected'
              AND plugin_id = ANY(:plugin_ids)
            ORDER BY
              CASE WHEN access_token IS NOT NULL OR credentials IS NOT NULL THEN 0 ELSE 1 END,
              org_id
            """
        ),
        {"plugin_ids": list(CATEGORIES)},
    ).mappings()
    sources: dict[str, dict[str, Any]] = {}
    for row in rows:
        sources.setdefault(row["plugin_id"], dict(row))
    return sources


with get_session() as db:
    sources = _source_rows(db)
    for org_id, pack in PACKS.items():
        allowed_repos = _repos_for_pack(pack)
        for plugin_id, category in CATEGORIES.items():
            source = sources.get(plugin_id)
            provider_data = _jsonish(source.get("provider_data") if source else None, {})
            config = _jsonish(source.get("config") if source else None, {})
            if plugin_id == "github":
                provider_data = {
                    **provider_data,
                    "github_org": "jimil-ct",
                    "allowed_repos": allowed_repos,
                    "allowed_repo_prefixes": [f"jimil-ct/{pack}-"],
                    "demo_industry": pack,
                }
                integration_identifier = f"jimil-ct:{pack}"
            else:
                provider_data = {
                    **provider_data,
                    "demo_industry": pack,
                    "allowed_repo_prefixes": [f"jimil-ct/{pack}-"],
                }
                integration_identifier = f"{pack}:{plugin_id}"

            db.execute(
                text(
                    """
                    INSERT INTO plugin_configs (
                        org_id, plugin_id, category, status, config, credentials,
                        credential_type, credential_status, credential_last_validated,
                        credential_error, integration_identifier, access_token,
                        refresh_token, token_scope, provider_data, connected_at,
                        disconnected_at, updated_at
                    )
                    VALUES (
                        :org_id, :plugin_id, :category, 'connected',
                        CAST(:config AS json), :credentials,
                        :credential_type, 'valid', :now,
                        NULL, :integration_identifier, :access_token,
                        :refresh_token, :token_scope, CAST(:provider_data AS jsonb),
                        :now, NULL, :now
                    )
                    ON CONFLICT (org_id, plugin_id) DO UPDATE SET
                        category = EXCLUDED.category,
                        status = 'connected',
                        config = EXCLUDED.config,
                        credentials = COALESCE(EXCLUDED.credentials, plugin_configs.credentials),
                        credential_type = COALESCE(EXCLUDED.credential_type, plugin_configs.credential_type),
                        credential_status = 'valid',
                        credential_last_validated = EXCLUDED.credential_last_validated,
                        credential_error = NULL,
                        integration_identifier = EXCLUDED.integration_identifier,
                        access_token = COALESCE(EXCLUDED.access_token, plugin_configs.access_token),
                        refresh_token = COALESCE(EXCLUDED.refresh_token, plugin_configs.refresh_token),
                        token_scope = COALESCE(EXCLUDED.token_scope, plugin_configs.token_scope),
                        provider_data = EXCLUDED.provider_data,
                        connected_at = COALESCE(plugin_configs.connected_at, EXCLUDED.connected_at),
                        disconnected_at = NULL,
                        updated_at = EXCLUDED.updated_at
                    """
                ),
                {
                    "org_id": org_id,
                    "plugin_id": plugin_id,
                    "category": category,
                    "config": json.dumps(config),
                    "credentials": source.get("credentials") if source else None,
                    "credential_type": source.get("credential_type") if source else None,
                    "integration_identifier": integration_identifier,
                    "access_token": source.get("access_token") if source else None,
                    "refresh_token": source.get("refresh_token") if source else None,
                    "token_scope": source.get("token_scope") if source else None,
                    "provider_data": json.dumps(provider_data),
                    "now": datetime.utcnow(),
                },
            )

    db.execute(
        text(
            """
            UPDATE plugin_configs
            SET status='disconnected',
                credential_status='revoked',
                disconnected_at=COALESCE(disconnected_at, now()),
                updated_at=now()
            WHERE plugin_id='azure_devops'
              AND org_id = ANY(:org_ids)
            """
        ),
        {"org_ids": list(PACKS)},
    )
    db.commit()
print("Plugin connections synced for all demo orgs.")
PY

echo "Building Brain seed payload..."
python3 - <<'PY' > /tmp/full_demo_seed_payload.json
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path("backend/demo_seed/industries")
PACKS = {
    "fintech": 1,
    "healthcare": 2,
    "ecommerce": 3,
    "saas": 4,
    "insurance": 5,
    "govpublic": 6,
    "manufacturing": 7,
    "media": 8,
}


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text()) if path.exists() else {}


payload = []
for pack, org_id in PACKS.items():
    root = ROOT / pack
    payload.append(
        {
            "industry": pack,
            "org_id": org_id,
            "org": load(root / "org.yaml") or {},
            "repos": (load(root / "repos.yaml") or {}).get("repos", []),
            "tickets": (load(root / "tickets.yaml") or {}).get("tickets", []),
            "docs": (load(root / "docs.yaml") or {}).get("docs", []),
            "policies": (load(root / "governance" / "policies.yaml") or {}).get("policies", []),
        }
    )
print(json.dumps(payload))
PY

echo "Seeding Brain graph..."
docker cp /tmp/full_demo_seed_payload.json "${BRAIN_CONTAINER}:/tmp/full_demo_seed_payload.json"
docker cp /tmp/full_demo_seed_payload.json "${BACKEND_CONTAINER}:/tmp/full_demo_seed_payload.json"
echo "Seeding UI-visible documents, repos, project links, and activity events..."
docker exec "${BACKEND_CONTAINER}" python /tmp/full_demo_surface_seed.py
docker cp "${ROOT_DIR}/backend/demo_seed/full_demo_brain_seed.py" \
  "${BRAIN_CONTAINER}:/tmp/full_demo_brain_seed.py"
docker exec "${BRAIN_CONTAINER}" python /tmp/full_demo_brain_seed.py

echo "Restarting backend and Brain API to load route/control-map changes..."
docker restart "${BACKEND_CONTAINER}" >/dev/null
docker restart "${BRAIN_CONTAINER}" >/dev/null

echo "Full demo is prepared."
echo "Login with the demo presenter account and switch orgs from the organization menu."
