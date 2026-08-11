/**
 * MetricsDashboardGrid — drag-and-drop metrics dashboard grid.
 *
 * Features:
 * - Multiple widget groups (collapsible)
 * - @dnd-kit drag-and-drop reordering within and between groups
 * - Edit mode with remove, resize (width + height), rename, add group, add widget
 * - Widget settings popover (gear icon)
 * - Widget info popover (i icon)
 * - Auto-arrange by widget category
 * - Auto-save on layout change
 */

import React, { useState, useCallback } from 'react';
import PropTypes from 'prop-types';
import {
  DndContext,
  closestCenter,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  DragOverlay,
} from '@dnd-kit/core';
import {
  sortableKeyboardCoordinates,
  arrayMove,
} from '@dnd-kit/sortable';
import WidgetGroup from './WidgetGroup';
import EditModeToolbar from './EditModeToolbar';
import WidgetCard, { HEIGHT_ORDER } from './WidgetCard';
import { useWidgetCatalog } from '../../hooks/useMetricsData';
import { useAuth } from '../../auth/useAuth.js';

const SIZE_ORDER = ['small', 'medium', 'large', 'full'];

// Category -> readable group title for auto-arrange
const CATEGORY_LABELS = {
  Productivity: 'Productivity',
  Cost: 'Cost & Spend',
  Delivery: 'Delivery & Lead Time',
  Quality: 'Quality',
  Efficiency: 'Efficiency',
  'PR Lifecycle': 'PR Lifecycle',
  Team: 'Team',
  Activity: 'Activity',
};

