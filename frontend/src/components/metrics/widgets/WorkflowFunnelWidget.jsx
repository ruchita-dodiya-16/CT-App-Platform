import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import { BarChart, Bar, XAxis, YAxis, Tooltip } from 'recharts';
import SafeResponsiveContainer from './SafeResponsiveContainer';

export default function WorkflowFunnelWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const workflow = data?.workflow;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!workflow) return <WidgetEmpty />;

  const chartData = Object.entries(workflow.intent_distribution || {})
    .map(([name, count]) => ({ name: name.replace(/_/g, ' '), count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 8);

  if (chartData.length === 0) return <WidgetEmpty message="No workflow data" />;

  return (
    <div className="p-4 h-full">
      <SafeResponsiveContainer width="100%" height={200} minWidth={1} minHeight={1}>
        <BarChart data={chartData} layout="vertical" margin={{ left: 8, right: 24 }}>
          <XAxis type="number" tick={{ fontSize: 11, fill: '#9494aa' }} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey="name" tick={{ fontSize: 11, fill: '#9494aa' }} axisLine={false} tickLine={false} width={90} />
          <Tooltip
            contentStyle={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8, fontSize: 12 }}
            cursor={{ fill: 'rgba(255,255,255,0.04)' }}
            formatter={(v) => [v, 'Traces']}
          />
          <Bar dataKey="count" name="Traces" fill="#a78bfa" radius={[0, 4, 4, 0]} />
        </BarChart>
      </SafeResponsiveContainer>
    </div>
  );
}
