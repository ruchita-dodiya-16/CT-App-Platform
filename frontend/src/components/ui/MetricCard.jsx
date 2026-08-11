import React from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, TrendingUp, TrendingDown, Minus } from "lucide-react";
import { Spinner } from "../Skeleton.jsx";

/**
 * Reusable metric card — extracted from DashboardPage and extended with
 * optional delta, subtitle, and danger/warning state props.
 *
 * @param {{
 *   icon: React.ComponentType,
 *   label: string,
 *   value: React.ReactNode,
 *   loading?: boolean,
 *   color?: string,
 *   to?: string,
 *   onClick?: () => void,
 *   delta?: number,
 *   deltaLabel?: string,
 *   subtitle?: string,
 *   danger?: boolean,
 *   warning?: boolean,
 * }} props
 */
export function MetricCard({
  icon: Icon,
  label,
  value,
  loading = false,
  color = "bg-surface-2 text-text-2",
  to,
  onClick,
  delta,
  deltaLabel,
  subtitle,
  danger = false,
  warning = false,
}) {
  const nav = useNavigate();

  const handleClick = () => {
    if (onClick) { onClick(); return; }
    if (to) nav(to);
  };

  const isClickable = !!(to || onClick);
  const borderClass = danger
    ? "border-rose/40 hover:border-rose/60"
    : warning
    ? "border-amber/40 hover:border-amber/60"
    : "hover:border-border-hover";

  return (
    <button
      onClick={handleClick}
      disabled={!isClickable}
      className={`group flex flex-col rounded-md border border-border bg-surface p-5 text-left transition-colors ${borderClass} disabled:cursor-default`}
    >
      <div className="flex items-center justify-between">
        <div className={`flex h-9 w-9 items-center justify-center rounded-md ${color}`}>
          <Icon size={18} />
        </div>
        {isClickable && (
          <ArrowRight
            size={14}
            className="text-text-3 opacity-0 transition-opacity group-hover:opacity-100"
          />
        )}
      </div>

      <div className="mt-4 text-2xl font-bold text-text">
        {loading ? <Spinner size="sm" /> : value}
      </div>

      <div className="mt-1 text-xs text-text-2">{label}</div>

      {(delta !== undefined || subtitle) && (
        <div className="mt-2 flex items-center gap-1.5">
          {delta !== undefined && <DeltaChip delta={delta} label={deltaLabel} />}
          {subtitle && <span className="text-xs text-text-3">{subtitle}</span>}
        </div>
      )}
    </button>
  );
}

/**
 * Inline delta indicator for MetricCard.
 * Positive delta = worsening (risk increased) when `invert` is false.
 *
 * @param {{ delta: number, label?: string, invert?: boolean }} props
 */
export function DeltaChip({ delta, label, invert = false }) {
  if (delta === undefined || delta === null) return null;
  const isPositive = delta > 0;
  const isBad = invert ? !isPositive : isPositive;
  const isZero = delta === 0;

  const colorClass = isZero
    ? "text-text-3"
    : isBad
    ? "text-rose"
    : "text-emerald";

  const Icon = isZero ? Minus : isBad ? TrendingUp : TrendingDown;
  const sign = isPositive ? "+" : "";

  return (
    <span className={`inline-flex items-center gap-0.5 text-xs font-medium ${colorClass}`}>
      <Icon size={11} />
      {sign}{delta}{label || ""}
    </span>
  );
}

export default MetricCard;
