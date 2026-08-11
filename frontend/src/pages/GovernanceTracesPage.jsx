import React, { useState, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { governanceAPI } from "../services/api.js";
import { Badge, Button, DataTable, Select } from "../components/ui/index.js";
import { useAPI } from "../hooks/useAPI.js";
import { BoneYardSkeleton } from "../components/Skeleton.jsx";
import { ArrowLeft, ChevronLeft, ChevronRight, Filter } from "lucide-react";

const PAGE_SIZE = 50;

export default function GovernanceTracesPage() {
  const nav = useNavigate();
  const [offset, setOffset] = useState(0);
  const [filters, setFilters] = useState({ agent: "", event_type: "", verdict: "" });

  const buildParams = useCallback(() => {
    const p = { limit: PAGE_SIZE, offset };
    if (filters.agent) p.agent = filters.agent;
    if (filters.event_type) p.event_type = filters.event_type;
    if (filters.verdict) p.verdict = filters.verdict;
    return p;
  }, [offset, filters]);

  const { data, loading, error } = useAPI(() => governanceAPI.getTraces(buildParams()), [offset, filters.agent, filters.event_type, filters.verdict]);

  const traces = data?.traces || data?.items || data || [];
  const totalCount = data?.total || data?.count || traces.length;

  function updateFilter(key, value) {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setOffset(0);
  }

  const columns = [
    {
      key: "created_at",
      label: "Time",
      render: (r) => r.created_at ? new Date(r.created_at).toLocaleString() : "—",
    },
    { key: "agent_name", label: "Agent", render: (r) => <span className="font-mono text-xs">{r.agent_name || r.agent || "—"}</span> },
    { key: "event_type", label: "Event" },
    {
      key: "verdict",
      label: "Verdict",
      render: (r) => {
        const v = r.verdict || "—";
        const variant = v === "allow" ? "connected" : v === "block" ? "disconnected" : "monitor";
        return <Badge variant={variant}>{v}</Badge>;
      },
    },
    { key: "reason", label: "Reason", render: (r) => <span className="max-w-[240px] truncate block text-text-2 text-xs">{r.reason || r.policy_name || "—"}</span> },
    {
      key: "latency_ms",
      label: "Latency",
      render: (r) => r.latency_ms != null ? `${r.latency_ms}ms` : "—",
    },
  ];

  return (
    <div className="space-y-6">
      <button onClick={() => nav("/governance")} className="inline-flex items-center gap-1.5 text-sm text-text-2 hover:text-text">
        <ArrowLeft size={16} /> Back to Governance
      </button>

      <div className="flex flex-wrap items-center gap-3 rounded-md border border-border bg-surface p-4">
        <Filter size={14} className="text-text-3" />
        <Select
          value={filters.verdict}
          onChange={(e) => updateFilter("verdict", e.target.value)}
          className="w-auto min-w-[140px] py-1.5"
          aria-label="Filter by verdict"
        >
          <option value="">All verdicts</option>
          <option value="allow">Allow</option>
          <option value="block">Block</option>
          <option value="monitor">Monitor</option>
        </Select>
        <input
          value={filters.agent}
          onChange={(e) => updateFilter("agent", e.target.value)}
          placeholder="Agent name…"
          className="rounded-sm border border-border bg-bg px-3 py-1.5 text-sm text-text placeholder:text-text-3 outline-none"
        />
        <input
          value={filters.event_type}
          onChange={(e) => updateFilter("event_type", e.target.value)}
          placeholder="Event type…"
          className="rounded-sm border border-border bg-bg px-3 py-1.5 text-sm text-text placeholder:text-text-3 outline-none"
        />
      </div>

      <BoneYardSkeleton
        name="governance-traces-table"
        loading={loading}
        fixture={
          <div className="rounded-md border border-border bg-surface">
            <div className="flex border-b border-border px-4 py-3 gap-4">
              <div className="h-3 w-20 rounded bg-surface-2" />
              <div className="h-3 w-24 rounded bg-surface-2" />
              <div className="h-3 w-16 rounded bg-surface-2" />
              <div className="h-3 w-20 rounded bg-surface-2" />
              <div className="h-3 w-16 rounded bg-surface-2" />
            </div>
            {[1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="flex border-b border-border/50 px-4 py-3 gap-4">
                <div className="h-3 w-20 rounded bg-surface-2" />
                <div className="h-3 w-24 rounded bg-surface-2" />
                <div className="h-5 w-14 rounded-full bg-surface-2" />
                <div className="h-3 w-16 rounded bg-surface-2" />
                <div className="h-3 w-20 rounded bg-surface-2" />
              </div>
            ))}
          </div>
        }
      >
        <DataTable
          columns={columns}
          data={Array.isArray(traces) ? traces : []}
          loading={loading}
          emptyTitle="No traces found"
          emptyMessage="Adjust your filters or wait for new agent activity."
        />
      </BoneYardSkeleton>

      {!loading && Array.isArray(traces) && traces.length > 0 && (
        <div className="flex items-center justify-between text-sm text-text-2">
          <span>
            Showing {offset + 1}–{offset + traces.length}{totalCount > PAGE_SIZE ? ` of ${totalCount}` : ""}
          </span>
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" disabled={offset === 0} onClick={() => setOffset((p) => Math.max(0, p - PAGE_SIZE))}>
              <ChevronLeft size={14} /> Prev
            </Button>
            <Button variant="secondary" size="sm" disabled={traces.length < PAGE_SIZE} onClick={() => setOffset((p) => p + PAGE_SIZE)}>
              Next <ChevronRight size={14} />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