export default function MetricsDashboardGrid({
  preferences,
  onSave,
  onOpenWidgetManager,
  onCustomizeHeader,
  saving = false,
  periodDays = '30',
}) {
  const [editMode, setEditMode] = useState(false);
  const [activeId, setActiveId] = useState(null);
  const [snapshot, setSnapshot] = useState(null);

  const { user } = useAuth();
  const userRole = user?.orgRole || user?.currentOrgRole || '';
  const userId = user?.id;
  const isAdmin = userRole === 'owner' || userRole === 'admin';

  const groups = preferences?.groups_json || [];
  const widgets = preferences?.widgets_json || [];

  // Catalog for widget metadata (category, info)
  const { data: catalogData } = useWidgetCatalog();
  const catalog = catalogData?.widgets || [];
  const catalogByType = Object.fromEntries(catalog.map((w) => [w.type, w]));

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates })
  );

  const widgetsInGroup = useCallback(
    (groupId) => {
      const all = widgets.filter((w) => w.groupId === groupId || w.group_id === groupId);
      if (editMode) return all;
      return all.filter((w) => isVisible(w.visibility));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [widgets, editMode, userRole, userId, isAdmin]
  );

  function enterEditMode() {
    setSnapshot({ widgets: [...widgets], groups: [...groups] });
    setEditMode(true);
  }

  function handleDone() {
    onSave?.({ widgets_json: widgets, groups_json: groups });
    setEditMode(false);
  }

  function handleDiscard() {
    if (snapshot) {
      onSave?.({ widgets_json: snapshot.widgets, groups_json: snapshot.groups });
    }
    setEditMode(false);
  }

  function handleDragStart(event) {
    setActiveId(event.active.id);
  }

  function handleDragEnd(event) {
    const { active, over } = event;
    setActiveId(null);
    if (!over || active.id === over.id) return;

    const activeWidget = widgets.find((w) => w.id === active.id);
    const overWidget = widgets.find((w) => w.id === over.id);

    if (!activeWidget) return;

    const sourceGroupId = activeWidget.groupId || activeWidget.group_id;
    const targetGroupId = overWidget ? (overWidget.groupId || overWidget.group_id) : sourceGroupId;

    const updatedWidgets = widgets.map((w) =>
      w.id === activeWidget.id ? { ...w, groupId: targetGroupId, group_id: targetGroupId } : w
    );

    const groupWidgets = updatedWidgets.filter(
      (w) => (w.groupId || w.group_id) === targetGroupId
    );
    const oldIdx = groupWidgets.findIndex((w) => w.id === active.id);
    const newIdx = groupWidgets.findIndex((w) => w.id === over.id);

    if (oldIdx !== -1 && newIdx !== -1) {
      const reordered = arrayMove(groupWidgets, oldIdx, newIdx);
      const others = updatedWidgets.filter(
        (w) => (w.groupId || w.group_id) !== targetGroupId
      );
      onSave?.({ widgets_json: [...others, ...reordered], groups_json: groups });
    } else {
      onSave?.({ widgets_json: updatedWidgets, groups_json: groups });
    }
  }

  function handleRemoveWidget(widgetId) {
    onSave?.({ widgets_json: widgets.filter((w) => w.id !== widgetId), groups_json: groups });
  }

  function handleResizeWidget(widgetId, direction) {
    const updated = widgets.map((w) => {
      if (w.id !== widgetId) return w;
      const idx = SIZE_ORDER.indexOf(w.size || 'medium');
      const newIdx = direction === 'grow'
        ? Math.min(idx + 1, SIZE_ORDER.length - 1)
        : Math.max(idx - 1, 0);
      return { ...w, size: SIZE_ORDER[newIdx] };
    });
    onSave?.({ widgets_json: updated, groups_json: groups });
  }

  function handleResizeWidgetHeight(widgetId, direction, value) {
    const updated = widgets.map((w) => {
      if (w.id !== widgetId) return w;
      if (direction === 'set') return { ...w, height: value };
      const idx = HEIGHT_ORDER.indexOf(w.height || 'default');
      const newIdx = direction === 'grow'
        ? Math.min(idx + 1, HEIGHT_ORDER.length - 1)
        : Math.max(idx - 1, 0);
      return { ...w, height: HEIGHT_ORDER[newIdx] };
    });
    onSave?.({ widgets_json: updated, groups_json: groups });
  }

  function handleUpdateWidgetSettings(widgetId, newSettings) {
    const updated = widgets.map((w) =>
      w.id === widgetId ? { ...w, settings: { ...(w.settings || {}), ...newSettings } } : w
    );
    onSave?.({ widgets_json: updated, groups_json: groups });
  }

  function handleUpdateWidgetVisibility(widgetId, visibility) {
    const updated = widgets.map((w) =>
      w.id === widgetId ? { ...w, visibility } : w
    );
    onSave?.({ widgets_json: updated, groups_json: groups });
  }

  function handleUpdateGroupVisibility(groupId, visibility) {
    const updated = groups.map((g) =>
      g.id === groupId ? { ...g, visibility } : g
    );
    onSave?.({ widgets_json: widgets, groups_json: updated });
  }

  // Visibility check — admins see everything; others filtered by role/member
  function isVisible(visibility) {
    if (!visibility || visibility.mode === 'all' || !visibility.mode) return true;
    if (isAdmin) return true;
    const { roles = [], member_ids = [] } = visibility;
    if (roles.length === 0 && member_ids.length === 0) return true;
    if (roles.includes(userRole)) return true;
    if (userId && member_ids.includes(Number(userId))) return true;
    return false;
  }

  function handleAddGroup() {
    const newGroupId = `g-${Date.now()}`;
    const newGroup = {
      id: newGroupId,
      title: 'New Group',
      order: groups.length,
      collapsed: false,
      visibility: { mode: 'all' },
    };
    onSave?.({ widgets_json: widgets, groups_json: [...groups, newGroup] });
    // Scroll to the new group after a brief render delay
    setTimeout(() => {
      const el = document.getElementById(`group-${newGroupId}`);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 150);
  }

  function handleRenameGroup(groupId, newTitle) {
    const updated = groups.map((g) => (g.id === groupId ? { ...g, title: newTitle } : g));
    onSave?.({ widgets_json: widgets, groups_json: updated });
  }

  function handleDeleteGroup(groupId) {
    onSave?.({
      widgets_json: widgets.filter((w) => (w.groupId || w.group_id) !== groupId),
      groups_json: groups.filter((g) => g.id !== groupId),
    });
  }

  // Auto-arrange: sort widgets into groups by catalog category
  function handleAutoArrange() {
    const categoryMap = new Map(); // category -> { group, widgets[] }
    const widgetsByCat = new Map();

    widgets.forEach((w) => {
      const cat = catalogByType[w.type]?.category || 'Other';
      if (!widgetsByCat.has(cat)) widgetsByCat.set(cat, []);
      widgetsByCat.get(cat).push(w);
    });

    const newGroups = [];
    const newWidgets = [];
    let order = 0;

    widgetsByCat.forEach((catWidgets, category) => {
      const groupId = `g-auto-${category.toLowerCase().replace(/\s+/g, '-')}-${Date.now()}`;
      newGroups.push({
        id: groupId,
        title: CATEGORY_LABELS[category] || category,
        order: order++,
        collapsed: false,
        visibility: { mode: 'all' },
      });

      // Sort within group: full → large → medium → small
      const sorted = [...catWidgets].sort((a, b) => {
        const ia = SIZE_ORDER.indexOf(a.size || 'medium');
        const ib = SIZE_ORDER.indexOf(b.size || 'medium');
        return ib - ia;
      });

      sorted.forEach((w) => {
        newWidgets.push({ ...w, groupId, group_id: groupId });
      });
    });

    onSave?.({ widgets_json: newWidgets, groups_json: newGroups });
  }

  const activeWidget = activeId ? widgets.find((w) => w.id === activeId) : null;
  const sortedGroups = [...groups]
    .sort((a, b) => (a.order || 0) - (b.order || 0))
    // In view mode, filter hidden groups; admins see all
    .filter((g) => editMode || isVisible(g.visibility));

  return (
    <div className="space-y-4">
      {/* Toolbar row */}
      <div className="flex items-center justify-end gap-2">
        {!editMode ? (
          <button
            onClick={enterEditMode}
            title="Customize widgets, groups and header cards"
            className="flex items-center gap-1.5 text-xs font-medium text-text-2 hover:text-text px-3 py-1.5 rounded border border-border hover:border-border-hover transition-colors"
          >
            Customize
          </button>
        ) : (
          <EditModeToolbar
            onAddGroup={handleAddGroup}
            onAddWidget={() => onOpenWidgetManager?.(null)}
            onAutoArrange={handleAutoArrange}
            onCustomizeHeader={onCustomizeHeader}
            onDone={handleDone}
            onDiscard={handleDiscard}
            saving={saving}
          />
        )}
      </div>

      {/* Groups */}
      <DndContext
        sensors={sensors}
        collisionDetection={closestCenter}
        onDragStart={handleDragStart}
        onDragEnd={handleDragEnd}
      >
        {sortedGroups.length === 0 && !editMode && (
          <div className="flex flex-col items-center justify-center py-20 text-text-2">
            <p className="text-sm">No widgets configured.</p>
            <button
              onClick={enterEditMode}
              className="mt-3 text-xs text-accent-2 hover:text-accent underline"
            >
              Click Customize to add widgets
            </button>
          </div>
        )}

        {sortedGroups.map((group) => (
          <WidgetGroup
            key={group.id}
            group={group}
            widgets={widgetsInGroup(group.id)}
            editMode={editMode}
            onRemoveWidget={handleRemoveWidget}
            onResizeWidget={handleResizeWidget}
            onResizeWidgetHeight={handleResizeWidgetHeight}
            onUpdateWidgetSettings={handleUpdateWidgetSettings}
            onUpdateWidgetVisibility={handleUpdateWidgetVisibility}
            onAddWidget={onOpenWidgetManager}
            onRenameGroup={handleRenameGroup}
            onDeleteGroup={handleDeleteGroup}
            onUpdateGroupVisibility={handleUpdateGroupVisibility}
            catalogByType={catalogByType}
          />
        ))}

        <DragOverlay>
          {activeWidget && (
            <div className="opacity-80">
              <WidgetCard widget={activeWidget} editMode={false} />
            </div>
          )}
        </DragOverlay>
      </DndContext>
    </div>
  );
}

MetricsDashboardGrid.propTypes = {
  preferences: PropTypes.object,
  onSave: PropTypes.func,
  onOpenWidgetManager: PropTypes.func,
  onCustomizeHeader: PropTypes.func,
  saving: PropTypes.bool,
  periodDays: PropTypes.string,
};
