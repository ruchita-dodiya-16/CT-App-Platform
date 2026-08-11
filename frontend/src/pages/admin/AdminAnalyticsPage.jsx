import React, { useState } from "react";
import { useAPI } from "../../hooks/useAPI.js";
import { platformAdminAPI } from "../../services/api.js";
import { Select } from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import {
  BarChart3,
  Activity,
  Building2,
  Shield,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  AlertTriangle,
} from "lucide-react";

const PERIOD_OPTIONS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
  { value: "365", label: "Last year" },
];

function MetricCard({ label, value, icon: Icon, color }) {
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <div className="flex items-center gap-3">
        <div
          className={`flex h-9 w-9 items-center justify-center rounded-md bg-surface-2 ${color}`}
        >
          <Icon size={18} />
        </div>
        <div>
          <p className="text-xs text-text-3">{label}</p>
          <p className="mt-0.5 font-display text-xl font-bold text-text">
            {typeof value === "number" ? value.toLocaleString() : value}
          </p>
        </div>
      </div>
    </div>
  );
}

function BreakdownTable({ title, icon: Icon, rows, labelKey, valueKey }) {
  if (!rows?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-surface">
      <div className="flex items-center gap-2 border-b border-border px-4 py-3">
        <Icon size={14} className="text-text-3" />
        <h3 className="text-sm font-semibold text-text">{title}</h3>
      </div>
      <div className="divide-y divide-border">
        {rows.map((row, i) => (
          <div
            key={i}
            className="flex items-center justify-between px-4 py-2.5"
          >
            <span className="text-sm text-text">
              {row[labelKey] || "Unknown"}
            </span>
            <span className="font-mono text-sm font-semibold text-text">
              {(row[valueKey] || 0).toLocaleString()}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function VerdictBar({ data }) {
  if (!data?.length) return null;
  const total = data.reduce((s, d) => s + (d.count || 0), 0);
  if (total === 0) return null;

  const verdictConfig = {
    allow: { color: "bg-emerald", icon: ShieldCheck, label: "Allowed" },
    block: { color: "bg-rose", icon: ShieldOff, label: "Blocked" },
    warn: { color: "bg-amber", icon: AlertTriangle, label: "Warned" },
  };

  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <h3 className="mb-3 text-sm font-semibold text-text">
        Verdict Distribution
      </h3>
      <div className="mb-3 flex h-3 w-full overflow-hidden rounded-full bg-surface-3">
        {data.map((d) => {
          const cfg = verdictConfig[d.verdict] || {
            color: "bg-surface-3",
            label: d.verdict,
          };
          const pct = ((d.count / total) * 100).toFixed(1);
          return (
            <div
              key={d.verdict}
              className={`${cfg.color} transition-all`}
              style={{ width: `${pct}%` }}
              title={`${cfg.label}: ${d.count} (${pct}%)`}
            />
          );
        })}
      </div>
      <div className="flex flex-wrap gap-4">
        {data.map((d) => {
          const cfg = verdictConfig[d.verdict] || {
            color: "bg-surface-3",
            icon: Shield,
            label: d.verdict,
          };
          const Icon = cfg.icon;
          const pct = ((d.count / total) * 100).toFixed(1);
          return (
            <div key={d.verdict} className="flex items-center gap-2">
              <Icon size={14} className="text-text-3" />
              <span className="text-xs text-text-3">
                {cfg.label}:{" "}
                <span className="font-semibold text-text">
                  {d.count.toLocaleString()}
                </span>{" "}
                ({pct}%)
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function AdminAnalyticsPage() {
  const [days, setDays] = useState("30");

  const { data, loading, error } = useAPI(
    () => platformAdminAPI.getUsageAnalytics(parseInt(days, 10)),
    [days],
  );

  if (loading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-6 w-48 rounded" />
        <div className="grid gap-4 sm:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-20 rounded-lg" />
          ))}
        </div>
        <Skeleton className="h-40 rounded-lg" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-rose/30 bg-rose/5 p-6 text-sm text-rose">
        Failed to load analytics: {error}
      </div>
    );
  }

  const analytics = data || {};

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-xl font-bold text-text">
            Usage Analytics
          </h1>
          <p className="mt-1 text-sm text-text-3">
            Platform-wide governance and usage metrics
          </p>
        </div>
        <Select
          value={days}
          onChange={(e) => setDays(e.target.value)}
          aria-label="Time period"
        >
          {PERIOD_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <MetricCard
          label="Total Traces"
          value={analytics.total_traces ?? 0}
          icon={Activity}
          color="text-accent-2"
        />
        <MetricCard
          label="Organizations Active"
          value={analytics.by_organization?.length ?? 0}
          icon={Building2}
          color="text-cyan"
        />
        <MetricCard
          label="Agent Types"
          value={analytics.by_agent?.length ?? 0}
          icon={BarChart3}
          color="text-violet"
        />
      </div>

      <VerdictBar data={analytics.by_verdict} />

      <div className="grid gap-6 lg:grid-cols-2">
        <BreakdownTable
          title="Traces by Organization"
          icon={Building2}
          rows={analytics.by_organization}
          labelKey="org_name"
          valueKey="trace_count"
        />
        <BreakdownTable
          title="Traces by Agent"
          icon={ShieldAlert}
          rows={analytics.by_agent}
          labelKey="agent"
          valueKey="count"
        />
      </div>
    </div>
  );
}
