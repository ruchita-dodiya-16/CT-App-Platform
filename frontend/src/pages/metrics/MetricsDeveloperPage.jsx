/**
 * MetricsDeveloperPage — per-developer deep-dive metrics.
 * Route: /metrics/developer/:userId
 */

import React from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft, User } from 'lucide-react';
import { useMetricsData } from '../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from '../../components/metrics/widgets/WidgetBase';

export default function MetricsDeveloperPage() {
  const { userId } = useParams();
  const { data, loading, error } = useMetricsData('getDeveloper', userId ? [userId] : null, {
    enabled: !!userId,
  });

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <Link to="/metrics" className="text-text-2 hover:text-text">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <User className="h-5 w-5 text-accent-2" />
        <h1 className="text-lg font-bold text-text">Developer Metrics</h1>
        <span className="text-sm text-text-2">ID: {userId}</span>
      </div>

      {loading && <WidgetSkeleton />}
      {error && <WidgetError message={error} />}
      {!loading && !error && !data && <WidgetEmpty message="No data for this developer" />}

      {data && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Total Traces" value={data.trace_count || 0} color="text-accent-2" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Total Spend" value={`$${(data.total_spend_usd || 0).toFixed(2)}`} color="text-text" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Sessions" value={data.session_count || 0} color="text-text" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Acceptance Rate" value={`${((data.acceptance_rate || 0) * 100).toFixed(1)}%`} color="text-emerald" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Retry Rate" value={`${((data.retry_rate || 0) * 100).toFixed(1)}%`} color={data.retry_rate > 0.3 ? 'text-red-400' : 'text-text'} />
          </div>
          {data.avg_context_usage_pct != null && (
            <div className="bg-card border border-border rounded-xl p-4">
              <StatCard label="Avg Context Usage" value={`${data.avg_context_usage_pct.toFixed(1)}%`} color="text-text" />
            </div>
          )}
        </div>
      )}

      {data?.intent_distribution && (
        <div className="bg-card border border-border rounded-xl p-4">
          <h2 className="text-sm font-semibold text-text mb-3">Intent Distribution</h2>
          <div className="grid grid-cols-3 md:grid-cols-6 gap-2">
            {Object.entries(data.intent_distribution).map(([intent, count]) => (
              <div key={intent} className="text-center">
                <p className="text-lg font-bold text-text">{count}</p>
                <p className="text-xs text-text-2 capitalize">{intent.replace(/_/g, ' ')}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {data?.model_usage && Object.keys(data.model_usage).length > 0 && (
        <div className="bg-card border border-border rounded-xl p-4">
          <h2 className="text-sm font-semibold text-text mb-3">Model Usage</h2>
          <ul className="space-y-1">
            {Object.entries(data.model_usage).map(([model, count]) => (
              <li key={model} className="flex justify-between text-sm">
                <span className="text-text-2">{model}</span>
                <span className="text-text font-medium">{count} traces</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
