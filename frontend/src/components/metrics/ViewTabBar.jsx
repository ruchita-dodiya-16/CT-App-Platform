/**
 * ViewTabBar — dynamic dashboard view category tabs.
 *
 * Renders org-scoped and personal view tabs. Supports:
 * - Tab switching (persisted to localStorage via useViewCategories)
 * - "+" create new view (opens dialog)
 * - Tab context menu: Rename, Delete
 * - Org tabs show globe icon, personal tabs show user icon
 * - Overflow scrolling for many tabs
 */

import React, { useState, useRef, useEffect, useCallback } from 'react';
import ReactDOM from 'react-dom';
import PropTypes from 'prop-types';
import {
  Globe,
  User,
  Plus,
  MoreHorizontal,
  Pencil,
  Trash2,
  X,
  Loader2,
  LayoutDashboard,
  Code2,
  TrendingUp,
  ShieldCheck,
} from 'lucide-react';
import { ConfirmDialog } from '../ui/index.js';

// Map icon names from backend to Lucide components
const ICON_MAP = {
  Code2,
  TrendingUp,
  ShieldCheck,
  LayoutDashboard,
  Globe,
  User,
};

function ViewIcon({ iconName, className = 'h-3.5 w-3.5' }) {
  const Icon = ICON_MAP[iconName] || LayoutDashboard;
  return <Icon className={className} />;
}

// ── Create View Dialog ─────────────────────────────────────────────────────────

