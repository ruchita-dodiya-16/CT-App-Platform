import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';
import { fmtPct } from '../../../utils/formatters';

export default function AcceptanceRateWidget({ settings = {} }) {
  const { data, loading, error, refetch } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const acceptance = data?.acceptance;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} onRetry={refetch} />;
  if (!acceptance) return <WidgetEmpty message="No IDE traces yet. Install the IDE extension to start tracking." />;

  const rate = (acceptance.ide_acceptance_rate || 0) * 100;
  const survival = (acceptance.code_survival_30d_rate || 0) * 100;
  const rateColor = rate >= 70 ? 'text-emerald-400' : rate >= 40 ? 'text-amber-400' : 'text-red-400';
  const barColor = rate >= 70 ? 'bg-emerald-500' : rate >= 40 ? 'bg-amber-500' : 'bg-red-500';

  return (
    <div className="p-4 space-y-3">
      <div className="flex items-end gap-2">
        <span className={`text-4xl font-bold ${rateColor}`}>{fmtPct(rate)}</span>
        <span className="text-sm text-text-2 mb-1">acceptance</span>
      </div>
      <div className="w-full bg-surface-2 rounded-full h-2">
        <div
          className={`${barColor} h-2 rounded-full transition-all`}
          style={{ width: `${Math.min(rate, 100)}%` }}
        />
      </div>
      <StatCard
        label="Code Survival 30d"
        value={fmtPct(survival)}
        color="text-emerald"
        sub={survival > 0 ? `${fmtPct(survival)} of AI code still in production` : undefined}
      />
    </div>
  );
}
