/**
 * MetricsPRLifecyclePage — PR lifecycle detail with pre/post comparison.
 * Route: /metrics/pr/:id
 */

import React from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft, GitPullRequest } from 'lucide-react';
import { useMetricsData } from '../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from '../../components/metrics/widgets/WidgetBase';
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Legend } from 'recharts';

export default function MetricsPRLifecyclePage() {
  const { id } = useParams();
  const { data, loading, error } = useMetricsData('getPRLifecycle', id, {
    enabled: !!id,
  });

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <Link to="/metrics" className="text-text-2 hover:text-text">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <GitPullRequest className="h-5 w-5 text-accent-2" />
        <h1 className="text-lg font-bold text-text">PR Lifecycle</h1>
        {data?.pr_number && (
          <span className="text-sm text-text-2">#{data.pr_number}</span>
        )}
      </div>

      {loading && <WidgetSkeleton />}
      {error && <WidgetError message={error} />}
      {!loading && !error && !data && <WidgetEmpty message="PR not found" />}

      {data && (
        <>
          {/* Pre/Post comparison cards */}
          <div className="grid grid-cols-2 gap-4">
            <div className="bg-card border border-border rounded-xl p-4 space-y-3">
              <p className="text-xs font-bold text-accent-2 uppercase tracking-wide">Pre-PR</p>
              <div className="grid grid-cols-2 gap-2">
                <StatCard label="Traces" value={data.pre_pr?.trace_count || 0} color="text-text" />
                <StatCard label="Spend" value={`$${(data.pre_pr?.total_spend_usd || 0).toFixed(2)}`} color="text-text" />
                <StatCard label="Sessions" value={data.pre_pr?.session_count || 0} color="text-text" />
                <StatCard label="Retry Rate" value={`${((data.pre_pr?.retry_rate || 0) * 100).toFixed(1)}%`} color="text-text" />
              </div>
            </div>
            <div className="bg-card border border-border rounded-xl p-4 space-y-3">
              <p className="text-xs font-bold text-orange-400 uppercase tracking-wide">Post-PR</p>
              <div className="grid grid-cols-2 gap-2">
                <StatCard label="Fix PRs" value={data.post_pr?.fix_pr_count || 0} color="text-orange-400" />
                <StatCard label="Fix Cost" value={`$${(data.post_pr?.total_fix_cost_usd || 0).toFixed(2)}`} color="text-text" />
                <StatCard label="Enhancements" value={data.post_pr?.enhancement_pr_count || 0} color="text-text" />
                <StatCard label="First Fix" value={data.post_pr?.time_to_first_fix_hours ? `${data.post_pr.time_to_first_fix_hours.toFixed(1)}h` : 'N/A'} color="text-text" />
              </div>
            </div>
          </div>

          {/* Comparison chart */}
          {(data.pre_pr?.trace_count || data.post_pr?.fix_pr_count) && (
            <div className="bg-card border border-border rounded-xl p-4">
              <h2 className="text-sm font-semibold text-text mb-3">Pre vs Post Comparison</h2>
              <ResponsiveContainer width="100%" height={160}>
                <BarChart
                  data={[
                    { name: 'Traces', pre: data.pre_pr?.trace_count || 0, post: data.post_pr?.trace_count || 0 },
                    { name: 'Spend ($)', pre: +(data.pre_pr?.total_spend_usd || 0).toFixed(2), post: +(data.post_pr?.total_spend_usd || 0).toFixed(2) },
                  ]}
                >
                  <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#9494aa' }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: '#9494aa' }} axisLine={false} tickLine={false} />
                  <Tooltip contentStyle={{ background: '#1a1a24', border: '1px solid #2a2a3a', borderRadius: 8 }} cursor={{ fill: 'rgba(255,255,255,0.04)' }} />
                  <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="pre" name="Pre-PR" fill="#a78bfa" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="post" name="Post-PR" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {/* Branch info */}
          {data.branch && (
            <div className="bg-card border border-border rounded-xl p-4">
              <p className="text-sm text-text-2">Branch: <span className="font-mono text-xs text-text">{data.branch}</span></p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
