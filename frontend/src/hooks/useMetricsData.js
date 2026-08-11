/**
 * useMetricsData — fetch and cache metrics data for widget components.
 *
 * Behaviour:
 *  - SWR (stale-while-revalidate): returns cached data immediately on first
 *    render, then revalidates in the background. No loading flash for cached keys.
 *  - Silent refresh: auto-refresh ticks (from RefreshContext) NEVER show the
 *    loading skeleton. Data updates in-place when the response arrives.
 *  - Period changes: shows loading skeleton only when no cached data exists for
 *    the new period key. If the user switches back to a previously loaded period,
 *    cached data is shown instantly while a fresh fetch runs silently.
 *  - Request dedup: concurrent calls with the same cacheKey share one in-flight
 *    request via the module-level _inFlight map.
 *  - All callers of the same endpoint + params share the cached result, so a
 *    dashboard with 8 widgets calling `getEngineering` triggers only one HTTP
 *    request per refresh cycle.
 */

import { useState, useEffect, useCallback, useRef, startTransition } from 'react';
import { metricsAPI } from '../services/api';
import { usePeriod, useRefreshTick } from '../contexts/PeriodContext';

// ── Module-level caches (persist for the browser session) ──────────────────
/** In-flight promise dedup: same key → same promise. */
const _inFlight = new Map();

/** SWR result cache: key → { data, ts }. */
const _resultCache = new Map();

async function _fetchWithDedup(key, fetchFn) {
  if (_inFlight.has(key)) return _inFlight.get(key);
  const promise = fetchFn().finally(() => _inFlight.delete(key));
  _inFlight.set(key, promise);
  return promise;
}

/** Imperatively invalidate cache entries (e.g. after a write operation). */
export function invalidateMetricsCache(keyPrefix) {
  if (keyPrefix) {
    for (const k of _resultCache.keys()) {
      if (k.startsWith(keyPrefix)) _resultCache.delete(k);
    }
  } else {
    _resultCache.clear();
  }
}

// ── Main hook ───────────────────────────────────────────────────────────────

/**
 * @param {string} metricType   - key in metricsAPI
 * @param {*}      params       - forwarded to the API call (primitive, array, or object)
 * @param {{ pollMs?: number, enabled?: boolean }} options
 */
export function useMetricsData(metricType, params, options = {}) {
  const { pollMs = 0, enabled = true } = options;

  // Period changes → cacheKey changes → re-fetch (possibly silent if cached)
  const { periodDays } = usePeriod(); // does NOT re-render on refresh ticks
  // Refresh tick → silent background re-fetch only
  const refreshTick = useRefreshTick();

  const cacheKey = `${metricType}:${JSON.stringify(params)}`;

  // Initialise state from cache so the very first render is non-empty if we
  // have a prior result (e.g. switching period back, or hot-reload).
  const [data, setData] = useState(() => _resultCache.get(cacheKey)?.data ?? null);
  const [loading, setLoading] = useState(enabled && !_resultCache.has(cacheKey));
  const [error, setError] = useState(null);

  const pollRef = useRef(null);

  // Track the refreshTick value at mount so that the refresh effect does not
  // fire immediately on mount (which would duplicate the primary load fetch).
  const initialTickRef = useRef(refreshTick);

  // ── fetchData ─────────────────────────────────────────────────────────────
  const fetchData = useCallback(
    async (silent = false) => {
      if (!enabled) return;

      const apiFn = metricsAPI[metricType];
      if (!apiFn) {
        if (!silent) {
          setError(`Unknown metric type: ${metricType}`);
          setLoading(false);
        }
        return;
      }

      if (!silent) {
        setLoading(true);
        setError(null);
      }

      try {
        const result = await _fetchWithDedup(cacheKey, () =>
          Array.isArray(params) ? apiFn(...params) : apiFn(params)
        );
        _resultCache.set(cacheKey, { data: result, ts: Date.now() });

        if (silent) {
          // Wrap in startTransition so React treats this as a low-priority
          // (background) update. Any in-progress user interaction — clicking a
          // PR, typing in a search box, navigating a detail view — will finish
          // first. The new data is then applied without interrupting the user
          // or resetting any local interactive state (selectedPR, focusedUserId,
          // scroll position, etc.).  Data is never skipped; React just schedules
          // it at the right moment.
          startTransition(() => setData(result));
        } else {
          setData(result);
        }
      } catch (err) {
        // On a silent background refresh, swallow errors so a transient network
        // hiccup never replaces a working view with an error screen.
        if (!silent) setError(err?.message || 'Failed to fetch metrics');
      } finally {
        if (!silent) setLoading(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [metricType, cacheKey, enabled]
  );

  // ── Primary data effect ───────────────────────────────────────────────────
  // Runs on mount and whenever cacheKey (params / period) changes.
  // If a cached result exists → show it immediately, then revalidate silently.
  // If no cache → show loading skeleton, then render when data arrives.
  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    const cached = _resultCache.get(cacheKey);
    if (cached) {
      setData(cached.data);
      setLoading(false);
      setError(null);
      fetchData(true); // background revalidation — no skeleton flash
    } else {
      fetchData(false); // first time — show skeleton
    }

    if (pollMs > 0) {
      pollRef.current = setInterval(() => fetchData(true), pollMs);
    }
    return () => {
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    };
    // fetchData identity changes when cacheKey changes, capturing period/param updates.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchData, pollMs, enabled]);

  // ── Refresh-tick effect ───────────────────────────────────────────────────
  // Fires ONLY when the auto-refresh timer ticks — always silent.
  // Skipped on mount (refreshTick === initialTickRef.current).
  useEffect(() => {
    if (refreshTick === initialTickRef.current) return;
    fetchData(true); // silent — never shows skeleton on auto-refresh
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  return { data, loading, error, refetch: () => fetchData(false) };
}

// ── Convenience hooks ────────────────────────────────────────────────────────

export function useEngineeringMetrics(params, opts) {
  return useMetricsData('getEngineering', params, opts);
}

export function useWasteReport(params, opts) {
  return useMetricsData('getWasteReport', params, opts);
}

export function useWidgetCatalog() {
  return useMetricsData('getWidgetCatalog', undefined);
}
