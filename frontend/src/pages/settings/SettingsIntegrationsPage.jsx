import React, { useState, useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/useAuth.js";
import { useAPI } from "../../hooks/useAPI.js";
import { pluginAPI, ideAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import {
  Badge,
  StatusDot,
  EmptyState,
  Button,
  ConfirmDialog,
} from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import {
  Search,
  ArrowRight,
  Puzzle,
  Link2,
  ExternalLink,
  ChevronDown,
  ChevronUp,
  Terminal,
  RefreshCw,
  CheckCircle,
  Copy,
  Monitor,
  Shield,
  AlertCircle,
  Clock,
  Server,
  Cloud,
  X,
} from "lucide-react";
import {
  PluginIcon,
  CATEGORY_LABELS,
  CATEGORY_ORDER,
  buildCategoryMeta,
} from "../../utils/pluginIcons.jsx";
import { isPluginConnected, executePluginConnectFlow } from "../../utils/pluginConnection.js";
import { AppManifestWizard } from "../../components/integrations/index.js";

function pluginLabel(plugin) {
  return plugin.display_name || plugin.name || plugin.id;
}

function healthMessage(result) {
  return result?.message || result?.details || result?.reason || result?.error || "";
}

function getHealthBadge(plugin, result) {
  const credentialStatus = String(plugin?.connection?.credential_status || "").toLowerCase();
  const connectionStatus = String(plugin?.connection?.status || "").toLowerCase();
  const reason = String(healthMessage(result)).toLowerCase();
  const failed = result && (result.ok === false || result.healthy === false);
  const needsReconnect =
    failed ||
    ["expired", "invalid", "reconnect_required", "unauthorized", "error"].includes(credentialStatus) ||
    ["expired", "invalid", "reconnect_required", "unauthorized"].includes(connectionStatus) ||
    reason.includes("401") ||
    reason.includes("unauthorized") ||
    reason.includes("reconnect") ||
    reason.includes("expired");

  if (needsReconnect) {
    return {
      label: "Reconnect needed",
      title: healthMessage(result) || "Credential test failed. Reconnect this integration.",
      className: "border-amber/30 bg-amber/10 text-amber",
      icon: AlertCircle,
    };
  }

  if (result?.ok === true || result?.healthy === true) {
    return {
      label: "Healthy",
      title: healthMessage(result) || "Last connection test passed.",
      className: "border-emerald/30 bg-emerald/10 text-emerald",
      icon: CheckCircle,
    };
  }

  return null;
}

/* ── Compact row card for connected integrations ──────────────────── */
function ConnectedRow({ plugin, health, onTest }) {
  const nav = useNavigate();
  const badge = getHealthBadge(plugin, health);
  const HealthIcon = badge?.icon;
  return (
    <div className={`flex items-center gap-3 rounded-lg border bg-surface px-4 py-3 transition-colors ${
      badge?.label === "Reconnect needed"
        ? "border-amber/30 hover:border-amber/45"
        : "border-emerald/20 hover:border-emerald/35"
    }`}>
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-surface-2">
        <PluginIcon plugin={plugin} size={18} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-text">
            {pluginLabel(plugin)}
          </span>
          <StatusDot color={badge?.label === "Reconnect needed" ? "amber" : "green"} pulse={badge?.label !== "Reconnect needed"} />
          {badge && (
            <span
              title={badge.title}
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badge.className}`}
            >
              {HealthIcon && <HealthIcon size={10} />}
              {badge.label}
            </span>
          )}
        </div>
        <p className="text-xs text-text-3 truncate">
          {badge?.label === "Reconnect needed"
            ? (badge.title || "Credential test failed. Reconnect this integration.")
            : plugin.description ||
            (plugin.capabilities?.length > 0
              ? plugin.capabilities.slice(0, 3).join(", ")
              : CATEGORY_LABELS[plugin.category] || plugin.category)}
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button size="sm" variant="secondary" onClick={() => onTest(plugin.id)}>
          <RefreshCw size={11} /> Test
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => nav(`/settings/integrations/${plugin.id}/setup`)}
        >
          Manage <ArrowRight size={11} />
        </Button>
      </div>
    </div>
  );
}

/* ── Deployment-type picker modal (manifest-driven) ──────────────── */
const DEPLOY_ICON_MAP = { cloud: Cloud, server: Server };
function DeploymentPickerModal({ plugin, onClose, onSelectOption }) {
  const options = plugin.connect_flow?.options || [];
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="w-full max-w-sm rounded-xl border border-border bg-surface shadow-2xl">
        <div className="flex items-start justify-between border-b border-border px-5 py-4">
          <div className="flex items-center gap-3">
            <PluginIcon plugin={plugin} size={22} />
            <div>
              <h3 className="text-sm font-semibold text-text">
                Connect {plugin.display_name || plugin.name}
              </h3>
              <p className="text-xs text-text-3 mt-0.5">Select your deployment type</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-text-3 hover:text-text hover:bg-surface-2"
          >
            <X size={14} />
          </button>
        </div>
        <div className="space-y-2 p-4">
          {options.map((opt, idx) => {
            const Icon = DEPLOY_ICON_MAP[opt.icon] || Cloud;
            const isFirst = idx === 0;
            return (
              <button
                key={opt.key}
                onClick={() => onSelectOption(opt)}
                className={`flex w-full items-center gap-3 rounded-lg border border-border bg-bg px-4 py-3 text-left transition-colors ${
                  isFirst ? "hover:border-accent/40 hover:bg-accent/5" : "hover:border-border-hover"
                }`}
              >
                <Icon size={18} className={`shrink-0 ${isFirst ? "text-accent-2" : "text-text-3"}`} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <p className="text-sm font-semibold text-text">{opt.label}</p>
                    {opt.badge && (
                      <span className="inline-flex items-center rounded-full bg-accent/10 px-2 py-0.5 text-[10px] font-semibold text-accent-2 ring-1 ring-inset ring-accent/20">
                        {opt.badge}
                      </span>
                    )}
                  </div>
                  {opt.description && (
                    <p className="text-xs text-text-3 mt-0.5">{opt.description}</p>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/* ── Dynamic form connect modal (manifest-driven) ────────────────── */
function DynamicFormModal({ plugin, flow, deploymentKey, onClose, onSubmit, loading }) {
  const fields = flow?.fields || [];
  const submitLabel = flow?.submit_label || "Connect";
  const [values, setValues] = useState(() => {
    const init = {};
    for (const f of fields) init[f.key] = "";
    return init;
  });

  const handleSubmit = (e) => {
    e.preventDefault();
    const missing = fields.filter((f) => f.required && !values[f.key]?.trim());
    if (missing.length > 0) {
      showToast(`${missing.map((f) => f.label).join(", ")} required`, "warning");
      return;
    }
    const payload = {};
    if (deploymentKey) payload.deployment_type = deploymentKey;
    for (const f of fields) {
      let val = (values[f.key] || "").trim();
      if (f.type === "url") val = val.replace(/\/$/, "");
      if (val) payload[f.key] = val;
    }
    onSubmit(payload);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="w-full max-w-md rounded-xl border border-border bg-surface shadow-2xl">
        <div className="flex items-start justify-between border-b border-border px-5 py-4">
          <div className="flex items-center gap-3">
            <Server size={18} className="shrink-0 text-text-3" />
            <div>
              <h3 className="text-sm font-semibold text-text">
                {plugin.display_name || plugin.name}
              </h3>
              <p className="text-xs text-text-3 mt-0.5">Enter your instance details</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-text-3 hover:text-text hover:bg-surface-2"
          >
            <X size={14} />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="space-y-3 p-5">
          {fields.map((f) => (
            <div key={f.key}>
              <label className="mb-1 block text-xs font-medium text-text-2">
                {f.label}{" "}
                {f.required ? <span className="text-rose">*</span> : <span className="text-text-3">(optional)</span>}
              </label>
              <input
                type={f.type === "password" ? "password" : f.type === "url" ? "url" : "text"}
                value={values[f.key] || ""}
                onChange={(e) => setValues((prev) => ({ ...prev, [f.key]: e.target.value }))}
                placeholder={f.placeholder || ""}
                required={f.required}
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent/50"
              />
              {f.help && <p className="mt-1 text-[10px] text-text-3">{f.help}</p>}
            </div>
          ))}
          <div className="flex gap-2 pt-1">
            <Button type="button" variant="secondary" onClick={onClose} className="flex-1">
              Cancel
            </Button>
            <Button type="submit" className="flex-1" disabled={loading}>
              {loading ? "Connecting…" : submitLabel}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}

/* ── Compact row card for available integrations (manifest-driven) ── */
function LibraryRow({ plugin, onConnect, isOrgAdmin }) {
  const isComingSoon = plugin.status === "coming_soon";
  const isBeta       = plugin.status === "beta";
  const needsAdmin   = !!plugin.admin_required;
  const adminNote    = plugin.admin_note || "Admin access required";

  return (
    <div
      className={`flex items-center gap-3 rounded-lg border bg-surface px-4 py-3 transition-colors ${
        isComingSoon
          ? "border-border opacity-60 cursor-default"
          : "border-border hover:border-border-hover"
      }`}
    >
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-surface-2">
        <PluginIcon plugin={plugin} size={18} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-sm font-semibold text-text">
            {plugin.display_name || plugin.name || plugin.id}
          </span>
          {isComingSoon && (
            <span className="inline-flex items-center rounded-full border border-violet/30 bg-violet/10 px-2 py-0.5 text-[10px] font-medium text-violet">
              {plugin.status_label || "Coming Soon"}
            </span>
          )}
          {isBeta && (
            <span className="inline-flex items-center rounded-full border border-blue/30 bg-blue/10 px-2 py-0.5 text-[10px] font-medium text-blue">
              {plugin.status_label || "Beta"}
            </span>
          )}
          {!isComingSoon && needsAdmin && (
            <span
              title={adminNote}
              className="inline-flex items-center gap-0.5 rounded-full border border-amber/30 bg-amber/10 px-1.5 py-0.5 text-[10px] font-medium text-amber cursor-help"
            >
              <Shield size={8} /> Admin
            </span>
          )}
        </div>
        {plugin.description && (
          <p className="text-xs text-text-3 truncate">{plugin.description}</p>
        )}
        {isComingSoon && (
          <p className="text-[10px] text-text-3 mt-0.5">Integration in development — check back soon</p>
        )}
      </div>
      <div className="shrink-0">
        {isComingSoon ? (
          <span
            className="inline-flex items-center rounded-md border border-border bg-surface-2 px-3 py-1.5 text-xs text-text-3 cursor-not-allowed select-none"
            aria-disabled="true"
          >
            Notify Me
          </span>
        ) : needsAdmin && !isOrgAdmin ? (
          <Button size="sm" disabled title={adminNote}>
            <Link2 size={11} /> Connect
          </Button>
        ) : (
          <Button size="sm" onClick={() => onConnect(plugin)}>
            <Link2 size={11} /> Connect
          </Button>
        )}
      </div>
    </div>
  );
}

/* ── IDE extension row (expandable setup guide, manifest-driven) ─── */
function IDESetupGuide({ plugin }) {
  const [copied, setCopied] = useState(false);

  const setupSection = (plugin.setup_sections || []).find((s) => s.type === "setup_guide");
  const steps = setupSection?.steps || ["Follow the integration documentation for this IDE"];
  const setupCmd = setupSection?.command || "";

  return (
    <div className="space-y-3 px-4 pb-4">
      <ol className="space-y-1.5">
        {steps.map((step, i) => (
          <li key={i} className="flex items-start gap-2.5 text-xs text-text-2">
            <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-accent/10 text-[9px] font-bold text-accent-2 mt-0.5">
              {i + 1}
            </span>
            {step}
          </li>
        ))}
      </ol>
      {setupCmd && (
        <div className="flex items-center gap-2 rounded-md border border-border bg-bg px-3 py-2">
          <Terminal size={12} className="shrink-0 text-text-3" />
          <code className="flex-1 font-mono text-xs text-text">{setupCmd}</code>
          <button
            onClick={() => {
              navigator.clipboard.writeText(setupCmd);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            }}
            className="shrink-0 rounded p-1 text-text-3 hover:text-text"
            title="Copy"
          >
            {copied ? (
              <CheckCircle size={12} className="text-emerald" />
            ) : (
              <Copy size={12} />
            )}
          </button>
        </div>
      )}
    </div>
  );
}

function IDERow({ plugin, sessions = [] }) {
  const [expanded, setExpanded] = useState(false);
  const isComingSoon = plugin.status === "coming_soon";

  const activeSessions = sessions.filter((s) => s.is_active);
  const staleSessions = sessions.filter((s) => !s.is_active && s.status !== "disconnected");
  const hasActive = activeSessions.length > 0;
  const hasStale = !hasActive && staleSessions.length > 0;

  // For IDE plugins, "connected" means at least one live session in the last 10 min.
  const dotColor = hasActive ? "green" : hasStale ? "amber" : "gray";

  return (
    <div
      className={`rounded-lg border bg-surface transition-colors ${
        isComingSoon
          ? "border-border opacity-60 cursor-default"
          : "border-border hover:border-border-hover"
      }`}
    >
      <button
        onClick={() => !isComingSoon && setExpanded(!expanded)}
        className="flex w-full items-center gap-3 px-4 py-3 text-left"
        disabled={isComingSoon}
      >
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-surface-2">
          <PluginIcon plugin={plugin} size={18} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-semibold text-text">
              {plugin.display_name || plugin.name || plugin.id}
            </span>
            {isComingSoon ? (
              <span className="inline-flex items-center rounded-full border border-violet/30 bg-violet/10 px-2 py-0.5 text-[10px] font-medium text-violet">
                Coming Soon
              </span>
            ) : (
              <>
                <StatusDot color={dotColor} pulse={hasActive} />
                {hasActive && (
                  <Badge variant="default">
                    {activeSessions.length} active session{activeSessions.length !== 1 ? "s" : ""}
                  </Badge>
                )}
                {hasStale && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-amber/30 bg-amber/10 px-2 py-0.5 text-[10px] font-medium text-amber">
                    <Clock size={9} />
                    Token expired
                  </span>
                )}
              </>
            )}
          </div>
          <p className="text-xs text-text-3 truncate">
            {isComingSoon
              ? "Integration in development — check back soon"
              : plugin.description || plugin.capabilities?.join(", ") || ""}
          </p>
        </div>
        {!isComingSoon && (
          <span className="shrink-0 text-text-3">
            {expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
          </span>
        )}
      </button>

      {!isComingSoon && expanded && (
        <div className="border-t border-border pt-3">
          {hasActive ? (
            <div className="flex items-center gap-2 px-4 pb-4 text-xs text-emerald">
              <CheckCircle size={13} />
              Extension is connected — governance hooks are active
              <span className="text-text-3 ml-1">
                ({activeSessions.length} active session{activeSessions.length !== 1 ? "s" : ""})
              </span>
            </div>
          ) : hasStale ? (
            <div className="space-y-2 px-4 pb-4">
              <div className="flex items-start gap-2 rounded-md border border-amber/20 bg-amber/5 px-3 py-2.5 text-xs text-amber">
                <Clock size={13} className="shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">Session token expired</p>
                  <p className="text-amber/80 mt-0.5">
                    The extension has not checked in for more than 10 minutes.
                    Re-authenticate from your IDE to restore the connection.
                  </p>
                </div>
              </div>
              <IDESetupGuide plugin={plugin} />
            </div>
          ) : (
            <IDESetupGuide plugin={plugin} />
          )}
        </div>
      )}
    </div>
  );
}

/* ── Section header ───────────────────────────────────────────────── */
function SectionLabel({ icon, label, count, color = "text-text-3" }) {
  return (
    <div className="mb-2 flex items-center gap-2">
      {React.createElement(icon, { size: 13, className: color })}
      <span className="text-[11px] font-semibold uppercase tracking-widest text-text-3">
        {label}
      </span>
      {count != null && (
        <span className="text-[11px] text-text-3 opacity-60">({count})</span>
      )}
    </div>
  );
}

/* ── Page ─────────────────────────────────────────────────────────── */
export default function SettingsIntegrationsPage() {
  const { user } = useAuth();
  const isOrgAdmin = user?.orgRole === "owner" || user?.orgRole === "admin";
  const [searchParams, setSearchParams] = useSearchParams();
  const { data, loading, error, refetch } = useAPI(() => pluginAPI.list(), []);
  const { data: cursorSessions } = useAPI(
    () => ideAPI.listSessions("cursor").catch(() => []),
    [],
  );
  const { data: claudeSessions } = useAPI(
    () => ideAPI.listSessions("claude_code").catch(() => []),
    [],
  );
  const [search, setSearch] = useState("");
  const [disconnectTarget, setDisconnectTarget] = useState(null);
  const [disconnecting, setDisconnecting] = useState(false);
  const [deploymentPickerPlugin, setDeploymentPickerPlugin] = useState(null);
  const [formPlugin, setFormPlugin] = useState(null);
  const [formFlow, setFormFlow] = useState(null);
  const [formDeploymentKey, setFormDeploymentKey] = useState(null);
  const [formConnecting, setFormConnecting] = useState(false);
  const [wizardPlugin, setWizardPlugin] = useState(null);
  const [healthByPlugin, setHealthByPlugin] = useState({});

  useEffect(() => {
    const connected = searchParams.get("connected");
    const oauthError = searchParams.get("error");
    const warning = searchParams.get("warning");
    const detail = searchParams.get("detail") || searchParams.get("desc");
    const installationId = searchParams.get("installation_id");
    const callbackPluginId = searchParams.get("plugin_id");

    // App install callback — two shapes are supported:
    //   Legacy:  ?action=complete_install&installation_id=X&plugin_id=Y
    //   Current: ?connected=Y&installation_id=X&plugin_id=Y
    // Both require the frontend to POST /connect (no JWT on backend during the redirect).
    const action = searchParams.get("action");
    const isAppInstallCallback =
      (action === "complete_install" && installationId && callbackPluginId) ||
      (connected && installationId && callbackPluginId);

    if (isAppInstallCallback) {
      const pid = callbackPluginId || connected;
      setSearchParams({}, { replace: true });
      pluginAPI
        .connect(pid, { installation_id: parseInt(installationId, 10) })
        .then(() => {
          showToast(`${pid} connected successfully!`, "success");
          refetch();
          // Broadcast so the originating tab (if still open) refreshes its state.
          try {
            const bc = new BroadcastChannel("ct-integrations");
            bc.postMessage({
              type: "integration_linked",
              plugin_id: pid,
              installation_id: parseInt(installationId, 10),
            });
            bc.close();
          } catch { /* BroadcastChannel unavailable — silently skip */ }
          // Attempt to close this tab (opened by window.open from the parent tab).
          // Browsers only allow window.close() when the window was opened via script;
          // if the attempt fails silently, the user sees the success toast instead.
          try {
            window.close();
          } catch { /* browser blocked — user can close manually */ }
        })
        .catch((err) => {
          showToast(err.message || `Failed to link ${pid} installation`, "error");
        });
      return;
    }

    if (connected) {
      showToast(`${connected.replace(/_/g, " ")} connected successfully!`, "success");
      if (warning) setTimeout(() => showToast(decodeURIComponent(warning), "warning"), 500);
      refetch();
    } else if (oauthError) {
      const msg = detail
        ? `Connection failed: ${decodeURIComponent(detail)}`
        : `Connection failed (${oauthError}). Check backend logs for details.`;
      showToast(msg, "error");
    }
    if (connected || oauthError) setSearchParams({}, { replace: true });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Listen for cross-tab integration-linked broadcasts so this page refreshes
  // when the new tab completes an App install flow.
  useEffect(() => {
    let bc;
    try {
      bc = new BroadcastChannel("ct-integrations");
      bc.onmessage = (ev) => {
        const type = ev?.data?.type;
        if (type === "integration_linked") {
          showToast(
            `${ev.data.plugin_id || "Integration"} connected in another tab`,
            "success",
          );
          refetch();
        } else if (type === "integration_unlinked") {
          // Another tab uninstalled the App on the provider — refresh so
          // our "connected" badge + repo lists reflect the cascade.
          refetch();
        }
      };
    } catch { /* BroadcastChannel unavailable */ }
    return () => { try { bc?.close(); } catch { /* noop */ } };
  }, [refetch]);

  const pluginList = data?.plugins || data || [];
  const allPlugins = Array.isArray(pluginList) ? pluginList : [];
  const apiCategories = data?.categories;
  const { labels: catLabels, order: catOrder } = buildCategoryMeta(apiCategories);

  const connectedPlugins = allPlugins.filter((p) => isPluginConnected(p) && p.category !== "ide");
  const idePlugins = allPlugins.filter((p) => p.category === "ide");
  const availablePlugins = allPlugins.filter((p) => !isPluginConnected(p) && p.category !== "ide");

  const readyPlugins = availablePlugins.filter((p) => p.status !== "coming_soon");
  const comingSoonPlugins = availablePlugins.filter((p) => p.status === "coming_soon");

  const filtered = search
    ? readyPlugins.filter((p) =>
        (p.display_name || p.name || p.id).toLowerCase().includes(search.toLowerCase()),
      )
    : readyPlugins;

  const sortByOrder = (a, b) => (a.order ?? 100) - (b.order ?? 100);

  const grouped = catOrder.reduce((acc, cat) => {
    if (cat === "ide") return acc;
    const items = filtered.filter((p) => p.category === cat).sort(sortByOrder);
    if (items.length > 0) acc.push({ category: cat, items });
    return acc;
  }, []);
  const uncategorized = filtered.filter(
    (p) => !catOrder.includes(p.category) && p.category !== "ide",
  );
  if (uncategorized.length > 0) grouped.push({ category: "other", items: uncategorized });

  const sortedIdePlugins = [
    ...idePlugins.filter((p) => p.status !== "coming_soon").sort(sortByOrder),
    ...idePlugins.filter((p) => p.status === "coming_soon").sort(sortByOrder),
  ];
  const connectedHealthKey = connectedPlugins.map((p) => p.id).sort().join("|");

  const cursorSessionList = Array.isArray(cursorSessions) ? cursorSessions : (cursorSessions?.sessions || []);
  const claudeSessionList = Array.isArray(claudeSessions) ? claudeSessions : (claudeSessions?.sessions || []);
  const sessionsByPlugin = { cursor: cursorSessionList, claude_code: claudeSessionList };

  useEffect(() => {
    let cancelled = false;
    if (!connectedHealthKey) {
      setHealthByPlugin({});
      return undefined;
    }

    async function loadHealth() {
      const entries = await Promise.all(
        connectedPlugins.map(async (plugin) => {
          try {
            const result = await pluginAPI.test(plugin.id);
            return [plugin.id, result];
          } catch (err) {
            return [plugin.id, { ok: false, details: err?.message || "Connection test failed" }];
          }
        }),
      );
      if (!cancelled) setHealthByPlugin(Object.fromEntries(entries));
    }

    loadHealth();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectedHealthKey]);

  async function handleConnect(plugin) {
    const flow = plugin.connect_flow || {};
    await executePluginConnectFlow(plugin, flow, {
      orgId: user?.orgId,
      redirectUri: window.location.href,
      onDeploymentPicker: () => setDeploymentPickerPlugin(plugin),
      onFormFlow: (f) => { setFormPlugin(plugin); setFormFlow(f); setFormDeploymentKey(null); },
      onWizardFlow: () => setWizardPlugin(plugin),
      showToast,
    });
  }

  async function handleDeploymentOption(option) {
    const plugin = deploymentPickerPlugin;
    setDeploymentPickerPlugin(null);
    if (!plugin || !option) return;
    const innerFlow = option.flow || {};
    await executePluginConnectFlow(plugin, innerFlow, {
      orgId: user?.orgId,
      redirectUri: window.location.href,
      onFormFlow: (f) => { setFormPlugin(plugin); setFormFlow(f); setFormDeploymentKey(option.key); },
      showToast,
    });
  }

  async function handleFormSubmit(config) {
    if (!formPlugin) return;
    setFormConnecting(true);
    try {
      await pluginAPI.connect(formPlugin.id, config);
      showToast(`${formPlugin.display_name || formPlugin.name} connected successfully!`, "success");
      setFormPlugin(null);
      setFormFlow(null);
      setFormDeploymentKey(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to connect", "error");
    } finally {
      setFormConnecting(false);
    }
  }

  async function handleTest(pluginId) {
    try {
      await pluginAPI.test(pluginId);
      showToast("Connection healthy", "success");
    } catch (err) {
      showToast(err.message || "Test failed", "error");
    }
  }

  async function handleDisconnect() {
    if (!disconnectTarget) return;
    setDisconnecting(true);
    try {
      await pluginAPI.disconnect(disconnectTarget.id);
      showToast("Disconnected", "success");
      setDisconnectTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to disconnect", "error");
    } finally {
      setDisconnecting(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-3">
        {[1, 2, 3, 4, 5, 6].map((i) => (
          <div key={i} className="flex items-center gap-3 rounded-lg border border-border bg-surface px-4 py-3">
            <Skeleton className="h-9 w-9 shrink-0 rounded-md" />
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-3.5 w-32 rounded" />
              <Skeleton className="h-2.5 w-48 rounded" />
            </div>
            <Skeleton className="h-7 w-20 rounded-md" />
          </div>
        ))}
      </div>
    );
  }

  if (error) {
    return <div className="py-12 text-center text-sm text-rose">{error}</div>;
  }

  return (
    <div className="space-y-6">

      {/* ── Connected integrations ───────────────────────────── */}
      {connectedPlugins.length > 0 && (
        <section>
          <SectionLabel icon={Link2} label="Connected" count={connectedPlugins.length} color="text-emerald" />
          <div className="space-y-1.5">
            {connectedPlugins.map((p) => (
              <ConnectedRow
                key={p.id}
                plugin={p}
                health={healthByPlugin[p.id]}
                onTest={handleTest}
              />
            ))}
          </div>
        </section>
      )}

      {/* ── Integration library ──────────────────────────────── */}
      <section>
        {(readyPlugins.length > 0 || comingSoonPlugins.length > 0) && (
          <div className="mb-3 flex items-center gap-3">
            <SectionLabel
              icon={Link2}
              label={connectedPlugins.length > 0 ? "Add Integration" : "Integration Library"}
            />
            <div className="ml-auto flex items-center gap-2 rounded-md border border-border bg-bg px-3 py-1.5">
              <Search size={12} className="shrink-0 text-text-3" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search…"
                className="w-36 bg-transparent text-xs text-text placeholder:text-text-3 outline-none"
              />
            </div>
          </div>
        )}

        {grouped.length === 0 && readyPlugins.length === 0 && comingSoonPlugins.length === 0 ? (
          connectedPlugins.length > 0 ? (
            <div className="rounded-md border border-border bg-surface px-5 py-6 text-center text-sm text-text-3">
              All available integrations are connected.
            </div>
          ) : (
            <EmptyState
              icon={Puzzle}
              title="No integrations available"
              message="Plugins will appear here once registered in the backend."
            />
          )
        ) : (
          <div className="space-y-5">
            {/* Ready integrations grouped by category */}
            {grouped.map(({ category, items }) => (
              <div key={category}>
                <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-widest text-text-3/60">
                  {catLabels[category] || category}
                </p>
                <div className="space-y-1.5">
                  {items.map((p) => (
                    <LibraryRow key={p.id} plugin={p} onConnect={handleConnect} isOrgAdmin={isOrgAdmin} />
                  ))}
                </div>
              </div>
            ))}

            {/* Coming Soon integrations always at the bottom */}
            {comingSoonPlugins.length > 0 && (
              <div>
                <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-widest text-text-3/60">
                  Coming Soon
                </p>
                <div className="space-y-1.5">
                  {comingSoonPlugins.map((p) => (
                    <LibraryRow key={p.id} plugin={p} onConnect={handleConnect} isOrgAdmin={isOrgAdmin} />
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* ── IDE Extensions — ready first, coming soon last ─── */}
      {sortedIdePlugins.length > 0 && (
        <section>
          <SectionLabel
            icon={Monitor}
            label="IDE Extensions"
            count={sortedIdePlugins.filter((p) => p.status !== "coming_soon").length}
            color="text-violet"
          />
          <div className="space-y-1.5">
            {sortedIdePlugins.map((p) => (
              <IDERow
                key={p.id}
                plugin={p}
                sessions={sessionsByPlugin[p.id] || []}
              />
            ))}
          </div>
        </section>
      )}

      <ConfirmDialog
        open={!!disconnectTarget}
        onClose={() => setDisconnectTarget(null)}
        onConfirm={handleDisconnect}
        title="Disconnect integration?"
        message={
          (disconnectTarget?.capabilities || []).includes("app_install")
            ? `This will uninstall the ${disconnectTarget?.display_name || disconnectTarget?.id} App from all linked organizations, deactivate linked repositories, mark in-flight analyses as outdated, and deactivate projects with no remaining active repos. You can reinstall later.`
            : `This will remove the ${disconnectTarget?.display_name || disconnectTarget?.id} connection.`
        }
        confirmLabel="Disconnect"
        danger
        loading={disconnecting}
      />

      {/* ── Deployment picker (Cloud vs DC, etc.) ─────────── */}
      {deploymentPickerPlugin && (
        <DeploymentPickerModal
          plugin={deploymentPickerPlugin}
          onClose={() => setDeploymentPickerPlugin(null)}
          onSelectOption={handleDeploymentOption}
        />
      )}

      {/* ── Dynamic form connect modal ─────────────────────── */}
      {formPlugin && formFlow && (
        <DynamicFormModal
          plugin={formPlugin}
          flow={formFlow}
          deploymentKey={formDeploymentKey}
          onClose={() => { setFormPlugin(null); setFormFlow(null); setFormDeploymentKey(null); }}
          onSubmit={handleFormSubmit}
          loading={formConnecting}
        />
      )}

      {/* ── App Manifest Wizard (on-prem wizard flows) ──────── */}
      {wizardPlugin && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <div className="w-full max-w-2xl rounded-xl border border-border bg-surface shadow-2xl p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-sm font-semibold text-text">
                Connect {wizardPlugin.display_name || wizardPlugin.name}
              </h3>
              <button
                onClick={() => setWizardPlugin(null)}
                className="rounded-md p-1 text-text-3 hover:text-text hover:bg-surface-2"
              >
                <X size={14} />
              </button>
            </div>
            <AppManifestWizard
              plugin={wizardPlugin}
              orgId={user?.orgId}
              onComplete={() => { setWizardPlugin(null); refetch(); }}
              onCancel={() => setWizardPlugin(null)}
            />
          </div>
        </div>
      )}
    </div>
  );
}
