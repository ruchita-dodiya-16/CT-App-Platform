import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import WidgetManager from '../WidgetManager';

vi.mock('../../../hooks/useMetricsData', () => ({
  useWidgetCatalog: () => ({
    data: {
      widgets: [
        {
          type: 'impact_insights',
          title: 'AI Impact',
          description: 'Link AI usage to throughput',
          category: 'Productivity',
          default_size: 'medium',
          sizes: ['medium', 'large'],
        },
        {
          type: 'waste_report',
          title: 'Waste Report',
          description: '8-pattern waste detection',
          category: 'Efficiency',
          default_size: 'large',
          sizes: ['large', 'full'],
        },
        {
          type: 'defect_rate',
          title: 'Defect Rate',
          description: 'AI vs human defect rates',
          category: 'Quality',
          default_size: 'medium',
          sizes: ['medium', 'large'],
        },
      ],
    },
    loading: false,
  }),
}));

describe('WidgetManager', () => {
  it('renders nothing when closed', () => {
    const { container } = render(
      <WidgetManager open={false} onClose={vi.fn()} onAddWidget={vi.fn()} />
    );
    expect(container.firstChild).toBeNull();
  });

  it('renders widget catalog when open', () => {
    render(<WidgetManager open onClose={vi.fn()} onAddWidget={vi.fn()} />);
    expect(screen.getByText('Widget Catalog')).toBeInTheDocument();
    expect(screen.getByText('AI Impact')).toBeInTheDocument();
    expect(screen.getByText('Waste Report')).toBeInTheDocument();
  });

  it('filters by search term', () => {
    render(<WidgetManager open onClose={vi.fn()} onAddWidget={vi.fn()} />);
    const searchInput = screen.getByPlaceholderText('Search widgets…');
    fireEvent.change(searchInput, { target: { value: 'waste' } });
    expect(screen.getByText('Waste Report')).toBeInTheDocument();
    expect(screen.queryByText('AI Impact')).not.toBeInTheDocument();
  });

  it('filters by category', () => {
    render(<WidgetManager open onClose={vi.fn()} onAddWidget={vi.fn()} />);
    // Click the category filter button (not the group header)
    const qualityButtons = screen.getAllByText('Quality');
    const categoryBtn = qualityButtons.find(
      (el) => el.tagName.toLowerCase() === 'button'
    );
    fireEvent.click(categoryBtn);
    expect(screen.getByText('Defect Rate')).toBeInTheDocument();
    expect(screen.queryByText('AI Impact')).not.toBeInTheDocument();
  });

  it('calls onAddWidget when add button clicked', () => {
    const onAddWidget = vi.fn();
    render(<WidgetManager open onClose={vi.fn()} onAddWidget={onAddWidget} />);
    const addButtons = screen.getAllByLabelText('add widget');
    fireEvent.click(addButtons[0]);
    expect(onAddWidget).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'impact_insights' })
    );
  });

  it('shows checkmark for already-added widgets', () => {
    render(
      <WidgetManager
        open
        onClose={vi.fn()}
        onAddWidget={vi.fn()}
        activeWidgetTypes={['impact_insights']}
      />
    );
    expect(screen.getByLabelText('added')).toBeInTheDocument();
  });

  it('calls onClose when backdrop clicked', () => {
    const onClose = vi.fn();
    render(<WidgetManager open onClose={onClose} onAddWidget={vi.fn()} />);
    const backdrop = document.querySelector('.bg-black\\/50');
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalled();
  });
});
