import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

import { ProvenancePRReceiptWidget } from './ComplianceGovernanceWidgets.jsx';

vi.mock('../../../hooks/useMetricsData', () => ({
  useMetricsData: () => ({
    loading: false,
    error: null,
    refetch: vi.fn(),
    data: {
      enabled: true,
      configured: true,
      awaiting_data: false,
      chain_hash: 'abc123def456',
      change: {
        payload: {
          title: 'Add tenant-safe query',
          pr_number: 42,
          repo_name: 'acme/api',
          primary_owner: 'alice',
        },
      },
      provenance_atoms: [{ agent_id: 'cursor' }],
      policies_applied: [{ atom_id: 'pol-1' }],
      human_reviewers: [{ name: 'ravi', verdict: 'approve' }],
      deployments: [{ environment: 'production', actor: 'deploy-bot', state: 'success' }],
      chain_of_custody: {
        author: 'alice',
        reviewers: ['ravi'],
        approvers: ['ravi'],
        merged_by: 'mona',
        deployed_by: ['deploy-bot'],
        deployments: [{ environment: 'production', actor: 'deploy-bot', state: 'success' }],
      },
    },
  }),
}));

vi.mock('./PRPicker', () => ({
  default: () => <div>PR picker</div>,
}));

describe('ProvenancePRReceiptWidget', () => {
  it('renders a chain-of-custody receipt from provenance data', () => {
    render(<ProvenancePRReceiptWidget settings={{ change_id: 'chg-1' }} />);

    expect(screen.getByText('Chain of custody')).toBeInTheDocument();
    expect(screen.getByText('alice')).toBeInTheDocument();
    expect(screen.getByText('ravi')).toBeInTheDocument();
    expect(screen.getByText('mona')).toBeInTheDocument();
    expect(screen.getByText('deploy-bot')).toBeInTheDocument();
    expect(screen.getByText('production')).toBeInTheDocument();
  });
});
