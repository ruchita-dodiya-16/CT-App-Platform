import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';

export default function FeatureVelocityWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const fv = data?.feature_velocity;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!fv) return <WidgetEmpty />;

  const features = fv.features || [];
  const totalCost = features.reduce((s, f) => s + (f.total_cost_usd || 0), 0);

  return (
    <div className="p-4 space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <StatCard label="Features Shipped" value={fv.total_features || 0} color="text-accent-2" />
        <StatCard label="Total Cost" value={`$${totalCost.toFixed(2)}`} color="text-text" />
      </div>
      <ul className="space-y-1">
        {features.slice(0, 5).map((f) => (
          <li key={f.feature_tag} className="flex justify-between items-center text-xs">
            <span className="text-text-2 truncate max-w-[140px]">{f.feature_tag}</span>
            <span className="text-text font-medium">${(f.total_cost_usd || 0).toFixed(2)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
