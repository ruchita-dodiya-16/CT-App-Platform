"""
Resolve SQLAlchemy database URL for runtime and Alembic.

When ``DB_HOST=postgres`` (Docker Compose service name), build a psycopg URL from
``DB_USER`` / ``DB_PASSWORD`` / ``DB_NAME`` so passwords with special characters
work and a host ``DATABASE_URL`` pointing at cloud-sql-proxy is ignored.
"""

import os

from dotenv import load_dotenv

load_dotenv()


def get_database_url() -> str:
    from sqlalchemy.engine import URL

    host = (os.getenv("DB_HOST") or "").strip()
    if host:
        # Build from individual parts so SQLAlchemy percent-encodes special
        # characters in the password (e.g. "@") automatically.  Constructing
        # the URL string manually in docker-compose.prod.yml causes the raw
        # "@" in passwords to be mis-parsed as the host/user separator.
        return URL.create(
            "postgresql+psycopg",
            username=os.getenv("DB_USER", "ct_user"),
            password=os.getenv("DB_PASSWORD") or "",
            host=host,
            port=int(os.getenv("DB_PORT", "5432")),
            database=os.getenv("DB_NAME", "cognitivtrust"),
        ).render_as_string(hide_password=False)
    url = os.getenv("DATABASE_URL")
    if not url:
        raise ValueError(
            "DATABASE_URL is not set. For local Compose, set DB_HOST "
            "(see docker-compose.dev.yml / docker-compose.prod.yml)."
        )
    return url
