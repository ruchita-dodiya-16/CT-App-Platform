from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException

from brain_api.config import PRSFlags, prs_flags
from brain_api.dependencies.auth import JWTClaims, get_jwt_claims
from brain_api.neo4j_client import Neo4jClient, neo4j_client
from brain_api.redis_client import RedisClient, redis_client
from brain_api.redpanda_client import RedpandaProducer, redpanda_producer
from brain_api.services.prs_broker import PRSBroker, build_broker


def get_prs_flags() -> PRSFlags:
    return prs_flags()


def require_flag(
    key: str,
    detail: str,
) -> Callable[[PRSFlags], PRSFlags]:
    def dependency(flags: Annotated[PRSFlags, Depends(get_prs_flags)]) -> PRSFlags:
        if not getattr(flags, key):
            raise HTTPException(status_code=503, detail=detail)
        return flags

    return dependency


require_prs_v2_enabled = require_flag("PRS_V2_ENABLED", "PRS v2 disabled")
require_rollup_enabled = require_flag("PRS_PROJECT_ROLLUP_ENABLED", "project readiness disabled")
require_projection_enabled = require_flag("PRS_PROJECTION_ENABLED", "projection disabled")
require_broker_enabled = require_flag("PRS_BROKER_ENABLED", "broker disabled")


async def get_neo_dependency() -> Neo4jClient:
    return await neo4j_client()


async def get_redis_dependency() -> RedisClient:
    return await redis_client()


async def get_redpanda_dependency() -> RedpandaProducer:
    return await redpanda_producer()


async def get_broker_dependency(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    flags: Annotated[PRSFlags, Depends(get_prs_flags)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
) -> PRSBroker:
    return await build_broker(
        claims=claims,
        flags=flags,
        neo_dep=neo_dep,
        redis_dep=redis_dep,
    )
