"""
Integration layer between backend services and the AI engine.

This package provides safe, isolated wrappers for invoking AI agents
from backend code (governance hooks, API routes, Celery tasks).
All agent failures are caught here — the backend never breaks.
"""
