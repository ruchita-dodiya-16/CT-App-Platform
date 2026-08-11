"""Tests for tasks.worker_config and tasks.queues."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tasks.queues import QUEUE_CONFIG, TASK_ROUTES
from tasks.worker_config import WORKER_POOLS, compute_pool_sizes, get_docker_compose_worker_command


class TestQueueConfig:
    def test_priority_order(self):
        priorities = [v["priority"] for v in QUEUE_CONFIG.values()]
        assert max(priorities) == 9
        assert min(priorities) == 1

    def test_has_essential_queues(self):
        assert "critical" in QUEUE_CONFIG
        assert "default" in QUEUE_CONFIG
        assert "governance" in QUEUE_CONFIG

    def test_task_routes(self):
        assert "tasks.governance_tasks.*" in TASK_ROUTES


class TestWorkerPools:
    def test_pools_defined(self):
        assert "critical" in WORKER_POOLS
        assert "default" in WORKER_POOLS
        assert "background" in WORKER_POOLS

    def test_resource_pct_sums_to_one(self):
        total = sum(p["resource_pct"] for p in WORKER_POOLS.values())
        assert abs(total - 1.0) < 0.01

    def test_compute_pool_sizes(self):
        sizes = compute_pool_sizes()
        for name, pool in sizes.items():
            assert pool["min"] >= 1
            assert pool["max"] >= pool["min"]
            assert len(pool["queues"]) > 0

    def test_docker_compose_command(self):
        cmd = get_docker_compose_worker_command("critical")
        assert "--queues=critical,governance" in cmd
        assert "--autoscale=" in cmd
        assert "-n critical@" in cmd

    def test_docker_compose_unknown_pool(self):
        import pytest

        with pytest.raises(ValueError):
            get_docker_compose_worker_command("nonexistent")
