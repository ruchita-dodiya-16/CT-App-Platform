/**
 * PeriodContext — two-layer context for the metrics dashboard.
 *
 * Layer 1: PeriodValueContext  { periodDays }
 *   — stable; only changes when the user clicks the period selector.
 *   — consumed by: WidgetCard (to merge period into settings), AIImpactBanner
 *
 * Layer 2: RefreshContext  { refreshTick }
 *   — volatile; increments on every auto-refresh interval tick.
 *   — consumed ONLY by useMetricsData to trigger silent background re-fetches.
 *   — WidgetCard does NOT subscribe here → zero skeleton flashes on refresh.
 *
 * The auto-refresh timer lives inside PeriodProvider so the page component
 * does NOT need to hold refreshTick state, preventing full page re-renders.
 */

import React, { createContext, useContext, useState, useEffect } from 'react';

const PeriodValueContext = createContext({ periodDays: 30 });
const RefreshContext = createContext({ refreshTick: 0 });

/**
 * PeriodProvider
 * @param {number} periodDays  - currently selected period (7 | 30 | 90)
 * @param {number} refreshInterval - auto-refresh in seconds (0 = off)
 */
export function PeriodProvider({ periodDays, refreshInterval = 0, children }) {
  const [refreshTick, setRefreshTick] = useState(0);

  useEffect(() => {
    if (refreshInterval <= 0) return;
    const id = setInterval(() => setRefreshTick((t) => t + 1), refreshInterval * 1000);
    return () => clearInterval(id);
  }, [refreshInterval]);

  return (
    <PeriodValueContext.Provider value={{ periodDays }}>
      <RefreshContext.Provider value={{ refreshTick }}>
        {children}
      </RefreshContext.Provider>
    </PeriodValueContext.Provider>
  );
}

/** Read period days only. Does NOT re-render on refresh ticks. */
// eslint-disable-next-line react-refresh/only-export-components
export function usePeriod() {
  return useContext(PeriodValueContext);
}

/** Read the refresh tick. Consumers re-render on every tick. */
// eslint-disable-next-line react-refresh/only-export-components
export function useRefreshTick() {
  return useContext(RefreshContext).refreshTick;
}
