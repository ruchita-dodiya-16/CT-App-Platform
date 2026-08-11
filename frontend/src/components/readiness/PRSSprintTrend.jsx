import React from "react";
import { Legend, Line, LineChart, Tooltip, XAxis, YAxis } from "recharts";
import SafeResponsiveContainer from "../metrics/widgets/SafeResponsiveContainer.jsx";

export default function PRSSprintTrend({ items = [], loading = false }) {
  return (
    <div className="rounded-md border border-border bg-surface p-4">
      <div className="mb-3">
        <div className="text-sm font-semibold text-text">PRS trend</div>
        <div className="text-xs text-text-3">Project readiness and open-PR exposure over the last 8 weeks.</div>
      </div>
      {loading ? (
        <div className="h-40 animate-pulse rounded bg-surface-2" />
      ) : items.length === 0 ? (
        <div className="flex h-40 items-center justify-center text-sm text-text-3">No trend data available.</div>
      ) : (
        <div className="h-40">
          <SafeResponsiveContainer width="100%" height={160}>
            <LineChart data={items} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <XAxis dataKey="bucket" tick={{ fontSize: 11 }} stroke="rgba(148,163,184,0.6)" />
              <YAxis tick={{ fontSize: 11 }} stroke="rgba(148,163,184,0.6)" domain={[0, 100]} />
              <Tooltip />
              <Legend
                iconSize={8}
                wrapperStyle={{ fontSize: 11 }}
                formatter={(value) => (value === "project_score" ? "Project PRS" : "Open PR exposure")}
              />
              <Line
                type="monotone"
                dataKey="project_score"
                name="project_score"
                stroke="#60a5fa"
                strokeWidth={2}
                dot={false}
              />
              <Line
                type="monotone"
                dataKey="open_pr_exposure"
                name="open_pr_exposure"
                stroke="#f59e0b"
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          </SafeResponsiveContainer>
        </div>
      )}
    </div>
  );
}
