import React, { useState } from 'react';
import { useMetricsData } from '../../../hooks/useMetricsData';
import { WidgetSkeleton, WidgetError, WidgetEmpty } from './WidgetBase';
import { RotateCcw, GitMerge, GitPullRequest, AlertCircle, Zap, ChevronRight } from 'lucide-react';

function relativeTime(dateStr) {
  if (!dateStr) return null;
  const diff = Date.now() - new Date(dateStr).getTime();
  const m = Math.floor(diff / 60000);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d}d ago`;
  return `${Math.floor(d / 30)}mo ago`;
}

function StatusBadge({ pr }) {
  if (pr.was_reverted) {
    return (
      <span className="flex items-center gap-0.5 shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-semibold border bg-red-500/10 text-red-400 border-red-500/20">
        <RotateCcw className="h-2.5 w-2.5" /> reverted
      </span>
    );
  }
  if (pr.status === 'merged' || pr.merged_at) {
    return (
      <span className="flex items-center gap-0.5 shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-semibold border bg-violet-500/10 text-violet-400 border-violet-500/20">
        <GitMerge className="h-2.5 w-2.5" /> merged
      </span>
    );
  }
  if (pr.status === 'closed') {
    return (
      <span className="flex items-center gap-0.5 shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-semibold border bg-red-500/10 text-red-400 border-red-500/20">
        <AlertCircle className="h-2.5 w-2.5" /> closed
      </span>
    );
  }
  return (
    <span className="flex items-center gap-0.5 shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-semibold border bg-emerald-500/10 text-emerald-400 border-emerald-500/20">
      <GitPullRequest className="h-2.5 w-2.5" /> open
    </span>
  );
}

function PRCard({ pr, onSelect }) {
  const ts = relativeTime(pr.merged_at || pr.created_at || pr.updated_at);
  const hasAI = pr.ai_assisted || pr.trace_count > 0;
  const totalCost = pr.total_cost_usd;
  const traceCount = pr.trace_count;

  return (
    <button
      onClick={() => onSelect(pr.pr_number)}
      className="group w-full flex items-start gap-2.5 px-3 py-2.5 rounded-lg border border-border hover:border-accent/30 hover:bg-surface-2 transition-all text-left"
    >
      {/* PR number badge */}
      <span className="shrink-0 rounded-md bg-surface-2 border border-border px-1.5 py-0.5 text-[10px] font-mono text-accent-2 mt-0.5">
        #{pr.pr_number}
      </span>

      {/* Main content */}
      <div className="flex-1 min-w-0 space-y-0.5">
        <div className="flex items-start gap-1.5 flex-wrap">
          <span className="text-xs font-medium text-text leading-snug flex-1 min-w-0">
            {pr.title || `PR #${pr.pr_number}`}
          </span>
        </div>

        {/* Meta row */}
        <div className="flex items-center flex-wrap gap-x-2 gap-y-0.5">
          {pr.repo && (
            <span className="text-[10px] text-text-3 truncate max-w-[140px]">{pr.repo}</span>
          )}
          {pr.author && (
            <>
              <span className="text-[10px] text-border">·</span>
              <span className="text-[10px] text-text-3">{pr.author}</span>
            </>
          )}
          {ts && (
            <>
              <span className="text-[10px] text-border">·</span>
              <span className="text-[10px] text-text-3">{ts}</span>
            </>
          )}
        </div>

        {/* Stats row */}
        <div className="flex items-center gap-2 flex-wrap pt-0.5">
          <StatusBadge pr={pr} />
          {hasAI && (
            <span className="flex items-center gap-0.5 text-[9px] text-violet-400 font-semibold">
              <Zap className="h-2.5 w-2.5" />
              {traceCount > 0 ? `${traceCount} AI traces` : 'AI-assisted'}
            </span>
          )}
          {totalCost > 0 && (
            <span className="text-[10px] text-text-3">${totalCost.toFixed(2)} spend</span>
          )}
          {pr.changed_files > 0 && (
            <span className="text-[10px] text-text-3">{pr.changed_files} files</span>
          )}
          {(pr.additions > 0 || pr.deletions > 0) && (
            <span className="text-[10px]">
              <span className="text-emerald-400">+{pr.additions || 0}</span>
              <span className="text-text-3 mx-0.5">/</span>
              <span className="text-red-400">−{pr.deletions || 0}</span>
            </span>
          )}
        </div>
      </div>

      <ChevronRight className="h-3.5 w-3.5 shrink-0 text-text-3 mt-1 opacity-0 group-hover:opacity-100 transition-opacity" />
    </button>
  );
}

