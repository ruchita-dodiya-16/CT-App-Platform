import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { fmtPct } from '../../../utils/formatters';

export default function DefectRateWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const dr = data?.defect_rate;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (!dr) return <WidgetEmpty message="No PR revert data found. Revert-based defect tracking requires VCS integration." />;

  const aiRate = (dr.ai?.defect_rate || 0) * 100;
  const humanRate = (dr.manual?.defect_rate || 0) * 100;
  const aiIsBetter = aiRate < humanRate;
  const deltaStr = humanRate > 0
    ? `${Math.abs(aiRate - humanRate).toFixed(2)}pp ${aiIsBetter ? 'lower' : 'higher'} than manual`
    : null;

  return (
    <div className="p-4 space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <StatCard
          label="AI Defect Rate"
          value={fmtPct(aiRate, { decimals: 2 })}
          sub={`${dr.ai?.reverted_prs || 0} reverts`}
          color={aiIsBetter ? 'text-emerald' : 'text-red-400'}
          trend={aiIsBetter ? 1 : aiRate > humanRate ? -1 : 0}
        />
        <StatCard
          label="Manual Defect Rate"
          value={fmtPct(humanRate, { decimals: 2 })}
          sub={`${dr.manual?.reverted_prs || 0} reverts`}
          color="text-text-2"
        />
      </div>
      {deltaStr && (
        <div className={`text-xs italic ${aiIsBetter ? 'text-emerald' : 'text-red-400'}`}>
          AI code has {deltaStr} — {aiIsBetter ? 'fewer reverts than human code' : 'more reverts than human code'}
        </div>
      )}
    </div>
  );
}
