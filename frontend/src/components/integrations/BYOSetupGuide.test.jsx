import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { BYOSetupGuide } from './BYOSetupGuide.jsx';

const mockFetchSetupAssets = vi.fn();

vi.mock('../../services/api.js', () => ({
  pluginAPI: {
    fetchSetupAssets: (...args) => mockFetchSetupAssets(...args),
  },
}));

beforeEach(() => {
  mockFetchSetupAssets.mockReset();
});

describe('BYOSetupGuide', () => {
  it('shows loading state initially', () => {
    mockFetchSetupAssets.mockReturnValue(new Promise(() => {})); // never resolves
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    expect(screen.getByText(/Loading setup guide/i)).toBeInTheDocument();
  });

  it('renders the webhook URL from setup assets', async () => {
    mockFetchSetupAssets.mockResolvedValue({
      webhook_url: 'https://api.example.com/v1/plugins/github/webhooks/1',
    });
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      expect(screen.getByText('https://api.example.com/v1/plugins/github/webhooks/1')).toBeInTheDocument();
    });
    expect(screen.getByText('Webhook URL')).toBeInTheDocument();
  });

  it('renders PAT instructions list', async () => {
    mockFetchSetupAssets.mockResolvedValue({
      pat_instructions: ['Go to settings', 'Click Developer settings', 'Generate a token'],
    });
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      expect(screen.getByText('Go to settings')).toBeInTheDocument();
      expect(screen.getByText('Click Developer settings')).toBeInTheDocument();
      expect(screen.getByText('Generate a token')).toBeInTheDocument();
    });
  });

  it('renders instructions list', async () => {
    mockFetchSetupAssets.mockResolvedValue({
      instructions: ['Step one', 'Step two'],
    });
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      expect(screen.getByText('Step one')).toBeInTheDocument();
      expect(screen.getByText('Step two')).toBeInTheDocument();
    });
  });

  it('renders create_pat_url link when provided', async () => {
    mockFetchSetupAssets.mockResolvedValue({
      webhook_url: 'https://api.example.com/hook',
      create_pat_url: 'https://github.com/settings/tokens',
    });
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      const link = screen.getByText('Create a new token');
      expect(link).toBeInTheDocument();
      expect(link.closest('a')).toHaveAttribute('href', 'https://github.com/settings/tokens');
    });
  });

  it('renders create_api_key_url link when provided', async () => {
    mockFetchSetupAssets.mockResolvedValue({
      create_api_key_url: 'https://linear.app/settings/api',
    });
    const plugin = { id: 'linear', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      const link = screen.getByText('Create API key');
      expect(link).toBeInTheDocument();
      expect(link.closest('a')).toHaveAttribute('href', 'https://linear.app/settings/api');
    });
  });

  it('shows an error message when fetch fails', async () => {
    mockFetchSetupAssets.mockRejectedValue(new Error('Network error'));
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      expect(screen.getByText(/Failed to load setup guide/i)).toBeInTheDocument();
    });
  });

  it('renders nothing when assets are empty', async () => {
    mockFetchSetupAssets.mockResolvedValue({});
    const plugin = { id: 'github', connect_flow: { type: 'form' } };
    const { container } = render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => {
      // Loading should be gone
      expect(screen.queryByText(/Loading setup guide/i)).not.toBeInTheDocument();
    });
    expect(container.firstChild).toBeNull();
  });

  it('calls fetchSetupAssets with the plugin id', async () => {
    mockFetchSetupAssets.mockResolvedValue({ webhook_url: 'https://example.com/hook' });
    const plugin = { id: 'linear', connect_flow: { type: 'form' } };
    render(<BYOSetupGuide plugin={plugin} />);
    await waitFor(() => expect(mockFetchSetupAssets).toHaveBeenCalledWith('linear'));
  });
});
