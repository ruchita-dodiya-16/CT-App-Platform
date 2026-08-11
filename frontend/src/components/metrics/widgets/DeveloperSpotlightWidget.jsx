/**
 * DeveloperSpotlightWidget
 *
 * Default (no user_id configured):
 *   Shows a live leaderboard of all developers sorted by activity.
 *   No configuration required — auto-discovers all org members.
 *
 * Focused (user_id configured or selected):
 *   Shows detailed stats for a single developer.
 *   User can change / clear the selection to return to the leaderboard.
 */

import React, { useState } from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import EntitySearchSelect from '../EntitySearchSelect';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { ChevronRight, ChevronLeft } from 'lucide-react';

function DevAvatar({ name }) {
  const initial = (name || '?')[0].toUpperCase();
  return (
    <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent to-violet text-[11px] font-bold text-white">
      {initial}
    </div>
  );
}

function AcceptancePill({ rate }) {
  const pct = Math.round((rate || 0) * 100);
  const color = pct >= 70 ? 'text-emerald bg-emerald/10 border-emerald/20'
    : pct >= 40 ? 'text-amber-400 bg-amber-400/10 border-amber-400/20'
    : 'text-red-400 bg-red-400/10 border-red-400/20';
  return (
    <span className={`rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${color}`}>
      {pct}%
    </span>
  );
}

// ── Leaderboard view ──────────────────────────────────────────────

function DevLeaderboard({ onSelectDev, periodDays = 30 }) {
  const { data, loading, error } = useMetricsData('getDevelopers', [{ period_days: periodDays }], { enabled: true });

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;

  const devs = data?.developers || [];
  if (devs.length === 0) return <WidgetEmpty message="No developer activity for this period." />;

  return (
    <div className="flex flex-col h-full">
      <div className="px-3 pt-2.5 pb-1 shrink-0">
        <div className="flex items-center justify-between">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-text-3">All Developers</p>
          <EntitySearchSelect
            type="developer"
            value={null}
            onSelect={(dev) => dev && onSelectDev(dev.user_id)}
            placeholder="Find developer…"
            className="w-44"
          />
        </div>
      </div>

      <div className="flex-1 overflow-y-auto">
        {devs.map((dev, idx) => (
          <button
            key={dev.user_id}
            onClick={() => onSelectDev(dev.user_id)}
            className="flex w-full items-center gap-2.5 px-3 py-2 hover:bg-surface-2 transition-colors group border-b border-border/30 last:border-0"
          >
            <span className="w-4 shrink-0 text-[10px] text-text-3 text-right">{idx + 1}</span>
            <DevAvatar name={dev.name || dev.email} />
            <div className="min-w-0 flex-1 text-left">
              <div className="truncate text-xs font-medium text-text">{dev.name || dev.email}</div>
              {dev.trace_count > 0 ? (
                <div className="text-[10px] text-text-3">
                  {dev.trace_count} traces · ${(dev.total_spend_usd ?? 0).toFixed(2)}
                </div>
              ) : (
                <div className="text-[10px] text-text-3">No activity this period</div>
              )}
            </div>
            <div className="shrink-0 flex items-center gap-1.5">
              {dev.trace_count > 0 && <AcceptancePill rate={dev.acceptance_rate} />}
              <ChevronRight className="h-3 w-3 text-text-3 opacity-0 group-hover:opacity-100 transition-opacity" />
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

// ── Single developer detail view ──────────────────────────────────

function DevDetail({ userId, onBack, onSwitch, periodDays = 30 }) {
  const { data, loading, error } = useMetricsData(
    'getDeveloper',
    [userId, { period_days: periodDays }],
    { enabled: !!userId }
  );

  // Also fetch name from dev list for display
  const { data: listData } = useMetricsData('getDevelopers', [{}], { enabled: true });
  const devInfo = listData?.developers?.find((d) => d.user_id === userId);

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 pt-2.5 pb-2 border-b border-border/40 shrink-0">
        <button
          onClick={onBack}
          className="p-0.5 rounded text-text-3 hover:text-text transition-colors"
          title="Back to all developers"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>
        {devInfo && <DevAvatar name={devInfo.name || devInfo.email} />}
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-semibold text-text">
            {devInfo?.name || devInfo?.email || `Developer #${userId}`}
          </div>
          {devInfo?.name && <div className="truncate text-[10px] text-text-3">{devInfo.email}</div>}
        </div>
        <EntitySearchSelect
          type="developer"
          value={userId}
          onSelect={(dev) => dev && onSwitch(dev.user_id)}
          placeholder="Switch developer…"
          className="w-40"
        />
      </div>

      {/* Stats */}
      <div className="flex-1 overflow-y-auto p-3">
        {loading ? (
          <WidgetSkeleton />
        ) : error ? (
          <WidgetError message={error} />
        ) : !data ? (
          <WidgetEmpty />
        ) : (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <StatCard label="Traces" value={data.trace_count || 0} color="text-accent-2" />
              <StatCard label="Spend" value={`$${(data.total_spend_usd || 0).toFixed(2)}`} color="text-text" />
              <StatCard label="Sessions" value={data.session_count || 0} color="text-text" />
              <StatCard
                label="Acceptance"
                value={`${((data.acceptance_rate || 0) * 100).toFixed(1)}%`}
                color="text-emerald"
              />
            </div>
            {data.retry_rate > 0 && (
              <StatCard label="Retry Rate" value={`${(data.retry_rate * 100).toFixed(1)}%`} color="text-amber-400" />
            )}
            {data.intent_distribution && Object.keys(data.intent_distribution).length > 0 && (
              <div className="pt-1 border-t border-border/40">
                <p className="text-[10px] text-text-3 mb-1.5">Top intents</p>
                <div className="flex flex-wrap gap-1">
                  {Object.entries(data.intent_distribution)
                    .sort((a, b) => b[1] - a[1])
                    .slice(0, 4)
                    .map(([intent, count]) => (
                      <span key={intent} className="rounded-full bg-surface-2 px-2 py-0.5 text-[10px] text-text-2 border border-border">
                        {intent} <span className="text-text-3">×{count}</span>
                      </span>
                    ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Main widget ───────────────────────────────────────────────────

export default function DeveloperSpotlightWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  // Only accept primitive user_id values — reject objects from stale settings
  const rawUserId = settings.user_id;
  const safeUserId = rawUserId && typeof rawUserId !== 'object' ? rawUserId : null;
  const [focusedUserId, setFocusedUserId] = useState(safeUserId);

  function handleSelectDev(userId) {
    setFocusedUserId(userId);
  }

  if (focusedUserId) {
    return (
      <DevDetail
        userId={focusedUserId}
        onBack={() => setFocusedUserId(null)}
        onSwitch={(id) => setFocusedUserId(id)}
        periodDays={periodDays}
      />
    );
  }

  return <DevLeaderboard onSelectDev={handleSelectDev} periodDays={periodDays} />;
}
