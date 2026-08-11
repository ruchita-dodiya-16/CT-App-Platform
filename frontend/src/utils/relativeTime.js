/**
 * Parse a server datetime string as UTC so relative time is correct in any timezone.
 * If the string has no timezone (Z or ±offset), treat it as UTC.
 */
function parseAsUTC(value) {
  if (value == null) return null;
  if (typeof value !== 'string') {
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  const s = value.trim();
  if (!s) return null;
  // If no trailing Z and no timezone offset (+/-), assume UTC
  const hasTimezone = /[Zz]$|[+-]\d{2}:?\d{2}$/.test(s);
  const toParse = hasTimezone ? s : s.replace(/\s*$/, '') + 'Z';
  const d = new Date(toParse);
  return Number.isNaN(d.getTime()) ? null : d;
}

/**
 * Format a date as relative time from now (e.g. "2 minutes ago", "2 mins ago").
 * Uses UTC parsing so server GMT times display correctly for all users.
 * @param {string|Date} value - ISO date string or Date
 * @param {{ short: boolean }} options - short: use "mins" instead of "minutes"
 * @returns {string}
 */
export function formatRelativeTime(value, options = {}) {
  const d = parseAsUTC(value);
  if (!d) return '';
  const elapsedMs = Date.now() - d.getTime();
  const short = options.short === true;

  if (elapsedMs < 0) return 'Just now'; // clock skew
  const sec = Math.floor(elapsedMs / 1000);
  if (sec < 45) return 'Just now';
  if (sec < 60) return `${sec} seconds ago`;

  const mins = Math.floor(sec / 60);
  if (mins < 60) {
    const label = short ? 'min' : 'minute';
    return `${mins} ${label}${mins === 1 ? '' : 's'} ago`;
  }

  const hours = Math.floor(mins / 60);
  if (hours < 24) {
    const label = short ? 'hr' : 'hour';
    return `${hours} ${label}${hours === 1 ? '' : 's'} ago`;
  }

  const days = Math.floor(hours / 24);
  const label = short ? 'day' : 'day';
  return `${days} ${label}${days === 1 ? '' : 's'} ago`;
}
