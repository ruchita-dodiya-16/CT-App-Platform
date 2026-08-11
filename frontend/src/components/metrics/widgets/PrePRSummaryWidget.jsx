import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';

export default function PrePRSummaryWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getPrePR', { period_days: settings.period_days || 30 });

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!data) return <WidgetEmpty />;

  return (
    <div className="p-4 space-y-3">
      <p className="text-xs font-semibold text-text-2 uppercase tracking-wide">Pre-PR Activity</p>
      <div className="grid grid-cols-2 gap-3">
        <StatCard label="Traces" value={data.trace_count || 0} color="text-accent-2" />
        <StatCard label="Spend" value={`$${(data.total_spend_usd || 0).toFixed(2)}`} color="text-text" />
        <StatCard label="Sessions" value={data.session_count || 0} color="text-text" />
        <StatCard label="Retry Rate" value={`${((data.retry_rate || 0) * 100).toFixed(1)}%`} color={data.retry_rate > 0.3 ? 'text-red-400' : 'text-emerald'} />
      </div>
    </div>
  );
}
