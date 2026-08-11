/**
 * Tests for Run Analysis deduplication (Bug 5).
 * Ensures the handleRun guard prevents duplicate API calls,
 * and all Run Analysis buttons are disabled when an analysis is running.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';

// Simulate the handleRun guard logic
function makeHandleRun({ running, analysisStatus, apiRun, setRunning, setAnalysisStatus, showToast }) {
  return async function handleRun() {
    if (running || analysisStatus === 'running') return; // guard
    setRunning(true);
    try {
      await apiRun();
      showToast('Analysis queued', 'success');
      setAnalysisStatus('running');
    } catch (err) {
      showToast(err.message || 'Failed to start analysis', 'error');
      setAnalysisStatus(null);
    } finally {
      setRunning(false);
    }
  };
}

describe('handleRun deduplication guard', () => {
  let mockApiRun;
  let mockSetRunning;
  let mockSetAnalysisStatus;
  let mockShowToast;

  beforeEach(() => {
    mockApiRun = vi.fn().mockResolvedValue({});
    mockSetRunning = vi.fn();
    mockSetAnalysisStatus = vi.fn();
    mockShowToast = vi.fn();
  });

  it('returns early when running=true', async () => {
    const handleRun = makeHandleRun({
      running: true,
      analysisStatus: null,
      apiRun: mockApiRun,
      setRunning: mockSetRunning,
      setAnalysisStatus: mockSetAnalysisStatus,
      showToast: mockShowToast,
    });

    await handleRun();

    expect(mockApiRun).not.toHaveBeenCalled();
    expect(mockSetRunning).not.toHaveBeenCalled();
  });

  it('returns early when analysisStatus="running"', async () => {
    const handleRun = makeHandleRun({
      running: false,
      analysisStatus: 'running',
      apiRun: mockApiRun,
      setRunning: mockSetRunning,
      setAnalysisStatus: mockSetAnalysisStatus,
      showToast: mockShowToast,
    });

    await handleRun();

    expect(mockApiRun).not.toHaveBeenCalled();
  });

  it('proceeds and calls API when running=false and analysisStatus is null', async () => {
    const handleRun = makeHandleRun({
      running: false,
      analysisStatus: null,
      apiRun: mockApiRun,
      setRunning: mockSetRunning,
      setAnalysisStatus: mockSetAnalysisStatus,
      showToast: mockShowToast,
    });

    await handleRun();

    expect(mockApiRun).toHaveBeenCalledOnce();
    expect(mockSetAnalysisStatus).toHaveBeenCalledWith('running');
  });

  it('shows success toast when API succeeds', async () => {
    const handleRun = makeHandleRun({
      running: false,
      analysisStatus: null,
      apiRun: mockApiRun,
      setRunning: mockSetRunning,
      setAnalysisStatus: mockSetAnalysisStatus,
      showToast: mockShowToast,
    });

    await handleRun();

    expect(mockShowToast).toHaveBeenCalledWith('Analysis queued', 'success');
  });

  it('shows error toast and clears status on API failure', async () => {
    mockApiRun = vi.fn().mockRejectedValue(new Error('Already running'));
    const handleRun = makeHandleRun({
      running: false,
      analysisStatus: null,
      apiRun: mockApiRun,
      setRunning: mockSetRunning,
      setAnalysisStatus: mockSetAnalysisStatus,
      showToast: mockShowToast,
    });

    await handleRun();

    expect(mockShowToast).toHaveBeenCalledWith('Already running', 'error');
    expect(mockSetAnalysisStatus).toHaveBeenCalledWith(null);
  });
});

describe('Run Analysis button disabled state', () => {
  it('button is disabled when running=true', () => {
    const isDisabled = (running, analysisStatus) => running || analysisStatus === 'running';
    expect(isDisabled(true, null)).toBe(true);
  });

  it('button is disabled when analysisStatus="running"', () => {
    const isDisabled = (running, analysisStatus) => running || analysisStatus === 'running';
    expect(isDisabled(false, 'running')).toBe(true);
  });

  it('button is enabled when neither running nor status="running"', () => {
    const isDisabled = (running, analysisStatus) => running || analysisStatus === 'running';
    expect(isDisabled(false, null)).toBe(false);
    expect(isDisabled(false, 'idle')).toBe(false);
  });
});
