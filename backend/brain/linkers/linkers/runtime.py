"""Real-time linker worker entrypoint.

Boots one event loop and runs every real-time linker as an asyncio task.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from linkers.ast_linker import ASTLinker
from linkers.change_edge_linker import ChangeEdgeLinker
from linkers.config import get_settings
from linkers.decision_linker import DecisionLinker
from linkers.docs_edge_linker import DocsEdgeLinker
from linkers.intel_overlay_linker import IntelOverlayLinker
from linkers.policy_match_linker import PolicyMatchLinker
from linkers.threat_linker import ThreatLinker
from linkers.work_edge_linker import WorkEdgeLinker

logging.basicConfig(level=get_settings().BRAIN_LOG_LEVEL)
log = logging.getLogger("brain_linkers.runtime")


async def main() -> None:
    linkers = [
        ASTLinker(),
        ThreatLinker(),
        DecisionLinker(),
        IntelOverlayLinker(),
        PolicyMatchLinker(),
        ChangeEdgeLinker(),
        WorkEdgeLinker(),
        DocsEdgeLinker(),
    ]
    log.info("starting %d real-time linkers", len(linkers))
    tasks = [asyncio.create_task(linker.run(), name=linker.name) for linker in linkers]

    loop = asyncio.get_event_loop()
    stop_event = asyncio.Event()

    def _stop() -> None:
        log.info("shutdown signal received")
        for linker in linkers:
            linker.stop()
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            pass

    await stop_event.wait()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
