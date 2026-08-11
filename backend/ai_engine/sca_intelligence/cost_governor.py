# SCA v2.5 - Spec §10 Cost governor
from __future__ import annotations

from datetime import datetime, timezone


class CostGovernor:
    def __init__(self, redis_client, *, daily_budget: int, sliding_window_seconds: int = 86400) -> None:
        self.redis_client = redis_client
        self.daily_budget = daily_budget
        self.sliding_window_seconds = sliding_window_seconds

    async def check_and_charge(self, *, org_id: int, agent_key: str, est_tokens: int) -> bool:
        key = self._key(org_id)
        value = self.redis_client.incrby(key, int(est_tokens))
        self.redis_client.expire(key, self.sliding_window_seconds)
        return int(value) <= self.daily_budget

    async def record_actual(self, *, org_id: int, agent_key: str, actual_tokens: int) -> None:
        self.redis_client.incrby(self._key(org_id), int(actual_tokens))
        self.redis_client.expire(self._key(org_id), self.sliding_window_seconds)

    @staticmethod
    def per_finding_cap(agent_key: str) -> int:
        return {"explainer": 1, "remediator": 5}.get(agent_key, 1)

    @staticmethod
    def _key(org_id: int) -> str:
        day = datetime.now(timezone.utc).date().isoformat()
        return f"sca_ai:cost:{org_id}:{day}"
