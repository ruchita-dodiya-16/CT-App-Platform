import React, { useEffect, useCallback, useState } from "react";
import { dashboardAPI } from "../services/api.js";
import { useAPI } from "../hooks/useAPI.js";
import {
  DashboardTier,
  RiskScoreCard,
  ReleaseGateCard,
  AttentionQueue,
  SeverityTrendChart,
  FindingChurnChart,
  TimeToReleaseCard,
  RunHealthStrip,
  TopRiskyProjects,
} from "../components/dashboard/index.js";

const PERIOD_OPTIONS = [
  { value: 7,  label: "7 days" },
  { value: 14, label: "14 days" },
  { value: 30, label: "30 days" },
];

function DashboardInitialSkeleton() {
  return (
    <div className="space-y-8">
      {[1, 2, 3].map((tier) => (
        <section key={tier} className="space-y-3">
          <div>
            <div className="h-4 w-44 rounded bg-surface-2 animate-pulse" />
            <div className="mt-2 h-3 w-72 rounded bg-surface-2 animate-pulse" />
          </div>
          <div className={`grid gap-4 ${tier === 3 ? "grid-cols-1 lg:grid-cols-2" : "grid-cols-1 lg:grid-cols-3"}`}>
            {Array.from({ length: tier === 3 ? 2 : 3 }).map((_, i) => (
              <div key={i} className="rounded-md border border-border bg-surface p-5">
                <div className="h-9 w-9 rounded-md bg-surface-2 animate-pulse" />
                <div className="mt-4 h-7 w-16 rounded bg-surface-2 animate-pulse" />
                <div className="mt-2 h-3 w-32 rounded bg-surface-2 animate-pulse" />
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

export default function DashboardPage() {
  const [periodDays, setPeriodDays] = useState(7);

  const { data, loading, refetch } = useAPI(
    () => dashboardAPI.getExecutiveMetrics({ period_days: periodDays }),
    [periodDays],
  );
  const pollErrorStreakRef = React.useRef(0);
  const MAX_POLL_ERRORS = 3;

  // Auto-refresh every 30s
  useEffect(() => {
    const id = setInterval(async () => {
      const res = await refetch({ silent: true, clearError: false });
      if (res == null) {
        pollErrorStreakRef.current += 1;
        if (pollErrorStreakRef.current >= MAX_POLL_ERRORS) {
          clearInterval(id);
        }
      } else {
        pollErrorStreakRef.current = 0;
      }
    }, 30_000);
    return () => clearInterval(id);
  }, [refetch]);

  const metrics = data || {};
  const isLoading = loading && !data;

  return (
    <div className="space-y-8">
      <div className="flex justify-end">
        <select
          value={periodDays}
          onChange={(e) => setPeriodDays(Number(e.target.value))}
          className="h-8 rounded-md border border-border bg-surface px-3 text-xs text-text focus:outline-none focus:ring-1 focus:ring-accent/50"
        >
          {PERIOD_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
      </div>

      {isLoading ? (
        <DashboardInitialSkeleton />
      ) : (
      <>
      {/* ── Tier 1: Immediate Attention ─────────────────────────────────── */}
      <DashboardTier
        title="Immediate Attention"
        subtitle="Blocking issues, release gates, and next actions"
        loading={isLoading}
        columns="grid-cols-1 lg:grid-cols-3"
        skeletonCount={3}
      >
        <RiskScoreCard data={metrics.risk_score} />
        <ReleaseGateCard data={metrics.release_gate} />
        <AttentionQueue data={metrics.attention_queue} />
      </DashboardTier>

      {/* ── Tier 2: Trends & Trade-offs ─────────────────────────────────── */}
      <section className="space-y-3">
        <div>
          <h2 className="font-display text-sm font-semibold uppercase tracking-wider text-text-3">
            Trends &amp; Trade-offs
          </h2>
          <p className="text-xs text-text-3">Accumulation, churn, and engineering drag signals</p>
        </div>

        {/* Compact horizontal strip */}
        <TimeToReleaseCard data={metrics.time_to_release} horizontal />

        {/* Wide 2-column chart grid */}
        <div className="grid gap-4 grid-cols-1 lg:grid-cols-2">
          <SeverityTrendChart data={metrics.severity_trend} periodDays={periodDays} />
          <FindingChurnChart data={metrics.finding_churn} />
        </div>
      </section>

      {/* ── Tier 3: Diagnostics ─────────────────────────────────────────── */}
      <DashboardTier
        title="Diagnostics"
        subtitle="Operational health and project-level risk detail"
        loading={isLoading}
        columns="grid-cols-1 lg:grid-cols-2"
        skeletonCount={2}
      >
        <RunHealthStrip data={metrics.run_health} />
        <TopRiskyProjects data={metrics.top_risky_projects} />
      </DashboardTier>
      </>
      )}
    </div>
  );
}