function RecentPRList({ onSelect }) {
  const { data, loading, error } = useMetricsData('getRecentPRs', [{ limit: 20 }], { enabled: true });

  if (loading) return <WidgetSkeleton />;
  if (error) return <WidgetError message={error} />;
  const prs = data?.prs || [];
  if (!prs.length) return <WidgetEmpty message="No PRs found. Connect your VCS to enable PR lineage tracking." />;

  return (
    <div className="flex flex-col h-full">
      <div className="px-3 pt-2.5 pb-2 shrink-0 border-b border-border/40">
        <p className="text-[10px] text-text-3 uppercase tracking-wide font-semibold">
          Recent Pull Requests — click to trace lineage
        </p>
      </div>
      <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
        {prs.map((pr) => (
          <PRCard key={pr.id} pr={pr} onSelect={onSelect} />
        ))}
      </div>
    </div>
  );
}

export default function PRLineageChainWidget({ settings = {} }) {
  const [selectedPR, setSelectedPR] = useState(settings.pr_number || null);

  const { data, loading, error } = useMetricsData(
    'getPRLineage',
    selectedPR,
    { enabled: !!selectedPR }
  );

  if (!selectedPR) {
    return <RecentPRList onSelect={setSelectedPR} />;
  }

  if (loading) return <WidgetSkeleton />;

  if (error) {
    return (
      <div className="flex flex-col h-full">
        <div className="flex items-center justify-between px-3 pt-2.5 pb-1.5 border-b border-border/40">
          <span className="text-xs font-semibold text-text">PR #{selectedPR}</span>
          <button onClick={() => setSelectedPR(null)} className="text-[10px] text-text-3 hover:text-accent-2 underline">
            ← All PRs
          </button>
        </div>
        <WidgetError message={error} />
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-3 pt-2.5 pb-1.5 border-b border-border/40 shrink-0">
        <span className="text-xs font-semibold text-text">PR #{selectedPR} — Lineage Chain</span>
        <button onClick={() => setSelectedPR(null)} className="text-[10px] text-text-3 hover:text-accent-2 underline">
          ← All PRs
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-3">
        {!data?.descendants?.length ? (
          <WidgetEmpty message="No lineage chain found for this PR. Lineage is built automatically when fix or enhancement PRs reference this PR via branch naming or commit messages." />
        ) : (
          <ul className="space-y-2">
            {data.descendants.map((link, idx) => {
              const type = link.lineage_type || 'related';
              const typeStyle = type === 'fix'
                ? 'bg-orange-500/10 text-orange-400 border-orange-500/20'
                : type === 'enhancement'
                  ? 'bg-accent/10 text-accent-2 border-accent/20'
                  : 'bg-surface-2 text-text-3 border-border';
              const pct = Math.round((link.confidence || 0) * 100);
              return (
                <li key={idx} className="rounded-lg border border-border bg-surface-2/50 px-3 py-2.5">
                  <div className="flex items-center gap-2 mb-1">
                    <span className={`shrink-0 rounded-full px-2 py-0.5 text-[9px] font-bold uppercase border ${typeStyle}`}>
                      {type}
                    </span>
                    <span className="text-xs font-semibold text-text">
                      PR #{link.child_pr_number || link.child_pr_id}
                    </span>
                    {link.child_feature_tag && (
                      <span className="text-[10px] text-text-3 truncate flex-1 font-mono">{link.child_feature_tag}</span>
                    )}
                    <span className={`ml-auto shrink-0 text-[10px] font-semibold ${pct >= 80 ? 'text-emerald-400' : pct >= 60 ? 'text-amber-400' : 'text-text-3'}`}>
                      {pct}%
                    </span>
                  </div>
                  <div className="flex items-center gap-2 text-[10px] text-text-3">
                    <span>{link.detection_method?.replace(/_/g, ' ')}</span>
                    {link.child_title && (
                      <>
                        <span>·</span>
                        <span className="truncate text-text-2 flex-1">{link.child_title}</span>
                      </>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
