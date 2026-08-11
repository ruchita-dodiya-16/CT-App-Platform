#!/usr/bin/env python3
"""
Write a .env file from GitHub Actions context variables and secrets.

Sources (in order — later entries overwrite earlier ones on duplicate keys):
  1. ALL_VARS  env var  — JSON blob of all GitHub environment Variables (toJSON(vars))
                          Only consumed when --prefix is _S_ (the default).
  2. <PREFIX>* env vars — secrets declared in the workflow's env: block (prefix stripped)

IMAGE_TAG and IMAGE_REGISTRY are appended by the shell step after this script so they
always reflect the current run's computed value; IMAGE_TAG is skipped here to avoid
writing a stale value from vars.

Usage:
  write-dotenv.py                # reads ALL_VARS + _S_* → platform .env
  write-dotenv.py --prefix _BS_  # reads _BS_* only      → brain .env.brain
"""
import argparse
import json
import os
import sys

SKIP = {"IMAGE_TAG"}

parser = argparse.ArgumentParser()
parser.add_argument(
    "--prefix",
    default="_S_",
    help="Env-var prefix to strip when collecting secrets (default: _S_)",
)
args = parser.parse_args()
PREFIX = args.prefix

lines: dict[str, str] = {}

# Step 1 — GitHub environment Variables (auto-expands; only in default _S_ mode).
#           Adding a new variable to the GitHub environment requires no changes here.
if PREFIX == "_S_" and "ALL_VARS" in os.environ:
    for k, v in sorted(json.loads(os.environ["ALL_VARS"]).items()):
        if k not in SKIP:
            lines[k] = v

# Step 2 — Secrets declared with the configured prefix in the workflow's env: block.
#           To add a new secret: add one <PREFIX> line in each deploy job's env: block
#           and run: gh secret set NAME --env ENV --body VALUE
for k in sorted(k for k in os.environ if k.startswith(PREFIX)):
    lines[k[len(PREFIX) :]] = os.environ[k]

for k, v in lines.items():
    sys.stdout.write(f"{k}={v}\n")
