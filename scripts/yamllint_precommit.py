"""Run yamllint on files read as UTF-8.

The upstream yamllint CLI opens paths with ``open(path, newline='')``, which on
Windows uses the process locale (often cp1252) and crashes on UTF-8 YAML that
contains non-ASCII (e.g. box-drawing in ``.github/workflows/cicd.yml``).
This entry point loads content with ``encoding='utf-8'`` and calls the linter API.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

from yamllint import linter
from yamllint.config import YamlLintConfig, YamlLintConfigError
from yamllint.linter import PROBLEM_LEVELS


def _parsable(problem: Any, filename: str) -> str:
    return (
        f"{filename}:{problem.line}:{problem.column}: "
        f"[{problem.level}] {problem.message}"
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-c", "--config-file", default=".yamllint.yml")
    parser.add_argument("--format", default="parsable", choices=("parsable",))
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)

    config_path = Path(args.config_file)
    if not config_path.is_file():
        print(f"Config not found: {config_path}", file=sys.stderr)
        return 255
    try:
        conf = YamlLintConfig(file=str(config_path.resolve()))
    except YamlLintConfigError as exc:
        print(exc, file=sys.stderr)
        return 255

    max_level = 0
    cwd = Path.cwd()

    for path in args.files:
        try:
            rel = path.relative_to(cwd)
            path_for_conf = rel.as_posix()
        except ValueError:
            path_for_conf = path.as_posix()

        if conf.is_file_ignored(path_for_conf):
            continue

        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(exc, file=sys.stderr)
            return 255
        except UnicodeDecodeError as exc:
            print(f"{path_for_conf}: not valid UTF-8 ({exc})", file=sys.stderr)
            return 255

        for problem in linter.run(text, conf, path_for_conf):
            max_level = max(max_level, PROBLEM_LEVELS[problem.level])
            if args.format == "parsable":
                print(_parsable(problem, path_for_conf))

    if max_level == PROBLEM_LEVELS["error"]:
        return 1
    if max_level == PROBLEM_LEVELS["warning"]:
        return 2 if os.environ.get("YAMLLINT_STRICT") == "1" else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
