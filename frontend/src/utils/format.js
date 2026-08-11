/**
 * format.js — shared formatting helpers for governance + compliance widgets.
 *
 * These are deliberately small re-exports of the underlying utilities so the
 * dashboard surface has one stable import path. Widgets should *not* inline
 * hash truncation, relative-time math, or framework casing — call into here.
 */

export {
  prettyFramework,
  shortHash,
  parseServerDate,
  formatDateTime,
  formatRelative as formatRelativeTime,
} from './audit';
