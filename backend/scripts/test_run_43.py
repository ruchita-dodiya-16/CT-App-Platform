"""Test script: run baseline analysis for project 43 directly."""

import logging
import sys
import time

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stdout,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

import uuid

from tasks.pr_analysis_tasks import _run_baseline_analysis_impl

job_id = str(uuid.uuid4())
print(f"Starting baseline analysis: org_id=1, project_id=43, job_id={job_id}")
start = time.time()
result = _run_baseline_analysis_impl(1, 43, job_id)
elapsed = time.time() - start
print(f"Result: {result}")
print(f"Elapsed: {elapsed:.1f}s")
