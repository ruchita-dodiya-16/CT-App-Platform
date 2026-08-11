/**
 * WidgetManager — slide-out drawer for browsing and adding metric widgets.
 *
 * Features:
 * - Fetches widget catalog from /v1/metrics/dashboard/widget-catalog
 * - Groups by category with category filter chips
 * - Search / filter bar
 * - Expandable info section per widget (i icon)
 * - Inline config form for widgets that require entity settings (user_id, group_id, pr_number)
 *   before they can be added
 * - Click "+" to add to a selected group
 */

import React, { useState, useMemo } from 'react';
import PropTypes from 'prop-types';
import { X, Search, Plus, Check, Info, ChevronUp } from 'lucide-react';
import { useWidgetCatalog } from '../../hooks/useMetricsData';
import WidgetInfoPopover from './WidgetInfoPopover';

// Widgets that can have multiple instances on the same dashboard
// (they're useful for comparing different entities or PRs side by side)
const MULTI_INSTANCE_TYPES = new Set(['developer_spotlight', 'team_summary', 'pr_lineage_chain']);

function WidgetRow({ widget, added, targetGroupId, onAddWidget, onRemoveWidget }) {
  const [infoOpen, setInfoOpen] = useState(false);

  // A non-multi-instance widget already on the dashboard becomes a toggle: the
  // checkmark removes it (deselect). Previously the button was disabled, so a
  // widget could be added but never removed from the catalog.
  const isAddedSingle = added && !MULTI_INSTANCE_TYPES.has(widget.type);
  // Already-added but multi-instance: user can add another copy
  const canAddAnother = added && MULTI_INSTANCE_TYPES.has(widget.type);

  function handleAdd() {
    if (isAddedSingle) {
      onRemoveWidget?.(widget.type);
      return;
    }
    onAddWidget?.({
      id: `w-${Date.now()}-${Math.random().toString(36).slice(2, 8)}-${widget.type}`,
      type: widget.type,
      title: widget.title,
      size: widget.default_size || 'medium',
      height: 'default',
      settings: {},
      groupId: targetGroupId,
      group_id: targetGroupId,
      visibility: { mode: 'all' },
    });
  }

  return (
    <div className="border-b border-border/40 last:border-0">
      <div className="flex items-start gap-3 px-4 py-2.5 hover:bg-surface-2/50 transition-colors">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap">
            <p className="text-sm font-medium text-text leading-tight">{widget.title}</p>
            <span className="shrink-0 rounded-full bg-surface-2 px-1.5 py-0.5 text-[9px] text-text-3 border border-border">
              {widget.category}
            </span>
            {isAddedSingle && (
              <span className="shrink-0 rounded-full bg-emerald/10 px-1.5 py-0.5 text-[9px] text-emerald border border-emerald/20">
                on dashboard
              </span>
            )}
            {canAddAnother && (
              <span className="shrink-0 rounded-full bg-emerald/10 px-1.5 py-0.5 text-[9px] text-emerald border border-emerald/20">
                on dashboard
              </span>
            )}
          </div>
          <p className="text-xs text-text-2 mt-0.5 leading-relaxed">{widget.description}</p>

          {/* Info section (inline expandable) */}
          {infoOpen && widget.info && (
            <WidgetInfoPopover
              info={widget.info}
              title={widget.title}
              onClose={() => setInfoOpen(false)}
              inline
            />
          )}

          {/* Size tags */}
          <div className="mt-1.5 flex items-center gap-1">
            {widget.sizes?.map((s) => (
              <span key={s} className="px-1.5 py-0.5 rounded text-[9px] bg-surface-2 text-text-3 border border-border">
                {s}
              </span>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0 mt-0.5">
          {/* Info toggle */}
          {widget.info && (
            <button
              onClick={() => setInfoOpen((v) => !v)}
              title={infoOpen ? 'Hide info' : 'Show info'}
              className="p-1 text-text-3 hover:text-accent-2 rounded transition-colors"
            >
              {infoOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <Info className="h-3.5 w-3.5" />}
            </button>
          )}

          {/* Add / remove toggle button */}
          <button
            onClick={handleAdd}
            className={`group/btn p-1.5 rounded transition-colors border ${
              isAddedSingle
                ? 'text-emerald bg-emerald/10 border-emerald/20 hover:text-rose hover:bg-rose/10 hover:border-rose/20'
                : 'text-text-2 hover:text-accent-2 hover:bg-accent/10 border-border'
            }`}
            aria-label={isAddedSingle ? 'remove widget' : 'add widget'}
            title={
              isAddedSingle
                ? 'Remove from dashboard'
                : canAddAnother
                ? 'Add another instance'
                : 'Add to dashboard'
            }
          >
            {isAddedSingle ? (
              <>
                <Check className="h-3.5 w-3.5 group-hover/btn:hidden" />
                <X className="h-3.5 w-3.5 hidden group-hover/btn:block" />
              </>
            ) : (
              <Plus className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

export default function WidgetManager({
  open = false,
  onClose,
  onAddWidget,
  onRemoveWidget,
  activeWidgetTypes = [],
  targetGroupId,
}) {
  const { data: catalogData, loading } = useWidgetCatalog();
  const [search, setSearch] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('All');

  const widgets = catalogData?.widgets || [];

  const categories = useMemo(() => {
    const cats = new Set(widgets.map((w) => w.category));
    return ['All', ...Array.from(cats)];
  }, [widgets]);

  const filtered = useMemo(() => {
    return widgets.filter((w) => {
      const matchesSearch =
        !search ||
        w.title.toLowerCase().includes(search.toLowerCase()) ||
        w.description.toLowerCase().includes(search.toLowerCase());
      const matchesCat = selectedCategory === 'All' || w.category === selectedCategory;
      return matchesSearch && matchesCat;
    });
  }, [widgets, search, selectedCategory]);

  const grouped = useMemo(() => {
    const map = {};
    filtered.forEach((w) => {
      if (!map[w.category]) map[w.category] = [];
      map[w.category].push(w);
    });
    return map;
  }, [filtered]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      {/* Backdrop */}
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" onClick={onClose} />

      {/* Drawer — stopPropagation prevents backdrop click from firing inside the drawer */}
      <div
        className="relative w-full max-w-sm bg-bg border-l border-border h-full flex flex-col shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-4 py-3 border-b border-border">
          <div>
            <h2 className="text-sm font-semibold text-text">Widget Catalog</h2>
            {targetGroupId && (
              <p className="text-[10px] text-text-3 mt-0.5">Adding to selected group</p>
            )}
          </div>
          <button onClick={onClose} className="flex items-center justify-center p-1 text-text-2 hover:text-text rounded">
            <X className="h-4 w-4 block" />
          </button>
        </div>

        {/* Search */}
        <div className="px-4 py-3 border-b border-border">
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-text-2" />
            <input
              type="text"
              placeholder="Search widgets…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-8 pr-3 py-1.5 bg-surface-2 border border-border rounded text-sm text-text placeholder:text-text-2 focus:outline-none focus:ring-1 focus:ring-accent"
            />
          </div>
        </div>

        {/* Category filter */}
        <div className="flex gap-1.5 px-4 py-2 overflow-x-auto border-b border-border scrollbar-hide">
          {categories.map((cat) => (
            <button
              key={cat}
              onClick={() => setSelectedCategory(cat)}
              className={`shrink-0 px-2.5 py-1 rounded-full text-[11px] font-medium transition-colors ${
                selectedCategory === cat
                  ? 'bg-accent text-white'
                  : 'bg-surface-2 text-text-2 hover:text-text'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>

        {/* Widget list — scrollable */}
        <div className="flex-1 overflow-y-auto">
          {loading && (
            <div className="flex justify-center py-10 text-text-2 text-sm">Loading…</div>
          )}
          {!loading && filtered.length === 0 && (
            <div className="flex justify-center py-10 text-text-3 text-sm">No widgets found.</div>
          )}
          {Object.entries(grouped).map(([category, items]) => (
            <div key={category} className="mb-1">
              <p className="sticky top-0 bg-bg/95 backdrop-blur px-4 py-1.5 text-[10px] font-bold text-text-3 uppercase tracking-wider border-b border-border/30">
                {category}
              </p>
              {items.map((widget) => (
                <WidgetRow
                  key={widget.type}
                  widget={widget}
                  added={activeWidgetTypes.includes(widget.type)}
                  targetGroupId={targetGroupId}
                  onAddWidget={onAddWidget}
                  onRemoveWidget={onRemoveWidget}
                />
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

WidgetManager.propTypes = {
  open: PropTypes.bool,
  onClose: PropTypes.func,
  onAddWidget: PropTypes.func,
  onRemoveWidget: PropTypes.func,
  activeWidgetTypes: PropTypes.arrayOf(PropTypes.string),
  targetGroupId: PropTypes.string,
};

WidgetRow.propTypes = {
  widget: PropTypes.object.isRequired,
  added: PropTypes.bool,
  targetGroupId: PropTypes.string,
  onAddWidget: PropTypes.func,
  onRemoveWidget: PropTypes.func,
};
