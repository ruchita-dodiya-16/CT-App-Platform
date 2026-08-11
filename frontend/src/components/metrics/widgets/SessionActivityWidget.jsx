import React from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from './WidgetBase';

export default function SessionActivityWidget({ settings = {} }) {
  const { data, loading, error } = useMetricsData('getEngineering', { period_days: settings.period_days || 30 });
  const workflow = data?.workflow;

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  if (!workflow) return <WidgetEmpty />;

  const modes = Object.entries(workflow.mode_distribution || {});
  const bgAgents = workflow.background_agent_traces || 0;

  return (
    <div className="p-4 space-y-3">
      <StatCard label="Background Agents" value={bgAgents} color="text-accent-2" />
      <ul className="space-y-1">
        {modes.slice(0, 5).map(([mode, count]) => (
          <li key={mode} className="flex justify-between items-center text-xs">
            <span className="text-text-2 capitalize">{mode.replace(/_/g, ' ')}</span>
            <span className="font-medium text-text">{count}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
