import { describe, expect, it, vi } from 'vitest';

vi.mock('../../services/api', () => ({
  metricsAPI: {
    getComplianceGaps: vi.fn(),
  },
}));

vi.mock('../../components/Toast.jsx', () => ({
  showToast: vi.fn(),
}));

import { changeTimelinePath } from './ComplianceGapsPage.jsx';

describe('changeTimelinePath', () => {
  it('builds a Brain change timeline route from a canonical change id', () => {
    expect(changeTimelinePath('chg_01KS2')).toBe('/brain/changes/chg_01KS2');
  });

  it('encodes ids so every link targets one route param', () => {
    expect(changeTimelinePath('repo/name#42')).toBe('/brain/changes/repo%2Fname%2342');
  });

  it('does not build a route for blank ids', () => {
    expect(changeTimelinePath('   ')).toBeNull();
  });
});