function CreateViewDialog({ templates, onClose, onCreate, userRole }) {
  const [label, setLabel] = useState('');
  const [scope, setScope] = useState('personal');
  const [templateKey, setTemplateKey] = useState('blank');
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');

  const canCreateOrg = userRole === 'owner' || userRole === 'admin';

  async function handleSubmit(e) {
    e.preventDefault();
    if (!label.trim()) {
      setError('View name is required.');
      return;
    }
    setCreating(true);
    setError('');
    try {
      await onCreate({ label: label.trim(), scope, template_key: templateKey || 'blank' });
      onClose();
    } catch (err) {
      setError(err?.message || 'Failed to create view.');
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        className="w-full max-w-md rounded-xl border border-border bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <h2 className="text-sm font-semibold text-text">Create New View</h2>
          <button onClick={onClose} className="rounded p-1 text-text-3 hover:text-text">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 px-5 py-4">
          {/* Name */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-2">View name</label>
            <input
              autoFocus
              type="text"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="e.g., My Sprint View, DevOps, QA"
              className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
            />
          </div>

          {/* Scope */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-2">Visibility</label>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setScope('personal')}
                className={`flex flex-1 items-center gap-2 rounded-md border px-3 py-2 text-xs transition-colors ${
                  scope === 'personal'
                    ? 'border-accent bg-accent/10 text-accent-2'
                    : 'border-border text-text-2 hover:border-border-hover'
                }`}
              >
                <User className="h-3.5 w-3.5" />
                <div className="text-left">
                  <div className="font-medium">Personal</div>
                  <div className="text-text-3">Only visible to you</div>
                </div>
              </button>
              <button
                type="button"
                onClick={() => canCreateOrg && setScope('org')}
                disabled={!canCreateOrg}
                title={!canCreateOrg ? 'Admin or owner required' : ''}
                className={`flex flex-1 items-center gap-2 rounded-md border px-3 py-2 text-xs transition-colors ${
                  scope === 'org'
                    ? 'border-accent bg-accent/10 text-accent-2'
                    : !canCreateOrg
                    ? 'cursor-not-allowed border-border opacity-50 text-text-3'
                    : 'border-border text-text-2 hover:border-border-hover'
                }`}
              >
                <Globe className="h-3.5 w-3.5" />
                <div className="text-left">
                  <div className="font-medium">Org-wide</div>
                  <div className="text-text-3">Visible to all members</div>
                </div>
              </button>
            </div>
          </div>

          {/* Template picker */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-text-2">Starting template</label>
            <div className="grid grid-cols-2 gap-2">
              {(templates || []).map((t) => (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setTemplateKey(t.key)}
                  className={`flex items-start gap-2 rounded-md border px-3 py-2 text-xs text-left transition-colors ${
                    templateKey === t.key
                      ? 'border-accent bg-accent/10 text-accent-2'
                      : 'border-border text-text-2 hover:border-border-hover'
                  }`}
                >
                  <ViewIcon iconName={t.icon} className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <div>
                    <div className="font-semibold">{t.label}</div>
                    <div className="mt-0.5 text-[10px] leading-tight text-text-3">{t.description}</div>
                  </div>
                </button>
              ))}
            </div>
          </div>

          {error && <p className="text-xs text-red-400">{error}</p>}

          <div className="flex justify-end gap-2 border-t border-border pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-border px-3 py-1.5 text-xs text-text-2 hover:text-text"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={creating || !label.trim()}
              className="flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent/90 disabled:opacity-50"
            >
              {creating && <Loader2 className="h-3 w-3 animate-spin" />}
              Create View
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ── Rename Dialog ──────────────────────────────────────────────────────────────

function RenameDialog({ view, onClose, onRename }) {
  const [label, setLabel] = useState(view.label);
  const [saving, setSaving] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    if (!label.trim()) return;
    setSaving(true);
    try {
      await onRename(view.id, { label: label.trim() });
      onClose();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        className="w-full max-w-sm rounded-xl border border-border bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-border px-5 py-4">
          <h2 className="text-sm font-semibold text-text">Rename View</h2>
          <button onClick={onClose} className="rounded p-1 text-text-3 hover:text-text">
            <X className="h-4 w-4" />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="px-5 py-4 space-y-4">
          <input
            autoFocus
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text focus:border-accent focus:outline-none"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-border px-3 py-1.5 text-xs text-text-2 hover:text-text"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving || !label.trim()}
              className="rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent/90 disabled:opacity-50"
            >
              Rename
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ── Tab context menu — rendered via portal to escape overflow:auto tab bar ─────

function TabMenu({ view, isAdmin, onRename, onDelete, onClose, anchorRect }) {
  const ref = useRef(null);

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    // Escape key also closes
    const keyHandler = (e) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('mousedown', handler);
    document.addEventListener('keydown', keyHandler);
    return () => {
      document.removeEventListener('mousedown', handler);
      document.removeEventListener('keydown', keyHandler);
    };
  }, [onClose]);

  const canEdit = view.scope === 'personal' || isAdmin;
  const canDelete = view.scope === 'personal' || isAdmin;

  // Position just below the anchor button
  const style = anchorRect ? {
    position: 'fixed',
    top: anchorRect.bottom + 4,
    right: window.innerWidth - anchorRect.right,
    zIndex: 9999,
  } : { position: 'fixed', top: 60, right: 16, zIndex: 9999 };

  return ReactDOM.createPortal(
    <div
      ref={ref}
      style={style}
      className="min-w-[160px] rounded-lg border border-border bg-surface shadow-xl"
    >
      {canEdit && (
        <button
          onClick={() => { onRename(); onClose(); }}
          className="flex w-full items-center gap-2 px-3 py-2 text-xs text-text-2 hover:bg-surface-2 hover:text-text"
        >
          <Pencil className="h-3.5 w-3.5" />
          Rename
        </button>
      )}
      {canDelete && (
        <button
          onClick={() => { onDelete(); onClose(); }}
          className="flex w-full items-center gap-2 px-3 py-2 text-xs text-red-400 hover:bg-surface-2 hover:text-red-300"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Delete
        </button>
      )}
    </div>,
    document.body
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

export default function ViewTabBar({
  orgViews,
  personalViews,
  activeViewId,
  onTabClick,
  onCreateView,
  onUpdateView,
  onDeleteView,
  templates,
  userRole,
  loading,
}) {
  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const [renameView, setRenameView] = useState(null);
  const [deleteView, setDeleteView] = useState(null);
  const [menuView, setMenuView] = useState(null);

  const isAdmin = userRole === 'owner' || userRole === 'admin';

  function handleTabClick(view) {
    onTabClick(view.id);
  }

  function toggleMenu(view) {
    setMenuView((prev) => (prev?.id === view.id ? null : view));
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 border-b border-border px-1 py-2 text-xs text-text-3">
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        Loading views…
      </div>
    );
  }

  return (
    <>
      <div className="flex items-center gap-0 border-b border-border overflow-x-auto scrollbar-hide">
        {/* Org views */}
        {orgViews.map((view) => (
          <Tab
            key={view.id}
            view={view}
            active={view.id === activeViewId}
            isAdmin={isAdmin}
            menuView={menuView}
            onTabClick={() => handleTabClick(view)}
            onMenuToggle={() => toggleMenu(view)}
            onMenuClose={() => setMenuView(null)}
            onRenameRequest={() => setRenameView(view)}
            onDeleteRequest={() => setDeleteView(view)}
          />
        ))}

        {/* Separator between org and personal */}
        {orgViews.length > 0 && personalViews.length > 0 && (
          <div className="mx-1 h-5 w-px shrink-0 bg-border" />
        )}

        {/* Personal views */}
        {personalViews.map((view) => (
          <Tab
            key={view.id}
            view={view}
            active={view.id === activeViewId}
            isAdmin={isAdmin}
            menuView={menuView}
            onTabClick={() => handleTabClick(view)}
            onMenuToggle={() => toggleMenu(view)}
            onMenuClose={() => setMenuView(null)}
            onRenameRequest={() => setRenameView(view)}
            onDeleteRequest={() => setDeleteView(view)}
          />
        ))}

        {/* Add tab button */}
        <button
          onClick={() => setCreateDialogOpen(true)}
          title="Create a new view"
          className="ml-1 flex shrink-0 items-center gap-1 rounded-md px-2 py-1.5 text-xs text-text-3 hover:bg-surface-2 hover:text-text transition-colors"
        >
          <Plus className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">New view</span>
        </button>
      </div>

      {/* Dialogs */}
      {createDialogOpen && (
        <CreateViewDialog
          templates={templates}
          userRole={userRole}
          onCreate={onCreateView}
          onClose={() => setCreateDialogOpen(false)}
        />
      )}

      {renameView && (
        <RenameDialog
          view={renameView}
          onRename={onUpdateView}
          onClose={() => setRenameView(null)}
        />
      )}

      {deleteView && (
        <ConfirmDialog
          open
          title={`Delete "${deleteView.label}"?`}
          message="This will permanently remove the view and all its saved widget layouts. This action cannot be undone."
          confirmLabel="Delete View"
          danger
          onConfirm={() => {
            onDeleteView(deleteView.id);
            setDeleteView(null);
          }}
          onClose={() => setDeleteView(null)}
        />
      )}
    </>
  );
}

// ── Single tab ─────────────────────────────────────────────────────────────────

function Tab({ view, active, isAdmin, menuView, onTabClick, onMenuToggle, onMenuClose, onRenameRequest, onDeleteRequest }) {
  const canEdit = view.scope === 'personal' || isAdmin;
  const isMenuOpen = menuView?.id === view.id;
  const menuBtnRef = useRef(null);
  const [anchorRect, setAnchorRect] = useState(null);

  const handleMenuToggle = useCallback((e) => {
    e.stopPropagation();
    if (menuBtnRef.current) {
      setAnchorRect(menuBtnRef.current.getBoundingClientRect());
    }
    onMenuToggle();
  }, [onMenuToggle]);

  return (
    <div className="group relative flex shrink-0 items-center">
      <button
        onClick={onTabClick}
        className={`flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium transition-colors whitespace-nowrap ${
          active
            ? 'border-accent text-accent-2'
            : 'border-transparent text-text-3 hover:text-text'
        }`}
      >
        {view.scope === 'org' ? (
          view.icon ? (
            <ViewIcon iconName={view.icon} />
          ) : (
            <Globe className="h-3.5 w-3.5" />
          )
        ) : (
          <User className="h-3.5 w-3.5" />
        )}
        <span>{view.label}</span>
      </button>

      {/* Context menu trigger — only shown on hover / when active */}
      {canEdit && (
        <button
          ref={menuBtnRef}
          onClick={handleMenuToggle}
          className={`ml-0.5 rounded p-0.5 text-text-3 transition-colors hover:text-text ${
            active ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
          }`}
        >
          <MoreHorizontal className="h-3.5 w-3.5" />
        </button>
      )}

      {isMenuOpen && (
        <TabMenu
          view={view}
          isAdmin={isAdmin}
          anchorRect={anchorRect}
          onClose={onMenuClose}
          onRename={onRenameRequest}
          onDelete={onDeleteRequest}
        />
      )}
    </div>
  );
}

ViewTabBar.propTypes = {
  orgViews: PropTypes.array.isRequired,
  personalViews: PropTypes.array.isRequired,
  activeViewId: PropTypes.number,
  onTabClick: PropTypes.func.isRequired,
  onCreateView: PropTypes.func.isRequired,
  onUpdateView: PropTypes.func.isRequired,
  onDeleteView: PropTypes.func.isRequired,
  templates: PropTypes.array,
  userRole: PropTypes.string,
  loading: PropTypes.bool,
};

ViewTabBar.defaultProps = {
  templates: [],
  userRole: '',
  loading: false,
};
