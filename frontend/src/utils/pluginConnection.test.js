import { describe, it, expect, vi } from 'vitest';
import { getConnectionMethodLabel, executePluginConnectFlow, isPluginConnected } from './pluginConnection.js';

vi.mock('../services/api.js', () => ({
  pluginAPI: {
    getAppInstallUrl: vi.fn(() => 'https://example.com/install'),
    startOAuthConnect: vi.fn().mockResolvedValue('https://example.com/oauth'),
    testConnection: vi.fn().mockResolvedValue({ ok: true }),
    fetchSetupAssets: vi.fn().mockResolvedValue({}),
  },
}));

describe('getConnectionMethodLabel', () => {
  it('returns correct label for known flow types', () => {
    expect(getConnectionMethodLabel({ type: 'app_install' })).toBe('App install');
    expect(getConnectionMethodLabel({ type: 'oauth' })).toBe('OAuth');
    expect(getConnectionMethodLabel({ type: 'form' })).toBe('PAT / API key');
    expect(getConnectionMethodLabel({ type: 'wizard' })).toBe('Manifest app');
  });

  it('returns flow type as fallback for unknown types', () => {
    expect(getConnectionMethodLabel({ type: 'unknown_type' })).toBe('unknown_type');
  });

  it('returns dash for null/undefined', () => {
    expect(getConnectionMethodLabel(null)).toBe('—');
    expect(getConnectionMethodLabel(undefined)).toBe('—');
  });
});

describe('executePluginConnectFlow', () => {
  it('calls onWizardFlow for wizard type', async () => {
    const onWizardFlow = vi.fn();
    const plugin = { id: 'slack', capabilities: [] };
    const flow = { type: 'wizard', wizard_id: 'app_manifest', steps: [] };
    await executePluginConnectFlow(plugin, flow, { onWizardFlow });
    expect(onWizardFlow).toHaveBeenCalledWith(flow);
  });

  it('calls onFormFlow for form type', async () => {
    const onFormFlow = vi.fn();
    const plugin = { id: 'github', capabilities: [] };
    const flow = { type: 'form', fields: [] };
    await executePluginConnectFlow(plugin, flow, { onFormFlow });
    expect(onFormFlow).toHaveBeenCalledWith(flow);
  });

  it('calls onDeploymentPicker for deployment_picker type', async () => {
    const onDeploymentPicker = vi.fn();
    const plugin = { id: 'github', capabilities: [] };
    const flow = { type: 'deployment_picker' };
    await executePluginConnectFlow(plugin, flow, { onDeploymentPicker });
    expect(onDeploymentPicker).toHaveBeenCalled();
  });

  it('opens app install URL for app_install type', async () => {
    const openSpy = vi.spyOn(window, 'open').mockReturnValue({});
    const plugin = { id: 'slack', capabilities: [] };
    const flow = { type: 'app_install' };
    await executePluginConnectFlow(plugin, flow, {});
    expect(openSpy).toHaveBeenCalled();
    openSpy.mockRestore();
  });
});

describe('isPluginConnected', () => {
  it('returns true when plugin has connected status', () => {
    const plugin = { connection: { connected: true, status: 'connected' } };
    expect(isPluginConnected(plugin)).toBe(true);
  });

  it('returns false when plugin is not connected', () => {
    expect(isPluginConnected(null)).toBe(false);
    expect(isPluginConnected({ connection: { connected: false } })).toBe(false);
  });

  it('returns false when connection object is absent', () => {
    expect(isPluginConnected({ id: 'github' })).toBe(false);
  });
});
