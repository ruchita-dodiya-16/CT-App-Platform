"""v2 PRS routes."""

from __future__ import annotations

from fastapi import FastAPI

from brain_api.routes_v2 import changes_list, changes_readiness, presentation, projects_readiness, readiness_analytics_v2


def include_v2_routers(app: FastAPI, settings: object) -> None:
    if not getattr(settings, "PRS_V2_ENABLED", False):
        return
    app.include_router(changes_readiness.router, prefix="/v2")
    app.include_router(changes_list.router, prefix="/v2")
    app.include_router(projects_readiness.router, prefix="/v2")
    app.include_router(readiness_analytics_v2.router, prefix="/v2")
    app.include_router(presentation.router, prefix="/v2")


__all__ = [
    "changes_list",
    "changes_readiness",
    "presentation",
    "projects_readiness",
    "readiness_analytics_v2",
    "include_v2_routers",
]
