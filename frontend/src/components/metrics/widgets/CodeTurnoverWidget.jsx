import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, Cell, LabelList,
} from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

function rateColor(rate) {
  if (rate >= 70) return '#34d399'; // emerald — good
  if (rate >= 40) return '#f59e0b'; // amber — moderate
  return '#f87171';                 // red — low / no data
}

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  const d = payload[0]?.payload;
  return (
    <div style={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, padding: '7px 12px', fontSize: 12 }}>
      <div style={{ fontWeight: 600, color: '#e4e4ef', marginBottom: 3 }}>{label} survival</div>
      {d.total > 0 ? (
        <>
          <div style={{ color: rateColor(d.rate) }}>{d.rate}% survived</div>
          <div style={{ color: '#6a6a7e', marginTop: 2 }}>{d.survived} of {d.total} file spans</div>
        </>
      ) : (
        <div style={{ color: '#6a6a7e' }}>No attribution data yet</div>
      )}
    </div>
  );
}

export default function CodeTurnoverWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 90 });
  const turnover = data?.code_turnover;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!turnover) return <WidgetEmpty />;

  const survival = turnover.ai_code_survival || {};
  const chartData = ['30d', '60d', '90d'].map((window) => ({
    name: window,
    rate: Math.round((survival[window]?.rate || 0) * 100),
    survived: survival[window]?.survived || 0,
    total: survival[window]?.total || 0,
  }));

  const hasAnyData = chartData.some((d) => d.total > 0);

  if (!hasAnyData) {
    return <WidgetEmpty message="No attribution data yet" />;
  }

  return (
    <div className="p-4 flex flex-col gap-3">
      <SafeResponsiveContainer width="100%" height={130} minWidth={1} minHeight={1}>
        <BarChart data={chartData} margin={{ top: 16, bottom: 0, left: -8 }}>
          <XAxis
            dataKey="name"
            tick={{ fontSize: 11, fill: '#9494aa' }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            domain={[0, 100]}
            tick={{ fontSize: 11, fill: '#9494aa' }}
            axisLine={false}
            tickLine={false}
            tickFormatter={(v) => `${v}%`}
          />
          <Tooltip content={<CustomTooltip />} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
          <Bar dataKey="rate" radius={[4, 4, 0, 0]} maxBarSize={56}>
            <LabelList
              dataKey="rate"
              position="top"
              formatter={(v) => v > 0 ? `${v}%` : '—'}
              style={{ fontSize: 11, fontWeight: 600, fill: '#9494aa' }}
            />
            {chartData.map((entry, i) => (
              <Cell key={i} fill={entry.total > 0 ? rateColor(entry.rate) : '#2a2a3a'} />
            ))}
          </Bar>
        </BarChart>
      </SafeResponsiveContainer>

      <p className="text-[11px] text-text-3 text-center">AI Code Survival Rate (%)</p>

      {/* Summary row */}
      <div className="flex gap-2 justify-center flex-wrap">
        {chartData.map((d) => (
          <div key={d.name} className="flex items-center gap-1 text-[11px]">
            <span className="h-2 w-2 rounded-full" style={{ background: d.total > 0 ? rateColor(d.rate) : '#2a2a3a' }} />
            <span className="text-text-3">{d.name}</span>
            <span className="font-semibold" style={{ color: d.total > 0 ? rateColor(d.rate) : '#4a4a5a' }}>
              {d.total > 0 ? `${d.rate}%` : 'N/A'}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
