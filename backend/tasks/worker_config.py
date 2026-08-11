"""Celery worker pool autoscaling configuration.

Each pool defines which queues it consumes and how many workers it
should run, as a percentage of available CPU resources.
"""

from __future__ import annotations

import multiprocessing
from typing import Dict

WORKER_POOLS: Dict[str, dict] = {
    "critical": {
        "queues": ["critical", "governance"],
        "min_workers": 2,
        "max_workers": 8,
        "resource_pct": 0.30,
    },
    "default": {
        "queues": ["webhooks", "analysis", "brain_bridge", "default"],
        "min_workers": 2,
        "max_workers": 12,
        "resource_pct": 0.50,
    },
    "background": {
        "queues": ["notifications", "cleanup"],
        "min_workers": 1,
        "max_workers": 4,
        "resource_pct": 0.20,
    },
}


def compute_pool_sizes() -> Dict[str, dict]:
    """Compute actual min/max workers per pool based on available CPUs.

    Returns a dict like::

        {"critical": {"min": 2, "max": 4, "queues": [...]}, ...}
    """
    cpus = multiprocessing.cpu_count()
    result = {}
    for pool_name, cfg in WORKER_POOLS.items():
        allocated = max(1, int(cpus * cfg["resource_pct"]))
        result[pool_name] = {
            "min": min(cfg["min_workers"], allocated),
            "max": min(cfg["max_workers"], allocated),
            "queues": cfg["queues"],
        }
    return result


def get_docker_compose_worker_command(pool_name: str) -> str:
    """Generate the Celery worker command for a Docker Compose service."""
    sizes = compute_pool_sizes()
    pool = sizes.get(pool_name)
    if not pool:
        raise ValueError(f"Unknown pool: {pool_name}")
    queues = ",".join(pool["queues"])
    return (
        f"celery -A tasks.celery_app worker "
        f"--queues={queues} "
        f"--autoscale={pool['max']},{pool['min']} "
        f"--loglevel=info "
        f"-n {pool_name}@%h"
    )
