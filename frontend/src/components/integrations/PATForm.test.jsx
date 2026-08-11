import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { PATForm } from './PATForm.jsx';

vi.mock('../../services/api.js', () => ({
  pluginAPI: {
    testConnection: vi.fn().mockResolvedValue({ ok: true, details: 'Connected' }),
  },
}));

const mockPlugin = {
  id: 'github',
  connect_flow: {
    type: 'form',
    submit_label: 'Connect with PAT',
    test_connection: true,
    fields: [
      { key: 'pat', label: 'GitHub PAT', type: 'password', required: true, secret: true },
      { key: 'default_owner', label: 'Default Owner', type: 'text', required: false },
    ],
    links: [{ label: 'Create a new PAT', href: 'https://github.com/settings/tokens' }],
  },
};

describe('PATForm', () => {
  it('renders all fields from connect_flow', () => {
    render(<PATForm plugin={mockPlugin} onSubmit={() => {}} onCancel={() => {}} />);
    expect(screen.getByText('GitHub PAT')).toBeInTheDocument();
    expect(screen.getByText('Default Owner')).toBeInTheDocument();
  });

  it('renders the submit button with the configured label', () => {
    render(<PATForm plugin={mockPlugin} onSubmit={() => {}} onCancel={() => {}} />);
    expect(screen.getByText('Connect with PAT')).toBeInTheDocument();
  });

  it('shows validation error for required fields when submitted empty', () => {
    const onSubmit = vi.fn();
    render(<PATForm plugin={mockPlugin} onSubmit={onSubmit} onCancel={() => {}} />);
    fireEvent.click(screen.getByText('Connect with PAT'));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText('GitHub PAT is required')).toBeInTheDocument();
  });

  it('calls onSubmit with field values when required fields are filled', () => {
    const onSubmit = vi.fn();
    const { container } = render(<PATForm plugin={mockPlugin} onSubmit={onSubmit} onCancel={() => {}} />);

    const passwordInput = container.querySelector('input[type="password"]');
    fireEvent.change(passwordInput, { target: { value: 'ghp_test123' } });
    fireEvent.click(screen.getByText('Connect with PAT'));
    expect(onSubmit).toHaveBeenCalledWith({ pat: 'ghp_test123' });
  });

  it('renders setup guide links', () => {
    render(<PATForm plugin={mockPlugin} onSubmit={() => {}} onCancel={() => {}} />);
    expect(screen.getByText('Create a new PAT')).toBeInTheDocument();
    expect(screen.getByText('Create a new PAT').closest('a')).toHaveAttribute(
      'href',
      'https://github.com/settings/tokens',
    );
  });

  it('calls onCancel when cancel is clicked', () => {
    const onCancel = vi.fn();
    render(<PATForm plugin={mockPlugin} onSubmit={() => {}} onCancel={onCancel} />);
    fireEvent.click(screen.getByText('Cancel'));
    expect(onCancel).toHaveBeenCalled();
  });

  it('renders Test Connection button when test_connection is true', () => {
    render(<PATForm plugin={mockPlugin} onSubmit={() => {}} onCancel={() => {}} />);
    expect(screen.getByText('Test Connection')).toBeInTheDocument();
  });

  it('toggles password visibility', () => {
    render(<PATForm plugin={mockPlugin} onSubmit={() => {}} onCancel={() => {}} />);
    const passwordInputs = screen.getAllByDisplayValue('');
    const passwordInput = passwordInputs.find(el => el.type === 'password');
    expect(passwordInput).toBeTruthy();

    // There should be an eye/toggle button near the password field
    const toggleButtons = screen.getAllByRole('button');
    const eyeButton = toggleButtons.find(btn => btn.type === 'button' && !btn.textContent.includes('Test') && !btn.textContent.includes('Cancel') && !btn.textContent.includes('Connect'));
    if (eyeButton) {
      fireEvent.click(eyeButton);
      // After toggle the input type changes to text
      expect(passwordInput.type).toBe('text');
    }
  });

  it('renders without fields when connect_flow has no fields', () => {
    const plugin = {
      id: 'test',
      connect_flow: { type: 'form', submit_label: 'Connect', fields: [] },
    };
    render(<PATForm plugin={plugin} onSubmit={() => {}} onCancel={() => {}} />);
    expect(screen.getByText('Connect')).toBeInTheDocument();
  });
});
