import React, { useState, useCallback } from "react";
import { useAPI } from "../../hooks/useAPI.js";
import { platformAdminAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import {
  Button,
  Badge,
  Modal,
  Select,
  DataTable,
  ConfirmDialog,
} from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import {
  Building2,
  Plus,
  Search,
  ChevronDown,
  ChevronUp,
  Trash2,
  Edit2,
  ToggleLeft,
  ToggleRight,
} from "lucide-react";

const TIERS = ["free", "starter", "professional", "enterprise"];
const STATUSES = ["active", "suspended", "deleted"];

function TierBadge({ tier }) {
  const colors = {
    free: "bg-surface-3 text-text-3",
    starter: "bg-cyan/10 text-cyan",
    professional: "bg-accent/10 text-accent-2",
    enterprise: "bg-amber/10 text-amber",
  };
  return (
    <span
      className={`inline-block rounded-sm px-2 py-0.5 text-[11px] font-semibold capitalize ${colors[tier] || colors.free}`}
    >
      {tier}
    </span>
  );
}

function StatusBadge({ status }) {
  const colors = {
    active: "bg-emerald/10 text-emerald",
    suspended: "bg-amber/10 text-amber",
    deleted: "bg-rose/10 text-rose",
  };
  return (
    <span
      className={`inline-block rounded-sm px-2 py-0.5 text-[11px] font-semibold capitalize ${colors[status] || "bg-surface-3 text-text-3"}`}
    >
      {status}
    </span>
  );
}

function OnboardModal({ open, onClose, onCreated }) {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [tier, setTier] = useState("free");
  const [saving, setSaving] = useState(false);

  function reset() {
    setName("");
    setSlug("");
    setDisplayName("");
    setOwnerEmail("");
    setTier("free");
  }

  async function handleSubmit() {
    if (!name.trim() || !slug.trim() || !ownerEmail.trim()) return;
    setSaving(true);
    try {
      await platformAdminAPI.onboardOrganization({
        name: name.trim(),
        slug: slug.trim(),
        display_name: displayName.trim() || name.trim(),
        owner_email: ownerEmail.trim(),
        tier,
      });
      showToast("Organization onboarded", "success");
      reset();
      onClose();
      onCreated?.();
    } catch (err) {
      showToast(err.message || "Failed to onboard", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Onboard Organization" wide>
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="mb-1 block text-sm font-medium text-text">
              Name <span className="text-rose">*</span>
            </label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Acme Corp"
              className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
            />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-text">
              Slug <span className="text-rose">*</span>
            </label>
            <input
              value={slug}
              onChange={(e) =>
                setSlug(
                  e.target.value
                    .toLowerCase()
                    .replace(/[^a-z0-9-]/g, "-"),
                )
              }
              placeholder="acme-corp"
              className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
            />
          </div>
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-text">
            Display Name
          </label>
          <input
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="Acme Corporation"
            className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
          />
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="mb-1 block text-sm font-medium text-text">
              Owner Email <span className="text-rose">*</span>
            </label>
            <input
              value={ownerEmail}
              onChange={(e) => setOwnerEmail(e.target.value)}
              placeholder="admin@acme.com"
              className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
            />
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-text">
              Tier
            </label>
            <Select
              value={tier}
              onChange={(e) => setTier(e.target.value)}
              aria-label="Tier"
            >
              {TIERS.map((t) => (
                <option key={t} value={t}>
                  {t.charAt(0).toUpperCase() + t.slice(1)}
                </option>
              ))}
            </Select>
          </div>
        </div>
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={handleSubmit}
            loading={saving}
            disabled={!name.trim() || !slug.trim() || !ownerEmail.trim()}
          >
            Onboard
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function OrgDetailPanel({ org, onClose, onRefresh }) {
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState({
    name: org.name || "",
    display_name: org.display_name || "",
    status: org.status || "active",
    subscription_tier: org.subscription_tier || "free",
  });
  const [saving, setSaving] = useState(false);

  const { data: featuresData } = useAPI(
    () => platformAdminAPI.getOrgFeatures(org.id),
    [org.id],
  );

  const features = featuresData?.features || {};

  async function handleSave() {
    setSaving(true);
    try {
      await platformAdminAPI.updateOrganization(org.id, form);
      showToast("Organization updated", "success");
      setEditing(false);
      onRefresh?.();
    } catch (err) {
      showToast(err.message || "Failed to update", "error");
    } finally {
      setSaving(false);
    }
  }

  async function toggleFeature(key, current) {
    try {
      await platformAdminAPI.updateOrgFeatures(org.id, {
        [key]: !current,
      });
      showToast(`Feature ${!current ? "enabled" : "disabled"}`, "success");
      onRefresh?.();
    } catch (err) {
      showToast(err.message || "Failed to toggle", "error");
    }
  }

  return (
    <div className="mt-4 rounded-lg border border-border bg-surface-2/30 p-5 space-y-5">
      <div className="flex items-center justify-between">
        <h4 className="font-display text-sm font-semibold text-text">
          {org.display_name || org.name}
        </h4>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => setEditing(!editing)}
          >
            <Edit2 size={12} /> {editing ? "Cancel" : "Edit"}
          </Button>
          <Button size="sm" variant="secondary" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>

      {editing ? (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs text-text-3">Name</label>
              <input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-3">
                Display Name
              </label>
              <input
                value={form.display_name}
                onChange={(e) =>
                  setForm({ ...form, display_name: e.target.value })
                }
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs text-text-3">Status</label>
              <Select
                value={form.status}
                onChange={(e) => setForm({ ...form, status: e.target.value })}
              >
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s.charAt(0).toUpperCase() + s.slice(1)}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-text-3">Tier</label>
              <Select
                value={form.subscription_tier}
                onChange={(e) =>
                  setForm({ ...form, subscription_tier: e.target.value })
                }
              >
                {TIERS.map((t) => (
                  <option key={t} value={t}>
                    {t.charAt(0).toUpperCase() + t.slice(1)}
                  </option>
                ))}
              </Select>
            </div>
          </div>
          <div className="flex justify-end">
            <Button size="sm" onClick={handleSave} loading={saving}>
              Save Changes
            </Button>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-4 text-sm">
          <div>
            <span className="text-text-3">Slug:</span>{" "}
            <span className="text-text">{org.slug}</span>
          </div>
          <div>
            <span className="text-text-3">Members:</span>{" "}
            <span className="text-text">{org.member_count ?? "—"}</span>
          </div>
          <div>
            <span className="text-text-3">Status:</span>{" "}
            <StatusBadge status={org.status} />
          </div>
          <div>
            <span className="text-text-3">Tier:</span>{" "}
            <TierBadge tier={org.subscription_tier} />
          </div>
          <div>
            <span className="text-text-3">Created:</span>{" "}
            <span className="text-text">
              {org.created_at
                ? new Date(org.created_at).toLocaleDateString()
                : "—"}
            </span>
          </div>
        </div>
      )}

      {Object.keys(features).length > 0 && (
        <div>
          <h5 className="mb-2 text-xs font-semibold uppercase tracking-wider text-text-3">
            Feature Flags
          </h5>
          <div className="grid grid-cols-2 gap-2">
            {Object.entries(features).map(([key, info]) => (
              <button
                key={key}
                onClick={() => toggleFeature(key, info.enabled)}
                className="flex items-center justify-between rounded-md border border-border bg-surface px-3 py-2 text-sm hover:bg-surface-2"
              >
                <span className="text-text">{info.name || key}</span>
                {info.enabled ? (
                  <ToggleRight size={18} className="text-emerald" />
                ) : (
                  <ToggleLeft size={18} className="text-text-3" />
                )}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export default function AdminOrganizationsPage() {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [tierFilter, setTierFilter] = useState("");
  const [onboardOpen, setOnboardOpen] = useState(false);
  const [expandedId, setExpandedId] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const fetchOrgs = useCallback(
    () =>
      platformAdminAPI.listOrganizations({
        search: search || undefined,
        status: statusFilter || undefined,
        tier: tierFilter || undefined,
        limit: 100,
      }),
    [search, statusFilter, tierFilter],
  );

  const { data, loading, refetch } = useAPI(fetchOrgs, [
    search,
    statusFilter,
    tierFilter,
  ]);

  const orgs = data?.organizations || [];

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await platformAdminAPI.deleteOrganization(deleteTarget.id);
      showToast("Organization soft-deleted", "success");
      setDeleteTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to delete", "error");
    } finally {
      setDeleting(false);
    }
  }

  const columns = [
    {
      key: "name",
      label: "Organization",
      render: (r) => (
        <button
          onClick={() => setExpandedId(expandedId === r.id ? null : r.id)}
          className="flex items-center gap-3 text-left"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-accent/10 text-xs font-bold text-accent-2">
            {(r.display_name || r.name || "?")[0].toUpperCase()}
          </div>
          <div>
            <div className="font-medium text-text">
              {r.display_name || r.name}
            </div>
            <div className="text-xs text-text-3">{r.slug}</div>
          </div>
          {expandedId === r.id ? (
            <ChevronUp size={14} className="ml-1 text-text-3" />
          ) : (
            <ChevronDown size={14} className="ml-1 text-text-3" />
          )}
        </button>
      ),
    },
    {
      key: "tier",
      label: "Tier",
      render: (r) => <TierBadge tier={r.subscription_tier} />,
    },
    {
      key: "status",
      label: "Status",
      render: (r) => <StatusBadge status={r.status} />,
    },
    {
      key: "members",
      label: "Members",
      render: (r) => r.member_count ?? "—",
    },
    {
      key: "created",
      label: "Created",
      render: (r) =>
        r.created_at ? new Date(r.created_at).toLocaleDateString() : "—",
    },
    {
      key: "actions",
      label: "",
      render: (r) =>
        r.status !== "deleted" && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              setDeleteTarget(r);
            }}
            className="rounded p-1.5 text-text-3 hover:bg-surface-2 hover:text-rose"
            title="Delete"
          >
            <Trash2 size={14} />
          </button>
        ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-xl font-bold text-text">
            Organizations
          </h1>
          <p className="mt-1 text-sm text-text-3">
            Manage all organizations on the platform
          </p>
        </div>
        <Button onClick={() => setOnboardOpen(true)}>
          <Plus size={14} /> Onboard
        </Button>
      </div>

      <div className="flex items-center gap-3">
        <div className="flex flex-1 items-center gap-2 rounded-md border border-border bg-surface px-3 py-2">
          <Search size={14} className="text-text-3" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search organizations..."
            className="flex-1 bg-transparent text-sm text-text placeholder:text-text-3 outline-none"
          />
        </div>
        <Select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label="Filter by status"
        >
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s.charAt(0).toUpperCase() + s.slice(1)}
            </option>
          ))}
        </Select>
        <Select
          value={tierFilter}
          onChange={(e) => setTierFilter(e.target.value)}
          aria-label="Filter by tier"
        >
          <option value="">All tiers</option>
          {TIERS.map((t) => (
            <option key={t} value={t}>
              {t.charAt(0).toUpperCase() + t.slice(1)}
            </option>
          ))}
        </Select>
      </div>

      <DataTable
        columns={columns}
        data={orgs}
        loading={loading}
        emptyTitle="No organizations"
        emptyMessage="Onboard your first organization to get started."
      />

      {expandedId && (
        <OrgDetailPanel
          key={expandedId}
          org={orgs.find((o) => o.id === expandedId) || {}}
          onClose={() => setExpandedId(null)}
          onRefresh={refetch}
        />
      )}

      <OnboardModal
        open={onboardOpen}
        onClose={() => setOnboardOpen(false)}
        onCreated={refetch}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="Delete organization?"
        message={`${deleteTarget?.display_name || deleteTarget?.name} will be soft-deleted and can be restored later.`}
        confirmLabel="Delete"
        danger
        loading={deleting}
      />
    </div>
  );
}
