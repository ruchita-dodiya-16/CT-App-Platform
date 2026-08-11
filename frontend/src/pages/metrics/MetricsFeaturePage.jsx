/**
 * MetricsFeaturePage — feature cost, timeline, contributors, PR lineage.
 * Route: /metrics/feature/:tag
 */

import React from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft, Tag } from 'lucide-react';
import { useMetricsData } from '../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from '../../components/metrics/widgets/WidgetBase';

export default function MetricsFeaturePage() {
  const { tag } = useParams();
  const { data, loading, error } = useMetricsData('getFeature', tag ? [tag] : null, {
    enabled: !!tag,
  });

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <Link to="/metrics" className="text-text-2 hover:text-text">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <Tag className="h-5 w-5 text-accent-2" />
        <h1 className="text-lg font-bold text-text">Feature Metrics</h1>
        <span className="text-sm text-text-2 font-mono bg-surface-2 px-2 py-0.5 rounded">{tag}</span>
      </div>

      {loading && <WidgetSkeleton />}
      {error && <WidgetError message={error} />}
      {!loading && !error && !data && <WidgetEmpty message="No data for this feature" />}

      {data && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Traces" value={data.trace_count || 0} color="text-accent-2" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Total Cost" value={`$${(data.total_cost_usd || 0).toFixed(2)}`} color="text-text" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Sessions" value={data.session_count || 0} color="text-text" />
          </div>
          <div className="bg-card border border-border rounded-xl p-4">
            <StatCard label="Contributors" value={data.user_count || 0} color="text-text" />
          </div>
        </div>
      )}

      {data?.lineage?.links?.length > 0 && (
        <div className="bg-card border border-border rounded-xl p-4">
          <h2 className="text-sm font-semibold text-text mb-3">PR Lineage Chain</h2>
          <ul className="space-y-2">
            {data.lineage.links.map((link) => (
              <li key={`${link.child_pr_id}-${link.parent_pr_id}`} className="flex items-center gap-2 text-sm">
                <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-accent/10 text-accent-2 border border-accent/20">
                  {link.lineage_type}
                </span>
                <span className="text-text-2">PR #{link.child_pr_id}</span>
                <span className="text-text-2">→</span>
                <span className="text-text">PR #{link.parent_pr_id}</span>
                <span className="text-xs text-text-2 ml-auto">
                  {(link.confidence * 100).toFixed(0)}% confidence
                </span>
              </li>
            ))}
          </ul>
          {data.lineage.total_cost && (
            <div className="mt-3 pt-3 border-t border-border text-sm">
              <span className="text-text-2">Total feature cost: </span>
              <span className="font-semibold text-accent-2">
                ${(data.lineage.total_cost.total_cost_usd || 0).toFixed(2)}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
