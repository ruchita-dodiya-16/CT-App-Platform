/**
 * WidgetCard — renders a single metric widget inside a card shell.
 *
 * In edit mode, shows drag handle, remove, width resize, height resize handle
 * (drag bottom edge), settings gear (only when widget has configurable fields),
 * visibility eye, and info icon.
 * In view mode shows info icon and optional detail-route chevron.
 */

import React, { useState, useRef, useCallback, useEffect, useMemo } from 'react';
import ReactDOM from 'react-dom';
import PropTypes from 'prop-types';
import { useSortable } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { usePeriod } from '../../contexts/PeriodContext';
import {
  GripVertical,
  X,
  Maximize2,
  Minimize2,
  ChevronRight,
  Settings,
  Info,
  Eye,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { getWidget } from './widgets/index';
import { WidgetError, WidgetErrorBoundary } from './widgets/WidgetBase';
import WidgetInfoPopover from './WidgetInfoPopover';
import WidgetSettingsPopover from './WidgetSettingsPopover';
import VisibilityPopover from './VisibilityPopover';

// Width size classes — maps to Tailwind col-span
const SIZE_CLASSES = {
  small: 'col-span-1',
  medium: 'col-span-2',
  large: 'col-span-3',
  full: 'col-span-4',
};

// Height size map — min-height values in px (used for snap detection)
const HEIGHT_PX = {
  short: 150,
  default: 220,
  tall: 320,
  auto: 450,
};

export const HEIGHT_ORDER = ['short', 'default', 'tall', 'auto'];

// Widgets that should allow vertical scroll (e.g., long lists)
const OVERFLOW_SCROLL_TYPES = new Set([
  'waste_report',
  'pr_lineage_chain',
  'provenance_pr_receipt',
  'pr_governance_score',
]);

// Widgets that expose the settings gear (optional configuration)
const CONFIGURABLE_WIDGET_TYPES = new Set([
  'developer_spotlight',
  'team_summary',
  'pr_lineage_chain',
  'spend_breakdown',
  'waste_pattern_card',
]);

// Detail routes navigable from view mode
const DETAIL_ROUTES = {
  developer_spotlight: (s) => s.user_id ? `/metrics/developer/${s.user_id}` : null,
  team_summary: (s) => s.group_id ? `/metrics/team/${s.group_id}` : null,
};

export default function WidgetCard({
  widget,
  editMode = false,
  onRemove,
  onResize,
  onResizeHeight,
  onUpdateSettings,
  onUpdateVisibility,
  catalogInfo,
}) {
  const { id, type, title, size = 'medium', height = 'default', settings = {}, visibility } = widget;
  const { periodDays } = usePeriod();
  // Memoize so the widget component receives a stable reference when neither
  // the period nor the widget-specific settings have actually changed.
  // This prevents unnecessary re-renders of widget children when unrelated
  // state (e.g. popover open/close) changes in WidgetCard.
  const effectiveSettings = useMemo(
    () => ({ ...settings, period_days: periodDays || settings.period_days || 30 }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [JSON.stringify(settings), periodDays]
  );
  const navigate = useNavigate();
  const [infoOpen, setInfoOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [visibilityOpen, setVisibilityOpen] = useState(false);
  const [popoverPos, setPopoverPos] = useState(null);

  const cardRef = useRef(null);
  const infoBtnRef = useRef(null);
  const settingsBtnRef = useRef(null);
  const visibilityBtnRef = useRef(null);

  function computePopoverPos(btnRef) {
    if (!btnRef?.current) return null;
    const rect = btnRef.current.getBoundingClientRect();
    const openUp = rect.top > window.innerHeight * 0.55;
    return {
      top: openUp ? undefined : rect.bottom + 4,
      bottom: openUp ? (window.innerHeight - rect.top + 4) : undefined,
      right: window.innerWidth - rect.right,
    };
  }

  useEffect(() => {
    if (!infoOpen && !settingsOpen && !visibilityOpen) return;
    function handleClick(e) {
      if (cardRef.current && !cardRef.current.contains(e.target)) {
        const portal = e.target.closest('[data-widget-popover]');
        if (!portal) {
          setInfoOpen(false);
          setSettingsOpen(false);
          setVisibilityOpen(false);
        }
      }
    }
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, [infoOpen, settingsOpen, visibilityOpen]);

  // Drag-to-resize height
  const resizingRef = useRef(false);
  const startYRef = useRef(0);
  const startHeightRef = useRef(0);
  const contentRef = useRef(null);

  const handleResizeMouseDown = useCallback((e) => {
    e.preventDefault();
    e.stopPropagation();
    resizingRef.current = true;
    startYRef.current = e.clientY;
    startHeightRef.current = contentRef.current?.offsetHeight || HEIGHT_PX[height] || HEIGHT_PX.default;

    function onMouseMove(e) {
      if (!resizingRef.current) return;
      const delta = e.clientY - startYRef.current;
      const newH = Math.max(100, startHeightRef.current + delta);
      if (contentRef.current) {
        contentRef.current.style.minHeight = `${newH}px`;
      }
    }

    function onMouseUp(e) {
      resizingRef.current = false;
      document.removeEventListener('mousemove', onMouseMove);
      document.removeEventListener('mouseup', onMouseUp);

      const finalH = contentRef.current?.offsetHeight || startHeightRef.current;
      // Reset inline style — the saved height tier will take over
      if (contentRef.current) contentRef.current.style.minHeight = '';

      // Snap to nearest tier
      let best = 'default';
      let bestDiff = Infinity;
      HEIGHT_ORDER.forEach((tier) => {
        const diff = Math.abs(HEIGHT_PX[tier] - finalH);
        if (diff < bestDiff) { bestDiff = diff; best = tier; }
      });
      onResizeHeight?.(id, 'set', best);
    }

    document.addEventListener('mousemove', onMouseMove);
    document.addEventListener('mouseup', onMouseUp);
  }, [height, id, onResizeHeight]);

  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id, disabled: !editMode });

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.5 : 1,
    zIndex: isDragging ? 50 : 'auto',
  };

  const minHeight = HEIGHT_PX[height] || HEIGHT_PX.default;
  const WidgetComponent = getWidget(type);
  const detailRoute = DETAIL_ROUTES[type]?.(settings);
  const allowScroll = OVERFLOW_SCROLL_TYPES.has(type);
  const hasSettings = CONFIGURABLE_WIDGET_TYPES.has(type);

  // Memoize the widget element so React skips re-rendering it when only the
  // card's local UI state (popovers, drag, resize) changes. The widget will
  // still re-render naturally when its own useMetricsData state updates.
  const widgetElement = useMemo(
    () =>
      WidgetComponent ? (
        <WidgetComponent settings={effectiveSettings} />
      ) : (
        <WidgetError message={`Unknown widget type: ${type}`} />
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [WidgetComponent, effectiveSettings]
  );

  return (
    <div
      ref={(el) => { setNodeRef(el); cardRef.current = el; }}
      style={style}
      className={`${SIZE_CLASSES[size] || SIZE_CLASSES.medium} bg-card border border-border rounded-xl flex flex-col transition-shadow hover:shadow-md relative`}
    >
      {/* Card header — rendered outside overflow context so popovers aren't clipped */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-card rounded-t-xl shrink-0">
        {editMode && (
          <button
            {...attributes}
            {...listeners}
            className="cursor-grab active:cursor-grabbing text-text-3 hover:text-text mr-1 shrink-0"
            aria-label="drag"
          >
            <GripVertical className="h-3.5 w-3.5" />
          </button>
        )}

        <span className="text-xs font-semibold text-text truncate flex-1 min-w-0">{title}</span>

        <div className="flex items-center gap-0.5 ml-1 shrink-0">
          {/* Info icon — always visible when catalog info exists */}
          {catalogInfo && (
            <>
              <button
                ref={infoBtnRef}
                onClick={(e) => {
                  e.stopPropagation();
                  setPopoverPos(computePopoverPos(infoBtnRef));
                  setInfoOpen((v) => !v);
                  setSettingsOpen(false);
                  setVisibilityOpen(false);
                }}
                title="Widget information"
                className="p-0.5 text-text-3 hover:text-accent-2 rounded transition-colors"
              >
                <Info className="h-3 w-3" />
              </button>
              {infoOpen && popoverPos && ReactDOM.createPortal(
                <div data-widget-popover style={{ position: 'fixed', ...popoverPos, zIndex: 9999 }}>
                  <WidgetInfoPopover info={catalogInfo} title={title} onClose={() => setInfoOpen(false)} />
                </div>,
                document.body
              )}
            </>
          )}

          {editMode && (
            <>
              {/* Settings gear — only for widgets that have configurable fields */}
              {hasSettings && (
                <>
                  <button
                    ref={settingsBtnRef}
                    onClick={(e) => {
                      e.stopPropagation();
                      setPopoverPos(computePopoverPos(settingsBtnRef));
                      setSettingsOpen((v) => !v);
                      setInfoOpen(false);
                      setVisibilityOpen(false);
                    }}
                    title="Widget settings"
                    className="p-0.5 text-text-3 hover:text-text rounded transition-colors"
                  >
                    <Settings className="h-3 w-3" />
                  </button>
                  {settingsOpen && popoverPos && ReactDOM.createPortal(
                    <div data-widget-popover style={{ position: 'fixed', ...popoverPos, zIndex: 9999 }}>
                      <WidgetSettingsPopover
                        widget={widget}
                        onSave={(newSettings) => { onUpdateSettings?.(id, newSettings); setSettingsOpen(false); }}
                        onClose={() => setSettingsOpen(false)}
                      />
                    </div>,
                    document.body
                  )}
                </>
              )}

              {/* Visibility */}
              <button
                ref={visibilityBtnRef}
                onClick={(e) => {
                  e.stopPropagation();
                  setPopoverPos(computePopoverPos(visibilityBtnRef));
                  setVisibilityOpen((v) => !v);
                  setInfoOpen(false);
                  setSettingsOpen(false);
                }}
                title={visibility?.mode === 'all' ? 'Visible to all' : `Visibility: ${visibility?.mode}`}
                className={`p-0.5 rounded transition-colors ${
                  visibility?.mode && visibility.mode !== 'all'
                    ? 'text-amber-400 hover:text-amber-300'
                    : 'text-text-3 hover:text-text'
                }`}
              >
                <Eye className="h-3 w-3" />
              </button>
              {visibilityOpen && popoverPos && ReactDOM.createPortal(
                <div data-widget-popover style={{ position: 'fixed', ...popoverPos, zIndex: 9999 }}>
                  <VisibilityPopover
                    visibility={visibility}
                    label={title}
                    onSave={(v) => { onUpdateVisibility?.(id, v); setVisibilityOpen(false); }}
                    onClose={() => setVisibilityOpen(false)}
                  />
                </div>,
                document.body
              )}

              {/* Width controls */}
              <button
                onClick={() => onResize?.(id, 'shrink')}
                title="Reduce width"
                className="p-0.5 text-text-3 hover:text-text rounded transition-colors"
              >
                <Minimize2 className="h-3 w-3" />
              </button>
              <button
                onClick={() => onResize?.(id, 'grow')}
                title="Increase width"
                className="p-0.5 text-text-3 hover:text-text rounded transition-colors"
              >
                <Maximize2 className="h-3 w-3" />
              </button>

              {/* Remove */}
              <button
                onClick={() => onRemove?.(id)}
                title="Remove widget"
                className="p-0.5 text-text-3 hover:text-red-400 rounded transition-colors"
              >
                <X className="h-3 w-3" />
              </button>
            </>
          )}

          {!editMode && detailRoute && (
            <button
              onClick={() => navigate(detailRoute)}
              title="View details"
              className="p-0.5 text-text-3 hover:text-accent-2 rounded transition-colors"
            >
              <ChevronRight className="h-3 w-3" />
            </button>
          )}
        </div>
      </div>

      {/* Widget content */}
      <div
        ref={contentRef}
        className={`flex-1 min-h-0 rounded-b-xl ${allowScroll ? 'overflow-auto' : 'overflow-visible'}`}
        style={{ minHeight: `${minHeight}px` }}
      >
        <WidgetErrorBoundary>
          {widgetElement}
        </WidgetErrorBoundary>
      </div>

      {/* Drag-to-resize handle (edit mode only) */}
      {editMode && (
        <div
          onMouseDown={handleResizeMouseDown}
          className="absolute bottom-0 left-1/2 -translate-x-1/2 w-12 h-2 flex items-center justify-center cursor-ns-resize group"
          title="Drag to resize height"
        >
          <div className="w-8 h-1 rounded-full bg-border group-hover:bg-accent-2 transition-colors" />
        </div>
      )}
    </div>
  );
}

WidgetCard.propTypes = {
  widget: PropTypes.shape({
    id: PropTypes.string.isRequired,
    type: PropTypes.string.isRequired,
    title: PropTypes.string,
    size: PropTypes.string,
    height: PropTypes.string,
    settings: PropTypes.object,
    visibility: PropTypes.object,
  }).isRequired,
  editMode: PropTypes.bool,
  onRemove: PropTypes.func,
  onResize: PropTypes.func,
  onResizeHeight: PropTypes.func,
  onUpdateSettings: PropTypes.func,
  onUpdateVisibility: PropTypes.func,
  catalogInfo: PropTypes.object,
};
