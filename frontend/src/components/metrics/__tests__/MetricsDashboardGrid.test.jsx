import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import MetricsDashboardGrid from '../MetricsDashboardGrid';

vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({ user: { email: 'test@example.com', orgRole: 'admin' } }),
}));

// Mock hooks used inside widgets
vi.mock('../../../hooks/useMetricsData', () => ({
  useMetricsData: () => ({ data: null, loading: false, error: null }),
  useWidgetCatalog: () => ({ data: null, loading: false }),
  useEngineeringMetrics: () => ({ data: null, loading: false }),
  useWasteReport: () => ({ data: null, loading: false }),
}));

const mockPreferences = {
  layout_json: [
    { i: 'w-1', x: 0, y: 0, w: 4, h: 3 },
    { i: 'w-2', x: 4, y: 0, w: 4, h: 3 },
  ],
  widgets_json: [
    { id: 'w-1', type: 'impact_insights', title: 'AI Impact', size: 'medium', groupId: 'g-1' },
    { id: 'w-2', type: 'acceptance_rate', title: 'Acceptance', size: 'small', groupId: 'g-1' },
  ],
  groups_json: [
    { id: 'g-1', title: 'Key Metrics', order: 0, collapsed: false },
  ],
  persona: 'em',
};

function renderGrid(props = {}) {
  return render(
    <MemoryRouter>
      <MetricsDashboardGrid
        preferences={mockPreferences}
        onSave={vi.fn()}
        onOpenWidgetManager={vi.fn()}
        {...props}
      />
    </MemoryRouter>
  );
}

describe('MetricsDashboardGrid', () => {
  it('renders group titles', () => {
    renderGrid();
    expect(screen.getByText('Key Metrics')).toBeInTheDocument();
  });

  it('renders widget titles', () => {
    renderGrid();
    expect(screen.getByText('AI Impact')).toBeInTheDocument();
    expect(screen.getByText('Acceptance')).toBeInTheDocument();
  });

  it('shows Customize button when not in edit mode', () => {
    renderGrid();
    expect(screen.getByText('Customize')).toBeInTheDocument();
  });

  it('enters edit mode on Customize click', () => {
    renderGrid();
    fireEvent.click(screen.getByText('Customize'));
    expect(screen.getByText('Edit Mode')).toBeInTheDocument();
    expect(screen.getByText('Done')).toBeInTheDocument();
  });

  it('shows Discard button in edit mode', () => {
    renderGrid();
    fireEvent.click(screen.getByText('Customize'));
    expect(screen.getByText('Discard')).toBeInTheDocument();
  });

  it('exits edit mode on Done click', () => {
    const onSave = vi.fn();
    renderGrid({ onSave });
    fireEvent.click(screen.getByText('Customize'));
    fireEvent.click(screen.getByText('Done'));
    expect(screen.queryByText('Edit Mode')).not.toBeInTheDocument();
    expect(onSave).toHaveBeenCalled();
  });

  it('renders empty state when no groups', () => {
    renderGrid({
      preferences: { ...mockPreferences, groups_json: [], widgets_json: [] },
    });
    expect(screen.getByText(/No widgets configured/i)).toBeInTheDocument();
  });

  it('calls onOpenWidgetManager when Add Widget clicked in edit mode', () => {
    const onOpenWidgetManager = vi.fn();
    renderGrid({ onOpenWidgetManager });
    fireEvent.click(screen.getByText('Customize'));
    const addButtons = screen.getAllByText('Add Widget');
    fireEvent.click(addButtons[0]);
    expect(onOpenWidgetManager).toHaveBeenCalled();
  });
});
