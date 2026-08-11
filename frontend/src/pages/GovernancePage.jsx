import React, { useState, useMemo, useEffect } from "react";
import { useAPI } from "../hooks/useAPI.js";
import { governanceAPI } from "../services/api.js";
import { showToast } from "../components/Toast.jsx";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";
import {
  Badge,
  Button,
  Checkbox,
  Modal,
  EmptyState,
  ConfirmDialog,
  Tabs,
  Select,
} from "../components/ui/index.js";
import {
  BoneYardSkeleton,
  NotificationSettingsSkeleton,
} from "../components/Skeleton.jsx";
import {
  Plus,
  Edit2,
  Trash2,
  Shield,
  Settings,
  BarChart3,
  DollarSign,
  X,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  TrendingUp,
  TrendingDown,
  Activity,
  ShieldCheck,
  ShieldAlert,
  Clock,
  Zap,
  Ban,
  Eye,
} from "lucide-react";

// ---- Policy Card ----

function PolicyCard({ policy, onEdit, onDelete, canEdit, canDelete }) {
  const [expanded, setExpanded] = useState(false);
  const modeVariant = {
    enforce: "enforce",
    monitor: "monitor",
    disabled: "inactive",
  };
  const ruleCount = policy.rules?.length || 0;

  return (
    <div className="rounded-lg border border-border bg-surface transition-colors hover:border-border-hover">
      <div className="flex items-start justify-between gap-3 p-5">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <Shield size={14} className="shrink-0 text-accent-2" />
            <h3 className="font-semibold text-sm text-text truncate">
              {policy.name}
            </h3>
            <Badge variant={modeVariant[policy.mode] || "default"}>
              {policy.mode}
            </Badge>
            {policy.is_active === false && (
              <Badge variant="inactive">Disabled</Badge>
            )}
          </div>
          {policy.description && (
            <p className="mt-1.5 text-xs text-text-2 line-clamp-2">
              {policy.description}
            </p>
          )}
          <div className="mt-2 flex items-center gap-4 text-[11px] text-text-3">
            <span>Priority {policy.priority ?? 0}</span>
            <span>
              {ruleCount} rule{ruleCount !== 1 && "s"}
            </span>
            {policy.created_at && (
              <span>
                Created {new Date(policy.created_at).toLocaleDateString()}
              </span>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          {ruleCount > 0 && (
            <button
              onClick={() => setExpanded(!expanded)}
              className="rounded-md p-1.5 text-text-3 hover:bg-surface-2 hover:text-text"
              title={expanded ? "Collapse rules" : "Expand rules"}
            >
              {expanded ? (
                <ChevronUp size={14} />
              ) : (
                <ChevronDown size={14} />
              )}
            </button>
          )}
          {canEdit && (
            <button
              onClick={() => onEdit(policy)}
              className="rounded-md p-1.5 text-text-3 hover:bg-surface-2 hover:text-text"
              title="Edit policy"
            >
              <Edit2 size={14} />
            </button>
          )}
          {canDelete && (
            <button
              onClick={() => onDelete(policy)}
              className="rounded-md p-1.5 text-text-3 hover:bg-surface-2 hover:text-rose"
              title="Delete policy"
            >
              <Trash2 size={14} />
            </button>
          )}
        </div>
      </div>
      {expanded && ruleCount > 0 && (
        <div className="border-t border-border px-5 py-3 space-y-2">
          {policy.rules.map((rule, idx) => (
            <div
              key={idx}
              className="flex items-start gap-3 rounded-md bg-bg px-3 py-2 text-xs"
            >
              <div className="shrink-0 mt-0.5">
                <SeverityDot severity={rule.severity} />
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-text">{rule.pattern}</span>
                  <Badge variant="default">{rule.target || "command"}</Badge>
                </div>
                {rule.message && (
                  <p className="mt-0.5 text-text-3">{rule.message}</p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function SeverityDot({ severity }) {
  const colors = {
    critical: "bg-rose",
    high: "bg-amber",
    medium: "bg-yellow-400",
    low: "bg-emerald",
  };
  return (
    <span
      className={`inline-block h-2 w-2 rounded-full ${colors[severity] || colors.medium}`}
      title={severity}
    />
  );
}

// ---- Rule Editor ----

const EMPTY_RULE = {
  pattern: "",
  target: "command",
  severity: "medium",
  message: "",
};

function RuleEditor({ rules, onChange }) {
  function addRule() {
    onChange([...rules, { ...EMPTY_RULE }]);
  }

  function updateRule(idx, field, value) {
    const updated = rules.map((r, i) =>
      i === idx ? { ...r, [field]: value } : r,
    );
    onChange(updated);
  }

  function removeRule(idx) {
    onChange(rules.filter((_, i) => i !== idx));
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <label className="text-sm font-medium text-text">Rules</label>
        <Button size="sm" variant="ghost" onClick={addRule}>
          <Plus size={12} /> Add Rule
        </Button>
      </div>
      {rules.length === 0 && (
        <p className="rounded-md border border-dashed border-border bg-bg/50 py-4 text-center text-xs text-text-3">
          No rules added. The policy description will be used by the AI engine
          to evaluate agent actions.
        </p>
      )}
      {rules.map((rule, idx) => (
        <div
          key={idx}
          className="rounded-md border border-border bg-bg p-3 space-y-2.5"
        >
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-text-3">
              Rule {idx + 1}
            </span>
            <button
              onClick={() => removeRule(idx)}
              className="rounded p-1 text-text-3 hover:text-rose"
            >
              <X size={12} />
            </button>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="mb-1 block text-[10px] text-text-3">
                Pattern (regex or keyword)
              </label>
              <input
                value={rule.pattern}
                onChange={(e) => updateRule(idx, "pattern", e.target.value)}
                placeholder="e.g. rm -rf|DROP TABLE"
                className="w-full rounded-sm border border-border bg-surface px-2 py-1.5 font-mono text-xs text-text outline-none focus:border-accent"
              />
            </div>
            <div>
              <label className="mb-1 block text-[10px] text-text-3">
                Target
              </label>
              <Select
                value={rule.target}
                onChange={(e) => updateRule(idx, "target", e.target.value)}
              >
                <option value="command">Command</option>
                <option value="file_path">File Path</option>
                <option value="code_snippet">Code Snippet</option>
              </Select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="mb-1 block text-[10px] text-text-3">
                Severity
              </label>
              <Select
                value={rule.severity}
                onChange={(e) => updateRule(idx, "severity", e.target.value)}
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-[10px] text-text-3">
                Message
              </label>
              <input
                value={rule.message}
                onChange={(e) => updateRule(idx, "message", e.target.value)}
                placeholder="Explanation when triggered"
                className="w-full rounded-sm border border-border bg-surface px-2 py-1.5 text-xs text-text outline-none focus:border-accent"
              />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

// ---- Empty form ----

const EMPTY_POLICY = {
  name: "",
  description: "",
  mode: "monitor",
  rules: [],
  priority: 0,
  is_active: true,
};

// ---- Tab definitions ----

const GOV_TABS = [
  { id: "policies", label: "Policies" },
  { id: "config", label: "Config" },
  { id: "analytics", label: "Analytics" },
];

function GovernancePoliciesInitialSkeleton() {
  return (
    <div className="space-y-3">
      {[1, 2, 3].map((i) => (
        <div
          key={i}
          className="rounded-lg border border-border bg-surface p-5"
        >
          <div className="flex items-center justify-between">
            <div className="space-y-2">
              <div className="h-4 w-40 rounded bg-surface-2 animate-pulse" />
              <div className="h-3 w-64 rounded bg-surface-2 animate-pulse" />
            </div>
            <div className="flex items-center gap-2">
              <div className="h-5 w-14 rounded-full bg-surface-2 animate-pulse" />
              <div className="h-7 w-7 rounded bg-surface-2 animate-pulse" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

// ---- Config Section (proper form, no raw JSON) ----

function ConfigSection({ canEdit }) {
  const {
    data: config,
    loading,
    error: configError,
    refetch,
  } = useAPI(() => governanceAPI.getConfig(), []);
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({});
  const [saving, setSaving] = useState(false);
  const [newCmd, setNewCmd] = useState("");
  const [newDomain, setNewDomain] = useState("");

  function startEdit() {
    setForm({
      default_mode: config?.default_mode || "monitor",
      fail_open: config?.fail_open !== false,
      blocked_commands: Array.isArray(config?.blocked_commands)
        ? [...config.blocked_commands]
        : [],
      allowed_domains: Array.isArray(config?.allowed_domains)
        ? [...config.allowed_domains]
        : [],
    });
    setEditing(true);
  }

  async function handleSave() {
    setSaving(true);
    try {
      await governanceAPI.updateConfig(form);
      showToast("Config updated", "success");
      setEditing(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update config", "error");
    } finally {
      setSaving(false);
    }
  }

  function addCmd() {
    const v = newCmd.trim();
    if (!v || form.blocked_commands.includes(v)) return;
    setForm({ ...form, blocked_commands: [...form.blocked_commands, v] });
    setNewCmd("");
  }

  function removeCmd(idx) {
    setForm({
      ...form,
      blocked_commands: form.blocked_commands.filter((_, i) => i !== idx),
    });
  }

  function addDomain() {
    const v = newDomain.trim();
    if (!v || form.allowed_domains.includes(v)) return;
    setForm({ ...form, allowed_domains: [...form.allowed_domains, v] });
    setNewDomain("");
  }

  function removeDomain(idx) {
    setForm({
      ...form,
      allowed_domains: form.allowed_domains.filter((_, i) => i !== idx),
    });
  }

  if (loading) return <NotificationSettingsSkeleton count={2} />;

  if (configError) {
    return (
      <div className="rounded-md border border-rose/20 bg-rose/5 px-5 py-4 text-sm text-rose">
        Failed to load governance config: {configError}
      </div>
    );
  }

  const blockedCmds = Array.isArray(config?.blocked_commands)
    ? config.blocked_commands
    : [];
  const allowedDomains = Array.isArray(config?.allowed_domains)
    ? config.allowed_domains
    : [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Settings size={16} className="text-text-3" />
          <h3 className="text-sm font-semibold text-text">
            Governance Configuration
          </h3>
        </div>
        {!editing && canEdit && (
          <Button size="sm" variant="secondary" onClick={startEdit}>
            <Edit2 size={12} /> Edit
          </Button>
        )}
      </div>

      {editing ? (
        <div className="space-y-5 rounded-md border border-border bg-surface p-5">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Default Mode
              </label>
              <Select
                value={form.default_mode || "monitor"}
                onChange={(e) =>
                  setForm({ ...form, default_mode: e.target.value })
                }
                aria-label="Default mode"
              >
                <option value="enforce">
                  Enforce — block policy violations
                </option>
                <option value="monitor">Monitor — log only</option>
              </Select>
              <p className="mt-1 text-[11px] text-text-3">
                How the governance engine responds to policy violations by
                default.
              </p>
            </div>
            <div className="flex items-start pt-7">
              <Checkbox
                id="fail-open"
                checked={form.fail_open !== false}
                onChange={(e) =>
                  setForm({ ...form, fail_open: e.target.checked })
                }
                label="Fail open"
                description="Allow actions when the governance engine is unreachable"
              />
            </div>
          </div>

          {/* Blocked commands */}
          <div>
            <label className="mb-1.5 block text-sm font-medium text-text">
              Blocked Commands
            </label>
            <p className="mb-2 text-[11px] text-text-3">
              Shell commands that should always be blocked regardless of policy
              rules.
            </p>
            <div className="flex flex-wrap gap-2 mb-2">
              {form.blocked_commands.map((cmd, idx) => (
                <span
                  key={idx}
                  className="inline-flex items-center gap-1.5 rounded-md border border-rose/20 bg-rose/5 px-2.5 py-1 font-mono text-xs text-rose"
                >
                  {cmd}
                  <button
                    onClick={() => removeCmd(idx)}
                    className="hover:text-rose/80"
                  >
                    <X size={10} />
                  </button>
                </span>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <input
                value={newCmd}
                onChange={(e) => setNewCmd(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && addCmd()}
                placeholder="e.g. rm -rf /"
                className="flex-1 rounded-md border border-border bg-bg px-3 py-2 font-mono text-xs text-text placeholder:text-text-3 outline-none focus:border-accent"
              />
              <Button size="sm" variant="secondary" onClick={addCmd}>
                Add
              </Button>
            </div>
          </div>

          {/* Allowed domains */}
          <div>
            <label className="mb-1.5 block text-sm font-medium text-text">
              Allowed Domains
            </label>
            <p className="mb-2 text-[11px] text-text-3">
              Domains that AI agents are permitted to access.
            </p>
            <div className="flex flex-wrap gap-2 mb-2">
              {form.allowed_domains.map((d, idx) => (
                <span
                  key={idx}
                  className="inline-flex items-center gap-1.5 rounded-md border border-emerald/20 bg-emerald/5 px-2.5 py-1 font-mono text-xs text-emerald"
                >
                  {d}
                  <button
                    onClick={() => removeDomain(idx)}
                    className="hover:text-emerald/80"
                  >
                    <X size={10} />
                  </button>
                </span>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <input
                value={newDomain}
                onChange={(e) => setNewDomain(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && addDomain()}
                placeholder="e.g. github.com"
                className="flex-1 rounded-md border border-border bg-bg px-3 py-2 font-mono text-xs text-text placeholder:text-text-3 outline-none focus:border-accent"
              />
              <Button size="sm" variant="secondary" onClick={addDomain}>
                Add
              </Button>
            </div>
          </div>

          <div className="flex justify-end gap-3 pt-2 border-t border-border">
            <Button variant="secondary" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button onClick={handleSave} loading={saving}>
              Save Config
            </Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <ConfigCard
              icon={
                config?.default_mode === "enforce" ? ShieldAlert : ShieldCheck
              }
              iconColor={
                config?.default_mode === "enforce"
                  ? "text-rose"
                  : "text-emerald"
              }
              label="Default Mode"
              value={config?.default_mode === "enforce" ? "Enforce" : "Monitor"}
              sublabel={
                config?.default_mode === "enforce"
                  ? "Policy violations will be blocked"
                  : "Violations are logged but not blocked"
              }
            />
            <ConfigCard
              icon={config?.fail_open !== false ? ShieldCheck : Ban}
              iconColor={
                config?.fail_open !== false ? "text-emerald" : "text-amber"
              }
              label="Fail Behavior"
              value={config?.fail_open !== false ? "Fail Open" : "Fail Closed"}
              sublabel={
                config?.fail_open !== false
                  ? "Actions allowed when engine is unreachable"
                  : "Actions blocked when engine is unreachable"
              }
            />
          </div>

          {blockedCmds.length > 0 && (
            <div className="rounded-md border border-border bg-surface p-4">
              <div className="flex items-center gap-2 mb-3">
                <Ban size={14} className="text-rose" />
                <h4 className="text-xs font-semibold text-text">
                  Blocked Commands
                </h4>
                <span className="text-xs text-text-3">
                  ({blockedCmds.length})
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                {blockedCmds.map((cmd, i) => (
                  <code
                    key={i}
                    className="rounded-md border border-rose/20 bg-rose/5 px-2.5 py-1 font-mono text-xs text-rose"
                  >
                    {cmd}
                  </code>
                ))}
              </div>
            </div>
          )}

          {allowedDomains.length > 0 && (
            <div className="rounded-md border border-border bg-surface p-4">
              <div className="flex items-center gap-2 mb-3">
                <ShieldCheck size={14} className="text-emerald" />
                <h4 className="text-xs font-semibold text-text">
                  Allowed Domains
                </h4>
                <span className="text-xs text-text-3">
                  ({allowedDomains.length})
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                {allowedDomains.map((d, i) => (
                  <code
                    key={i}
                    className="rounded-md border border-emerald/20 bg-emerald/5 px-2.5 py-1 font-mono text-xs text-emerald"
                  >
                    {d}
                  </code>
                ))}
              </div>
            </div>
          )}

          {blockedCmds.length === 0 && allowedDomains.length === 0 && (
            <p className="text-xs text-text-3">
              No blocklists or allowlists configured. Click Edit to add
              restrictions.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function ConfigCard({ icon: Icon, iconColor, label, value, sublabel }) {
  return (
    <div className="rounded-md border border-border bg-surface p-4">
      <div className="flex items-center gap-3">
        <div
          className={`flex h-9 w-9 items-center justify-center rounded-md bg-surface-2 ${iconColor}`}
        >
          <Icon size={18} />
        </div>
        <div>
          <p className="text-[11px] text-text-3">{label}</p>
          <p className="text-sm font-semibold text-text">{value}</p>
          {sublabel && (
            <p className="text-[11px] text-text-3 mt-0.5">{sublabel}</p>
          )}
        </div>
      </div>
    </div>
  );
}

// ---- Analytics Section (real metrics from traces) ----

function StatCard({ icon: Icon, iconBg, label, value, delta, deltaLabel }) {
  const positive = delta != null && delta >= 0;
  return (
    <div className="rounded-lg border border-border bg-surface p-5">
      <div className="flex items-center gap-3 mb-3">
        <div
          className={`flex h-9 w-9 items-center justify-center rounded-md ${iconBg}`}
        >
          <Icon size={18} />
        </div>
        <span className="text-xs text-text-3">{label}</span>
      </div>
      <p className="text-2xl font-bold text-text">{value}</p>
      {delta != null && (
        <div className="mt-1.5 flex items-center gap-1.5 text-xs">
          {positive ? (
            <TrendingUp size={12} className="text-emerald" />
          ) : (
            <TrendingDown size={12} className="text-rose" />
          )}
          <span className={positive ? "text-emerald" : "text-rose"}>
            {positive ? "+" : ""}
            {delta}%
          </span>
          {deltaLabel && <span className="text-text-3">{deltaLabel}</span>}
        </div>
      )}
    </div>
  );
}

function AnalyticsSection() {
  const { data: analytics, loading: aLoading, refetch: refetchAnalytics } = useAPI(
    () => governanceAPI.getAnalytics().catch(() => null),
    [],
  );
  const { data: cogs, loading: cLoading, refetch: refetchCogs } = useAPI(
    () => governanceAPI.getCogs().catch(() => null),
    [],
  );

  // Auto-refresh every 15 seconds so new blocks/warns appear without a manual reload.
  useEffect(() => {
    const id = setInterval(() => {
      refetchAnalytics({ silent: true });
      refetchCogs({ silent: true });
    }, 15000);
    return () => clearInterval(id);
  }, [refetchAnalytics, refetchCogs]);

  const stats = useMemo(() => {
    if (!analytics) return null;
    const tl = analytics.timeline || {};
    // Key-events verdict: only beforeShellExecution / beforeMCPExecution / beforeSubmitPrompt
    const kv  = analytics.by_verdict_key_events || analytics.by_verdict || {};
    // All-events verdict: used for warn + monitor (they can come from any hook event)
    const all = analytics.by_verdict || {};
    const byUser   = analytics.by_user   || [];
    const byRepo   = analytics.by_repo   || [];
    const byBranch = analytics.by_branch || [];
    const byIde    = analytics.by_ide    || [];

    const blocked   = kv.block  || 0;
    const allowed   = kv.allow  || 0;
    // warn + monitor come from all event types, not just key events
    const warned    = all.warn    || 0;
    const monitorOnly = all.monitor || 0;
    const monitored = warned + monitorOnly;
    const totalTraces = allowed + blocked + monitored;

    const blockRate   = totalTraces > 0 ? Math.round((blocked   / totalTraces) * 100) : 0;
    const allowRate   = totalTraces > 0 ? Math.round((allowed   / totalTraces) * 100) : 0;
    const monitorRate = totalTraces > 0 ? Math.round((monitored / totalTraces) * 100) : 0;

    return {
      totalTraces,
      blockRate,
      allowRate,
      monitorRate,
      blocked,
      allowed,
      warned,
      monitorOnly,
      monitored,
      byUser,
      byRepo,
      byBranch,
      byIde,
      timeline: tl,
    };
  }, [analytics]);

  const cogsStats = useMemo(() => {
    if (!cogs) return null;
    return {
      totalTraces: cogs.total_traces || 0,
      totalTokens: cogs.total_tokens || 0,
      estimatedCost: cogs.estimated_cost_usd || 0,
      byAgent: cogs.by_agent || {},
      byVerdict: cogs.by_verdict || {},
    };
  }, [cogs]);

  if (aLoading || cLoading) {
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div
              key={i}
              className="rounded-lg border border-border bg-surface p-5 space-y-3"
            >
              <div className="flex items-center gap-3">
                <div className="h-9 w-9 rounded-md bg-surface-2 animate-pulse" />
                <div className="h-3 w-20 rounded bg-surface-2 animate-pulse" />
              </div>
              <div className="h-7 w-16 rounded bg-surface-2 animate-pulse" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (!analytics && !cogs) {
    return (
      <EmptyState
        icon={BarChart3}
        title="No analytics yet"
        message="Analytics will appear here once AI agent activity is recorded through the governance engine. Connect your IDE extensions to start capturing traces."
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          icon={Activity}
          iconBg="bg-accent/10 text-accent-2"
          label="Total Events"
          value={
            stats?.totalTraces?.toLocaleString() ||
            cogsStats?.totalTraces?.toLocaleString() ||
            "0"
          }
        />
        <StatCard
          icon={ShieldCheck}
          iconBg="bg-emerald/10 text-emerald"
          label="Allowed"
          value={stats?.allowed?.toLocaleString() || "0"}
          delta={stats?.allowRate}
          deltaLabel="of all events"
        />
        <StatCard
          icon={Ban}
          iconBg="bg-rose/10 text-rose"
          label="Blocked"
          value={stats?.blocked?.toLocaleString() || "0"}
          delta={stats?.blockRate}
          deltaLabel="block rate"
        />
        <StatCard
          icon={Eye}
          iconBg="bg-amber/10 text-amber"
          label="Warned & Monitored"
          value={stats?.monitored?.toLocaleString() || "0"}
          delta={stats?.monitorRate}
          deltaLabel={stats?.warned > 0 ? `${stats.warned} warn · ${stats.monitorOnly} monitor` : "of all events"}
        />
      </div>

      {/* Verdict breakdown */}
      {stats && stats.totalTraces > 0 && (
        <div className="rounded-lg border border-border bg-surface p-5">
          <h4 className="text-sm font-semibold text-text mb-4">
            Verdict Distribution
          </h4>
          <div className="flex h-3 w-full overflow-hidden rounded-full bg-surface-2">
            {stats.allowed > 0 && (
              <div
                className="h-full bg-emerald transition-all"
                style={{ width: `${(stats.allowed / stats.totalTraces) * 100}%` }}
                title={`Allowed: ${stats.allowed}`}
              />
            )}
            {stats.warned > 0 && (
              <div
                className="h-full bg-amber transition-all"
                style={{ width: `${(stats.warned / stats.totalTraces) * 100}%` }}
                title={`Warned: ${stats.warned}`}
              />
            )}
            {stats.monitorOnly > 0 && (
              <div
                className="h-full bg-yellow-600/70 transition-all"
                style={{ width: `${(stats.monitorOnly / stats.totalTraces) * 100}%` }}
                title={`Monitored: ${stats.monitorOnly}`}
              />
            )}
            {stats.blocked > 0 && (
              <div
                className="h-full bg-rose transition-all"
                style={{ width: `${(stats.blocked / stats.totalTraces) * 100}%` }}
                title={`Blocked: ${stats.blocked}`}
              />
            )}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-emerald" /> Allowed ({stats.allowed})
            </span>
            {stats.warned > 0 && (
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-amber" /> Warned ({stats.warned})
              </span>
            )}
            {stats.monitorOnly > 0 && (
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-yellow-600/70" /> Monitored ({stats.monitorOnly})
              </span>
            )}
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-rose" /> Blocked ({stats.blocked})
            </span>
          </div>
        </div>
      )}

      {/* Breakdown Tables */}
      <div className="grid grid-cols-2 gap-4">
        {stats?.byUser?.length > 0 && (
          <BreakdownTable title="By User" data={stats.byUser} keyField="user_email" />
        )}
        {stats?.byRepo?.length > 0 && (
          <BreakdownTable title="By Repository" data={stats.byRepo} keyField="repo_name" />
        )}
        {stats?.byIde?.length > 0 && (
          <BreakdownTable title="By IDE" data={stats.byIde} keyField="ide_name" />
        )}
        {stats?.byBranch?.length > 0 && (
          <BreakdownTable title="By Branch" data={stats.byBranch} keyField="branch_name" />
        )}
      </div>

      {/* COGS */}
      {cogsStats && cogsStats.totalTraces > 0 && (
        <div className="rounded-lg border border-border bg-surface p-5">
          <div className="flex items-center gap-2 mb-4">
            <DollarSign size={16} className="text-amber" />
            <h4 className="text-sm font-semibold text-text">
              Cost of Governance (COGS)
            </h4>
          </div>
          <div className="grid grid-cols-3 gap-4">
            <div>
              <p className="text-[11px] text-text-3 mb-1">Total Traces</p>
              <p className="text-lg font-bold text-text">
                {cogsStats.totalTraces.toLocaleString()}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-text-3 mb-1">Tokens Used</p>
              <p className="text-lg font-bold text-text">
                {cogsStats.totalTokens.toLocaleString()}
              </p>
            </div>
            <div>
              <p className="text-[11px] text-text-3 mb-1">Estimated Cost</p>
              <p className="text-lg font-bold text-text">
                ${cogsStats.estimatedCost.toFixed(2)}
              </p>
            </div>
          </div>
          {Object.keys(cogsStats.byAgent).length > 0 && (
            <div className="mt-4 border-t border-border pt-4">
              <h5 className="text-xs font-semibold text-text-3 mb-2">
                By Agent
              </h5>
              <div className="space-y-1.5">
                {Object.entries(cogsStats.byAgent).map(([agent, count]) => (
                  <div
                    key={agent}
                    className="flex items-center justify-between text-xs"
                  >
                    <span className="font-mono text-text">{agent}</span>
                    <span className="text-text-3">{count} traces</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function BreakdownTable({ title, data, keyField }) {
  if (!data || data.length === 0) return null;
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <h4 className="text-xs font-semibold text-text mb-3">{title}</h4>
      <div className="space-y-2">
        {data.slice(0, 8).map((row, i) => {
          const label = row[keyField] || "—";
          const count = row.count || row.total || 0;
          return (
            <div
              key={i}
              className="flex items-center justify-between text-xs"
            >
              <span className="text-text truncate max-w-[60%]">{label}</span>
              <span className="font-mono text-text-3">{count}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ---- Main Page ----

export default function GovernancePage() {
  const { hasPermission } = usePermissionContext();
  const canCreate = hasPermission("governance:write");
  const canEdit   = hasPermission("governance:write");
  const canDelete = hasPermission("governance:delete");

  const [activeTab, setActiveTab] = useState("policies");
  const {
    data,
    loading,
    error,
    refetch,
  } = useAPI(() => governanceAPI.listPolicies(), []);
  const [modalOpen, setModalOpen] = useState(false);
  const [form, setForm] = useState(EMPTY_POLICY);
  const [editingId, setEditingId] = useState(null);
  const [saving, setSaving] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const policies = data?.policies || data || [];
  const isInitialPoliciesLoading = loading && !data;

  function openCreate() {
    setForm({ ...EMPTY_POLICY });
    setEditingId(null);
    setModalOpen(true);
  }

  function openEdit(p) {
    setForm({
      name: p.name,
      description: p.description || "",
      mode: p.mode,
      rules: p.rules || [],
      priority: p.priority ?? 0,
      is_active: p.is_active !== false,
    });
    setEditingId(p.id);
    setModalOpen(true);
  }

  async function handleSave() {
    if (!form.name.trim()) {
      showToast("Policy name is required", "error");
      return;
    }
    if (
      !form.description?.trim() &&
      (!form.rules || form.rules.length === 0)
    ) {
      showToast(
        "Provide a policy description or at least one rule",
        "error",
      );
      return;
    }
    setSaving(true);
    try {
      if (editingId) {
        await governanceAPI.updatePolicy(editingId, form);
        showToast("Policy updated", "success");
      } else {
        await governanceAPI.createPolicy(form);
        showToast("Policy created", "success");
      }
      setModalOpen(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to save policy", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await governanceAPI.deletePolicy(deleteTarget.id);
      showToast("Policy deleted", "success");
      setDeleteTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to delete", "error");
    } finally {
      setDeleting(false);
    }
  }

  const canSave =
    form.name.trim() &&
    (form.description?.trim() || (form.rules && form.rules.length > 0));

  return (
    <div className="space-y-6">
      <Tabs tabs={GOV_TABS} active={activeTab} onChange={setActiveTab} />

      {activeTab === "policies" && (
        <>
          {canCreate && (
            <div className="flex justify-end">
              <Button onClick={openCreate}>
                <Plus size={14} /> New Policy
              </Button>
            </div>
          )}
          <BoneYardSkeleton
            name="governance-policies"
            loading={loading}
            fixture={<GovernancePoliciesInitialSkeleton />}
          >
            {isInitialPoliciesLoading ? (
              <GovernancePoliciesInitialSkeleton />
            ) : (
              error ? (
              <div className="py-12 text-center text-sm text-rose">
                {error}
              </div>
            ) : !Array.isArray(policies) || policies.length === 0 ? (
              <EmptyState
                icon={Shield}
                title="No governance policies"
                message="Create your first custom policy to define rules for AI agent behavior — describe what should be blocked, monitored, or enforced in plain language."
                actionLabel={canCreate ? "Create Policy" : undefined}
                onAction={canCreate ? openCreate : undefined}
              />
            ) : (
              <div className="space-y-3">
                {policies.map((p) => (
                  <PolicyCard
                    key={p.id}
                    policy={p}
                    onEdit={openEdit}
                    onDelete={setDeleteTarget}
                    canEdit={canEdit}
                    canDelete={canDelete}
                  />
                ))}
              </div>
            ))}
          </BoneYardSkeleton>
        </>
      )}

      {activeTab === "config" && <ConfigSection canEdit={canEdit} />}
      {activeTab === "analytics" && <AnalyticsSection />}

      {/* ---- Policy Modal ---- */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editingId ? "Edit Policy" : "New Custom Policy"}
        wide
      >
        <div className="space-y-5">
          <p className="text-xs text-text-3">
            Define a governance policy in plain language. The AI Policy Engine
            will evaluate agent actions against your description and rules.
          </p>

          <div>
            <label className="mb-1.5 block text-sm font-medium text-text">
              Policy Name <span className="text-rose">*</span>
            </label>
            <input
              autoFocus
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="e.g. Block destructive shell commands"
              className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
            />
          </div>

          <div>
            <label className="mb-1.5 block text-sm font-medium text-text">
              Description <span className="text-rose">*</span>
            </label>
            <p className="mb-1.5 text-[11px] text-text-3">
              Describe what this policy should do in plain English. The AI
              engine will interpret and enforce this alongside any specific
              rules below.
            </p>
            <textarea
              value={form.description}
              onChange={(e) =>
                setForm({ ...form, description: e.target.value })
              }
              rows={4}
              placeholder="e.g. Prevent AI agents from executing commands that could delete files, drop databases, or modify production infrastructure."
              className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
            />
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Mode
              </label>
              <Select
                value={form.mode}
                onChange={(e) => setForm({ ...form, mode: e.target.value })}
                aria-label="Policy mode"
              >
                <option value="enforce">Enforce (block violations)</option>
                <option value="monitor">Monitor (log only)</option>
                <option value="disabled">Disabled</option>
              </Select>
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Priority
              </label>
              <input
                type="number"
                value={form.priority}
                onChange={(e) =>
                  setForm({ ...form, priority: Number(e.target.value) })
                }
                min={0}
                className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
              />
            </div>
            <div className="flex items-end pb-1">
              <Checkbox
                id="active-toggle"
                checked={form.is_active}
                onChange={(e) =>
                  setForm({ ...form, is_active: e.target.checked })
                }
                label="Active"
              />
            </div>
          </div>

          <div className="border-t border-border pt-4">
            <RuleEditor
              rules={form.rules || []}
              onChange={(rules) => setForm({ ...form, rules })}
            />
          </div>

          {!canSave && form.name.trim() && (
            <div className="flex items-center gap-2 rounded-md border border-amber/30 bg-amber/5 px-3 py-2 text-xs text-amber">
              <AlertTriangle size={14} />
              Provide a description or at least one rule for the policy to be
              actionable.
            </div>
          )}

          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleSave} loading={saving} disabled={!canSave}>
              {editingId ? "Save Changes" : "Create Policy"}
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="Delete policy?"
        message={`"${deleteTarget?.name}" will be permanently removed. Any active enforcement will stop.`}
        confirmLabel="Delete"
        danger
        loading={deleting}
      />
    </div>
  );
}
