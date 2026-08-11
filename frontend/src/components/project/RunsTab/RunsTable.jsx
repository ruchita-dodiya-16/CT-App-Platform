import React from "react";
import { GitPullRequest, BookOpen, Clock, ChevronRight, ExternalLink } from "lucide-react";
import { SeverityBadge, SeverityChipRow } from "../../ui/SeverityBadge.jsx";
import { RunStatusBadge } from "./RunStatusBadge.jsx";

/** Format milliseconds into a human readable string. */
function formatDuration(ms) {
  if (!ms) return "—";
  const s = Math.floor(ms / 1000);
  if (s < 60)  return `${s}s`;
  const m = Math.floor(s / 60);
  const rs = s % 60;
  if (m < 60)  return `${m}m ${rs}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

/** Format ISO date string into locale-relative display. */
function formatDate(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

/**
 * Table body for the Runs tab.
 *
 * @param {{
 *   runs: object[],
 *   loading: boolean,
 *   onSortChange: (field: string) => void,
 *   sortKey: string,
 * }} props
 */
export function RunsTable({ runs = [], loading, onSortChange, sortKey }) {
  if (loading) {
    return (
      <div className="divide-y divide-border/50">
        {[1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="flex items-center gap-4 px-5 py-4">
            <div className="h-4 w-28 animate-pulse rounded bg-surface-3" />
            <div className="h-4 w-48 animate-pulse rounded bg-surface-3" />
            <div className="h-4 w-20 animate-pulse rounded bg-surface-3" />
          </div>
        ))}
      </div>
    );
  }

  if (runs.length === 0) {
    return (
      <div className="py-16 text-center text-sm text-text-3">
        No runs found. Try adjusting the filters.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border bg-surface-2/50 text-left text-xs uppercase tracking-wider text-text-3">
            <th className="px-5 py-3 font-medium">Type / Title</th>
            <th className="px-5 py-3 font-medium">Status</th>
            <th
              className="cursor-pointer select-none px-5 py-3 font-medium hover:text-text-2"
              onClick={() => onSortChange("started_at")}
            >
              <span className="inline-flex items-center gap-1">
                Started {sortKey?.startsWith("started_at") && <ChevronRight size={10} className="rotate-90" />}
              </span>
            </th>
            <th
              className="cursor-pointer select-none px-5 py-3 font-medium hover:text-text-2"
              onClick={() => onSortChange("duration_ms")}
            >
              Duration {sortKey?.startsWith("duration_ms") && <ChevronRight size={10} className="rotate-90" />}
            </th>
            <th className="px-5 py-3 font-medium">Findings</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border/50">
          {runs.map((run) => (
            <RunRow key={`${run.run_type}-${run.run_id}`} run={run} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

const SEVS = ["critical", "high", "medium", "low"];
const MITIGATED_STYLE = "bg-emerald-500/15 text-emerald-400 border-emerald-500/25";

/**
 * Shows per-severity signed chips identical to baseline severity chips,
 * except with a "+" prefix (severity color) for introduced findings and
 * a "−" prefix (green) for mitigated findings.
 * Uses net_severity_delta so each severity level shows its net change.
 */
function PRFindingsSummary({ run }) {
  const delta = run.net_severity_delta || {};
  const net   = run.net_finding_change ?? null;

  const hasAnyDelta = SEVS.some((s) => (delta[s] || 0) !== 0);

  // Fallback — no delta data, show plain severity chips or "No change"
  if (!hasAnyDelta) {
    const hasFindings = Object.values(run.severity_counts || {}).some((n) => n > 0);
    if (hasFindings) return <SeverityChipRow counts={run.severity_counts} />;
    return (
      <span className="text-xs text-text-3">
        {run.status === "completed" ? "No change" : "—"}
      </span>
    );
  }

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-1.5">
        {SEVS.map((sev) => {
          const n = delta[sev] || 0;
          if (n === 0) return null;
          if (n > 0) {
            // Introduced — same color as baseline severity chip
            return (
              <SeverityBadge key={sev} severity={sev}>
                +{n}
              </SeverityBadge>
            );
          }
          // Mitigated — always green
          return (
            <span
              key={sev}
              className={`inline-flex items-center rounded-sm border px-2 py-0.5 text-[11px] font-medium leading-tight ${MITIGATED_STYLE}`}
            >
              {n}
            </span>
          );
        })}
      </div>
      {net !== null && (
        <span className={`text-[10px] ${net > 0 ? "text-rose/70" : net < 0 ? "text-emerald-400/70" : "text-text-3"}`}>
          Net {net > 0 ? `+${net}` : net}
        </span>
      )}
    </div>
  );
}

function RunRow({ run }) {
  const isPR = run.run_type === "pr";
  const Icon = isPR ? GitPullRequest : BookOpen;
  const hasFindings = Object.values(run.severity_counts || {}).some((v) => v > 0);

  const superseded = run.superseded === true;

  return (
    <tr className={`transition-colors hover:bg-surface-2/40 ${superseded ? "opacity-50" : ""}`}>
      {/* Type / Title */}
      <td className="px-5 py-3">
        <div className="flex items-start gap-2">
          <Icon size={14} className="mt-0.5 shrink-0 text-text-3" />
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="truncate font-medium text-text">
                {isPR
                  ? (run.pr_title || `PR #${run.pr_number}`)
                  : `Baseline · ${run.base_branch || "default branch"}`}
              </span>
              {isPR && run.pr_number && (
                <span className="shrink-0 rounded bg-surface-3 px-1.5 py-0.5 font-mono text-[10px] text-text-3">
                  #{run.pr_number}
                </span>
              )}
              {isPR && run.trigger === "auto_pr_merge" && (
                <span className="shrink-0 rounded border border-amber-500/20 bg-amber-500/8 px-1.5 py-0.5 text-[9px] font-medium text-amber-400/70">
                  Auto
                </span>
              )}
              {isPR && run.pr_url && (
                <a
                  href={run.pr_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="shrink-0 text-text-3 hover:text-accent-2"
                  title="Open PR"
                >
                  <ExternalLink size={11} />
                </a>
              )}
            </div>
            <div className="text-xs text-text-3">
              {run.repo_full_name || ""}
              {isPR && run.pr_author ? ` · by ${run.pr_author}` : ""}
            </div>
          </div>
        </div>
      </td>

      {/* Status */}
      <td className="px-5 py-3">
        <RunStatusBadge
          status={run.status}
          analysisQuality={run.analysis_quality}
          artifactPresent={run.artifact_present}
        />
        {superseded && (
          <div className="mt-0.5 text-[10px] text-text-3">Superseded · seq {run.run_sequence}</div>
        )}
        {run.error_message && (
          <div className="mt-1 max-w-[200px] truncate text-[10px] text-rose" title={run.error_message}>
            {run.error_message}
          </div>
        )}
      </td>

      {/* Started */}
      <td className="px-5 py-3 text-xs text-text-2">
        <span className="inline-flex items-center gap-1">
          <Clock size={11} className="text-text-3" />
          {formatDate(run.started_at || run.created_at)}
        </span>
      </td>

      {/* Duration */}
      <td className="px-5 py-3 text-xs font-mono text-text-2">
        {formatDuration(run.duration_ms)}
      </td>

      {/* Findings — PR rows show "X new · Y fixed", baseline rows show severity chips */}
      <td className="px-5 py-3">
        {isPR ? (
          <PRFindingsSummary run={run} />
        ) : hasFindings ? (
          <SeverityChipRow counts={run.severity_counts} />
        ) : (
          <span className="text-xs text-text-3">
            {run.status === "completed" ? "No findings" : "—"}
          </span>
        )}
      </td>
    </tr>
  );
}

export default RunsTable;
