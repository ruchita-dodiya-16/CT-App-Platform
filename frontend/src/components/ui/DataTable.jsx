import React from "react";
import { ArrowUpDown } from "lucide-react";
import EmptyState from "./EmptyState.jsx";

function SkeletonRows({ columns, rows = 5 }) {
  return Array.from({ length: rows }).map((_, i) => (
    <tr key={i}>
      {columns.map((col) => (
        <td key={col.key} className="px-4 py-3">
          <div className="h-4 w-full animate-pulse rounded bg-surface-3" />
        </td>
      ))}
    </tr>
  ));
}

export default function DataTable({
  columns,
  data = [],
  loading = false,
  emptyTitle,
  emptyMessage,
  sortKey,
  sortDir,
  onSort,
  onRowClick,
}) {
  return (
    <div className="overflow-hidden rounded-md border border-border">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border bg-surface-2/50">
            {columns.map((col) => (
              <th
                key={col.key}
                className={`px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-text-3 ${col.sortable ? "cursor-pointer select-none hover:text-text-2" : ""}`}
                onClick={() => col.sortable && onSort?.(col.key)}
              >
                <span className="inline-flex items-center gap-1">
                  {col.label}
                  {col.sortable && (
                    <ArrowUpDown
                      size={12}
                      className={sortKey === col.key ? "text-accent-2" : "opacity-30"}
                    />
                  )}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border/50">
          {loading ? (
            <SkeletonRows columns={columns} />
          ) : data.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="p-0">
                <EmptyState
                  title={emptyTitle || "No data"}
                  message={emptyMessage}
                />
              </td>
            </tr>
          ) : (
            data.map((row, i) => (
              <tr
                key={row.id ?? i}
                onClick={() => onRowClick?.(row)}
                className={`transition-colors ${onRowClick ? "cursor-pointer hover:bg-surface-2/50" : ""}`}
              >
                {columns.map((col) => (
                  <td key={col.key} className="px-4 py-3 text-text">
                    {col.render ? col.render(row) : row[col.key]}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
