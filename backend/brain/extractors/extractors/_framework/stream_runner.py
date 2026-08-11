"""Long-running Redpanda consumers for every `WebhookExtractor`.

Docker `brain-extractor-realtime` runs Celery workers only; this module is the
entrypoint for `brain-extractor-stream`, which supervises `consume_loop()` on
all webhook-style extractors so `raw.*` events materialise into Neo4j (see
`brain/GETTING_STARTED.md` §7).
"""

from __future__ import annotations

import asyncio
import logging
import signal

from extractors.azure_devops_extractor.extractor import AzureDevOpsExtractor
from extractors.change_correlator.correlator import ChangeCorrelator
from extractors.code_extractor.extractor import CodeExtractor
from extractors.docs_extractor.extractor import DocsExtractor
from extractors.github_extractor.extractor import GitHubExtractor
from extractors.governance_extractor.extractor import GovernanceExtractor
from extractors.ide_extractor.extractor import IDEExtractor
from extractors.project_analysis_extractor.extractor import ProjectAnalysisExtractor
from extractors.provenance_extractor.extractor import ProvenanceExtractor
from extractors.slack_extractor.extractor import SlackExtractor
from extractors.ticket_extractor.extractor import TicketExtractor
from extractors.verification_extractor.extractor import VerificationExtractor

log = logging.getLogger("brain_extractors.stream_runner")


def _webhook_extractors():
    return [
        ChangeCorrelator(),
        GitHubExtractor(),
        AzureDevOpsExtractor(),
        IDEExtractor(),
        SlackExtractor(),
        GovernanceExtractor(),
        TicketExtractor(),
        DocsExtractor(),
        ProjectAnalysisExtractor(),
        CodeExtractor(),
        VerificationExtractor(),
        ProvenanceExtractor(),
    ]


async def _run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    extractors = _webhook_extractors()
    tasks = [asyncio.create_task(x.consume_loop(), name=x.name) for x in extractors]
    log.info("stream_runner booted count=%s names=%s", len(tasks), [x.name for x in extractors])

    def _request_shutdown() -> None:
        log.info("shutdown requested")
        for t in tasks:
            t.cancel()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown)
        except NotImplementedError:
            pass

    results = await asyncio.gather(*tasks, return_exceptions=True)
    errors = [r for r in results if isinstance(r, BaseException) and not isinstance(r, asyncio.CancelledError)]
    if errors:
        log.error("extractor task failures: %s", errors)
        raise errors[0]


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
