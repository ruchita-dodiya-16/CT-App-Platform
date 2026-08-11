/**
 * WidgetGroup — a collapsible group of widgets with dnd-kit sortable context.
 */

import React, { useState } from 'react';
import PropTypes from 'prop-types';
import {
  SortableContext,
  horizontalListSortingStrategy,
} from '@dnd-kit/sortable';
import { ChevronDown, ChevronRight, Plus, Pencil, Trash2, Eye } from 'lucide-react';
import VisibilityPopover from './VisibilityPopover';
import WidgetCard from './WidgetCard';

export default function WidgetGroup({
  group,
  widgets,
  editMode = false,
  onRemoveWidget,
  onResizeWidget,
  onResizeWidgetHeight,
  onUpdateWidgetSettings,
  onUpdateWidgetVisibility,
  onAddWidget,
  onRenameGroup,
  onDeleteGroup,
  onUpdateGroupVisibility,
  catalogByType = {},
}) {
  const [collapsed, setCollapsed] = useState(group.collapsed ?? false);
  const [renaming, setRenaming] = useState(false);
  const [draftTitle, setDraftTitle] = useState(group.title);
  const [groupVisibilityOpen, setGroupVisibilityOpen] = useState(false);

  function handleRename() {
    if (draftTitle.trim()) {
      onRenameGroup?.(group.id, draftTitle.trim());
    }
    setRenaming(false);
  }

  return (
    <div className="mb-6" id={`group-${group.id}`}>
      {/* Group header */}
      <div className="flex items-center gap-2 mb-3 px-1">
        <button
          onClick={() => setCollapsed((c) => !c)}
          className="flex items-center gap-1.5 text-text-2 hover:text-text text-sm font-semibold"
        >
          {collapsed ? (
            <ChevronRight className="h-4 w-4" />
          ) : (
            <ChevronDown className="h-4 w-4" />
          )}
          {renaming ? (
            <input
              autoFocus
              value={draftTitle}
              onChange={(e) => setDraftTitle(e.target.value)}
              onBlur={handleRename}
              onKeyDown={(e) => { if (e.key === 'Enter') handleRename(); if (e.key === 'Escape') setRenaming(false); }}
              className="bg-surface-2 border border-border rounded px-2 py-0.5 text-sm text-text focus:outline-none focus:ring-1 focus:ring-accent"
              onClick={(e) => e.stopPropagation()}
            />
          ) : (
            <span>{group.title}</span>
          )}
        </button>
        <span className="text-xs text-text-2 opacity-60">({widgets.length})</span>

        {editMode && (
          <div className="ml-auto flex items-center gap-1">
            <button
              onClick={() => setRenaming(true)}
              title="Rename group"
              className="p-1 text-text-2 hover:text-text rounded"
            >
              <Pencil className="h-3.5 w-3.5" />
            </button>
            <button
              onClick={() => onAddWidget?.(group.id)}
              title="Add widget to group"
              className="p-1 text-text-2 hover:text-accent-2 rounded"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
            {/* Group visibility */}
            <div className="relative">
              <button
                onClick={() => setGroupVisibilityOpen((v) => !v)}
                title={group.visibility?.mode === 'all' ? 'Group visible to all' : `Group visibility: ${group.visibility?.mode}`}
                className={`p-1 rounded transition-colors ${
                  group.visibility?.mode && group.visibility.mode !== 'all'
                    ? 'text-amber-400 hover:text-amber-300'
                    : 'text-text-2 hover:text-text'
                }`}
              >
                <Eye className="h-3.5 w-3.5" />
              </button>
              {groupVisibilityOpen && (
                <div className="absolute right-0 top-8 z-[200]">
                  <VisibilityPopover
                    visibility={group.visibility}
                    label={group.title}
                    onSave={(v) => { onUpdateGroupVisibility?.(group.id, v); setGroupVisibilityOpen(false); }}
                    onClose={() => setGroupVisibilityOpen(false)}
                  />
                </div>
              )}
            </div>
            <button
              onClick={() => onDeleteGroup?.(group.id)}
              title="Delete group"
              className="p-1 text-text-2 hover:text-red-400 rounded"
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
        )}
      </div>

      {/* Widgets grid */}
      {!collapsed && (
        <SortableContext
          items={widgets.map((w) => w.id)}
          strategy={horizontalListSortingStrategy}
        >
          <div className="grid grid-cols-4 gap-4" style={{ gridAutoRows: 'minmax(150px, auto)' }}>
            {widgets.length === 0 && !editMode && (
              <div className="col-span-4 rounded-xl border border-dashed border-border bg-surface/40 p-6 text-center">
                <p className="text-sm font-medium text-text">No widgets visible in this group.</p>
                <p className="mt-1 text-xs text-text-2">
                  Add widgets or adjust visibility while customizing the dashboard.
                </p>
              </div>
            )}
            {widgets.map((widget) => (
              <WidgetCard
                key={widget.id}
                widget={widget}
                editMode={editMode}
                onRemove={onRemoveWidget}
                onResize={onResizeWidget}
                onResizeHeight={onResizeWidgetHeight}
                onUpdateSettings={onUpdateWidgetSettings}
                onUpdateVisibility={onUpdateWidgetVisibility}
                catalogInfo={catalogByType[widget.type]?.info}
              />
            ))}
            {editMode && (
              <button
                onClick={() => onAddWidget?.(group.id)}
                className="col-span-1 flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-border hover:border-accent text-text-2 hover:text-accent transition-colors min-h-[100px]"
              >
                <Plus className="h-5 w-5" />
                <span className="text-xs">Add Widget</span>
              </button>
            )}
          </div>
        </SortableContext>
      )}
    </div>
  );
}

WidgetGroup.propTypes = {
  group: PropTypes.shape({
    id: PropTypes.string.isRequired,
    title: PropTypes.string.isRequired,
    collapsed: PropTypes.bool,
    visibility: PropTypes.object,
  }).isRequired,
  widgets: PropTypes.array.isRequired,
  editMode: PropTypes.bool,
  onRemoveWidget: PropTypes.func,
  onResizeWidget: PropTypes.func,
  onResizeWidgetHeight: PropTypes.func,
  onUpdateWidgetSettings: PropTypes.func,
  onUpdateWidgetVisibility: PropTypes.func,
  onAddWidget: PropTypes.func,
  onRenameGroup: PropTypes.func,
  onDeleteGroup: PropTypes.func,
  onUpdateGroupVisibility: PropTypes.func,
  catalogByType: PropTypes.object,
};
