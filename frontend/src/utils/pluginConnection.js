import { pluginAPI } from '../services/api.js';

/**
 * Plugin list/detail API nests org connection under `connection`.
 * Use these helpers instead of reading `plugin.status` at the top level.
 */

export function getPluginConnection(plugin) {
  if (!plugin) {
    return {
      connected: false,
      status: "not_configured",
      integration_identifier: null,
    };
  }
  const c = plugin.connection;
  if (c && typeof c === "object") {
    return {
      connected: !!c.connected,
      status: c.status ?? "not_configured",
      integration_identifier: c.integration_identifier ?? null,
    };
  }
  return {
    connected: false,
    status: plugin.status || "not_configured",
    integration_identifier: null,
  };
}

export function isPluginConnected(plugin) {
  return getPluginConnection(plugin).connected;
}

/**
 * Execute a plugin's connect_flow by type.
 *
 * Handles app_install, oauth, deployment_picker, and form flows driven
 * by the manifest's connect_flow descriptor. Form and deployment_picker
 * are handled via callbacks because they involve page-specific state.
 *
 * @param {object}   plugin                  - plugin object (id, connect_flow, capabilities)
 * @param {object}   flow                    - flow descriptor to execute (may be an inner
 *                                            flow from a deployment_picker option)
 * @param {object}   opts
 * @param {number}   opts.orgId              - platform org ID
 * @param {string}   opts.redirectUri        - URL to return to after OAuth round-trip
 * @param {Function} opts.onDeploymentPicker - called when flow.type === "deployment_picker"
 * @param {Function} opts.onFormFlow         - called with (flow) when flow.type === "form"
 * @param {Function} opts.onWizardFlow       - called with (flow) when flow.type === "wizard"
 * @param {Function} opts.showToast          - (message, level) toast helper
 */
export async function executePluginConnectFlow(plugin, flow, {
  orgId,
  redirectUri,
  onDeploymentPicker,
  onFormFlow,
  onWizardFlow,
  showToast,
} = {}) {
  const flowType = flow?.type;
  const capabilities = plugin?.capabilities || [];

  if (flowType === "deployment_picker") {
    onDeploymentPicker?.();
    return;
  }

  // Explicit flow type from server (DEPLOYMENT_MODE-aware) takes priority over
  // capability-based detection. Capability fallbacks only apply when there is no
  // server-supplied flowType (i.e. legacy plugins without connect_flows in manifest).
  if (flowType === "form") {
    onFormFlow?.(flow);
    return;
  }

  if (flowType === "wizard") {
    onWizardFlow?.(flow);
    return;
  }

  if (flowType === "app_install" || (!flowType && capabilities.includes("app_install"))) {
    try {
      const url = pluginAPI.getAppInstallUrl(plugin.id);
      const win = window.open(url, "_blank", "noopener,noreferrer");
      if (!win) {
        showToast?.("Popup blocked. Please allow popups or the install will not start.", "warning");
      }
    } catch (err) {
      showToast?.(err.message || "Failed to start App install", "error");
    }
    return;
  }

  if (flowType === "oauth" || (!flowType && capabilities.includes("oauth"))) {
    try {
      const url = await pluginAPI.startOAuthConnect(plugin.id, orgId, redirectUri);
      if (url) window.location.href = url;
      else showToast?.("OAuth not configured for this plugin", "warning");
    } catch (err) {
      if (err.status === 403) {
        showToast?.("You need to be an org admin to connect this integration", "error");
      } else {
        showToast?.(err.message || "Failed to start connection", "error");
      }
    }
    return;
  }

  showToast?.("Connect flow not implemented for this plugin", "info");
}

export function getConnectionMethodLabel(connectFlow) {
  const labels = {
    app_install: "App install",
    oauth: "OAuth",
    form: "PAT / API key",
    wizard: "Manifest app",
    none: "None",
  };
  return labels[connectFlow?.type] || connectFlow?.type || "—";
}
