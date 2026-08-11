import React, { useState, useCallback, useEffect } from "react";
import { RefreshCw, ChevronLeft, ChevronRight } from "lucide-react";
import { projectAnalysisAPI } from "../../../services/api.js";
import { useAPI } from "../../../hooks/useAPI.js";
import { RunsToolbar } from "./RunsToolbar.jsx";
import { RunsSummaryStrip } from "./RunsSummaryStrip.jsx";
import { RunsTable } from "./RunsTable.jsx";

const PAGE_SIZE = 25;

/**
 * Orchestrator for the Project Detail Runs tab.
 * Manages all state; passes data and callbacks down to sub-components.
 *
 * @param {{ projectId: number }} props
 */
export function RunsTab({ projectId }) {
  const [category, setCategory]         = useState("all");
  const [q, setQ]                       = useState("");
  const [selectedStatuses, setStatuses] = useState([]);
  const [sort, setSort]                 = useState("created_at_desc");
  const [page, setPage]                 = useState(0);
  const [showFullHistory, setShowFullHistory] = useState(false);

  const offset = page * PAGE_SIZE;

  const params = {
    category,
    ...(q           ? { q }             : {}),
    ...(selectedStatuses.length ? { status: selectedStatuses.join(",") } : {}),
    sort,
    limit:  PAGE_SIZE,
    offset,
    latest_only: !showFullHistory,
  };

  const {
    data:    runsData,
    loading: runsLoading,
    refetch: refetchRuns,
  } = useAPI(
    () => projectAnalysisAPI.listRuns(projectId, params),
    [projectId, category, q, selectedStatuses.join(","), sort, page, showFullHistory],
  );

  const {
    data:    summaryData,
    loading: summaryLoading,
    refetch: refetchSummary,
  } = useAPI(
    () => projectAnalysisAPI.getRunsSummary(projectId),
    [projectId],
  );

  // Reset to first page when filters change
  useEffect(() => { setPage(0); }, [category, q, selectedStatuses.join(",")]);

  const refetchAll = useCallback(() => {
    refetchRuns();
    refetchSummary();
  }, [refetchRuns, refetchSummary]);

  // 30s auto-refresh while there are in-progress runs
  useEffect(() => {
    const runs = runsData?.runs || [];
    const hasActive = runs.some((r) => r.status === "in_progress" || r.status === "pending");
    if (!hasActive) return;
    const id = setInterval(refetchAll, 30_000);
    return () => clearInterval(id);
  }, [runsData, refetchAll]);

  const handleStatusToggle = (status) => {
    setStatuses((prev) =>
      prev.includes(status) ? prev.filter((s) => s !== status) : [...prev, status]
    );
  };

  const handleClear = () => {
    setQ("");
    setStatuses([]);
    setCategory("all");
    setPage(0);
  };

  const handleSortChange = (field) => {
    setSort((prev) =>
      prev === `${field}_desc` ? `${field}_asc` : `${field}_desc`
    );
    setPage(0);
  };

  const runs   = runsData?.runs  || [];
  const total  = runsData?.total || 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="rounded-md border border-border bg-surface">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-border px-5 py-4">
        <div>
          <h3 className="font-display text-base font-semibold text-text">Run History</h3>
          <p className="text-xs text-text-3">All PR analyses and baseline runs for this project</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => { setShowFullHistory((v) => !v); setPage(0); }}
            className={`flex h-8 items-center rounded-md border px-3 text-xs transition-colors ${
              showFullHistory
                ? "border-accent/40 bg-accent/10 text-accent-2"
                : "border-border text-text-3 hover:text-text-2"
            }`}
          >
            {showFullHistory ? "Latest only" : "Show full history"}
          </button>
          <button
            onClick={refetchAll}
            disabled={runsLoading}
            className="flex h-8 items-center gap-1.5 rounded-md border border-border px-3 text-xs text-text-2 hover:border-border-hover hover:text-text disabled:opacity-50"
          >
            <RefreshCw size={12} className={runsLoading ? "animate-spin" : ""} />
            Refresh
          </button>
        </div>
      </div>

      {/* Summary strip */}
      <RunsSummaryStrip summary={summaryData} loading={summaryLoading} />

      {/* Toolbar */}
      <RunsToolbar
        q={q}
        onQChange={setQ}
        category={category}
        onCategoryChange={setCategory}
        selectedStatuses={selectedStatuses}
        onStatusToggle={handleStatusToggle}
        onClear={handleClear}
      />

      {/* Table */}
      <RunsTable
        runs={runs}
        loading={runsLoading}
        onSortChange={handleSortChange}
        sortKey={sort}
      />

      {/* Pagination */}
      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between border-t border-border px-5 py-3 text-xs text-text-3">
          <span>{total} total runs</span>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              disabled={page === 0}
              className="flex h-7 w-7 items-center justify-center rounded-sm border border-border text-text-2 hover:border-border-hover disabled:opacity-40"
            >
              <ChevronLeft size={14} />
            </button>
            <span>
              {page + 1} / {totalPages}
            </span>
            <button
              onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
              disabled={page >= totalPages - 1}
              className="flex h-7 w-7 items-center justify-center rounded-sm border border-border text-text-2 hover:border-border-hover disabled:opacity-40"
            >
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default RunsTab;
