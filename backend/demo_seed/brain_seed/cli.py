"""CLI for the demo Brain industry-pack seeder."""

from __future__ import annotations

import argparse
import sys

from demo_seed.brain_seed.core import render_plan_text, seed_industry_brain


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed demo Brain atoms for an industry pack.")
    parser.add_argument("--industry", required=True, help="Industry pack slug, e.g. fintech")
    parser.add_argument("--org-id", required=True, type=int, help="Organization ID to scope seeded atoms")
    parser.add_argument("--reset", action="store_true", help="Plan/delete only demo Brain atoms for this industry and org")
    parser.add_argument("--dry-run", action="store_true", help="Print the action plan without touching services")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    try:
        plan = seed_industry_brain(
            args.industry,
            args.org_id,
            pack=args.industry,
            reset=args.reset,
            dry_run=args.dry_run,
        )
        print(render_plan_text(plan))
        return 0
    except Exception as exc:
        print(f"brain-seed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
