import React, { useState, useMemo } from "react";
import { useAuth } from "../../auth/useAuth.js";
import { useAPI } from "../../hooks/useAPI.js";
import { organizationsAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import { Button, Modal, DataTable, ConfirmDialog } from "../../components/ui/index.js";
import { Shield, Plus, Trash2, Pencil, Check, Eye, ChevronDown, ChevronUp } from "lucide-react";
import {
  countPermissions,
  getVisiblePermissionCategories,
} from "../../constants/permissions.js";
import { FEATURE_API_KEYS } from "../../runtime-env.js";

function emptyPermissions() {
  return {};
}

function toggleAction(perms, categoryKey, actionKey) {
  const next = { ...perms };
  const list = new Set(next[categoryKey] || []);
  if (list.has(actionKey)) {
    list.delete(actionKey);
  } else {
    list.add(actionKey);
  }
  if (list.size === 0) {
    delete next[categoryKey];
  } else {
    next[categoryKey] = Array.from(list);
  }
  return next;
}

function PermissionMatrix({ value, onChange, readOnly = false }) {
  const [expanded, setExpanded] = useState({});
  const categories = useMemo(
    () => Object.values(getVisiblePermissionCategories(FEATURE_API_KEYS)),
    []
  );

  if (readOnly) {
    // Read-only: group by category, show only granted permissions
    const granted = categories.filter((cat) => (value[cat.key] || []).length > 0);
    const denied = categories.filter((cat) => (value[cat.key] || []).length === 0);

    return (
      <div className="space-y-1 max-h-[60vh] overflow-y-auto pr-1">
        {granted.length === 0 && (
          <p className="py-6 text-center text-sm text-text-3">No permissions assigned.</p>
        )}
        {granted.map((cat) => {
          const actions = value[cat.key] || [];
          const isOpen = expanded[cat.key] !== false; // default open
          return (
            <div key={cat.key} className="rounded-md border border-border bg-surface overflow-hidden">
              <button
                type="button"
                onClick={() => setExpanded((p) => ({ ...p, [cat.key]: !isOpen }))}
                className="flex w-full items-center justify-between px-3 py-2.5 hover:bg-surface-2 transition-colors"
              >
                <div className="flex items-center gap-2">
                  <span className="text-sm font-medium text-text">{cat.label}</span>
                  <span className="rounded-full bg-accent/15 px-2 py-0.5 text-[10px] font-semibold text-accent-2">
                    {actions.length}/{cat.permissions.length}
                  </span>
                </div>
                {isOpen ? <ChevronUp size={14} className="text-text-3" /> : <ChevronDown size={14} className="text-text-3" />}
              </button>
              {isOpen && (
                <div className="border-t border-border px-3 py-2.5 grid grid-cols-2 gap-1.5">
                  {cat.permissions.map((p) => {
                    const has = actions.includes(p.key);
                    return (
                      <div
                        key={p.key}
                        className={`flex items-center gap-1.5 rounded px-2 py-1 text-xs ${
                          has
                            ? "bg-accent/8 text-accent-2"
                            : "text-text-4 line-through opacity-40"
                        }`}
                      >
                        <span
                          className={`flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-sm border ${
                            has ? "border-accent bg-accent text-white" : "border-border bg-bg"
                          }`}
                        >
                          {has && <Check size={9} strokeWidth={3} />}
                        </span>
                        {p.label}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
        {denied.length > 0 && (
          <details className="mt-2">
            <summary className="cursor-pointer text-xs text-text-3 hover:text-text-2 select-none py-1">
              {denied.length} categor{denied.length === 1 ? "y" : "ies"} with no access
            </summary>
            <div className="mt-1 space-y-1">
              {denied.map((cat) => (
                <div key={cat.key} className="rounded border border-border/50 px-3 py-2 flex items-center justify-between opacity-50">
                  <span className="text-xs text-text-3">{cat.label}</span>
                  <span className="text-[10px] text-text-4">No access</span>
                </div>
              ))}
            </div>
          </details>
        )}
      </div>
    );
  }

  // Editable matrix (unchanged original behaviour)
  return (
    <div className="max-h-72 space-y-4 overflow-y-auto rounded-md border border-border bg-bg p-4">
      <p className="text-xs text-text-3">
        Select permissions for this custom role.
      </p>
      {categories.map((cat) => (
        <div key={cat.key}>
          <div className="mb-2 text-xs font-semibold text-text-2">{cat.label}</div>
          <div className="flex flex-wrap gap-2">
            {cat.permissions.map((p) => {
              const checked = (value[cat.key] || []).includes(p.key);
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => onChange(toggleAction(value, cat.key, p.key))}
                  className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
                    checked
                      ? "border-accent bg-accent/10 text-accent-2"
                      : "border-border text-text-3 hover:border-border-hover hover:text-text-2"
                  }`}
                >
                  <span
                    className={`flex h-3.5 w-3.5 items-center justify-center rounded-sm border transition-colors ${
                      checked ? "border-accent bg-accent text-white" : "border-border bg-bg"
                    }`}
                  >
                    {checked && <Check size={9} strokeWidth={3} />}
                  </span>
                  {p.label}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

export default function SettingsRolesPage() {
  const { user } = useAuth();
  const orgId = user?.orgId;
  const { data, loading, refetch } = useAPI(() => organizationsAPI.listRoles(orgId), [orgId]);
  const [createOpen, setCreateOpen] = useState(false);
  const [editTarget, setEditTarget] = useState(null);
  const [viewTarget, setViewTarget] = useState(null);
  const [roleName, setRoleName] = useState("");
  const [permissions, setPermissions] = useState(emptyPermissions);
  const [saving, setSaving] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const roles = data?.roles || data || [];

  if (!orgId) return <div className="py-16 text-center text-sm text-text-3">No organization selected.</div>;

  function openCreate() {
    setRoleName("");
    setPermissions(emptyPermissions());
    setCreateOpen(true);
  }

  function openEdit(role) {
    setEditTarget(role);
    setRoleName(role.name || "");
    const p = role.permissions;
    setPermissions(p && typeof p === "object" && !Array.isArray(p) ? { ...p } : emptyPermissions());
  }

  function openView(role) {
    setViewTarget(role);
  }

  async function handleCreate() {
    setSaving(true);
    try {
      await organizationsAPI.createRole(orgId, {
        name: roleName.trim(),
        permissions,
      });
      showToast("Role created", "success");
      setCreateOpen(false);
      setRoleName("");
      setPermissions(emptyPermissions());
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to create role", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveEdit() {
    if (!editTarget) return;
    setSaving(true);
    try {
      await organizationsAPI.updateRole(orgId, editTarget.id, {
        name: roleName.trim(),
        permissions,
      });
      showToast("Role updated", "success");
      setEditTarget(null);
      setRoleName("");
      setPermissions(emptyPermissions());
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update role", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await organizationsAPI.deleteRole(orgId, deleteTarget.id);
      showToast("Role deleted", "success");
      setDeleteTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to delete", "error");
    } finally {
      setDeleting(false);
    }
  }

  function permSummary(r) {
    const p = r.permissions;
    if (!p || typeof p !== "object" || Array.isArray(p)) return "—";
    const n = countPermissions(p);
    return n === 0 ? "None" : `${n} permission(s)`;
  }

  /** Normalise a role's permissions into a plain {category: [actions]} object. */
  function resolvePerms(role) {
    const p = role.permissions;
    if (p && typeof p === "object" && !Array.isArray(p)) return p;
    return {};
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Shield className="h-5 w-5 text-accent-2" />
          <h3 className="font-display text-base font-semibold text-text">Roles</h3>
        </div>
        <Button size="sm" onClick={openCreate}>
          <Plus size={14} /> New Role
        </Button>
      </div>

      <DataTable
        columns={[
          {
            key: "name",
            label: "Name",
            render: (r) => (
              <span className="font-medium text-text capitalize">{r.name || r.display_name}</span>
            ),
          },
          {
            key: "permissions",
            label: "Permissions",
            render: (r) => (
              <button
                type="button"
                onClick={() => openView(r)}
                className="group inline-flex items-center gap-1.5 rounded px-2 py-1 text-xs text-text-2 hover:bg-surface-2 hover:text-accent-2 transition-colors"
                title="View permissions"
              >
                {permSummary(r)}
                <Eye
                  size={12}
                  className="opacity-0 group-hover:opacity-100 transition-opacity text-accent-2"
                />
              </button>
            ),
          },
          {
            key: "type",
            label: "Type",
            render: (r) => (
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                  r.is_system
                    ? "bg-surface-2 text-text-3"
                    : "bg-accent/10 text-accent-2"
                }`}
              >
                {r.is_system ? "Default" : "Custom"}
              </span>
            ),
          },
          {
            key: "actions",
            label: "",
            render: (r) =>
              r.is_system ? (
                <button
                  type="button"
                  onClick={() => openView(r)}
                  className="rounded-sm p-1.5 text-text-3 hover:bg-surface-2 hover:text-accent-2"
                  title="View permissions"
                >
                  <Eye size={14} />
                </button>
              ) : (
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => openEdit(r)}
                    className="rounded-sm p-1.5 text-text-3 hover:bg-surface-2 hover:text-accent-2"
                    title="Edit role"
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(r)}
                    className="rounded-sm p-1.5 text-text-3 hover:bg-surface-2 hover:text-rose"
                    title="Delete role"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ),
          },
        ]}
        data={Array.isArray(roles) ? roles : []}
        loading={loading}
        emptyTitle="No custom roles"
      />

      {/* ── View permissions (read-only, all roles) ────────────────────────── */}
      <Modal
        open={!!viewTarget}
        onClose={() => setViewTarget(null)}
        title={
          viewTarget
            ? `${viewTarget.name || viewTarget.display_name} — permissions`
            : "Permissions"
        }
        wide
      >
        {viewTarget && (
          <div className="space-y-4">
            <div className="flex items-center gap-2">
              <span className="text-sm text-text-2">
                {countPermissions(resolvePerms(viewTarget))} permission(s) assigned
              </span>
              {viewTarget.is_system && (
                <span className="rounded-full bg-surface-2 px-2 py-0.5 text-[10px] font-semibold text-text-3">
                  Default role — read-only
                </span>
              )}
            </div>
            <PermissionMatrix
              value={resolvePerms(viewTarget)}
              onChange={() => {}}
              readOnly
            />
            <div className="flex justify-end gap-3 pt-2">
              {!viewTarget.is_system && (
                <Button
                  variant="secondary"
                  onClick={() => {
                    openEdit(viewTarget);
                    setViewTarget(null);
                  }}
                >
                  <Pencil size={13} /> Edit Role
                </Button>
              )}
              <Button onClick={() => setViewTarget(null)}>Close</Button>
            </div>
          </div>
        )}
      </Modal>

      {/* ── Create role ────────────────────────────────────────────────────── */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Role">
        <div className="space-y-4">
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Role name</label>
            <input
              value={roleName}
              onChange={(e) => setRoleName(e.target.value)}
              className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent"
            />
          </div>
          <PermissionMatrix value={permissions} onChange={setPermissions} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleCreate} loading={saving} disabled={!roleName.trim()}>
              Create
            </Button>
          </div>
        </div>
      </Modal>

      {/* ── Edit role ──────────────────────────────────────────────────────── */}
      <Modal open={!!editTarget} onClose={() => setEditTarget(null)} title="Edit Role">
        <div className="space-y-4">
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Role name</label>
            <input
              value={roleName}
              onChange={(e) => setRoleName(e.target.value)}
              className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent"
            />
          </div>
          <PermissionMatrix value={permissions} onChange={setPermissions} />
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setEditTarget(null)}>
              Cancel
            </Button>
            <Button onClick={handleSaveEdit} loading={saving} disabled={!roleName.trim()}>
              Save
            </Button>
          </div>
        </div>
      </Modal>

      {/* ── Delete confirmation ────────────────────────────────────────────── */}
      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="Delete role?"
        message={`"${deleteTarget?.name}" will be permanently removed.`}
        confirmLabel="Delete"
        danger
        loading={deleting}
      />
    </div>
  );
}
