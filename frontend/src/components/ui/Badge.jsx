import React from "react";

const presets = {
  connected: "bg-emerald/10 text-emerald border-emerald/20",
  disconnected: "bg-rose/10 text-rose border-rose/20",
  enforce: "bg-accent/10 text-accent-2 border-accent/20",
  monitor: "bg-amber/10 text-amber border-amber/20",
  inactive: "bg-surface-3 text-text-3 border-border",
  warning: "bg-amber/10 text-amber border-amber/20",
  info: "bg-cyan/10 text-cyan border-cyan/20",
  default: "bg-surface-2 text-text-2 border-border",
};

export default function Badge({ variant = "default", children, className = "" }) {
  return (
    <span
      className={`inline-flex items-center rounded-sm border px-2 py-0.5 text-[11px] font-medium leading-tight ${presets[variant] || presets.default} ${className}`}
    >
      {children}
    </span>
  );
}
