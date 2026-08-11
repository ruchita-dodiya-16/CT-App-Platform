/**
 * EditModeToolbar — shown when in dashboard edit mode.
 *
 * Provides buttons to add groups, add widgets, auto-arrange, save, and exit.
 */

import React from 'react';
import PropTypes from 'prop-types';
import { Plus, Check, X, RefreshCw, Wand2, LayoutGrid, LayoutDashboard } from 'lucide-react';

export default function EditModeToolbar({
  onAddGroup,
  onAddWidget,
  onAutoArrange,
  onCustomizeHeader,
  onDone,
  onDiscard,
  saving = false,
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 px-4 py-2 bg-accent/5 border border-accent/20 rounded-lg w-full">
      <span className="text-xs font-semibold text-accent-2 whitespace-nowrap">Edit Mode</span>
      <div className="h-4 w-px bg-border" />

      <button
        onClick={onAddWidget}
        title="Open widget catalog to add a widget"
        className="flex items-center gap-1.5 text-xs text-text-2 hover:text-accent-2 px-2 py-1 rounded hover:bg-surface-2 transition-colors"
      >
        <Plus className="h-3.5 w-3.5" />
        Add Widget
      </button>

      <button
        onClick={onAddGroup}
        title="Add a new widget group"
        className="flex items-center gap-1.5 text-xs text-text-2 hover:text-text px-2 py-1 rounded hover:bg-surface-2 transition-colors"
      >
        <LayoutGrid className="h-3.5 w-3.5" />
        Add Group
      </button>

      <button
        onClick={onAutoArrange}
        title="Automatically sort widgets into groups by category"
        className="flex items-center gap-1.5 text-xs text-text-2 hover:text-text px-2 py-1 rounded hover:bg-surface-2 transition-colors"
      >
        <Wand2 className="h-3.5 w-3.5" />
        Auto-arrange
      </button>

      {onCustomizeHeader && (
        <>
          <div className="h-4 w-px bg-border" />
          <button
            onClick={onCustomizeHeader}
            title="Customize header KPI cards"
            className="flex items-center gap-1.5 text-xs text-text-2 hover:text-accent-2 px-2 py-1 rounded hover:bg-surface-2 transition-colors"
          >
            <LayoutDashboard className="h-3.5 w-3.5" />
            Header Cards
          </button>
        </>
      )}

      <div className="ml-auto flex items-center gap-2">
        {saving && (
          <span className="flex items-center gap-1 text-xs text-text-2 whitespace-nowrap">
            <RefreshCw className="h-3 w-3 animate-spin" /> Saving…
          </span>
        )}
        <button
          onClick={onDiscard}
          title="Discard changes and exit edit mode"
          className="flex items-center gap-1.5 text-xs text-text-2 hover:text-text px-2 py-1 rounded hover:bg-surface-2 transition-colors"
        >
          <X className="h-3.5 w-3.5" />
          Discard
        </button>
        <button
          onClick={onDone}
          disabled={saving}
          title="Save changes and exit edit mode"
          className="flex items-center gap-1.5 text-xs font-semibold text-white bg-accent hover:bg-accent/80 px-3 py-1.5 rounded transition-colors disabled:opacity-50"
        >
          <Check className="h-3.5 w-3.5" />
          Done
        </button>
      </div>
    </div>
  );
}

EditModeToolbar.propTypes = {
  onAddGroup: PropTypes.func,
  onAddWidget: PropTypes.func,
  onAutoArrange: PropTypes.func,
  onCustomizeHeader: PropTypes.func,
  onDone: PropTypes.func,
  onDiscard: PropTypes.func,
  saving: PropTypes.bool,
};
