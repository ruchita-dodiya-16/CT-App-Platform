import React, { useState } from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import { BarChart, Bar, XAxis, YAxis, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

const SERIES = [
  { key: 'pre', label: 'Pre-PR', color: '#a78bfa' },
  { key: 'post', label: 'Post-PR', color: '#f59e0b' },
];

export default function PRLifecycleCompareWidget({ settings = {} }) {
  const { data: preData, loading: preLoading, error: preError } = useMetricsData('getPrePR', { period_days: settings.period_days || 30 });
  const { data: postData, loading: postLoading, error: postError } = useMetricsData('getPostPR', { period_days: settings.period_days || 30 });
  const [hoveredSeries, setHoveredSeries] = useState(null);

  if (preLoading || postLoading) return <WidgetSkeleton />;
  if (preError || postError) return <WidgetError message={preError || postError} />;
  if (!preData || !postData) return <WidgetEmpty message="No PR lifecycle data available for this period." />;

  const chartData = [
    { name: 'Traces', pre: preData.trace_count || 0, post: postData.trace_count || 0 },
    { name: 'Spend ($)', pre: +(preData.total_spend_usd || 0).toFixed(2), post: +(postData.total_spend_usd || 0).toFixed(2) },
    { name: 'Fix PRs', pre: preData.session_count || 0, post: postData.fix_pr_count || 0 },
  ];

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
        <span className="ml-auto text-[10px] text-text-3 italic">sessions pre · fix count post</span>
      </div>

      <SafeResponsiveContainer width="100%" height={140} minWidth={1} minHeight={1}>
        <BarChart data={chartData} margin={{ bottom: 0 }}>
          <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#9494aa' }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fontSize: 11, fill: '#9494aa' }} axisLine={false} tickLine={false} />
          <Tooltip
            contentStyle={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, fontSize: 12 }}
            cursor={{ fill: 'rgba(255,255,255,0.04)' }}
          />
          {SERIES.map((s) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              name={s.label}
              fill={s.color}
              radius={[4, 4, 0, 0]}
              opacity={hoveredSeries && hoveredSeries !== s.key ? 0.25 : 1}
            />
          ))}
        </BarChart>
      </SafeResponsiveContainer>
    </div>
  );
}
