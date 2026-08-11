import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import { AreaChart, Area, XAxis, YAxis, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

const GRADIENT_ID = 'spendGradTrend';

export default function SpendTrendWidget({ settings = {} }) {
  const periodDays = settings.period_days || 90;
  const { data, loading, error } = useMetricsData('getSpendSeries', { period_days: periodDays });
  const { data: engData } = useMetricsData('getEngineering', { period_days: periodDays });
  const total = engData?.spend?.total_cost_usd || 0;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;

  const buckets = data?.buckets || [];
  const chartData = buckets.map((b) => ({ day: b.date?.slice(5) || b.date, cost: +(b.cost_usd || 0).toFixed(4) }));
  const hasData = chartData.length > 0;

  if (!hasData) {
    return (
      <div className="p-4 space-y-2">
        {total > 0 && (
          <p className="text-xs text-text-2">
            Total: <strong className="text-accent-2">${total.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong>
            <span className="ml-1 text-text-3">({periodDays}d)</span>
          </p>
        )}
        <div className="flex items-center justify-center h-24 text-xs text-text-3">
          No daily spend data yet — connect your AI provider to see trends.
        </div>
      </div>
    );
  }

  return (
    <div className="p-4">
      <div className="flex items-baseline justify-between mb-2">
        <p className="text-xs text-text-2">
          Total: <strong className="text-accent-2">${total.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong>
          <span className="ml-1 text-text-3">({periodDays}d)</span>
        </p>
      </div>
      <SafeResponsiveContainer width="100%" height={150} minWidth={1} minHeight={1}>
        <AreaChart data={chartData} margin={{ top: 4, right: 12, bottom: 4, left: 4 }}>
          <defs>
            <linearGradient id={GRADIENT_ID} x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#a78bfa" stopOpacity={0.3} />
              <stop offset="95%" stopColor="#a78bfa" stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis
            dataKey="day"
            tick={{ fontSize: 10, fill: '#9494aa' }}
            axisLine={false}
            tickLine={false}
            interval={Math.max(0, Math.floor(chartData.length / 5) - 1)}
          />
          <YAxis tick={{ fontSize: 10, fill: '#9494aa' }} axisLine={false} tickLine={false} tickFormatter={(v) => `$${v}`} width={36} />
          <Tooltip
            contentStyle={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, fontSize: 12 }}
            cursor={{ fill: 'rgba(255,255,255,0.04)' }}
            formatter={(v) => [`$${v}`, 'AI Spend']}
            labelFormatter={(l) => `Date: ${l}`}
          />
          <Area type="monotone" dataKey="cost" name="AI Spend" stroke="#a78bfa" fill={`url(#${GRADIENT_ID})`} strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
        </AreaChart>
      </SafeResponsiveContainer>
    </div>
  );
}
