"""
Database configuration with optimized connection pooling.

Configured for high concurrency with:
- Connection pool (20 base + 30 overflow = 50 max)
- Connection recycling every 30 minutes
- Health checks on checkout
"""

from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from database.database_url import get_database_url

DATABASE_URL = get_database_url()

# Optimized connection pool for high concurrency
# Supports 50 concurrent connections (20 base + 30 overflow)
engine = create_engine(
    DATABASE_URL,
    poolclass=QueuePool,
    pool_size=20,  # Base connections
    max_overflow=30,  # Burst capacity (total: 50)
    pool_timeout=30,  # Wait for connection (seconds)
    pool_recycle=1800,  # Recycle connections every 30 min
    pool_pre_ping=True,  # Verify connection health on checkout
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,  # Don't expire objects after commit
)


@contextmanager
def get_db_session():
    """
    Context manager for database sessions.
    Ensures proper cleanup even on exceptions.

    Usage:
        with get_db_session() as session:
            user = session.query(User).first()
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db():
    """FastAPI dependency for database sessions."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
