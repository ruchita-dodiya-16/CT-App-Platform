"""``/v2/*`` PRS read-side proxy router.

Every request that hits this router is an authenticated browser call
that we forward to the Brain service. The router is intentionally thin
— it does no business logic, no DB calls, and no schema validation
beyond what FastAPI provides for the path parameter. All policy
(tenant isolation, role checks, response shape) is enforced by
brain-api on the receiving end, and our forwarder mints a tightly
scoped JWT so brain-api's checks operate on the same user identity
the platform authenticated.

The single catch-all route exists so we don't have to re-declare every
v2 endpoint here when brain-api adds new ones — the contract lives in
the Brain repo, and the platform stays agnostic.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from services.brain_bridge.read_proxy import proxy_to_brain
from services.rbac import get_current_user

router = APIRouter(
    prefix="/v2",
    tags=["PRS"],
)


@router.api_route(
    "/{path:path}",
    methods=["GET", "POST"],
    include_in_schema=False,
)
async def proxy_prs(
    path: str,
    request: Request,
    user: dict = Depends(get_current_user),
) -> Response:
    """Forward any ``/v2/<subpath>`` request to brain-api.

    Allowed methods are limited to GET and POST: the public Brain v2
    surface is read-side and idempotent re-compute. PUT/PATCH/DELETE are
    not used by any v2 endpoint today; if they ever are, add them
    explicitly here to keep the surface small and auditable.
    """
    return await proxy_to_brain(
        request=request,
        user=user,
        target_subpath=path,
    )
