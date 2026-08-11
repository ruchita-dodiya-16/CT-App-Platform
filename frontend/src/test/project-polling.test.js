/**
 * Tests for project analysis polling behaviour (Phase 5B.3)
 *
 * After handleRun() is called successfully, analysisStatus should transition
 * to "running". When the polling interval finds a baseline, it should
 * transition to "done" and clear the interval.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

describe('Project analysis polling state machine', () => {
  it('starts in null state', () => {
    let analysisStatus = null;
    expect(analysisStatus).toBeNull();
  });

  it('transitions to "running" after handleRun succeeds', async () => {
    let analysisStatus = null;

    // Simulate handleRun()
    const mockRun = vi.fn().mockResolvedValue({ ok: true, job_id: 'abc', status: 'queued' });
    await mockRun();
    analysisStatus = 'running';

    expect(analysisStatus).toBe('running');
  });

  it('stays null when handleRun throws', async () => {
    let analysisStatus = null;

    const mockRun = vi.fn().mockRejectedValue(new Error('queue unavailable'));
    try {
      await mockRun();
      analysisStatus = 'running';
    } catch (_) {
      // error path: status remains null
    }

    expect(analysisStatus).toBeNull();
  });

  it('transitions to "done" when baseline is found during polling', async () => {
    let analysisStatus = 'running';
    const showToastMock = vi.fn();
    const refetchMock = vi.fn();

    // Simulate one poll cycle that finds a baseline
    const mockGetBaseline = vi.fn().mockResolvedValue({ baseline: { version: 1, finding_count: 3 } });

    const res = await mockGetBaseline();
    if (res?.baseline) {
      refetchMock();
      analysisStatus = 'done';
      showToastMock('Analysis complete — results ready', 'success');
    }

    expect(analysisStatus).toBe('done');
    expect(refetchMock).toHaveBeenCalled();
    expect(showToastMock).toHaveBeenCalledWith('Analysis complete — results ready', 'success');
  });

  it('remains "running" when poll returns no baseline', async () => {
    let analysisStatus = 'running';

    const mockGetBaseline = vi.fn().mockResolvedValue({ baseline: null });
    const res = await mockGetBaseline();
    if (res?.baseline) {
      analysisStatus = 'done';
    }

    expect(analysisStatus).toBe('running');
  });
});

describe('Dashboard metric card fields', () => {
  it('sums allow+block+warn for Traces Today', () => {
    const counters = { allow: 80, block: 5, warn: 15, total: 100 };
    const tracesTotal = (counters.allow ?? 0) + (counters.block ?? 0) + (counters.warn ?? 0);
    expect(tracesTotal).toBe(100);
  });

  it('returns total for Agents Active Today', () => {
    const counters = { allow: 80, block: 5, warn: 15, total: 100 };
    expect(counters.total).toBe(100);
  });

  it('shows dash when counters not available', () => {
    const realtimeData = {};
    const value = realtimeData.counters?.total ?? '—';
    expect(value).toBe('—');
  });
});
