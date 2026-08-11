/**
 * TeamSummaryWidget
 *
 * Default (no group_id configured):
 *   Shows a list of all org teams sorted by activity, plus org-wide aggregate row.
 *   No configuration required — auto-discovers all teams.
 *
 * Focused (group_id configured or selected):
 *   Shows detailed stats for a single team.
 *   "← All teams" back button to return to the list.
 */

import React, { useState } from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import EntitySearchSelect from '../EntitySearchSelect';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { ChevronRight, ChevronLeft, Users } from 'lucide-react';

function TeamIcon({ name }) {
  const initial = (name || '?')[0].toUpperCase();
  return (
    <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-surface-2 border border-border">
      <span className="text-[11px] font-bold text-text-2">{initial}</span>
    </div>
  );
}

// ── Team list view ────────────────────────────────────────────────

function TeamList({ onSelectTeam, periodDays = 30 }) {
  const { data: teamsData, loading: teamsLoading, error: teamsError } = useMetricsData(
    'getTeams', [{ period_days: periodDays }], { enabled: true }
  );
  const { data: orgData, loading: orgLoading } = useMetricsData(
    'getTeam', ['_all', { period_days: periodDays }], { enabled: true }
  );

  const loading = teamsLoading || orgLoading;
  if (loading) return <WidgetSkeleton />;
  if (teamsError) return <WidgetError message={teamsError} />;

  const teams = teamsData?.teams || [];

  return (
    <div className="flex flex-col h-full">
      <div className="px-3 pt-2.5 pb-1 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-text-3 whitespace-nowrap">
            All Teams
          </p>
          <EntitySearchSelect
            type="team"
            value={null}
            onSelect={(t) => t && onSelectTeam(t.id)}
            placeholder="Find team…"
            className="w-44"
          />
        </div>
      </div>

      <div className="flex-1 overflow-y-auto">
        {/* Org-wide row */}
        {orgData && (
          <button
            onClick={() => onSelectTeam('_all')}
            className="flex w-full items-center gap-2.5 px-3 py-2.5 hover:bg-surface-2 transition-colors group border-b border-border/60 last:border-0"
          >
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-accent/10 border border-accent/20">
              <Users className="h-3.5 w-3.5 text-accent-2" />
            </div>
            <div className="min-w-0 flex-1 text-left">
              <div className="text-xs font-semibold text-accent-2">Entire Organisation</div>
              <div className="text-[10px] text-text-3">
                {orgData.member_count} active members · {orgData.total_traces} traces
              </div>
            </div>
            <ChevronRight className="h-3 w-3 text-text-3 opacity-0 group-hover:opacity-100 transition-opacity" />
          </button>
        )}

        {teams.length === 0 ? (
          <div className="py-6 text-center text-xs text-text-3">No teams configured. Set up org groups in Settings to compare team performance.</div>
        ) : (
          teams.map((team) => (
            <button
              key={team.id}
              onClick={() => onSelectTeam(team.id)}
              className="flex w-full items-center gap-2.5 px-3 py-2 hover:bg-surface-2 transition-colors group border-b border-border/30 last:border-0"
            >
              <TeamIcon name={team.display_name || team.name} />
              <div className="min-w-0 flex-1 text-left">
                <div className="truncate text-xs font-medium text-text">
                  {team.display_name || team.name}
                </div>
                <div className="text-[10px] text-text-3">
                  {team.member_count} member{team.member_count !== 1 ? 's' : ''}
                  {team.trace_count > 0 && ` · ${team.trace_count} traces`}
                </div>
              </div>
              <ChevronRight className="h-3 w-3 text-text-3 opacity-0 group-hover:opacity-100 transition-opacity" />
            </button>
          ))
        )}
      </div>
    </div>
  );
}

// ── Single team detail view ───────────────────────────────────────

function TeamDetail({ teamId, onBack, onSwitch, periodDays = 30 }) {
  const { data, loading, error } = useMetricsData(
    'getTeam',
    [String(teamId), { period_days: periodDays }],
    { enabled: !!teamId }
  );
  const { data: teamsData } = useMetricsData('getTeams', [{}], { enabled: true });
  const teamInfo = teamsData?.teams?.find((t) => t.id === teamId);
  const isOrgWide = teamId === '_all';

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 pt-2.5 pb-2 border-b border-border/40 shrink-0">
        <button
          onClick={onBack}
          className="p-0.5 rounded text-text-3 hover:text-text transition-colors"
          title="Back to all teams"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
        </button>
        <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-surface-2 border border-border">
          <Users className="h-3 w-3 text-text-2" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-semibold text-text">
            {isOrgWide ? 'Entire Organisation'
              : (teamInfo?.display_name || teamInfo?.name || `Team #${teamId}`)}
          </div>
          {!isOrgWide && teamInfo && (
            <div className="text-[10px] text-text-3">{teamInfo.member_count} members</div>
          )}
        </div>
        {!isOrgWide && (
          <EntitySearchSelect
            type="team"
            value={teamId}
            onSelect={(t) => t && onSwitch(t.id)}
            placeholder="Switch team…"
            className="w-40"
          />
        )}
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
              <StatCard label="Active Members" value={data.member_count || 0} color="text-accent-2" />
              <StatCard label="Total Traces" value={data.total_traces || 0} color="text-text" />
              <StatCard label="Spend" value={`$${(data.total_spend_usd || 0).toFixed(2)}`} color="text-text" />
              <StatCard
                label="Avg Acceptance"
                value={`${((data.avg_acceptance_rate || 0) * 100).toFixed(1)}%`}
                color="text-emerald"
              />
            </div>
            {data.top_models && data.top_models.length > 0 && (
              <div className="pt-1 border-t border-border/40">
                <p className="text-[10px] text-text-3 mb-1.5">Top models</p>
                <div className="flex flex-wrap gap-1">
                  {data.top_models.slice(0, 4).map((m) => (
                    <span key={m.model} className="rounded-full bg-surface-2 px-2 py-0.5 text-[10px] text-text-2 border border-border">
                      {m.model} <span className="text-text-3">×{m.count}</span>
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

export default function TeamSummaryWidget({ settings = {} }) {
  const periodDays = settings.period_days || 30;
  // Only accept primitive group_id values (string/number) — reject objects from stale settings
  const rawGroupId = settings.group_id;
  const safeGroupId = rawGroupId && typeof rawGroupId !== 'object' ? rawGroupId : null;
  const [focusedTeamId, setFocusedTeamId] = useState(safeGroupId);

  if (focusedTeamId) {
    return (
      <TeamDetail
        teamId={focusedTeamId}
        onBack={() => setFocusedTeamId(null)}
        onSwitch={(id) => setFocusedTeamId(id)}
        periodDays={periodDays}
      />
    );
  }

  return <TeamList onSelectTeam={(id) => setFocusedTeamId(id)} periodDays={periodDays} />;
}
