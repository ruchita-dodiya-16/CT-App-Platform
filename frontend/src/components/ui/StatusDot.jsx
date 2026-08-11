import React from "react";

const colors = {
  green: "bg-emerald",
  red: "bg-rose",
  amber: "bg-amber",
  blue: "bg-accent",
  gray: "bg-text-3",
};

export default function StatusDot({ color = "gray", pulse = false, className = "" }) {
  return (
    <span className={`relative inline-flex h-2.5 w-2.5 ${className}`}>
      {pulse && (
        <span
          className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-40 ${colors[color]}`}
        />
      )}
      <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${colors[color]}`} />
    </span>
  );
}
