/**
 * MetricsSessionPage — session detail with trace timeline and outcome.
 * Route: /metrics/session/:conversationId
 */

import React from 'react';
import { useParams, Link } from 'react-router-dom';
import { ArrowLeft, MessageSquare } from 'lucide-react';
import { useMetricsData } from '../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty, StatCard } from '../../components/metrics/widgets/WidgetBase';

export default function MetricsSessionPage() {
  const { conversationId } = useParams();
  const { data, loading, error } = useMetricsData('getSession', conversationId, {
    enabled: !!conversationId,
  });

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-3">
        <Link to="/metrics" className="text-text-2 hover:text-text">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <MessageSquare className="h-5 w-5 text-accent-2" />
        <h1 className="text-lg font-bold text-text">Session Detail</h1>
      </div>

      {loading && <WidgetSkeleton />}
      {error && <WidgetError message={error} />}
      {!loading && !error && !data && <WidgetEmpty message="Session not found" />}

      {data && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="bg-card border border-border rounded-xl p-4">
              <StatCard label="Traces" value={data.trace_count || 0} color="text-accent-2" />
            </div>
            <div className="bg-card border border-border rounded-xl p-4">
              <StatCard label="Cost" value={`$${(data.total_cost_usd || 0).toFixed(4)}`} color="text-text" />
            </div>
            <div className="bg-card border border-border rounded-xl p-4">
              <StatCard label="Input Tokens" value={(data.total_input_tokens || 0).toLocaleString()} color="text-text" />
            </div>
            <div className="bg-card border border-border rounded-xl p-4">
              <StatCard label="Output Tokens" value={(data.total_output_tokens || 0).toLocaleString()} color="text-text" />
            </div>
          </div>

          <div className="bg-card border border-border rounded-xl p-4 space-y-2">
            <h2 className="text-sm font-semibold text-text">Session Info</h2>
            <div className="grid grid-cols-2 gap-x-8 gap-y-2 text-sm">
              <div>
                <span className="text-text-2">Conversation ID: </span>
                <span className="text-text font-mono text-xs">{data.conversation_id}</span>
              </div>
              <div>
                <span className="text-text-2">Status: </span>
                <span className={`font-medium ${data.status === 'completed' ? 'text-emerald' : 'text-text'}`}>
                  {data.status}
                </span>
              </div>
              {data.composer_mode && (
                <div>
                  <span className="text-text-2">Composer Mode: </span>
                  <span className="text-text capitalize">{data.composer_mode}</span>
                </div>
              )}
              {data.dominant_intent && (
                <div>
                  <span className="text-text-2">Dominant Intent: </span>
                  <span className="text-text capitalize">{data.dominant_intent.replace(/_/g, ' ')}</span>
                </div>
              )}
              {data.work_category && (
                <div>
                  <span className="text-text-2">Work Category: </span>
                  <span className="text-text capitalize">{data.work_category}</span>
                </div>
              )}
              {data.is_background_agent !== undefined && (
                <div>
                  <span className="text-text-2">Background Agent: </span>
                  <span className="text-text">{data.is_background_agent ? 'Yes' : 'No'}</span>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
