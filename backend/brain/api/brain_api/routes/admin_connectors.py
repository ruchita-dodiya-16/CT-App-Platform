"""Admin generic-connector YAML store (postgres-brain `generic_connector_config`)."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_admin, require_org_access
from brain_api.governance.audit import audit_writer

router = APIRouter(prefix="/admin", tags=["admin"])


def _spec_hash(spec_yaml: str) -> str:
    return hashlib.sha256(spec_yaml.encode("utf-8")).hexdigest()


@router.get("/connectors")
async def list_connectors(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    org_id: Annotated[int | None, Query()] = None,
) -> dict[str, Any]:
    require_admin(claims)
    oid = require_org_access(claims, org_id if org_id is not None else claims.org_id)
    aw = await audit_writer()
    rows = await aw.pool.fetch(
        """
        SELECT config_id, org_id, mode, config, status, spec_yaml, created_at,
               promoted_at, updated_at
        FROM generic_connector_config
        WHERE org_id = $1
        ORDER BY updated_at DESC, created_at DESC
        """,
        oid,
    )
    items: list[dict[str, Any]] = []
    for r in rows:
        cfg = r["config"]
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except json.JSONDecodeError:
                cfg = {}
        items.append(
            {
                "config_id": r["config_id"],
                "org_id": r["org_id"],
                "mode": r["mode"],
                "config": cfg or {},
                "status": r["status"],
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                "promoted_at": r["promoted_at"].isoformat() if r["promoted_at"] else None,
            }
        )
    return {"items": items, "count": len(items)}


class UploadConnectorBody(BaseModel):
    org_id: int = Field(..., ge=1)
    config_id: str = Field(..., min_length=1)
    yaml_text: str = Field(..., validation_alias="yaml")
    mode: str = Field(default="dry_run")

    model_config = {"populate_by_name": True}


@router.post("/connectors")
async def upload_connector(
    body: UploadConnectorBody,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    require_admin(claims)
    require_org_access(claims, body.org_id)
    try:
        parsed = yaml.safe_load(body.yaml_text)
    except yaml.YAMLError as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"invalid yaml: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "yaml must be a mapping")
    yaml_id = parsed.get("config_id")
    if yaml_id and str(yaml_id) != body.config_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"config_id mismatch: body={body.config_id!r} yaml={yaml_id!r}",
        )
    h = _spec_hash(body.yaml_text)
    aw = await audit_writer()
    await aw.pool.execute(
        """
        INSERT INTO generic_connector_config
            (config_id, org_id, name, spec_yaml, spec_hash, status, created_by,
             mode, config)
        VALUES ($1, $2, $3, $4, $5, 'staging', $6, $7, $8::jsonb)
        ON CONFLICT (org_id, config_id) DO UPDATE SET
            name = EXCLUDED.name,
            spec_yaml = EXCLUDED.spec_yaml,
            spec_hash = EXCLUDED.spec_hash,
            mode = EXCLUDED.mode,
            config = EXCLUDED.config,
            updated_at = now(),
            status = 'staging',
            promoted_at = NULL
        """,
        body.config_id,
        body.org_id,
        body.config_id,
        body.yaml_text,
        h,
        claims.sub,
        body.mode,
        parsed,
    )
    return {"ok": True, "config_id": body.config_id, "mode": body.mode}


class PromoteBody(BaseModel):
    org_id: int = Field(..., ge=1)


@router.post("/connectors/{config_id}/promote")
async def promote_connector(
    config_id: Annotated[str, Path(min_length=1)],
    body: PromoteBody,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    require_admin(claims)
    require_org_access(claims, body.org_id)
    aw = await audit_writer()
    res = await aw.pool.execute(
        """
        UPDATE generic_connector_config
        SET status = 'promoted',
            mode = 'live',
            promoted_at = now(),
            updated_at = now()
        WHERE org_id = $1 AND config_id = $2
        """,
        body.org_id,
        config_id,
    )
    if not res.endswith("UPDATE 1"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "connector not found")
    return {"ok": True, "config_id": config_id, "mode": "live", "status": "promoted"}
