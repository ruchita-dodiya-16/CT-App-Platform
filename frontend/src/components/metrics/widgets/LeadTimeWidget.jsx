import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { fmtHours } from '../../../utils/formatters';

export default function LeadTimeWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const lt = data?.lead_time;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (!lt) return <WidgetEmpty message="No deployment data available for this period." />;

  const hours = lt.avg_lead_time_hours || 0;
  const days = (hours / 24).toFixed(1);
  const businessSubtitle = hours > 0
    ? `New features reach customers in ~${days} days`
    : 'No deployments recorded this period';

  return (
    <div className="p-4 space-y-3">
      <StatCard
        label="Avg Lead Time"
        value={fmtHours(hours)}
        sub={`${lt.deployed_pr_count || 0} deployed PRs`}
        color="text-accent-2"
      />
      <div className="text-xs text-text-2 italic">{businessSubtitle}</div>
      <div className="text-[10px] text-text-3">
        From first AI trace to production deployment.
      </div>
    </div>
  );
}
