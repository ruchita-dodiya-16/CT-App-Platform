import React, { useState } from "react";
import { useAPI } from "../../hooks/useAPI.js";
import { apiKeysAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import { Button, Badge, Modal, DataTable, ConfirmDialog } from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import { Key, Plus, Trash2, Copy } from "lucide-react";

export default function SettingsApiKeysPage() {
  const { data, loading, refetch } = useAPI(() => apiKeysAPI.list(), []);
  const { data: scopesData } = useAPI(() => apiKeysAPI.getScopes().catch(() => []), []);
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({ name: "", scopes: [], expires_in_days: 90 });
  const [saving, setSaving] = useState(false);
  const [newKey, setNewKey] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [copied, setCopied] = useState(false);

  const keys = (data?.keys || data || []).filter((k) => k.is_active !== false);
  const scopes = scopesData?.scopes || scopesData || [];

  function toggleScope(s) {
    setForm((prev) => ({
      ...prev,
      scopes: prev.scopes.includes(s) ? prev.scopes.filter((x) => x !== s) : [...prev.scopes, s],
    }));
  }

  async function handleCreate() {
    setSaving(true);
    try {
      const res = await apiKeysAPI.create(form);
      setNewKey(res?.key || res?.api_key || res?.token || null);
      showToast("API key created", "success");
      setCreateOpen(false);
      setForm({ name: "", scopes: [], expires_in_days: 90 });
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to create key", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleRevoke() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await apiKeysAPI.revoke(deleteTarget.id);
      showToast("API key revoked", "success");
      setDeleteTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to revoke", "error");
    } finally {
      setDeleting(false);
    }
  }

  function copyKey() {
    if (newKey) {
      navigator.clipboard.writeText(newKey);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Key size={16} className="text-accent-2" />
          <h3 className="text-sm font-semibold text-text">API Keys</h3>
        </div>
        <Button size="sm" onClick={() => setCreateOpen(true)}><Plus size={12} /> Create Key</Button>
      </div>

      {newKey && (
        <div className="rounded-sm border border-emerald/30 bg-emerald/5 p-4">
          <p className="mb-2 text-xs font-medium text-emerald">New API key — copy it now, you won't see it again:</p>
          <div className="flex items-center gap-2">
            <code className="flex-1 overflow-x-auto rounded-sm bg-bg px-3 py-2 font-mono text-xs text-text">{newKey}</code>
            <button onClick={copyKey} className="shrink-0 rounded-sm border border-border p-2 text-text-3 hover:text-text">
              <Copy size={14} />
            </button>
          </div>
          {copied && <p className="mt-1 text-xs text-emerald">Copied!</p>}
        </div>
      )}

      {loading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-4 rounded-sm border border-border px-4 py-3">
              <Skeleton className="h-4 w-32 rounded" />
              <Skeleton className="h-4 w-20 rounded" />
              <Skeleton className="h-4 w-16 rounded-full" />
              <Skeleton className="h-4 w-24 rounded" />
              <Skeleton className="h-4 w-24 rounded" />
            </div>
          ))}
        </div>
      ) : !Array.isArray(keys) || keys.length === 0 ? (
        <div className="py-8 text-center text-sm text-text-3">No API keys yet. Create one to authenticate programmatic access.</div>
      ) : (
        <DataTable
          columns={[
            { key: "name", label: "Name" },
            { key: "prefix", label: "Prefix", render: (r) => <code className="text-xs text-text-3">{r.prefix || r.key_prefix || "***"}</code> },
            { key: "scopes", label: "Scopes", render: (r) => (r.scopes || []).map((s) => <Badge key={s} variant="default">{s}</Badge>) },
            { key: "created_at", label: "Created", render: (r) => r.created_at ? new Date(r.created_at).toLocaleDateString() : "—" },
            { key: "expires_at", label: "Expires", render: (r) => r.expires_at ? new Date(r.expires_at).toLocaleDateString() : "Never" },
            {
              key: "actions",
              label: "",
              render: (r) => (
                <button onClick={() => setDeleteTarget(r)} className="rounded-sm p-1.5 text-text-3 hover:text-rose">
                  <Trash2 size={14} />
                </button>
              ),
            },
          ]}
          data={keys}
        />
      )}

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create API Key">
        <div className="space-y-4">
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Key name</label>
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="My CI/CD key" className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Expiration (days)</label>
            <input type="number" min={1} value={form.expires_in_days} onChange={(e) => setForm({ ...form, expires_in_days: Number(e.target.value) })} className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent" />
          </div>
          {Array.isArray(scopes) && scopes.length > 0 && (
            <div>
              <label className="mb-2 block text-sm text-text-2">Scopes</label>
              <div className="flex flex-wrap gap-2">
                {scopes.map((s) => {
                  const active = form.scopes.includes(typeof s === "string" ? s : s.id);
                  const scopeId = typeof s === "string" ? s : s.id;
                  return (
                    <button
                      key={scopeId}
                      onClick={() => toggleScope(scopeId)}
                      className={`rounded-full border px-3 py-1 text-xs transition-colors ${
                        active ? "border-accent bg-accent/10 text-accent-2" : "border-border text-text-3 hover:border-border-hover"
                      }`}
                    >
                      {typeof s === "string" ? s : s.name || s.id}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button onClick={handleCreate} loading={saving} disabled={!form.name.trim()}>Create Key</Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleRevoke}
        title="Revoke API key?"
        message={`"${deleteTarget?.name}" will be permanently revoked and can no longer be used.`}
        confirmLabel="Revoke"
        danger
        loading={deleting}
      />
    </div>
  );
}
