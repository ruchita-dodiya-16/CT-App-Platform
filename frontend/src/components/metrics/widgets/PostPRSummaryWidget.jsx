import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';

export default function PostPRSummaryWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getPostPR', { period_days: settings.period_days || 30 });

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!data) return <WidgetEmpty />;

  return (
    <div className="p-4 space-y-3">
      <p className="text-xs font-semibold text-text-2 uppercase tracking-wide">Post-PR Activity</p>
      <div className="grid grid-cols-2 gap-3">
        <StatCard label="Fix PRs" value={data.fix_pr_count || 0} color="text-orange-400" />
        <StatCard label="Enhancements" value={data.enhancement_pr_count || 0} color="text-accent-2" />
        <StatCard label="Fix Cost" value={`$${(data.total_fix_cost_usd || 0).toFixed(2)}`} color="text-text" />
        <StatCard label="First Fix" value={data.time_to_first_fix_hours ? `${data.time_to_first_fix_hours.toFixed(1)}h` : 'N/A'} color="text-text" />
      </div>
    </div>
  );
}
