import React from "react";
import { Spinner } from "../Skeleton.jsx";

const variants = {
  primary:
    "bg-accent hover:bg-accent-2 text-white shadow-sm shadow-accent-glow",
  secondary:
    "bg-surface-2 hover:bg-surface-3 text-text border border-border",
  danger:
    "bg-rose/10 hover:bg-rose/20 text-rose border border-rose/30",
  ghost:
    "bg-transparent hover:bg-surface-2 text-text-2 hover:text-text",
};

const sizes = {
  sm: "px-3 py-1.5 text-xs rounded-sm gap-1.5",
  md: "px-4 py-2 text-sm rounded-md gap-2",
  lg: "px-5 py-2.5 text-sm rounded-md gap-2",
};

export default function Button({
  variant = "primary",
  size = "md",
  loading = false,
  disabled = false,
  children,
  className = "",
  ...props
}) {
  return (
    <button
      disabled={loading || disabled}
      className={`inline-flex items-center justify-center font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50 disabled:opacity-50 disabled:pointer-events-none ${variants[variant]} ${sizes[size]} ${className}`}
      {...props}
    >
      {loading && <Spinner size="sm" />}
      {children}
    </button>
  );
}
