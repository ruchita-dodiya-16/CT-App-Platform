import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';

const SEVERITY_COLORS = {
  critical: 'text-red-400 bg-red-400/10 border-red-400/20',
  high: 'text-orange-400 bg-orange-400/10 border-orange-400/20',
  medium: 'text-yellow-400 bg-yellow-400/10 border-yellow-400/20',
  low: 'text-text-2 bg-surface-2 border-border',
};

export default function WasteReportWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getWasteReport', { period_days: settings.period_days || 30 });

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!data?.patterns?.length) return <WidgetEmpty message="No waste patterns detected — your team is efficient!" />;

  const totalWaste = data.total_estimated_waste_usd || 0;
  const patterns = data.patterns.slice(0, 6);

  return (
    <div className="p-4 space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-xs text-text-2">Estimated Waste</span>
        <span className="text-lg font-bold text-red-400">${totalWaste.toFixed(2)}</span>
      </div>
      <ul className="space-y-1.5">
        {patterns.map((p) => (
          <li key={p.pattern_name} className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] font-bold border ${SEVERITY_COLORS[p.severity] || SEVERITY_COLORS.low}`}>
                {(p.severity || 'low').toUpperCase()}
              </span>
              <span className="text-xs text-text truncate">
                {(p.pattern_name || '').replace(/_/g, ' ')}
              </span>
            </div>
            <span className="text-xs font-medium text-text shrink-0">
              ${(p.estimated_waste_usd || 0).toFixed(2)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
