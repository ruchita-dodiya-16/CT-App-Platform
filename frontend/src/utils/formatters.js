/**
 * Shared number formatting utilities for metric widgets.
 *
 * All formatters are null-safe and never return "NaN%", "Infinity%", or "undefined".
 */

/**
 * Format a USD currency value.
 * $1,234.56 for large amounts, $12.34 for small.
 */
export function fmtCurrency(value, opts = {}) {
  const n = Number(value);
  if (!isFinite(n)) return '$0.00';
  return n.toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: opts.decimals ?? 2,
    maximumFractionDigits: opts.decimals ?? 2,
    ...opts,
  });
}

/**
 * Format a percentage (0–100 scale).
 * Always shows 1 decimal place, never NaN% or Infinity%.
 */
export function fmtPct(value, { decimals = 1 } = {}) {
  const n = Number(value);
  if (!isFinite(n)) return '0.0%';
  return `${n.toFixed(decimals)}%`;
}

/**
 * Format a raw fraction (0.0–1.0) as a percentage.
 */
export function fmtRatio(value, opts) {
  const n = Number(value);
  if (!isFinite(n)) return '0.0%';
  return fmtPct(n * 100, opts);
}

/**
 * Normalize readiness scores to the canonical 0-100 contract.
 *
 * The backend contract is 0-100. Values in the 0-1 range are treated as
 * legacy payloads and converted defensively so older Brain rows still render
 * correctly.
 */
export function normalizeReadinessScore(value) {
  const n = Number(value);
  if (!isFinite(n)) return 0;
  const score = n > 0 && n <= 1 ? n * 100 : n;
  return Math.max(0, Math.min(100, score));
}

export function fmtReadinessScore(value) {
  if (value === null || value === undefined || !isFinite(Number(value))) {
    return "—";
  }
  return String(Math.round(normalizeReadinessScore(value)));
}

/**
 * Format hours into human-readable duration.
 * < 1h  → "45m"
 * < 24h → "4.2h"
 * ≥ 24h → "2.1 days"
 */
export function fmtHours(value) {
  const h = Number(value);
  if (!isFinite(h) || h === 0) return '0h';
  if (h < 1) return `${Math.round(h * 60)}m`;
  if (h < 24) return `${h.toFixed(1)}h`;
  return `${(h / 24).toFixed(1)} days`;
}

/**
 * Format an integer count with comma separators.
 */
export function fmtCount(value) {
  const n = Number(value);
  if (!isFinite(n)) return '0';
  return Math.round(n).toLocaleString('en-US');
}

/**
 * Compute trend direction from two values.
 * Returns: 'up' | 'down' | 'flat'
 */
export function trendDir(current, previous, { higherIsBetter = true, threshold = 0.02 } = {}) {
  const c = Number(current);
  const p = Number(previous);
  if (!isFinite(c) || !isFinite(p) || p === 0) return 'flat';
  const delta = (c - p) / Math.abs(p);
  if (Math.abs(delta) < threshold) return 'flat';
  const isUp = delta > 0;
  if (higherIsBetter) return isUp ? 'up' : 'down';
  return isUp ? 'down' : 'up';
}

/**
 * Format a trend arrow with percentage change.
 * Returns { arrow, label, color } for rendering.
 */
export function trendInfo(current, previous, { higherIsBetter = true } = {}) {
  const dir = trendDir(current, previous, { higherIsBetter });
  const p = Number(previous);
  const c = Number(current);
  const pctStr = p !== 0 && isFinite(p)
    ? `${Math.abs(((c - p) / Math.abs(p)) * 100).toFixed(1)}%`
    : null;

  return {
    dir,
    pctStr,
    color: dir === 'up' ? 'text-emerald-400' : dir === 'down' ? 'text-red-400' : 'text-text-3',
    arrow: dir === 'up' ? '↑' : dir === 'down' ? '↓' : '→',
    label: pctStr ? `${dir === 'up' ? '↑' : dir === 'down' ? '↓' : '→'} ${pctStr}` : '—',
  };
}
