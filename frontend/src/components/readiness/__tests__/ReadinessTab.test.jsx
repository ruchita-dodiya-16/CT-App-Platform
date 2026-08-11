import { describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import ReadinessTab from '../ReadinessTab';
import * as prsApi from '../../../services/prsApi';

// Mock the API service
vi.mock('../../../services/prsApi', () => ({
  getProjectReadiness: vi.fn(),
  getProjectChanges: vi.fn(),
  getProjectTimeseries: vi.fn(),
}));

describe('ReadinessTab', () => {
  it('renders KPI strip from GET /v2/projects/{id}/readiness mock data', async () => {
    prsApi.getProjectReadiness.mockResolvedValue({
      project_id: 'proj_1',
      org_id: 1,
      window: '14d',
      project_score: 85.0,
      open_pr_exposure: 75.0,
      worst_if_merged: 60.0,
      band_distribution: { ready: 10, warn: 2, blocked: 0 },
      gate_recommendation_distribution: { READY: 10, NEEDS_REVIEW: 2, NOT_READY: 0 },
      receipt: {}
    });

    prsApi.getProjectChanges.mockResolvedValue({ items: [], count: 0 });
    prsApi.getProjectTimeseries.mockResolvedValue({ items: [] });

    render(<ReadinessTab projectId="proj_1" />);
    
    await waitFor(() => {
      expect(screen.getByText(/Current PRS/i)).toBeDefined();
      expect(screen.getByText(/85/)).toBeDefined();
      expect(screen.getByText(/Open PR Exposure/i)).toBeDefined();
      expect(screen.getByText(/75/)).toBeDefined();
      expect(screen.getByText(/Worst If-Merged/i)).toBeDefined();
      expect(screen.getByText(/60/)).toBeDefined();
    });
  });
});
