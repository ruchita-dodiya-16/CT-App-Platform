
import React, { useState, useEffect } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { useAPI } from "../hooks/useAPI.js";
import { pluginAPI, azuredevopsAPI } from "../services/api.js";
import { showToast } from "../components/Toast.jsx";
import { Badge, Button, StatusDot, ConfirmDialog, EmptyState, DataTable, Select } from "../components/ui/index.js";
import { BoneYardSkeleton, IntegrationProviderListSkeleton } from "../components/Skeleton.jsx";
import {
  ArrowLeft,
  ExternalLink,
  CheckCircle,
  XCircle,
  RefreshCw,
  Shield,
  Building2,
  FolderOpen,
  Info,
  MessageSquare,
  Hash,
  Bell,
  Send,
  Trash2,
  Plus,
  Settings,
  Cloud,
  Server,
  X,
} from "lucide-react";
import { PluginIcon, CATEGORY_LABELS } from "../utils/pluginIcons.jsx";
import { isPluginConnected, executePluginConnectFlow, getConnectionMethodLabel } from "../utils/pluginConnection.js";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";
import { PATForm, AppManifestWizard, BYOSetupGuide } from "../components/integrations/index.js";

/* Scopes are now provided by the backend via plugin.scopes_display.
 * Static fallbacks removed — the manifest is the single source of truth. */

/* ── App Installations Management ────────────────────────────────────
 * Lists all App installations linked to the current org for an
 * APP_INSTALL plugin (e.g. GitHub App).  For each installation shows:
 *   • account_login + type (Organization / User)
 *   • repository_selection (all / selected)
 *   • "Manage on {provider}" — opens provider's per-install settings in
 *     a NEW TAB (deep-linked via manage_url)
 *   • "Unlink" — uninstalls the App from the provider AND cascades:
 *     linked repos → inactive, active PR analyses → outdated (with
 *     in-flight Celery tasks revoked), projects with zero active repos
 *     → inactive.  This matches user intent ("stop integrating with
 *     this org") and avoids the "already installed" state on re-install.
 *
 * Also exposes a "Install on another organization" button that opens
 * the App install flow in a new tab so users can add a second org.
 * Listens to BroadcastChannel('ct-integrations') so newly linked
 * installations show up without a manual refresh.
 */
