"""golden_set_generator — synthesizes golden tasks from production traces.

Two sources:
  1. high-confidence FeedbackAtoms (delegates to golden_set_curator)
  2. champion-challenger losers (challenger wins → captured for follow-up review)

Output JSON files land in `brain/eval/golden_set/_curated/`.
Run ad-hoc: ``python -m brain.tools.golden_set_generator --since 7d``.
"""

from __future__ import annotations

import argparse
import asyncio


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="7d", help="lookback window, e.g. 7d / 24h")
    parser.add_argument(
        "--source", choices=["feedback", "ab", "both"], default="feedback"
    )
    args = parser.parse_args()

    if args.source in ("feedback", "both"):
        from brain_eval.golden_set_curator import run as curator_run

        asyncio.run(curator_run())
    if args.source in ("ab", "both"):
        from brain_eval.champion_challenger import run as ab_run

        asyncio.run(ab_run())


if __name__ == "__main__":
    main()
