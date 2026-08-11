import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { PieChart, Pie, Cell, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';
import { fmtPct, fmtHours, fmtCurrency } from '../../../utils/formatters';

const SLICE_COLORS = [
  { color: '#a78bfa', label: 'AI-Assisted' },
  { color: '#6ee7b7', label: 'Manual' },
];

function CustomTooltip({ active, payload }) {
  if (!active || !payload?.length) return null;
  const item = payload[0];
  return (
    <div style={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, padding: '6px 10px', fontSize: 12, boxShadow: '0 8px 24px rgba(0,0,0,.5)', pointerEvents: 'none' }}>
      <div style={{ fontWeight: 600, color: '#e4e4ef' }}>{item.name}</div>
      <div style={{ marginTop: 2, color: '#9494aa' }}>{item.value} PRs <span style={{ color: '#6a6a7e' }}>({item.payload.pct}%)</span></div>
    </div>
  );
}

export default function ImpactInsightsWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const impact = data?.impact;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (!impact) return <WidgetEmpty message="No PRs analyzed yet. Connect your VCS to see AI impact." />;

  const totalPRs = (impact.prs_ai_assisted || 0) + (impact.prs_manual || 0);
  const aiPct = totalPRs > 0 ? Math.round((impact.prs_ai_assisted / totalPRs) * 100) : 0;
  const manualPct = totalPRs > 0 ? 100 - aiPct : 0;
  const chartData = totalPRs > 0
    ? [
        { name: 'AI-Assisted', value: impact.prs_ai_assisted || 0, pct: aiPct },
        { name: 'Manual', value: impact.prs_manual || 0, pct: manualPct },
      ]
    : [];

  const hoursSaved = impact.estimated_hours_saved;
  const costSaved = impact.estimated_cost_saved_usd;
  const hasCostSaved = costSaved && costSaved > 0;

  return (
    <div className="p-4 space-y-4">
      <div className="grid grid-cols-2 gap-4">
        <StatCard
          label="AI-Assisted PRs"
          value={impact.prs_ai_assisted ?? 0}
          color="text-accent-2"
          sub={impact.prs_manual > 0 ? `${impact.prs_manual} manual` : undefined}
        />
        <StatCard
          label="AI Contribution"
          value={fmtPct(impact.agent_contribution_pct || 0)}
          color="text-emerald"
          sub="of all PRs this period"
        />
      </div>

      {/* ROI row */}
      {hoursSaved != null && (
        <div className="grid grid-cols-2 gap-4 pt-1 border-t border-border/40">
          <StatCard
            label="Est. Hours Saved"
            value={fmtHours(hoursSaved)}
            color="text-teal-400"
            sub="developer capacity freed"
          />
          {hasCostSaved ? (
            <StatCard
              label="Est. Cost Saved"
              value={fmtCurrency(costSaved, { decimals: 0 })}
              color="text-emerald"
              sub="at configured hourly rate"
            />
          ) : (
            <StatCard
              label="Total Traces"
              value={impact.total_traces ?? 0}
              color="text-text"
              sub="AI interactions this period"
            />
          )}
        </div>
      )}

      {chartData.length > 0 && (
        <div className="pt-1 border-t border-border/40">
          <div className="flex items-center gap-4">
            {/* Donut chart */}
            <div className="relative h-24 w-24 shrink-0">
              <SafeResponsiveContainer width="100%" height="100%" minWidth={1} minHeight={1}>
                <PieChart>
                  <Pie
                    data={chartData}
                    cx="50%"
                    cy="50%"
                    innerRadius={28}
                    outerRadius={42}
                    dataKey="value"
                    paddingAngle={3}
                    startAngle={90}
                    endAngle={-270}
                  >
                    {chartData.map((_, i) => (
                      <Cell key={i} fill={SLICE_COLORS[i % SLICE_COLORS.length].color} stroke="transparent" />
                    ))}
                  </Pie>
                  <Tooltip
                    content={<CustomTooltip />}
                    wrapperStyle={{ zIndex: 1000, pointerEvents: 'none' }}
                    allowEscapeViewBox={{ x: true, y: true }}
                    cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                  />
                </PieChart>
              </SafeResponsiveContainer>
              {/* Center label */}
              <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                <span className="text-lg font-bold text-text">{totalPRs}</span>
                <span className="text-[9px] text-text-3 leading-none">PRs</span>
              </div>
            </div>
            {/* Legend */}
            <div className="flex-1 space-y-2">
              {chartData.map((d, i) => (
                <div key={d.name} className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <div className="h-2 w-2 shrink-0 rounded-full" style={{ background: SLICE_COLORS[i].color }} />
                    <span className="text-xs text-text-2 truncate">{d.name}</span>
                  </div>
                  <div className="text-right shrink-0">
                    <span className="text-xs font-semibold text-text">{d.value}</span>
                    <span className="ml-1 text-[10px] text-text-3">{d.pct}%</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
