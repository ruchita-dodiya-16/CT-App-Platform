import React, { useState } from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import { BarChart, Bar, XAxis, YAxis, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

const SERIES = [
  { key: 'dev', label: 'Dev Cost', color: '#a78bfa' },
  { key: 'fix', label: 'Fix Cost', color: '#f59e0b' },
];

export default function CostPerFeatureWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const cpf = data?.cost_per_feature;
  const [hoveredSeries, setHoveredSeries] = useState(null);

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!cpf || !cpf.features?.length) return <WidgetEmpty message="No feature cost data" />;

  const chartData = cpf.features.slice(0, 6).map((f) => ({
    name: (f.feature_tag || 'unknown').slice(0, 16),
    dev: +(f.dev_cost_usd || 0).toFixed(2),
    fix: +(f.fix_cost_usd || 0).toFixed(2),
  }));

  return (
    <div className="p-4 flex flex-col gap-3">
      {/* Custom legend with hover-dim */}
      <div className="flex items-center gap-4">
        {SERIES.map((s) => (
          <button
            key={s.key}
            onMouseEnter={() => setHoveredSeries(s.key)}
            onMouseLeave={() => setHoveredSeries(null)}
            className="flex items-center gap-1.5 text-xs transition-opacity"
            style={{ opacity: hoveredSeries && hoveredSeries !== s.key ? 0.3 : 1 }}
          >
            <span className="h-2.5 w-2.5 rounded-sm shrink-0" style={{ background: s.color }} />
            <span className="text-text-2">{s.label}</span>
          </button>
        ))}
      </div>

      <SafeResponsiveContainer width="100%" height={160} minWidth={1} minHeight={1}>
        <BarChart data={chartData} margin={{ bottom: 18 }}>
          <XAxis
            dataKey="name"
            tick={{ fontSize: 10, fill: '#9494aa' }}
            axisLine={false}
            tickLine={false}
            angle={-18}
            textAnchor="end"
            interval={0}
          />
          <YAxis tick={{ fontSize: 10, fill: '#9494aa' }} axisLine={false} tickLine={false} tickFormatter={(v) => `$${v}`} />
          <Tooltip
            formatter={(v) => [`$${v}`, undefined]}
            contentStyle={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, fontSize: 12 }}
            cursor={{ fill: 'rgba(255,255,255,0.04)' }}
          />
          {SERIES.map((s) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              name={s.label}
              fill={s.color}
              stackId="a"
              radius={s.key === 'fix' ? [4, 4, 0, 0] : [0, 0, 0, 0]}
              opacity={hoveredSeries && hoveredSeries !== s.key ? 0.25 : 1}
            />
          ))}
        </BarChart>
      </SafeResponsiveContainer>
    </div>
  );
}
