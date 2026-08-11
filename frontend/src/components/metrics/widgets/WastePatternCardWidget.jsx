import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';

export default function WastePatternCardWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getWasteReport', { period_days: settings.period_days || 30 });

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;

  const pattern = (settings.pattern
    ? data?.patterns?.find((p) => p.pattern_name === settings.pattern)
    : null) || data?.patterns?.[0];
  if (!pattern) return <WidgetEmpty message="No waste patterns detected — your team is efficient!" />;

  const severityColor = {
    critical: 'text-red-400',
    high: 'text-orange-400',
    medium: 'text-yellow-400',
    low: 'text-text-2',
  }[pattern.severity] || 'text-text-2';

  return (
    <div className="p-4 space-y-2">
      <span className={`text-[10px] font-bold uppercase ${severityColor}`}>{pattern.severity}</span>
      <p className="text-sm font-semibold text-text">{(pattern.pattern_name || '').replace(/_/g, ' ')}</p>
      <p className="text-2xl font-bold text-red-400">${(pattern.estimated_waste_usd || 0).toFixed(2)}</p>
      <p className="text-xs text-text-2 line-clamp-2">{pattern.recommendation || ''}</p>
    </div>
  );
}
