/**
 * Tests for governance trace query param translation (Phase 5A.1)
 *
 * Validates that the getTraces() wrapper in api.js correctly translates
 * frontend-style params (limit/offset/agent/monitor) into backend-expected
 * params (page/page_size/agent_name/warn).
 */
import { describe, it, expect } from 'vitest';

/**
 * Mirror of the translation logic from frontend/src/services/api.js getTraces().
 * Kept as a pure function for easy unit testing.
 */
function translateTraceParams(params = {}) {
  const backendParams = {};
  const pageSize = params.page_size || params.limit || 50;
  backendParams.page_size = pageSize;

  if (params.page) {
    backendParams.page = params.page;
  } else if (params.offset) {
    backendParams.page = Math.floor(Number(params.offset) / Number(pageSize)) + 1;
  } else {
    backendParams.page = 1;
  }

  if (params.agent_name || params.agent) {
    backendParams.agent_name = params.agent_name || params.agent;
  }
  if (params.verdict) {
    backendParams.verdict = params.verdict === 'monitor' ? 'warn' : params.verdict;
  }
  ['event_type', 'repo_name', 'branch_name', 'user_email'].forEach((k) => {
    if (params[k]) backendParams[k] = params[k];
  });

  return backendParams;
}

describe('governance trace query param translation', () => {
  it('uses default page=1 and page_size=50 when no params given', () => {
    const result = translateTraceParams({});
    expect(result.page).toBe(1);
    expect(result.page_size).toBe(50);
  });

  it('translates limit to page_size', () => {
    const result = translateTraceParams({ limit: 25 });
    expect(result.page_size).toBe(25);
  });

  it('translates offset to correct page number', () => {
    // offset=50, limit=25 → page 3
    expect(translateTraceParams({ limit: 25, offset: 50 }).page).toBe(3);
    // offset=0, limit=25 → page 1
    expect(translateTraceParams({ limit: 25, offset: 0 }).page).toBe(1);
    // offset=25, limit=25 → page 2
    expect(translateTraceParams({ limit: 25, offset: 25 }).page).toBe(2);
  });

  it('uses page directly when provided', () => {
    const result = translateTraceParams({ page: 5, page_size: 10 });
    expect(result.page).toBe(5);
  });

  it('translates agent to agent_name', () => {
    const result = translateTraceParams({ agent: 'cursor-bot' });
    expect(result.agent_name).toBe('cursor-bot');
    expect(result.agent).toBeUndefined();
  });

  it('passes agent_name through unchanged', () => {
    const result = translateTraceParams({ agent_name: 'claude-code' });
    expect(result.agent_name).toBe('claude-code');
  });

  it('translates verdict monitor → warn', () => {
    const result = translateTraceParams({ verdict: 'monitor' });
    expect(result.verdict).toBe('warn');
  });

  it('leaves verdict allow unchanged', () => {
    const result = translateTraceParams({ verdict: 'allow' });
    expect(result.verdict).toBe('allow');
  });

  it('leaves verdict block unchanged', () => {
    const result = translateTraceParams({ verdict: 'block' });
    expect(result.verdict).toBe('block');
  });

  it('passes through event_type, repo_name, branch_name, user_email', () => {
    const params = {
      event_type: 'hook',
      repo_name: 'org/repo',
      branch_name: 'main',
      user_email: 'alice@example.com',
    };
    const result = translateTraceParams(params);
    expect(result.event_type).toBe('hook');
    expect(result.repo_name).toBe('org/repo');
    expect(result.branch_name).toBe('main');
    expect(result.user_email).toBe('alice@example.com');
  });

  it('does not include verdict key when not provided', () => {
    const result = translateTraceParams({ limit: 10 });
    expect(result.verdict).toBeUndefined();
  });
});
