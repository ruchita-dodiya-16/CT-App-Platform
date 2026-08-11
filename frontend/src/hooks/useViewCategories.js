/**
 * useViewCategories — manage dynamic dashboard view tabs.
 *
 * Fetches org-scoped and personal views from the backend. Handles create,
 * update, and delete operations. Persists the active view ID in localStorage
 * so the user's last-opened tab is remembered across page loads.
 *
 * localStorage key: metrics_active_view_id
 */

import { useState, useEffect, useCallback } from 'react';
import { metricsAPI } from '../services/api';

const LS_ACTIVE_VIEW_KEY = 'metrics_active_view_id';

export function useViewCategories() {
  const [orgViews, setOrgViews] = useState([]);
  const [personalViews, setPersonalViews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [activeViewId, setActiveViewIdState] = useState(() => {
    const stored = localStorage.getItem(LS_ACTIVE_VIEW_KEY);
    return stored ? parseInt(stored, 10) : null;
  });

  // ── Fetch views ──────────────────────────────────────────────────
  const fetchViews = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await metricsAPI.getViews();
      const org = data?.org_views || [];
      const personal = data?.personal_views || [];
      setOrgViews(org);
      setPersonalViews(personal);

      // If active view is no longer visible, default to first available
      const allViews = [...org, ...personal];
      if (allViews.length > 0) {
        const stored = localStorage.getItem(LS_ACTIVE_VIEW_KEY);
        const storedId = stored ? parseInt(stored, 10) : null;
        const stillVisible = storedId && allViews.some((v) => v.id === storedId);
        if (!stillVisible) {
          const firstId = allViews[0].id;
          localStorage.setItem(LS_ACTIVE_VIEW_KEY, String(firstId));
          setActiveViewIdState(firstId);
        }
      }
    } catch (err) {
      setError(err?.message || 'Failed to load dashboard views');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchViews();
  }, [fetchViews]);

  // ── Active view ──────────────────────────────────────────────────
  const setActiveViewId = useCallback((id) => {
    localStorage.setItem(LS_ACTIVE_VIEW_KEY, String(id));
    setActiveViewIdState(id);
  }, []);

  const allViews = [...orgViews, ...personalViews];
  const activeView = allViews.find((v) => v.id === activeViewId) || allViews[0] || null;
  const activeDashboardKey = activeView ? activeView.dashboard_key : 'engineering_metrics';

  // ── CRUD ─────────────────────────────────────────────────────────
  const createView = useCallback(
    async (body) => {
      const created = await metricsAPI.createView(body);
      await fetchViews();
      setActiveViewId(created.id);
      return created;
    },
    [fetchViews, setActiveViewId]
  );

  const updateView = useCallback(
    async (id, body) => {
      const updated = await metricsAPI.updateView(id, body);
      await fetchViews();
      return updated;
    },
    [fetchViews]
  );

  const deleteView = useCallback(
    async (id) => {
      await metricsAPI.deleteView(id);
      // If we deleted the active view, switch to the first remaining
      if (id === activeViewId) {
        const remaining = allViews.filter((v) => v.id !== id);
        if (remaining.length > 0) {
          setActiveViewId(remaining[0].id);
        }
      }
      await fetchViews();
    },
    [activeViewId, allViews, fetchViews, setActiveViewId]
  );

  return {
    orgViews,
    personalViews,
    allViews,
    loading,
    error,
    activeViewId,
    activeView,
    activeDashboardKey,
    setActiveViewId,
    createView,
    updateView,
    deleteView,
    refetch: fetchViews,
  };
}
