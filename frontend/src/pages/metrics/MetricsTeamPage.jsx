/**
 * MetricsTeamPage — team-level aggregated metrics.
 * Route: /metrics/team/:groupId
 */

import React from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft, Users } from 'lucide-react';
import { useMetricsData } from '../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from '../../components/metrics/widgets/WidgetBase';

export default function MetricsTeamPage() {
  const { groupId } = useParams();
  const { data, loading, error } = useMetricsData('getTeam', groupId ? [groupId] : null, {
    enabled: !!groupId,
  });

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <Link to="/metrics" className="text-text-2 hover:text-text">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <Users className="h-5 w-5 text-accent-2" />
        <h1 className="text-lg font-bold text-text">Team Metrics</h1>
        <span className="text-sm text-text-2">Group: {groupId}</span>
      </div>

      {loading && <WidgetSkeleton />}
      {error && <WidgetError message={error} />}
      {!loading && !error && !data && <WidgetEmpty message="No data for this team" />}

      {data && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Members" value={data.member_count || 0} color="text-accent-2" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Total Traces" value={data.total_traces || 0} color="text-text" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Total Spend" value={`$${(data.total_spend_usd || 0).toFixed(2)}`} color="text-text" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Avg Acceptance" value={`${((data.avg_acceptance_rate || 0) * 100).toFixed(1)}%`} color="text-emerald" />
          </div>
        </div>
      )}

      {data?.top_models?.length > 0 && (
        <div className="bg-card border border-border rounded-xl p-4">
          <h2 className="text-sm font-semibold text-text mb-3">Top Models Used</h2>
          <ul className="space-y-1">
            {data.top_models.map((m, i) => (
              <li key={i} className="flex justify-between text-sm">
                <span className="text-text-2">{m.model_id || m.key || `Model ${i + 1}`}</span>
                <span className="text-text font-medium">{m.trace_count || m.count || 0} traces</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
