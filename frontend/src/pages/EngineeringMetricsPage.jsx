/**
 * EngineeringMetricsPage — primary dashboard for AI Engineering Metrics.
 *
 * Route: /dashboard (replaces the old executive dashboard as the primary nav entry)
 *
 * Features:
 * - Dynamic view category tabs (org-wide + personal) via useViewCategories
 * - Per-view widget layout persisted to backend via useDashboardPreferences
 * - Copy-on-write: editing a template-seeded view auto-creates a personal copy
 * - Period selector: 7d / 30d / 90d (stored in localStorage)
 * - Auto-refresh interval selector: off / 15s / 30s / 60s / 120s (localStorage)
 * - Customize mode with drag-and-drop grid, height+width resizing
 * - Widget manager drawer
 * - ConfirmDialog for destructive actions (replaces window.confirm)
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  RefreshCw,
  RotateCcw,
  ChevronDown,
  Check,
  ShieldOff,
} from 'lucide-react';
import MetricsDashboardGrid from '../components/metrics/MetricsDashboardGrid';
import WidgetManager from '../components/metrics/WidgetManager';
import ViewTabBar from '../components/metrics/ViewTabBar';
import AIImpactBanner from '../components/metrics/AIImpactBanner';
import { ConfirmDialog } from '../components/ui/index.js';
import { useDashboardPreferences } from '../hooks/useDashboardPreferences';
import { useViewCategories } from '../hooks/useViewCategories';
import { useAuth } from '../auth/useAuth.js';
import { metricsAPI } from '../services/api';
import { PeriodProvider } from '../contexts/PeriodContext';

// ── LocalStorage keys ────────────────────────────────────────────────────────
const LS_PERIOD_KEY = 'metrics_period';
const LS_REFRESH_KEY = 'metrics_autorefresh_interval';

// ── Period options ───────────────────────────────────────────────────────────
const PERIODS = [
  { key: '7', label: '7d', title: 'Last 7 days' },
  { key: '30', label: '30d', title: 'Last 30 days' },
  { key: '90', label: '90d', title: 'Last 90 days' },
];

// ── Auto-refresh options ─────────────────────────────────────────────────────
const REFRESH_OPTIONS = [
  { value: 0, label: 'Off' },
  { value: 15, label: '15s' },
  { value: 30, label: '30s' },
  { value: 60, label: '1m' },
  { value: 120, label: '2m' },
];

// ── AutoRefreshDropdown ──────────────────────────────────────────────────────

function AutoRefreshDropdown({ value, onChange }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const selected = REFRESH_OPTIONS.find((o) => o.value === value) || REFRESH_OPTIONS[0];
  const isActive = value > 0;

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((p) => !p)}
        title={isActive ? `Auto-refresh: every ${selected.label}` : 'Auto-refresh: off'}
        className={`flex items-center gap-1.5 rounded border px-2 py-1.5 text-xs font-medium transition-colors ${
          isActive
            ? 'border-accent bg-accent/10 text-accent-2'
            : 'border-border text-text-2 hover:text-text'
        }`}
      >
        <RefreshCw className={`h-3.5 w-3.5 ${isActive ? 'animate-spin' : ''}`} />
        <span className="hidden sm:inline">{isActive ? selected.label : 'Off'}</span>
        <ChevronDown className="h-3 w-3 opacity-60" />
      </button>

      {open && (
        <div className="absolute right-0 top-9 z-50 min-w-[120px] rounded-lg border border-border bg-surface shadow-xl">
          <div className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wide text-text-3">
            Auto-refresh
          </div>
          {REFRESH_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              onClick={() => { onChange(opt.value); setOpen(false); }}
              className="flex w-full items-center justify-between px-3 py-1.5 text-xs text-text-2 hover:bg-surface-2 hover:text-text"
            >
              {opt.label}
              {opt.value === value && <Check className="h-3 w-3 text-accent-2" />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Main page ────────────────────────────────────────────────────────────────

export default function EngineeringMetricsPage() {
  const { user } = useAuth();
  const userRole = user?.orgRole || user?.currentOrgRole || '';

  // Dynamic view categories
  const {
    orgViews,
    personalViews,
    loading: viewsLoading,
    activeViewId,
    activeDashboardKey,
    setActiveViewId,
    createView,
    updateView,
    deleteView,
  } = useViewCategories();

  // Dashboard layout preferences for the active view
  const {
    preferences,
    loading: prefsLoading,
    saving,
    savePreferences,
    flushSave,
    resetToDefaults,
  } = useDashboardPreferences(activeDashboardKey);

  // localStorage-backed UI state
  const [period, setPeriodState] = useState(() => localStorage.getItem(LS_PERIOD_KEY) || '30');
  const [refreshInterval, setRefreshIntervalState] = useState(() => {
    const stored = localStorage.getItem(LS_REFRESH_KEY);
    return stored ? parseInt(stored, 10) : 0;
  });

  const setPeriod = useCallback((val) => {
    localStorage.setItem(LS_PERIOD_KEY, val);
    setPeriodState(val);
  }, []);

  const setRefreshInterval = useCallback((val) => {
    localStorage.setItem(LS_REFRESH_KEY, String(val));
    setRefreshIntervalState(val);
  }, []);

  // Auto-refresh timer is now managed inside PeriodProvider (RefreshContext).
  // The page no longer needs a refreshTick state — eliminating full page re-renders
  // every N seconds and the skeleton flash that came with them.

  // Widget manager state
  const [widgetManagerOpen, setWidgetManagerOpen] = useState(false);
  const [widgetManagerGroupId, setWidgetManagerGroupId] = useState(null);

  // Confirm dialog state for reset
  const [confirmReset, setConfirmReset] = useState(false);
  // Header cards customize dialog — triggered from edit mode toolbar
  const [headerCustomizeOpen, setHeaderCustomizeOpen] = useState(false);

  // Templates for create-view dialog
  const [templates, setTemplates] = useState([]);
  useEffect(() => {
    metricsAPI.getTemplates().then((data) => setTemplates(data?.templates || [])).catch(() => {});
  }, []);

  // Page-level access control
  const [accessSettings, setAccessSettings] = useState(null);
  useEffect(() => {
    metricsAPI.getAccessSettings().then(setAccessSettings).catch(() => {});
  }, []);

  const hasAccess = !accessSettings || accessSettings.allowed_roles?.includes(userRole) || userRole === 'owner' || userRole === 'admin';

  if (accessSettings && !hasAccess) {
    return (
      <div className="flex min-h-64 flex-col items-center justify-center gap-4 py-20 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-surface-2">
          <ShieldOff className="h-6 w-6 text-text-3" />
        </div>
        <div>
          <p className="text-base font-semibold text-text">Access Restricted</p>
          <p className="mt-1 text-sm text-text-2">
            You don&apos;t have permission to access Engineering Metrics.
          </p>
          <p className="mt-1 text-xs text-text-3">Contact your org admin to request access.</p>
        </div>
      </div>
    );
  }

  // Handlers
  function handleOpenWidgetManager(groupId = null) {
    setWidgetManagerGroupId(groupId);
    setWidgetManagerOpen(true);
  }

  function handleAddWidget(widgetConfig) {
    const currentWidgets = preferences?.widgets_json || [];
    const currentGroups = preferences?.groups_json || [];
    let finalWidget = { ...widgetConfig };

    // If no group assigned, auto-assign to first group or create a default group
    if (!finalWidget.groupId && !finalWidget.group_id) {
      if (currentGroups.length === 0) {
        const newGroup = {
          id: `g-default-${Date.now()}`,
          title: 'My Widgets',
          order: 0,
          collapsed: false,
          visibility: { mode: 'all' },
        };
        finalWidget = { ...finalWidget, groupId: newGroup.id, group_id: newGroup.id };
        savePreferences({
          ...preferences,
          widgets_json: [...currentWidgets, finalWidget],
          groups_json: [newGroup],
        });
        return;
      }
      // Assign to first group
      const firstGroup = [...currentGroups].sort((a, b) => (a.order ?? 0) - (b.order ?? 0))[0];
      finalWidget = { ...finalWidget, groupId: firstGroup.id, group_id: firstGroup.id };
    }

    savePreferences({
      ...preferences,
      widgets_json: [...currentWidgets, finalWidget],
    });
  }

  function handleRemoveWidgetByType(widgetType) {
    const currentWidgets = preferences?.widgets_json || [];
    savePreferences({
      ...preferences,
      widgets_json: currentWidgets.filter((w) => w.type !== widgetType),
    });
  }

  function handleSave(updates) {
    savePreferences({ ...preferences, ...updates });
  }

  function handleResetConfirmed() {
    const activeView = [...orgViews, ...personalViews].find((v) => v.id === activeViewId);
    const templateKey = activeView?.template_key || 'engineering';
    resetToDefaults(templateKey);
    setConfirmReset(false);
  }

  const loading = viewsLoading || (prefsLoading && !preferences);
  const activeWidgetTypes = (preferences?.widgets_json || []).map((w) => w.type);

  if (loading) {
    return (
      <div className="flex min-h-64 items-center justify-center text-sm text-text-2">
        <RefreshCw className="mr-2 h-4 w-4 animate-spin" />
        Loading dashboard…
      </div>
    );
  }

  const periodDaysNum = parseInt(period, 10) || 30;

  return (
    <PeriodProvider periodDays={periodDaysNum} refreshInterval={refreshInterval}>
    <div className="space-y-0">
      {/* Page header */}
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3">
        <div className="flex items-center gap-2">
          {saving && (
            <span className="flex items-center gap-1 text-[10px] text-text-3">
              <RefreshCw className="h-3 w-3 animate-spin" />
              Saving…
            </span>
          )}
        </div>

        {/* Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Period selector */}
          <div className="flex items-center overflow-hidden rounded-lg border border-border">
            {PERIODS.map(({ key, label, title }) => (
              <button
                key={key}
                onClick={() => setPeriod(key)}
                title={title}
                className={`px-3 py-1.5 text-xs font-semibold transition-colors ${
                  period === key
                    ? 'bg-surface-2 text-text'
                    : 'text-text-2 hover:bg-surface-2 hover:text-text'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Auto-refresh */}
          <AutoRefreshDropdown value={refreshInterval} onChange={setRefreshInterval} />

          {/* Reset to template */}
          <button
            onClick={() => setConfirmReset(true)}
            title="Reset this view to its template defaults"
            className="flex items-center gap-1.5 rounded border border-border px-2.5 py-1.5 text-xs text-text-2 transition-colors hover:text-text"
          >
            <RotateCcw className="h-3 w-3" />
            Reset view
          </button>
        </div>
      </div>

      {/* View category tab bar */}
      <ViewTabBar
        orgViews={orgViews}
        personalViews={personalViews}
        activeViewId={activeViewId}
        onTabClick={setActiveViewId}
        onCreateView={createView}
        onUpdateView={updateView}
        onDeleteView={deleteView}
        templates={templates}
        userRole={userRole}
        loading={viewsLoading}
      />

      {/* AI Impact Banner — always visible, above the grid */}
      <AIImpactBanner
        periodDays={periodDaysNum}
        viewTemplateKey={
          [...orgViews, ...personalViews].find((v) => v.id === activeViewId)?.template_key || 'engineering'
        }
        customizeOpen={headerCustomizeOpen}
        onCustomizeClose={() => setHeaderCustomizeOpen(false)}
      />

      {/* Dashboard grid */}
      <div className="pt-2">
        <MetricsDashboardGrid
          preferences={preferences}
          onSave={handleSave}
          onOpenWidgetManager={handleOpenWidgetManager}
          onCustomizeHeader={() => setHeaderCustomizeOpen(true)}
          saving={saving}
          periodDays={periodDaysNum}
        />
      </div>

      {/* Widget Manager drawer */}
      <WidgetManager
        open={widgetManagerOpen}
        onClose={() => setWidgetManagerOpen(false)}
        onAddWidget={handleAddWidget}
        onRemoveWidget={handleRemoveWidgetByType}
        activeWidgetTypes={activeWidgetTypes}
        targetGroupId={widgetManagerGroupId}
      />

      {/* Reset confirm dialog */}
      <ConfirmDialog
        open={confirmReset}
        title="Reset to template defaults?"
        message="This will restore this view to its original template layout. Your current widget arrangement will be lost."
        confirmLabel="Reset View"
        danger
        onConfirm={handleResetConfirmed}
        onClose={() => setConfirmReset(false)}
      />
    </div>
    </PeriodProvider>
  );
}
