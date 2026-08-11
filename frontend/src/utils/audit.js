/**
 * audit.js — helpers for compliance / governance widgets.
 *
 * Everything here is small, side-effect-free, and safe to import from any
 * widget. We keep these helpers out of the widget files so the rendering
 * code stays declarative — no inline hash truncation or framework casing.
 */

import { formatRelativeTime } from './relativeTime';

const FRAMEWORK_LABELS = {
  soc2: 'SOC 2',
  soc_2: 'SOC 2',
  iso27001: 'ISO 27001',
  iso_27001: 'ISO 27001',
  eu_ai_act: 'EU AI Act',
  euaiact: 'EU AI Act',
};

/**
 * Render a friendly framework label.
 *   prettyFramework('soc2')      → 'SOC 2'
 *   prettyFramework('iso_27001') → 'ISO 27001'
 *   prettyFramework(null)        → 'SOC 2'   (sensible default for empty state)
 */
export function prettyFramework(framework) {
  if (!framework) return 'SOC 2';
  const key = String(framework).trim().toLowerCase().replace(/\s+/g, '_');
  return FRAMEWORK_LABELS[key] || framework;
}

/**
 * Truncate a long audit chain hash to its first 7 / last 6 characters.
 *   shortHash('0xabcdef1234567890') → '0xabcde…567890'
 * Returns a soft placeholder when the value is missing so the UI never
 * shows a literal "undefined" or empty pill.
 */
export function shortHash(value) {
  if (!value) return 'Not generated';
  const s = String(value);
  return s.length > 14 ? `${s.slice(0, 7)}…${s.slice(-6)}` : s;
}

/**
 * Parse a server timestamp defensively. Accepts:
 *   - ISO 8601 with or without timezone (treated as UTC when bare)
 *   - epoch seconds or milliseconds
 *   - Date instance
 * Returns ``null`` for anything unparseable (including the literal
 * "Invalid Date" that ``new Date()`` produces for garbage input).
 */
export function parseServerDate(value) {
  if (value == null || value === '') return null;
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value;
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    const ms = value > 10 ** 12 ? value : value * 1000;
    const d = new Date(ms);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return null;
    const hasTz = /[Zz]$|[+-]\d{2}:?\d{2}$/.test(trimmed);
    const d = new Date(hasTz ? trimmed : `${trimmed}Z`);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  return null;
}

/**
 * Format a server timestamp with ``Intl.DateTimeFormat``. Falls back to ``—``
 * when the input is unparseable. This is the function widgets should call
 * instead of ``new Date(value).toLocaleString()`` (which renders the dreaded
 * "Invalid Date" on bad input).
 */
export function formatDateTime(value, opts = {}) {
  const d = parseServerDate(value);
  if (!d) return '—';
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: opts.dateStyle || 'medium',
      timeStyle: opts.timeStyle || 'short',
    }).format(d);
  } catch {
    return d.toISOString();
  }
}

/**
 * Format a server timestamp as relative time (e.g. "2 hours ago"). Falls back
 * to ``Just now`` for clock-skew cases and ``—`` for unparseable input.
 */
export function formatRelative(value) {
  const d = parseServerDate(value);
  if (!d) return '—';
  return formatRelativeTime(d);
}

export { formatRelativeTime };
