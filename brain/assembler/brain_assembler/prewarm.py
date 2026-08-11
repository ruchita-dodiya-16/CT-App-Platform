"""Prewarm — Celery task that builds PR-review AND change_view bundles when
a PR opens, plus an in-process consumer that subscribes to `brain.prewarm`
on Redpanda for fire-and-forget triggers from the API."""

from __future__ import annotations

import asyncio
import json

from aiokafka import AIOKafkaConsumer

from brain_assembler.config import get_settings
from brain_assembler.types import AssembleRequest


async def consume_prewarm_loop() -> None:  # pragma: no cover - long-running
    """Consume `brain.prewarm` events and warm the cache for both bundles."""
    from brain_assembler.service import build_for_strategy  # local to avoid cycle

    settings = get_settings()
    consumer = AIOKafkaConsumer(
        "brain.prewarm",
        bootstrap_servers=settings.REDPANDA_BOOTSTRAP,
        group_id="brain-assembler-prewarm",
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        auto_offset_reset="latest",
    )
    await consumer.start()
    try:
        async for msg in consumer:
            event = msg.value
            org_id = event.get("org_id")
            change_id = event.get("change_id")
            pr_id = event.get("pr_id")
            repo = event.get("repo")
            if not org_id:
                continue
            tasks = []
            if pr_id and repo:
                tasks.append(
                    build_for_strategy(
                        AssembleRequest(
                            org_id=org_id,
                            strategy="pr_review",
                            actor="prewarm",
                            inputs={
                                "repo": repo,
                                "pr_id": pr_id,
                                "change_id": change_id,
                            },
                        )
                    )
                )
            if change_id:
                tasks.append(
                    build_for_strategy(
                        AssembleRequest(
                            org_id=org_id,
                            strategy="change_view",
                            actor="prewarm",
                            inputs={"change_id": change_id},
                        )
                    )
                )
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        await consumer.stop()
