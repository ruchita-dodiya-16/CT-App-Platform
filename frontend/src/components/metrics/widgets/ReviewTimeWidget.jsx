import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { fmtHours } from '../../../utils/formatters';

export default function ReviewTimeWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const rt = data?.review_time;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (!rt) return <WidgetEmpty message="No review data available for this period." />;

  const aiHours = rt.ai?.avg_review_hours || 0;
  const manualHours = rt.manual?.avg_review_hours || 0;
  const reviewSpeedDelta = manualHours > 0 && aiHours > 0
    ? Math.round(((manualHours - aiHours) / manualHours) * 100)
    : null;

  const businessSubtitle = reviewSpeedDelta != null
    ? reviewSpeedDelta > 0
      ? `AI PRs get reviewed ${reviewSpeedDelta}% faster than manual`
      : reviewSpeedDelta < 0
        ? `Manual PRs get reviewed ${Math.abs(reviewSpeedDelta)}% faster than AI`
        : 'AI and manual PRs have similar review times'
    : null;

  return (
    <div className="p-4 space-y-3">
      <StatCard
        label="AI PRs Avg Review"
        value={fmtHours(aiHours)}
        sub={`${rt.ai?.pr_count || 0} PRs`}
        color="text-accent-2"
        trend={reviewSpeedDelta != null ? (reviewSpeedDelta > 0 ? 1 : reviewSpeedDelta < 0 ? -1 : 0) : undefined}
      />
      <StatCard
        label="Manual PRs Avg Review"
        value={fmtHours(manualHours)}
        sub={`${rt.manual?.pr_count || 0} PRs`}
        color="text-text-2"
      />
      {businessSubtitle && (
        <div className="text-xs text-text-2 italic pt-1 border-t border-border/30">{businessSubtitle}</div>
      )}
    </div>
  );
}
