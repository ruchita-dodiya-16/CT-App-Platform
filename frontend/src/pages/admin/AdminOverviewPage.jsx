import React from "react";
import { useAPI } from "../../hooks/useAPI.js";
import { platformAdminAPI } from "../../services/api.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import { Building2, Users, Activity, BarChart3 } from "lucide-react";

function StatCard({ label, value, icon: Icon, color }) {
  return (
    <div className="rounded-lg border border-border bg-surface p-5">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-text-3">
            {label}
          </p>
          <p className="mt-2 font-display text-3xl font-bold text-text">
            {typeof value === "number" ? value.toLocaleString() : value}
          </p>
        </div>
        <div
          className={`flex h-11 w-11 items-center justify-center rounded-lg bg-surface-2 ${color}`}
        >
          <Icon size={22} />
        </div>
      </div>
    </div>
  );
}

export default function AdminOverviewPage() {
  const { data, loading, error } = useAPI(
    () => platformAdminAPI.getStats(),
    [],
  );

  if (loading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-6 w-48 rounded" />
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((i) => (
            <Skeleton key={i} className="h-28 rounded-lg" />
          ))}
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-rose/30 bg-rose/5 p-6 text-sm text-rose">
        Failed to load stats: {error}
      </div>
    );
  }

  const stats = data || {};

  return (
    <div className="space-y-8">
      <div>
        <h1 className="font-display text-xl font-bold text-text">
          Platform Overview
        </h1>
        <p className="mt-1 text-sm text-text-3">
          CognitivTrust platform-wide statistics
        </p>
      </div>

      <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Total Organizations"
          value={stats.total_organizations ?? 0}
          icon={Building2}
          color="text-accent-2"
        />
        <StatCard
          label="Active Organizations"
          value={stats.active_organizations ?? 0}
          icon={Building2}
          color="text-emerald"
        />
        <StatCard
          label="Total Users"
          value={stats.total_users ?? 0}
          icon={Users}
          color="text-cyan"
        />
        <StatCard
          label="Total Traces"
          value={stats.total_traces ?? 0}
          icon={Activity}
          color="text-violet"
        />
      </div>

      <div className="rounded-lg border border-border bg-surface p-6">
        <div className="flex items-center gap-2 text-text-3">
          <BarChart3 size={16} />
          <span className="text-sm font-medium">
            Detailed analytics available in the Analytics tab
          </span>
        </div>
      </div>
    </div>
  );
}
