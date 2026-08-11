"""Priority queue definitions for Celery.

Higher numeric priority = processed first.
"""

from __future__ import annotations

from typing import Dict

QUEUE_CONFIG: Dict[str, dict] = {
    "critical": {"priority": 9, "exchange": "tasks", "routing_key": "priority.9"},
    "governance": {"priority": 8, "exchange": "tasks", "routing_key": "priority.8"},
    "webhooks": {"priority": 7, "exchange": "tasks", "routing_key": "priority.7"},
    "analysis": {"priority": 5, "exchange": "tasks", "routing_key": "priority.5"},
    "default": {"priority": 3, "exchange": "tasks", "routing_key": "priority.3"},
    "notifications": {"priority": 2, "exchange": "tasks", "routing_key": "priority.2"},
    "cleanup": {"priority": 1, "exchange": "tasks", "routing_key": "priority.1"},
}


TASK_ROUTES: Dict[str, dict] = {
    "tasks.governance_tasks.*": {"queue": "governance"},
    "tasks.agent_tasks.*": {"queue": "analysis"},
    "tasks.webhook_tasks.*": {"queue": "webhooks"},
    "tasks.plugin_tasks.*": {"queue": "default"},
    "tasks.notification_tasks.*": {"queue": "notifications"},
    "tasks.integration_tasks.*": {"queue": "default"},
    "tasks.document_tasks.*": {"queue": "analysis"},
}


def get_celery_queues():
    """Return ``kombu.Queue`` list for Celery app configuration."""
    from kombu import Queue

    return [Queue(name, exchange=cfg["exchange"], routing_key=cfg["routing_key"]) for name, cfg in QUEUE_CONFIG.items()]