function AppInstallationsSection({ pluginId, pluginDisplayName }) {
  const [confirmUnlink, setConfirmUnlink] = useState(null);
  const [unlinking, setUnlinking] = useState(false);
  const { data, loading, error, refetch } = useAPI(
    () => pluginAPI.listLinkedInstallations(pluginId),
    [pluginId],
  );

  useEffect(() => {
    let bc;
    try {
      bc = new BroadcastChannel("ct-integrations");
      bc.onmessage = (ev) => {
        const type = ev?.data?.type;
        if (
          (type === "integration_linked" || type === "integration_unlinked") &&
          ev.data.plugin_id === pluginId
        ) {
          refetch();
        }
      };
    } catch { /* BroadcastChannel unavailable */ }
    return () => { try { bc?.close(); } catch { /* noop */ } };
  }, [pluginId, refetch]);

  const installations = data?.installations || [];

  function handleAddAnother() {
    try {
      const url = pluginAPI.getAppInstallUrl(pluginId);
      const win = window.open(url, "_blank", "noopener,noreferrer");
      if (!win) {
        showToast(
          "Popup blocked. Please allow popups for this site to install on another organization.",
          "warning",
        );
      }
    } catch (err) {
      showToast(err.message || "Failed to start install flow", "error");
    }
  }

  async function handleUnlink() {
    if (!confirmUnlink) return;
    setUnlinking(true);
    try {
      const result = await pluginAPI.unlinkInstallation(
        pluginId,
        confirmUnlink.installation_id,
      );
      // Build a summary so the user can see what was deactivated in the
      // cascade (repos/runs/projects) — the backend returns counts.
      const parts = [];
      if (result?.uninstalled_from_provider) {
        parts.push(`uninstalled on ${pluginDisplayName}`);
      }
      if (result?.repos_deactivated) {
        parts.push(
          `${result.repos_deactivated} repo${result.repos_deactivated === 1 ? "" : "s"} deactivated`,
        );
      }
      if (result?.runs_outdated) {
        parts.push(
          `${result.runs_outdated} analysis run${result.runs_outdated === 1 ? "" : "s"} marked outdated`,
        );
      }
      if (result?.projects_deactivated) {
        parts.push(
          `${result.projects_deactivated} project${result.projects_deactivated === 1 ? "" : "s"} deactivated`,
        );
      }
      const suffix = parts.length ? ` — ${parts.join(", ")}` : "";
      showToast(
        `Unlinked ${confirmUnlink.account_login || "installation"}${suffix}`,
        "success",
      );
      setConfirmUnlink(null);
      refetch();
      try {
        const bc = new BroadcastChannel("ct-integrations");
        bc.postMessage({ type: "integration_unlinked", plugin_id: pluginId });
        bc.close();
      } catch {
        // BroadcastChannel unsupported — non-fatal.
      }
    } catch (err) {
      showToast(err.message || "Failed to unlink installation", "error");
    } finally {
      setUnlinking(false);
    }
  }

  return (
    <div className="rounded-md border border-border bg-surface">
      <div className="flex items-center gap-3 border-b border-border px-5 py-4">
        <Settings size={16} className="text-text-3" />
        <h3 className="flex-1 text-sm font-semibold text-text">
          Linked App Installations
        </h3>
        <Button variant="secondary" size="sm" onClick={refetch} disabled={loading}>
          <RefreshCw size={12} /> Refresh
        </Button>
        <Button size="sm" onClick={handleAddAnother}>
          <Plus size={12} /> Install on another org
        </Button>
      </div>

      <div className="px-5 py-4">
        {loading ? (
          <p className="text-xs text-text-3">Loading installations…</p>
        ) : error ? (
          <p className="text-xs text-rose">{error}</p>
        ) : installations.length === 0 ? (
          <div className="rounded-sm border border-dashed border-border bg-bg px-4 py-6 text-center">
            <p className="text-sm text-text-2">No installations linked yet.</p>
            <p className="mt-1 text-xs text-text-3">
              Click “Install on another org” to add one.
            </p>
          </div>
        ) : (
          <ul className="space-y-2">
            {installations.map((inst) => {
              const isUser = (inst.account_type || "").toLowerCase() === "user";
              const repoSel = inst.repository_selection === "all"
                ? "All repositories"
                : "Selected repositories";
              return (
                <li
                  key={inst.installation_id}
                  className="flex items-start gap-3 rounded-sm border border-border bg-bg px-4 py-3"
                >
                  {inst.avatar_url ? (
                    <img
                      src={inst.avatar_url}
                      alt=""
                      className="h-9 w-9 shrink-0 rounded-sm object-cover"
                    />
                  ) : (
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm bg-surface-2">
                      <Building2 size={16} className="text-text-3" />
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-text">
                        {inst.account_login || `installation #${inst.installation_id}`}
                      </span>
                      <Badge variant="default">
                        {isUser ? "User" : "Organization"}
                      </Badge>
                      <Badge variant={inst.repository_selection === "all" ? "info" : "default"}>
                        {repoSel}
                      </Badge>
                      {inst.suspended_at && (
                        <Badge variant="warning">Suspended</Badge>
                      )}
                    </div>
                    <p className="mt-0.5 font-mono text-xs text-text-3">
                      installation_id: {inst.installation_id}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {inst.manage_url && (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() =>
                          window.open(
                            inst.manage_url,
                            "_blank",
                            "noopener,noreferrer",
                          )
                        }
                      >
                        <ExternalLink size={12} /> Manage on {pluginDisplayName}
                      </Button>
                    )}
                    <Button
                      variant="danger"
                      size="sm"
                      onClick={() => setConfirmUnlink(inst)}
                    >
                      <Trash2 size={12} /> Unlink
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}

        <div className="mt-3 rounded-sm border border-blue/20 bg-blue/5 px-3 py-2 text-xs text-text-2">
          <p>
            <strong className="text-text">Manage on {pluginDisplayName}</strong> opens the
            provider's settings page where you can change selected repositories
            or adjust permissions. <strong className="text-text">Unlink</strong>{" "}
            uninstalls the App on {pluginDisplayName} and cascades: linked
            repos become <em>inactive</em>, in-flight PR analyses become{" "}
            <em>outdated</em>, and projects left with zero active repos become
            <em> inactive</em>. Use <em>Manage</em> for scope tweaks and{" "}
            <em>Unlink</em> when you want to stop integrating with that org.
          </p>
        </div>
      </div>

      <ConfirmDialog
        open={!!confirmUnlink}
        onClose={() => setConfirmUnlink(null)}
        onConfirm={handleUnlink}
        title={`Unlink ${confirmUnlink?.account_login || "installation"}?`}
        message={
          `This will UNINSTALL the ${pluginDisplayName} App from ` +
          `${confirmUnlink?.account_login || `installation #${confirmUnlink?.installation_id || ""}`} ` +
          `and mark all linked repositories inactive, cancel any in-flight ` +
          `PR analyses for them, and deactivate projects that are left with ` +
          `no active repos. You can re-install later to restore access.`
        }
        confirmLabel="Uninstall & Unlink"
        danger
        loading={unlinking}
      />
    </div>
  );
}


function SlackChatConfig({ pluginId, isOrgAdmin }) {
  const { data: channelsData, loading: channelsLoading } = useAPI(
    () => pluginAPI.listChannels(pluginId).catch(() => null),
    [pluginId],
  );
  const { data: configData, loading: configLoading } = useAPI(
    () => pluginAPI.getChatConfig(pluginId).catch(() => null),
    [pluginId],
  );

  const [selectedChannel, setSelectedChannel] = useState("");
  // Tracks the channel that was actually persisted — updated on successful save.
  // Separate from configData so the UI reflects saves without a refetch round-trip.
  // `null` = not yet synced from API.
  const [savedChannel, setSavedChannel]   = useState(null);
  const [saving, setSaving]               = useState(false);
  const [confirmJoin, setConfirmJoin]     = useState(false);
  const [sending, setSending]             = useState(false);
  const [testResult, setTestResult]       = useState(null);
  // Manual channel name input (always visible, takes priority over dropdown).
  const [manualChannel, setManualChannel] = useState("");

  const channels = channelsData?.channels || [];

  // Sync savedChannel + selectedChannel once the config API call completes.
  // IMPORTANT: useAPI initialises `data` as `null` before the call finishes,
  // so we must gate on `loading` (false = done), not on configData identity.
  // Without this guard the effect fires while still loading, sets
  // savedChannel="" prematurely, and the real value never syncs.
  useEffect(() => {
    if (configLoading) return;         // API not done yet — wait
    if (savedChannel !== null) return; // already synced — don't overwrite
    const apiChannel = configData?.config?.notification_channel || "";
    setSavedChannel(apiChannel);
    if (apiChannel && !selectedChannel) setSelectedChannel(apiChannel);
  }, [configLoading, configData, savedChannel, selectedChannel]);

  /** Safe display name: strips any rogue leading '#' from raw IDs / names */
  function channelDisplayName(id) {
    const ch = channels.find((c) => c.id === id);
    const raw = ch ? ch.name : (id || "");
    return raw.replace(/^#+/, "");
  }

  /** Is the bot absent from the currently-selected channel? */
  const selectedCh    = channels.find((c) => c.id === selectedChannel);
  const botAbsent     = selectedCh ? !selectedCh.is_member : false;
  // Manual input takes priority; fall back to dropdown selection.
  const effectiveChannel = manualChannel.trim() || selectedChannel;
  const hasUnsaved    = !!effectiveChannel && effectiveChannel !== savedChannel;
  const needsDefaultChannel = !configLoading && savedChannel === "";

  async function doSave() {
    if (!effectiveChannel) return;
    setSaving(true);
    setConfirmJoin(false);
    try {
      await pluginAPI.updateChatConfig(pluginId, { notification_channel: effectiveChannel });
      setSavedChannel(effectiveChannel);   // immediately update UI — no refetch needed
      showToast("Notification channel saved", "success");
    } catch (err) {
      showToast(err.message || "Failed to save", "error");
    } finally {
      setSaving(false);
    }
  }

  function handleSaveClick() {
    if (!effectiveChannel) return;
    // Show join confirmation only when picking from the dropdown and bot is absent.
    // Manual entry always goes straight to save (backend handles the join).
    if (!manualChannel.trim() && botAbsent) {
      setConfirmJoin(true);
    } else {
      doSave();
    }
  }

  async function handleSendTest() {
    if (!savedChannel) return;
    setSending(true);
    setTestResult(null);
    try {
      await pluginAPI.sendNotification(pluginId, {
        title:     "🚨 Security Risk — Merge Blocked",
        text:      "[TEST] Hardcoded AWS credentials detected in `src/config.py`. Secrets must be rotated before merge.",
        severity:  "critical",
        verdict:   "escalate",
        repo:      "acme-corp/backend",
        pr_number: 42,
        pr_url:    "https://github.com/acme-corp/backend/pull/42",
        channel:   savedChannel,
      });
      setTestResult({ ok: true, message: `Test notification sent to #${channelDisplayName(savedChannel)}. Check Slack.` });
    } catch (err) {
      setTestResult({ ok: false, message: err.message || "Failed to send test notification." });
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="space-y-4">
      {/* ── Notification Channel ─────────────────────────────────── */}
      <div className="rounded-md border border-border bg-surface">
        <div className="flex items-center gap-3 border-b border-border px-5 py-4">
          <Bell size={16} className="text-accent-2" />
          <h3 className="text-sm font-semibold text-text">Notification Channel</h3>
        </div>
        <div className="space-y-4 px-5 py-5">
          <p className="text-xs text-text-2">
            Select the primary channel where CognitivTrust will send security alerts, analysis
            results, and governance notifications.
          </p>

          {needsDefaultChannel && (
            <div className="flex items-start gap-2 rounded-md border border-amber/30 bg-amber/5 px-3 py-2.5 text-xs text-text-2">
              <Bell size={13} className="mt-0.5 shrink-0 text-amber" />
              <div>
                <p className="font-medium text-text">
                  {isOrgAdmin ? "Pick a default Slack channel" : "Default Slack channel not set"}
                </p>
                <p className="mt-0.5">
                  {isOrgAdmin
                    ? "Choose where alerts should go. Joined channels are listed first so messages are less likely to fail."
                    : "Ask an org admin to choose where Slack alerts should be delivered."}
                </p>
              </div>
            </div>
          )}

          {channelsLoading ? (
            <div className="space-y-2">
              <div className="h-3 w-16 animate-pulse rounded bg-surface-2" />
              <div className="h-10 animate-pulse rounded-md border border-border bg-surface-2" />
            </div>
          ) : (
            <div className="space-y-3">
              {/* ── Channel picker ───────────────────────────────── */}
              <div className="space-y-3">
                {/* Row 1: dropdown — pick from bot-visible channels */}
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-text-2">
                    Pick from list
                    {channels.length > 0 && (
                      <span className="ml-1.5 font-normal text-text-3">
                        ({channels.length})
                      </span>
                    )}
                  </label>
                  <Select
                    searchable
                    searchPlaceholder="Search channels…"
                    value={manualChannel.trim() ? "" : selectedChannel}
                    onChange={(e) => { setSelectedChannel(e.target.value); setManualChannel(""); }}
                    placeholder="Select a channel…"
                    disabled={!!manualChannel.trim()}
                    options={(() => {
                      const opts = [];
                      if (savedChannel && !channels.find((c) => c.id === savedChannel)) {
                          opts.push({ isGroup: true, label: "Configured" });
                          opts.push({ value: savedChannel, label: channelDisplayName(savedChannel) });
                        }
                      const joined   = channels.filter((c) => c.is_member && !c.is_private);
                      const private_ = channels.filter((c) => c.is_private);
                      const notIn    = channels.filter((c) => !c.is_member && !c.is_private);
                      if (joined.length) {
                          opts.push({ isGroup: true, label: "Joined channels" });
                          joined.forEach((ch) => opts.push({ value: ch.id, label: ch.name }));
                        }
                        if (private_.length) {
                          opts.push({ isGroup: true, label: "Private channels" });
                          private_.forEach((ch) => opts.push({ value: ch.id, label: ch.name, private: true }));
                        }
                        if (notIn.length) {
                          opts.push({ isGroup: true, label: "Not joined" });
                          notIn.forEach((ch) => opts.push({ value: ch.id, label: ch.name }));
                        }
                      return opts;
                    })()}
                  />
                </div>

                {/* Divider */}
                <div className="flex items-center gap-3">
                  <div className="flex-1 border-t border-border" />
                  <span className="text-xs font-medium text-text-2">or</span>
                  <div className="flex-1 border-t border-border" />
                </div>

                {/* Row 2: manual name / ID — always visible, works for private */}
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-text-2">
                    Enter channel name
                    <span className="ml-1.5 font-normal text-text-3">(public or private)</span>
                  </label>
                  <div className="flex items-center gap-3">
                    <input
                      type="text"
                      value={manualChannel}
                      onChange={(e) => { setManualChannel(e.target.value); setSelectedChannel(""); }}
                      placeholder="#channel-name or channel-name"
                      className={`flex-1 rounded-md border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none transition-colors focus:border-accent focus:ring-1 focus:ring-accent/30 ${
                        manualChannel.trim() ? "border-accent" : "border-border"
                      }`}
                    />
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={handleSaveClick}
                      disabled={!effectiveChannel || saving || !hasUnsaved}
                      loading={saving}
                    >
                      Save
                    </Button>
                  </div>
                  <p className="mt-1.5 text-xs text-text-2">
                    Public channels are joined automatically. For private channels,
                    message{" "}
                    <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-text">
                      Hello @CognitivTrust
                    </code>{" "}
                    inside the channel in Slack first, then enter the name here.
                  </p>
                </div>
              </div>

              {/* Bot not in channel warning — only for dropdown picks */}
              {!manualChannel.trim() && selectedChannel && botAbsent && (
                <div className="flex items-start gap-2 rounded-md border border-amber/30 bg-amber/5 px-3 py-2.5 text-xs text-text-2">
                  <Bell size={13} className="mt-0.5 shrink-0 text-amber" />
                  <span>
                    The bot is <strong className="text-amber">not a member</strong> of this channel.
                    Saving will instruct the app to join it automatically — this requires the channel
                    to allow bot members.
                  </span>
                </div>
              )}

              {/* Active channel chip */}
              {savedChannel && (
                <div className={`flex items-center gap-2 rounded-md border px-3 py-2 ${hasUnsaved ? "border-amber/30 bg-amber/5" : "border-border bg-surface-2"}`}>
                  <Hash size={13} className="shrink-0 text-text-3" />
                  <span className="text-xs text-text-2">Active channel</span>
                  <span className="text-xs font-semibold text-text">
                    #{channelDisplayName(savedChannel)}
                  </span>
                  {hasUnsaved && (
                    <span className="ml-auto text-[11px] font-medium text-amber">
                      Unsaved change
                    </span>
                  )}
                </div>
              )}

              {channels.length === 0 && (
                <p className="text-xs text-text-3">
                  No channels found. Make sure the bot is added to your Slack workspace.
                </p>
              )}
            </div>
          )}
        </div>
      </div>

      {/* ── Bot-join confirmation dialog ─────────────────────────── */}
      {confirmJoin && (
        <div className="rounded-md border border-amber/40 bg-amber/5 px-5 py-4 space-y-3">
          <div className="flex items-start gap-3">
            <Bell size={16} className="mt-0.5 shrink-0 text-amber" />
            <div className="space-y-1">
              <p className="text-sm font-semibold text-text">Bot will join this channel</p>
              <p className="text-xs text-text-2">
                <strong className="text-text">#{channelDisplayName(selectedChannel)}</strong> is
                currently not accessible to the bot. Saving will trigger an automatic{" "}
                <code className="rounded bg-surface-2 px-1 font-mono text-[11px]">conversations.join</code>{" "}
                call — the bot will appear as a member of the channel. Proceed?
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={doSave} loading={saving} disabled={saving}>
              Yes, join &amp; save
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirmJoin(false)} disabled={saving}>
              Cancel
            </Button>
          </div>
        </div>
      )}

      {/* ── Send Test Notification ───────────────────────────────── */}
      <div className="flex items-center justify-between gap-4 rounded-md border border-border bg-surface px-5 py-4">
        <div className="flex items-center gap-3">
          <Send size={15} className="shrink-0 text-text-3" />
          <div>
            <p className="text-sm font-semibold text-text">Send Test Notification</p>
            <p className="text-xs text-text-2">
              {savedChannel ? (
                <>Posts a mock security alert to <strong className="text-text">#{channelDisplayName(savedChannel)}</strong>.</>
              ) : (
                "Save a channel above to enable test notifications."
              )}
            </p>
          </div>
        </div>
        <Button
          size="sm"
          variant="secondary"
          onClick={handleSendTest}
          loading={sending}
          disabled={sending || !savedChannel}
        >
          <Send size={13} /> Send Test
        </Button>
      </div>

      {testResult && (
        <div className={`flex items-center gap-3 rounded-md border px-5 py-4 ${testResult.ok ? "border-emerald/30 bg-emerald/10" : "border-rose/30 bg-rose/10"}`}>
          {testResult.ok
            ? <CheckCircle size={18} className="text-emerald" />
            : <XCircle size={18} className="text-rose" />}
          <span className="text-sm text-text">{testResult.message}</span>
        </div>
      )}
    </div>
  );
}

function IntegrationChecklist({ pluginId, connected }) {
  const [reloadKey, setReloadKey] = useState(0);
  const { data, loading, error, refetch } = useAPI(
    () => (connected ? pluginAPI.getChecklist(pluginId) : Promise.resolve(null)),
    [pluginId, connected, reloadKey]
  );

  const summary = data?.summary || {};
  const checks = data?.checks || [];

  const statusClasses = {
    pass: "text-emerald border-emerald/30 bg-emerald/10",
    warn: "text-amber border-amber/30 bg-amber/10",
    fail: "text-rose border-rose/30 bg-rose/10",
    info: "text-sky border-sky/30 bg-sky/10",
    skipped: "text-text-3 border-border bg-surface-2",
  };

  async function refreshChecklist() {
    await refetch();
    setReloadKey((k) => k + 1);
  }

  if (!connected) return null;

  return (
    <div className="rounded-md border border-border bg-surface">
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-4">
        <h3 className="text-sm font-semibold text-text">Integration Checklist</h3>
        <Button variant="secondary" size="sm" onClick={refreshChecklist}>
          <RefreshCw size={14} /> Refresh
        </Button>
      </div>
      <div className="px-5 py-4 space-y-4">
        {loading ? (
          <p className="text-sm text-text-3">Running integration diagnostics...</p>
        ) : error ? (
          <p className="text-sm text-rose">{error}</p>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant="default">Total: {summary.total ?? 0}</Badge>
              <Badge variant="connected">Pass: {summary.pass ?? 0}</Badge>
              <Badge variant="warning">Warn: {summary.warn ?? 0}</Badge>
              <Badge variant="disconnected">Fail: {summary.fail ?? 0}</Badge>
              <Badge variant="info">Info: {summary.info ?? 0}</Badge>
            </div>
            <div className="space-y-2">
              {checks.map((c) => (
                <div key={c.id} className="rounded-sm border border-border bg-bg px-3 py-2">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-sm font-medium text-text">{c.label}</div>
                      <div className="text-xs text-text-2 mt-0.5">{c.message}</div>
                    </div>
                    <span className={`shrink-0 rounded px-2 py-0.5 text-[11px] font-semibold uppercase ${statusClasses[c.status] || statusClasses.info}`}>
                      {c.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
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

function TestConnectionButton({ pluginId }) {
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const test = async () => {
    setLoading(true);
    try {
      const r = await pluginAPI.testConnection(pluginId);
      setResult(r);
    } catch (e) {
      setResult({ ok: false, details: e.message });
    } finally {
      setLoading(false);
    }
  };
  return (
    <div className="flex items-center gap-2">
      <button
        onClick={test}
        disabled={loading}
        className="text-sm px-3 py-1.5 rounded border border-gray-600 text-gray-300 hover:bg-gray-700 disabled:opacity-50"
      >
        {loading ? 'Testing…' : 'Test Connection'}
      </button>
      {result && (
        <span className={`text-xs ${result.ok ? 'text-green-400' : 'text-red-400'}`}>
          {result.ok ? '✓' : '✗'} {result.details}
        </span>
      )}
    </div>
  );
}

export default function IntegrationSetupPage() {
  const { provider: pluginId } = useParams();
  const nav = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { user } = useAuth();
  const { hasPermission } = usePermissionContext();
  const isOrgAdmin = user?.orgRole === "owner" || user?.orgRole === "admin";
  const { data: plugin, loading, error, refetch } = useAPI(() => pluginAPI.get(pluginId), [pluginId]);

  useEffect(() => {
    // App install callback — two shapes supported (see SettingsIntegrationsPage):
    //   Legacy:  ?action=complete_install&installation_id=X&plugin_id=Y
    //   Current: ?connected=Y&installation_id=X&plugin_id=Y
    const action = searchParams.get("action");
    const connectedPlugin = searchParams.get("connected");
    const installationId = searchParams.get("installation_id");
    const callbackPluginId = searchParams.get("plugin_id") || pluginId;

    const isAppInstallCallback =
      (action === "complete_install" && installationId) ||
      (connectedPlugin && installationId);

    if (isAppInstallCallback) {
      const pid = callbackPluginId || connectedPlugin;
      setSearchParams({}, { replace: true });
      pluginAPI
        .connect(pid, { installation_id: parseInt(installationId, 10) })
        .then(() => {
          showToast(`${pid} connected successfully!`, "success");
          refetch();
          try {
            const bc = new BroadcastChannel("ct-integrations");
            bc.postMessage({
              type: "integration_linked",
              plugin_id: pid,
              installation_id: parseInt(installationId, 10),
            });
            bc.close();
          } catch { /* BroadcastChannel unavailable */ }
        })
        .catch((err) => {
          showToast(err.message || `Failed to link ${pid} installation`, "error");
        });
      return;
    }

    const linkedTrue = searchParams.get("linked") === "true";
    if (!connectedPlugin && !linkedTrue) return;
    refetch();
    const successMsg = connectedPlugin
      ? `${connectedPlugin.replace(/_/g, " ")} connected successfully!`
      : "Integration connected";
    showToast(successMsg, "success");
    const next = new URLSearchParams(searchParams);
    next.delete("linked");
    next.delete("connected");
    next.delete("provider");
    setSearchParams(next, { replace: true });
  }, [pluginId, searchParams, setSearchParams, refetch]);

  // Cross-tab refresh: when another tab completes an App install, this page
  // refetches itself so the "Linked installations" section stays current.
  useEffect(() => {
    let bc;
    try {
      bc = new BroadcastChannel("ct-integrations");
      bc.onmessage = (ev) => {
        const type = ev?.data?.type;
        if (type === "integration_linked" || type === "integration_unlinked") {
          refetch();
        }
      };
    } catch { /* BroadcastChannel unavailable */ }
    return () => { try { bc?.close(); } catch { /* noop */ } };
  }, [refetch]);

  const [tokenInput, setTokenInput] = useState("");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [disconnectOpen, setDisconnectOpen] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [showScopes, setShowScopes] = useState(false);
  const [deploymentPickerPlugin, setDeploymentPickerPlugin] = useState(null);
  const [formPlugin, setFormPlugin] = useState(null);
  const [formFlow, setFormFlow] = useState(null);
  const [formDeploymentKey, setFormDeploymentKey] = useState(null);
  const [formConnecting, setFormConnecting] = useState(false);
  const [showWizard, setShowWizard] = useState(false);
  const [wizardFlow, setWizardFlow] = useState(null);


  const connected = isPluginConnected(plugin);

  const { data: repos, loading: reposLoading } = useAPI(
    () => connected && plugin?.capabilities?.includes("repos") ? pluginAPI.listRepos(pluginId) : Promise.resolve(null),
    [pluginId, connected, plugin?.capabilities]
  );

  const { data: adoOrgs } = useAPI(
    () => connected && pluginId === "azure_devops" ? azuredevopsAPI.listOrganizations().catch(() => null) : Promise.resolve(null),
    [pluginId, connected]
  );

  const { data: adoProjects } = useAPI(
    () => {
      const orgList = adoOrgs?.organizations || adoOrgs || [];
      if (connected && pluginId === "azure_devops" && orgList.length > 0) {
        return azuredevopsAPI.listProjects(orgList[0]?.name || orgList[0]).catch(() => null);
      }
      return Promise.resolve(null);
    },
    [pluginId, connected, adoOrgs]
  );

  async function handleDeploymentOption(option) {
    setDeploymentPickerPlugin(null);
    if (!option) return;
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

  async function handleConnect() {
    const flow = plugin?.connect_flow || {};
    const flowType = flow.type;
    const capabilities = plugin?.capabilities || [];

    // Structured flows are all delegated to the shared helper.
    // Note: capability-based fallbacks (app_install, oauth) are intentionally
    // placed AFTER explicit flowType checks inside executePluginConnectFlow, so
    // on-prem plugins with "app_install" capability still trigger the form/wizard
    // flow when their connect_flow.type is "form" or "wizard".
    if (
      flowType === "app_install" || capabilities.includes("app_install") ||
      flowType === "deployment_picker" ||
      flowType === "oauth" || capabilities.includes("oauth") ||
      flowType === "form" || flowType === "wizard"
    ) {
      await executePluginConnectFlow(plugin, flow, {
        orgId: user?.orgId,
        redirectUri: window.location.href,
        onDeploymentPicker: () => setDeploymentPickerPlugin(plugin),
        onFormFlow: (f) => { setFormPlugin(plugin); setFormFlow(f); setFormDeploymentKey(null); },
        onWizardFlow: (f) => { setWizardFlow(f); setShowWizard(true); },
        showToast,
      });
      return;
    }

    // Legacy fallback: raw access-token input for plugins with no connect_flow.
    if (!tokenInput.trim()) {
      showToast("Please enter an access token", "warning");
      return;
    }
    try {
      await pluginAPI.connect(pluginId, { access_token: tokenInput.trim() });
      showToast("Connected successfully", "success");
      setTokenInput("");
      refetch();
    } catch (err) {
      showToast(err.message || "Connection failed", "error");
    }
  }

  async function handleTest() {
    setTesting(true);
    setTestResult(null);
    try {
      const res = await pluginAPI.test(pluginId);
      setTestResult({ ok: true, message: res?.message || "Connection healthy" });
      showToast("Connection test passed", "success");
    } catch (err) {
      setTestResult({ ok: false, message: err.message || "Test failed" });
      showToast("Connection test failed", "error");
    } finally {
      setTesting(false);
    }
  }

  async function handleDisconnect() {
    setDisconnecting(true);
    try {
      await pluginAPI.disconnect(pluginId);
      showToast("Disconnected", "success");
      setDisconnectOpen(false);
      setTestResult(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to disconnect", "error");
    } finally {
      setDisconnecting(false);
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-4xl space-y-6 px-4 py-8">
        <IntegrationProviderListSkeleton count={2} />
      </div>
    );
  }

  if (error || !plugin) {
    return (
      <EmptyState
        title="Plugin not found"
        message={`Could not load "${pluginId}". It may not be registered.`}
        actionLabel="Back to Integrations"
        onAction={() => nav("/settings/integrations")}
      />
    );
  }

  const repoList = repos?.repositories || repos || [];
  const scopesDisplay = plugin?.scopes_display || [];

  return (
    <div className="space-y-6">
      <button onClick={() => nav("/settings/integrations")} className="inline-flex items-center gap-1.5 text-sm text-text-2 hover:text-text">
        <ArrowLeft size={16} /> Back to Integrations
      </button>

      <div className="flex items-start gap-4 rounded-md border border-border bg-surface p-6">
        <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-md bg-surface-2">
          <PluginIcon plugin={plugin} size={24} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-display text-lg font-bold text-text">
              {plugin.display_name || plugin.name || pluginId}
            </h2>
            <StatusDot color={connected ? "green" : "red"} pulse={connected} />
            <Badge variant={connected ? "connected" : "disconnected"}>
              {connected ? "Connected" : "Not connected"}
            </Badge>
            {plugin?.connect_flow && (
              <span className="text-xs px-2 py-0.5 rounded-full bg-gray-700 text-gray-400 border border-gray-600">
                {getConnectionMethodLabel(plugin.connect_flow)}
              </span>
            )}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-text-2">
            <span>{CATEGORY_LABELS[plugin.category] || plugin.category}</span>
            {plugin.capabilities?.map((c) => <Badge key={c} variant="default">{c}</Badge>)}
          </div>
        </div>
        {connected && (
          <div className="flex shrink-0 items-center gap-2">
            {connected && plugin?.connect_flow?.type !== 'app_install' && plugin?.connect_flow?.type !== 'oauth' && (
              <TestConnectionButton pluginId={plugin.id} />
            )}
            <Button variant="secondary" size="sm" onClick={handleTest} loading={testing}>
              <RefreshCw size={14} /> Test
            </Button>
            {hasPermission("plugins:disconnect") && (
              <Button variant="danger" size="sm" onClick={() => setDisconnectOpen(true)}>
                Disconnect
              </Button>
            )}
          </div>
        )}
      </div>

      {testResult && (
        <div className={`flex items-center gap-3 rounded-md border px-5 py-4 ${testResult.ok ? "border-emerald/30 bg-emerald/10" : "border-rose/30 bg-rose/10"}`}>
          {testResult.ok ? <CheckCircle size={18} className="text-emerald" /> : <XCircle size={18} className="text-rose" />}
          <span className="text-sm text-text">{testResult.message}</span>
        </div>
      )}

      {/* Permissions Required Panel */}
      {scopesDisplay.length > 0 && (
        <div className="rounded-md border border-border bg-surface">
          <button
            onClick={() => setShowScopes(!showScopes)}
            className="flex w-full items-center gap-3 px-5 py-4 text-left"
          >
            <Shield size={16} className="text-accent-2" />
            <h3 className="text-sm font-semibold text-text flex-1">Permissions Required</h3>
            <Info size={14} className="text-text-3" />
          </button>
          {showScopes && (
            <div className="border-t border-border px-5 py-4 space-y-2">
              {scopesDisplay.map(({ scope, description }) => (
                <div key={scope} className="flex items-start gap-3">
                  <code className="mt-0.5 shrink-0 rounded-sm bg-bg px-2 py-0.5 font-mono text-xs text-accent-2">{scope}</code>
                  <span className="text-xs text-text-2">{description}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Connect Section (manifest-driven) */}
      {!connected && hasPermission("plugins:connect") && (
        <div className="rounded-md border border-border bg-surface p-6">
          <h3 className="text-sm font-semibold text-text mb-4">Connect</h3>
          {(() => {
            const flow = plugin?.connect_flow || {};
            const flowType = flow.type;
            const displayName = plugin.display_name || plugin.name || pluginId;

            // form / wizard flows take priority — they are the on-prem connect paths
            // and must be checked BEFORE the capability-based app_install / oauth
            // fallbacks (which also fire for plugins that declare those capabilities).
            if (flowType === "form") {
              return (
                <div className="space-y-4">
                  {plugin.description && <p className="text-sm text-text-2">{plugin.description}</p>}
                  <Button onClick={handleConnect}>
                    {flow.submit_label || `Connect ${displayName}`}
                  </Button>
                </div>
              );
            }

            if (flowType === "wizard") {
              return (
                <div className="space-y-4">
                  {plugin.description && <p className="text-sm text-text-2">{plugin.description}</p>}
                  <Button onClick={handleConnect}>
                    <ExternalLink size={14} /> {flow.button_label || `Set Up ${displayName}`}
                  </Button>
                </div>
              );
            }

            if (flowType === "app_install" || (!flowType && (plugin.capabilities || []).includes("app_install"))) {
              const warning = flow.admin_warning;
              return (
                <div className="space-y-4">
                  <p className="text-sm text-text-2">
                    Install the {displayName} App on your organization.
                    You will be redirected to {displayName} to choose which
                    organization and repositories to grant access.
                  </p>
                  {warning && (
                    <div className="flex items-start gap-2.5 rounded-md border border-blue/30 bg-blue/5 px-4 py-3 text-xs text-text-2">
                      <Shield size={14} className="mt-0.5 shrink-0 text-blue" />
                      <div>
                        <p className="font-medium text-text">{warning.title || "Admin required"}</p>
                        {warning.message && <p className="mt-1">{warning.message}</p>}
                      </div>
                    </div>
                  )}
                  <Button onClick={handleConnect}>
                    <ExternalLink size={14} /> {flow.button_label || `Install ${displayName} App`}
                  </Button>
                </div>
              );
            }

            if (flowType === "oauth" || (!flowType && (plugin.capabilities || []).includes("oauth"))) {
              const warning = flow.admin_warning;
              const adminBlocked = !!plugin.admin_required && !isOrgAdmin;
              return (
                <div className="space-y-4">
                  {plugin.description && <p className="text-sm text-text-2">{plugin.description}</p>}
                  {warning && (
                    <div className="flex items-start gap-2.5 rounded-md border border-amber/30 bg-amber/5 px-4 py-3 text-xs text-text-2">
                      <Shield size={14} className="mt-0.5 shrink-0 text-amber" />
                      <div>
                        <p className="font-medium text-text">{warning.title || "Admin access required"}</p>
                        {warning.message && <p className="mt-1">{warning.message}</p>}
                      </div>
                    </div>
                  )}
                  <Button
                    onClick={handleConnect}
                    disabled={adminBlocked}
                    title={adminBlocked ? (plugin.admin_note || "Admin access required") : undefined}
                  >
                    <ExternalLink size={14} /> {flow.button_label || `Connect with ${displayName}`}
                  </Button>
                </div>
              );
            }

            if (flowType === "deployment_picker") {
              return (
                <div className="space-y-4">
                  {plugin.description && <p className="text-sm text-text-2">{plugin.description}</p>}
                  <Button onClick={handleConnect}>
                    <ExternalLink size={14} /> Connect {displayName}
                  </Button>
                </div>
              );
            }

            return (
              <div className="space-y-4">
                <div>
                  <label className="mb-1.5 block text-sm text-text-2">Access Token / API Key</label>
                  <input
                    type="password"
                    value={tokenInput}
                    onChange={(e) => setTokenInput(e.target.value)}
                    placeholder="Paste your token…"
                    className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent"
                  />
                </div>
                <Button onClick={handleConnect} disabled={!tokenInput.trim()}>Connect</Button>
              </div>
            );
          })()}
        </div>
      )}

      {/* ── Dynamic setup sections (manifest-driven) ──────── */}
      {connected && (plugin?.setup_sections || []).map((section, idx) => {
        switch (section.type) {
          case "app_installations":
            return (
              <AppInstallationsSection
                key={idx}
                pluginId={pluginId}
                pluginDisplayName={plugin.display_name || pluginId}
              />
            );
          case "repositories":
            return Array.isArray(repoList) && repoList.length > 0 ? (
              <BoneYardSkeleton key={idx} name="integration-repos" loading={reposLoading}>
                <div className="rounded-md border border-border bg-surface">
                  <div className="border-b border-border px-5 py-4">
                    <h3 className="text-sm font-semibold text-text">Repositories ({repoList.length})</h3>
                  </div>
                  <DataTable
                    columns={[
                      { key: "full_name", label: "Repository", render: (r) => <span className="font-mono text-xs">{r.full_name || r.name}</span> },
                      { key: "default_branch", label: "Branch" },
                      { key: "visibility", label: "Visibility", render: (r) => <Badge variant={r.visibility === "private" ? "default" : "info"}>{r.visibility || "—"}</Badge> },
                    ]}
                    data={repoList}
                    loading={reposLoading}
                    emptyTitle="No repositories"
                  />
                </div>
              </BoneYardSkeleton>
            ) : null;
          case "chat_config":
            return <SlackChatConfig key={idx} pluginId={pluginId} isOrgAdmin={isOrgAdmin} />;
          case "checklist":
            return <IntegrationChecklist key={idx} pluginId={pluginId} connected={connected} />;
          case "byo_setup_guide":
            return <BYOSetupGuide key={section.type} plugin={plugin} orgId={user?.org_id} />;
          default:
            return null;
        }
      })}

      {/* Azure DevOps Organizations & Projects — plugin-specific, retained for compat */}
      {connected && pluginId === "azure_devops" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-md border border-border bg-surface p-5">
            <div className="flex items-center gap-2 mb-3">
              <Building2 size={16} className="text-text-3" />
              <h3 className="text-sm font-semibold text-text">Organizations</h3>
            </div>
            {adoOrgs ? (
              <ul className="space-y-1">
                {(adoOrgs.organizations || adoOrgs || []).map((o, i) => (
                  <li key={i} className="rounded-sm px-3 py-1.5 text-sm text-text-2 bg-surface-2">{o.name || o}</li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-text-3">Loading...</p>
            )}
          </div>
          <div className="rounded-md border border-border bg-surface p-5">
            <div className="flex items-center gap-2 mb-3">
              <FolderOpen size={16} className="text-text-3" />
              <h3 className="text-sm font-semibold text-text">Projects</h3>
            </div>
            {adoProjects ? (
              <ul className="space-y-1">
                {(adoProjects.projects || adoProjects || []).map((p, i) => (
                  <li key={i} className="rounded-sm px-3 py-1.5 text-sm text-text-2 bg-surface-2">{p.name || p}</li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-text-3">Loading...</p>
            )}
          </div>
        </div>
      )}

      {/* Fallback checklist for plugins without explicit setup_sections */}
      {connected && !(plugin?.setup_sections || []).some((s) => s.type === "checklist") && (
        <IntegrationChecklist pluginId={pluginId} connected={connected} />
      )}

      <ConfirmDialog
        open={disconnectOpen}
        onClose={() => setDisconnectOpen(false)}
        onConfirm={handleDisconnect}
        title="Disconnect integration?"
        message={
          (plugin?.capabilities || []).includes("app_install")
            ? `This will uninstall the ${plugin.display_name || pluginId} App from all linked organizations, deactivate linked repositories, mark in-flight analyses as outdated, and deactivate projects with no remaining active repos. You can reinstall later.`
            : `This will remove the ${plugin.display_name || pluginId} connection. You can reconnect later.`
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
      {formPlugin && formFlow && formFlow.type !== 'form' && (
        <DynamicFormModal
          plugin={formPlugin}
          flow={formFlow}
          deploymentKey={formDeploymentKey}
          onClose={() => { setFormPlugin(null); setFormFlow(null); setFormDeploymentKey(null); }}
          onSubmit={handleFormSubmit}
          loading={formConnecting}
        />
      )}

      {/* ── PAT / API-key form (form flow) ─────────────────── */}
      {formPlugin && formFlow && formFlow.type === 'form' && (
        <PATForm
          plugin={formPlugin}
          onSubmit={async (values) => {
            try {
              await pluginAPI.connect(formPlugin.id, values);
              setFormPlugin(null);
              setFormFlow(null);
              setFormDeploymentKey(null);
              showToast('Connected successfully', 'success');
              refetch();
            } catch (err) {
              showToast(err.message || 'Connection failed', 'error');
            }
          }}
          onCancel={() => { setFormPlugin(null); setFormFlow(null); setFormDeploymentKey(null); }}
        />
      )}

      {/* ── App-manifest wizard (wizard flow) ──────────────── */}
      {showWizard && wizardFlow && (
        <AppManifestWizard
          plugin={plugin}
          orgId={user?.org_id}
          onComplete={() => { setShowWizard(false); refetch(); }}
          onCancel={() => setShowWizard(false)}
        />
      )}
    </div>
  );
}
