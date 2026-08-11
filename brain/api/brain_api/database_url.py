from __future__ import annotations

from sqlalchemy.engine import URL

from brain_api.config import get_settings


def get_database_url() -> str:
    settings = get_settings()
    if settings.BRAIN_DATABASE_URL:
        return settings.BRAIN_DATABASE_URL
    return URL.create(
        "postgresql+psycopg",
        username=settings.PGB_USER,
        password=settings.PGB_PASSWORD,
        host=settings.PGB_HOST,
        port=settings.PGB_PORT,
        database=settings.PGB_DATABASE,
    ).render_as_string(hide_password=False)
