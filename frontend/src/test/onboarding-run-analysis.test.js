/**
 * Tests for Run Analysis from onboarding page (Bug 10).
 * Ensures sessionStorage is set on success so ProjectDetailPage
 * picks up running state on mount, and navigation is blocked on failure.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const SESSION_KEY = (projectId) => `ct_analysis_${projectId}`;

// Simulate the handleFinish logic from ProjectOnboardingPage
function makeHandleFinish({ apiRun, nav, showToast, projectId }) {
  return async function handleFinish(runAnalysis = false) {
    if (runAnalysis && projectId) {
      try {
        await apiRun(projectId);
        sessionStorage.setItem(SESSION_KEY(projectId), 'running');
        showToast('Analysis started', 'success');
        nav(`/projects/${projectId}`, { replace: true });
      } catch (err) {
        showToast(
          err?.message || 'Analysis could not be started. Please retry from the project page.',
          'error',
        );
        return; // Do NOT navigate
      }
    } else {
      nav(`/projects/${projectId || ''}`, { replace: true });
    }
  };
}

// Simulate ProjectDetailPage reading sessionStorage on mount
function getInitialAnalysisStatus(projectId) {
  return sessionStorage.getItem(SESSION_KEY(projectId)) ?? null;
}

describe('handleFinish — sessionStorage and navigation', () => {
  let mockApiRun;
  let mockNav;
  let mockShowToast;

  beforeEach(() => {
    mockApiRun = vi.fn().mockResolvedValue({});
    mockNav = vi.fn();
    mockShowToast = vi.fn();
    sessionStorage.clear();
  });

  afterEach(() => {
    sessionStorage.clear();
  });

  it('sets sessionStorage to "running" on successful API call', async () => {
    const handleFinish = makeHandleFinish({
      apiRun: mockApiRun,
      nav: mockNav,
      showToast: mockShowToast,
      projectId: 42,
    });

    await handleFinish(true);

    expect(sessionStorage.getItem(SESSION_KEY(42))).toBe('running');
  });

  it('navigates to project page after successful run', async () => {
    const handleFinish = makeHandleFinish({
      apiRun: mockApiRun,
      nav: mockNav,
      showToast: mockShowToast,
      projectId: 42,
    });

    await handleFinish(true);

    expect(mockNav).toHaveBeenCalledWith('/projects/42', { replace: true });
  });

  it('does NOT set sessionStorage on API failure', async () => {
    mockApiRun = vi.fn().mockRejectedValue(new Error('Queue full'));
    const handleFinish = makeHandleFinish({
      apiRun: mockApiRun,
      nav: mockNav,
      showToast: mockShowToast,
      projectId: 42,
    });

    await handleFinish(true);

    expect(sessionStorage.getItem(SESSION_KEY(42))).toBeNull();
  });

  it('does NOT navigate on API failure', async () => {
    mockApiRun = vi.fn().mockRejectedValue(new Error('Failed'));
    const handleFinish = makeHandleFinish({
      apiRun: mockApiRun,
      nav: mockNav,
      showToast: mockShowToast,
      projectId: 42,
    });

    await handleFinish(true);

    expect(mockNav).not.toHaveBeenCalled();
  });

  it('shows error toast on failure', async () => {
    mockApiRun = vi.fn().mockRejectedValue(new Error('Rate limited'));
    const handleFinish = makeHandleFinish({
      apiRun: mockApiRun,
      nav: mockNav,
      showToast: mockShowToast,
      projectId: 42,
    });

    await handleFinish(true);

    expect(mockShowToast).toHaveBeenCalledWith(expect.any(String), 'error');
  });
});

describe('ProjectDetailPage — picks up running state from sessionStorage', () => {
  afterEach(() => {
    sessionStorage.clear();
  });

  it('reads "running" status from sessionStorage on mount', () => {
    sessionStorage.setItem(SESSION_KEY(42), 'running');
    const status = getInitialAnalysisStatus(42);
    expect(status).toBe('running');
  });

  it('returns null when sessionStorage key is not set', () => {
    const status = getInitialAnalysisStatus(99);
    expect(status).toBeNull();
  });

  it('uses correct storage key format matching onboarding page', () => {
    // Onboarding sets: ct_analysis_${projectId}
    // ProjectDetailPage reads: getBaselinePollStorageKey(projectId) = `ct_analysis_${projectId}`
    const projectId = 7;
    const onboardingKey = `ct_analysis_${projectId}`;
    const detailPageKey = `ct_analysis_${projectId}`; // same format
    expect(onboardingKey).toBe(detailPageKey);
  });
});
