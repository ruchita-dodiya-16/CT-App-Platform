import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { BarChart, Bar, XAxis, YAxis, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

export default function SpendBreakdownWidget({ settings = {} }) {
  const groupBy = settings.groupBy || 'model';
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 30, group_by: groupBy });
  const spend = data?.spend;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!spend) return <WidgetEmpty message="No AI spend recorded for this period." />;

  const breakdown = (spend.breakdown || []).slice(0, 6).map((b) => ({
    name: (b.key || '').slice(0, 20),
    cost: Number(b.cost_usd || 0).toFixed(2),
    pct: b.pct_of_total || 0,
  }));

  return (
    <div className="p-4 space-y-3">
      <StatCard label="Total Spend" value={`$${(spend.total_cost_usd || 0).toFixed(2)}`} color="text-accent-2" />
      {breakdown.length > 0 ? (
        <SafeResponsiveContainer width="100%" height={130} minWidth={1} minHeight={1}>
          <BarChart data={breakdown} layout="vertical" margin={{ left: 4, right: 8 }}>
            <XAxis type="number" tick={{ fontSize: 10, fill: '#9494aa' }} axisLine={false} tickLine={false} />
            <YAxis type="category" dataKey="name" tick={{ fontSize: 10, fill: '#9494aa' }} axisLine={false} tickLine={false} width={80} />
            <Tooltip
              formatter={(v) => `$${v}`}
              contentStyle={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, fontSize: 12 }}
              cursor={{ fill: 'rgba(255,255,255,0.04)' }}
            />
            <Bar dataKey="cost" fill="#a78bfa" radius={[0, 4, 4, 0]} />
          </BarChart>
        </SafeResponsiveContainer>
      ) : (
        <WidgetEmpty message="No spend data" />
      )}
    </div>
  );
}
