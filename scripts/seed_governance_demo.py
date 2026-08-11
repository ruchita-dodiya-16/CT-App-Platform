"""Demo seed for the executive governance dashboards.

Idempotent: re-running drops rows the seed previously inserted (identified
by ``pr_author='demo-seed'`` for PRs and ``user_email='demo-seed@cognitivtrust.com'``
for traces) and reinserts a fresh, deterministic dataset for the last 30
days. Targets ``org_id=1`` and ``project_id=1`` ("Brain-Test").

Populates:
  * 25 ``pr_analysis_runs`` (mix of merged, deployed, reverted)
  * 60 ``agent_traces`` (mix of allow / warn / block, 3 agents, 6 repos)
  * 12 ``verification_advisories`` (mix of pass / warn / block)

Run::

    docker exec -i backend python /tmp/seed_governance_demo.py
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone

# Force-load env, then app imports
import os
os.environ.setdefault("DB_HOST", "postgres")

from database.session import SessionLocal  # noqa: E402
from database.models.governance_models import (  # noqa: E402
    AgentTrace,
    HookVerdict,
    VerificationAdvisory,
    VerificationAdvisoryVerdict,
)
from database.models.pr_analysis_models import (  # noqa: E402
    PRAnalysisRun,
    PRAnalysisRunStatus,
)

ORG_ID = 1
PROJECT_ID = 1
DEMO_SEED_AUTHOR = "demo-seed"
DEMO_SEED_EMAIL = "demo-seed@cognitivtrust.com"

REPOS = [
    "jimil-ct/Test-repo",
    "jimil-ct/brain-auth-service",
    "jimil-ct/brain-demo-platform",
    "jimil-ct/brain-infra-config",
    "jimil-ct/brain-organic-test",
    "jimil-ct/brain-payment-api",
]
AGENTS = ["cursor-agent", "copilot", "claude-cli"]
EVENT_TYPES = ["code.write", "tool.run", "pr.commit", "chat.complete"]
AGENT_AUTHORS = {
    "cursor-agent": "ai-bot[cursor]",
    "copilot": "ai-bot[copilot]",
    "claude-cli": "ai-bot[claude]",
}


def seed() -> None:
    rng = random.Random(20260521)
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        deleted_advs = (
            db.query(VerificationAdvisory)
            .filter(VerificationAdvisory.agent_id.like("demo-seed%"))
            .delete(synchronize_session=False)
        )
        deleted_runs = (
            db.query(PRAnalysisRun)
            .filter(PRAnalysisRun.pr_author == DEMO_SEED_AUTHOR)
            .delete(synchronize_session=False)
        )
        deleted_traces = (
            db.query(AgentTrace)
            .filter(AgentTrace.user_email == DEMO_SEED_EMAIL)
            .delete(synchronize_session=False)
        )
        db.commit()
        print(f"cleared previous demo rows: advs={deleted_advs} prs={deleted_runs} traces={deleted_traces}")

        pr_runs: list[PRAnalysisRun] = []
        for i in range(25):
            days_ago = rng.uniform(0.5, 29.5)
            created = now - timedelta(days=days_ago)
            completed = created + timedelta(minutes=rng.randint(5, 90))
            repo = rng.choice(REPOS)
            agent = rng.choice(AGENTS)
            roll_bucket = rng.random()
            was_reverted = roll_bucket < 0.18
            deployed = (not was_reverted) and roll_bucket < 0.65
            status = (
                PRAnalysisRunStatus.DISCARDED.value
                if was_reverted
                else PRAnalysisRunStatus.MERGED.value
            )
            run = PRAnalysisRun(
                project_id=PROJECT_ID,
                pr_number=4000 + i,
                pr_url=f"https://github.com/{repo}/pull/{4000 + i}",
                pr_title=f"[{agent}] demo PR #{i + 1}",
                pr_author=DEMO_SEED_AUTHOR,
                repo_full_name=repo,
                base_branch="main",
                source_branch=f"{agent}/feature-{i + 1}",
                head_sha=f"{rng.randrange(16**12):012x}",
                status=status,
                started_at=created,
                completed_at=completed,
                deployed_at=completed + timedelta(minutes=12) if deployed else None,
                deployment_environment="production" if deployed else None,
                was_reverted=was_reverted,
                reverted_at=completed + timedelta(hours=2) if was_reverted else None,
                created_at=created,
                updated_at=completed,
            )
            db.add(run)
            pr_runs.append(run)
        db.flush()
        print(f"created {len(pr_runs)} pr_analysis_runs")

        traces_total = 0
        for i in range(60):
            days_ago = rng.uniform(0.1, 29.9)
            created = now - timedelta(days=days_ago)
            agent = rng.choice(AGENTS)
            repo = rng.choice(REPOS)
            roll = rng.random()
            verdict = (
                HookVerdict.BLOCK.value
                if roll < 0.08
                else HookVerdict.WARN.value
                if roll < 0.22
                else HookVerdict.ALLOW.value
            )
            event = rng.choice(EVENT_TYPES)
            tr = AgentTrace(
                org_id=ORG_ID,
                user_id=1,
                event_type=event,
                agent_name=agent,
                ide_source="cursor" if agent == "cursor-agent" else "vscode",
                repo_name=repo,
                branch_name=f"{agent}/feature-{rng.randint(1, 25)}",
                commit_sha=f"{rng.randrange(16**10):010x}",
                user_email=DEMO_SEED_EMAIL,
                payload_summary={"event": event, "agent": agent},
                verdict=verdict,
                reason="policy ok" if verdict == "allow" else "rule matched",
                token_usage=rng.randint(120, 4800),
                latency_ms=rng.randint(80, 2500),
                created_at=created.replace(tzinfo=None),
                model_id="gpt-4o" if agent != "claude-cli" else "claude-3.5-sonnet",
            )
            db.add(tr)
            traces_total += 1
        db.flush()
        print(f"created {traces_total} agent_traces")

        adv_total = 0
        for idx, run in enumerate(pr_runs[:12]):
            score = (
                95 - idx * 5
                if not run.was_reverted
                else max(15, 60 - idx * 3)
            )
            verdict = (
                VerificationAdvisoryVerdict.PASS.value
                if score >= 70
                else VerificationAdvisoryVerdict.WARN.value
                if score >= 40
                else VerificationAdvisoryVerdict.BLOCK.value
            )
            adv = VerificationAdvisory(
                org_id=ORG_ID,
                change_id=f"chg_demoseed_{run.id}",
                pr_run_id=run.id,
                agent_id=f"demo-seed-{rng.choice(AGENTS)}",
                score=score,
                verdict=verdict,
                reasons=[
                    {
                        "code": "missing_review" if score < 70 else "ok",
                        "detail": "Auto-merged by AI" if score < 70 else "Reviewed by maintainer",
                    }
                ],
                posted_status="success" if verdict == "pass" else "failure",
                chain_hash=f"{rng.randrange(16**20):020x}",
                blocking_enabled_at_post=False,
                block_threshold_at_post=50,
                created_at=run.completed_at or now,
            )
            db.add(adv)
            adv_total += 1
        db.flush()
        print(f"created {adv_total} verification_advisories")

        db.commit()
        print("DONE")
    except Exception as exc:
        db.rollback()
        print(f"FAILED: {exc!r}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()
