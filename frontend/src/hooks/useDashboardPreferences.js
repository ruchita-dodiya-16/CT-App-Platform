/**
 * useDashboardPreferences — load, save, and reset per-user dashboard layout.
 *
 * Wraps /v1/metrics/dashboard/preferences with auto-save debouncing (1 s).
 *
 * Copy-on-write semantics: if the backend returns source='template' (meaning
 * no personal prefs exist yet and the view has a template seed), the layout
 * is shown read-only until the user makes an edit, at which point
 * savePreferences() creates a personal copy automatically.
 *
 * localStorage key: metrics_active_view_id (managed by useViewCategories)
 */

import { useState, useEffect, useCallback, useRef } from 'react';
import { metricsAPI } from '../services/api';

const DEBOUNCE_MS = 1000;

export function useDashboardPreferences(dashboardKey = 'engineering_metrics') {
  const [preferences, setPreferences] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const saveTimerRef = useRef(null);

  // Load preferences whenever dashboardKey changes
  useEffect(() => {
    if (!dashboardKey) return;
    let cancelled = false;
    setLoading(true);
    setPreferences(null);
    metricsAPI
      .getPreferences(dashboardKey)
      .then((data) => {
        if (!cancelled) setPreferences(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err?.message || 'Failed to load preferences');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dashboardKey]);

  // Debounced auto-save (copy-on-write: always saves as personal prefs)
  const savePreferences = useCallback(
    (updates) => {
      const merged = { ...preferences, ...updates, dashboard_key: dashboardKey };
      setPreferences(merged);

      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      saveTimerRef.current = setTimeout(async () => {
        setSaving(true);
        try {
          const saved = await metricsAPI.savePreferences(merged);
          setPreferences(saved);
        } catch (err) {
          setError(err?.message || 'Failed to save preferences');
        } finally {
          setSaving(false);
        }
      }, DEBOUNCE_MS);
    },
    [preferences, dashboardKey]
  );

  // Immediate save (used on "Done" button)
  const flushSave = useCallback(async () => {
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    if (!preferences) return;
    setSaving(true);
    try {
      const saved = await metricsAPI.savePreferences(preferences);
      setPreferences(saved);
    } catch (err) {
      setError(err?.message || 'Failed to save preferences');
    } finally {
      setSaving(false);
    }
  }, [preferences]);

  // Reset to template defaults (replaces old persona-based reset)
  const resetToDefaults = useCallback(
    async (templateKey = 'engineering') => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
      setLoading(true);
      try {
        const defaults = await metricsAPI.resetPreferences(dashboardKey, templateKey);
        setPreferences(defaults);
      } catch (err) {
        setError(err?.message || 'Failed to reset preferences');
      } finally {
        setLoading(false);
      }
    },
    [dashboardKey]
  );

  return {
    preferences,
    loading,
    error,
    saving,
    savePreferences,
    flushSave,
    resetToDefaults,
  };
}
