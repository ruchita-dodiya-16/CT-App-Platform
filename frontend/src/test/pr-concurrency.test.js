/**
 * Tests for PR analysis concurrency — optimistic status must be isolated per
 * composite key (repo_full_name:pr_number), not pr.number alone.
 */
import { describe, it, expect, beforeEach } from 'vitest';

const PR_STATUS = {
  NOT_RUN: 'not_run',
  PENDING_BASELINE: 'pending_baseline',
  IN_PROGRESS: 'in_progress',
  COMPLETED: 'completed',
  FAILED: 'failed',
};
const ACTIVE_PR_STATUSES = new Set([PR_STATUS.PENDING_BASELINE, PR_STATUS.IN_PROGRESS]);

const REPO_A = 'org/repo-a';

function prKey(pr) {
  const repo = pr.repo_full_name ?? '';
  const num = pr.number ?? pr.pr_number ?? 0;
  return repo ? `${repo}:${num}` : String(num);
}

function applyOptimisticStatuses(livePRs, optimisticPRStatuses) {
  return livePRs.map((pr) => {
    const key = prKey(pr);
    return {
      ...pr,
      analysis_status: optimisticPRStatuses[key] ?? pr.analysis_status,
      can_trigger: pr.can_trigger && !optimisticPRStatuses[key],
    };
  });
}

describe('PR concurrency — composite key isolation', () => {
  let livePRs;
  let optimisticPRStatuses;

  beforeEach(() => {
    livePRs = [
      { number: 1, repo_full_name: REPO_A, analysis_status: PR_STATUS.IN_PROGRESS, can_trigger: false },
      { number: 2, repo_full_name: REPO_A, analysis_status: PR_STATUS.NOT_RUN, can_trigger: true },
    ];
    optimisticPRStatuses = {};
  });

  it('triggering PR #2 does not change PR #1 active status', () => {
    optimisticPRStatuses = { [`${REPO_A}:2`]: PR_STATUS.PENDING_BASELINE };

    const merged = applyOptimisticStatuses(livePRs, optimisticPRStatuses);

    const pr1 = merged.find((p) => p.number === 1);
    const pr2 = merged.find((p) => p.number === 2);

    expect(ACTIVE_PR_STATUSES.has(pr1.analysis_status)).toBe(true);
    expect(pr1.analysis_status).toBe(PR_STATUS.IN_PROGRESS);
    expect(pr2.analysis_status).toBe(PR_STATUS.PENDING_BASELINE);
  });

  it('optimistic update sets triggered PR to pending_baseline', () => {
    optimisticPRStatuses = { [`${REPO_A}:2`]: PR_STATUS.PENDING_BASELINE };
    const merged = applyOptimisticStatuses(livePRs, optimisticPRStatuses);

    const pr2 = merged.find((p) => p.number === 2);
    expect(ACTIVE_PR_STATUSES.has(pr2.analysis_status)).toBe(true);
    expect(pr2.can_trigger).toBe(false);
  });

  it('number-only keys do not cross-contaminate PR #1 when PR #2 is triggered', () => {
    // Wrong keying by pr.number alone would set key "2" but also affect lookups incorrectly.
    optimisticPRStatuses = { 2: PR_STATUS.PENDING_BASELINE };
    const merged = applyOptimisticStatuses(livePRs, optimisticPRStatuses);

    expect(merged[0].analysis_status).toBe(PR_STATUS.IN_PROGRESS);
    expect(merged[1].analysis_status).toBe(PR_STATUS.NOT_RUN);
  });

  it('composite keys isolate PRs across repos with the same number', () => {
    livePRs = [
      { number: 5, repo_full_name: 'org/a', analysis_status: PR_STATUS.COMPLETED, can_trigger: false },
      { number: 5, repo_full_name: 'org/b', analysis_status: PR_STATUS.NOT_RUN, can_trigger: true },
    ];
    optimisticPRStatuses = { 'org/b:5': PR_STATUS.PENDING_BASELINE };
    const merged = applyOptimisticStatuses(livePRs, optimisticPRStatuses);

    expect(merged[0].analysis_status).toBe(PR_STATUS.COMPLETED);
    expect(merged[1].analysis_status).toBe(PR_STATUS.PENDING_BASELINE);
  });

  it('non-triggered PRs keep server status', () => {
    optimisticPRStatuses = { [`${REPO_A}:2`]: PR_STATUS.PENDING_BASELINE };
    const merged = applyOptimisticStatuses(livePRs, optimisticPRStatuses);

    expect(merged[0].analysis_status).toBe(PR_STATUS.IN_PROGRESS);
    expect(merged[0].can_trigger).toBe(false);
  });
});
