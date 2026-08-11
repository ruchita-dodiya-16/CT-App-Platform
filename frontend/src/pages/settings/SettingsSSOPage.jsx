import React, { useState } from "react";
import { useAuth } from "../../auth/useAuth.js";
import { useAPI } from "../../hooks/useAPI.js";
import { organizationsAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import { Button, Badge, Modal, ConfirmDialog, Select } from "../../components/ui/index.js";
import { BoneYardSkeleton } from "../../components/Skeleton.jsx";
import { Lock } from "lucide-react";

export default function SettingsSSOPage() {
  const { user } = useAuth();
  const orgId = user?.orgId;
  const { data: ssoConfig, loading, refetch } = useAPI(() => organizationsAPI.getSSOConfig(orgId).catch(() => null), [orgId]);
  const [configOpen, setConfigOpen] = useState(false);
  const [form, setForm] = useState({ provider: "saml", entity_id: "", sso_url: "", certificate: "" });
  const [saving, setSaving] = useState(false);
  const [disableOpen, setDisableOpen] = useState(false);
  const [disabling, setDisabling] = useState(false);

  if (!orgId) return <div className="py-16 text-center text-sm text-text-3">No organization selected.</div>;

  const isEnabled = ssoConfig?.enabled || ssoConfig?.sso_enabled;

  async function handleConfigure() {
    setSaving(true);
    try {
      await organizationsAPI.configureSso(orgId, {
        provider: form.provider,
        config: {
          entity_id: form.entity_id,
          sso_url: form.sso_url,
          certificate: form.certificate,
        },
        is_enabled: true,
      });
      showToast("SSO configured", "success");
      setConfigOpen(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to configure SSO", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleDisable() {
    setDisabling(true);
    try {
      await organizationsAPI.disableSso(orgId);
      showToast("SSO disabled", "success");
      setDisableOpen(false);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to disable SSO", "error");
    } finally {
      setDisabling(false);
    }
  }

  if (loading) {
    return (
      <div className="min-h-[200px]">
        <BoneYardSkeleton name="settings-sso" loading className="min-h-[200px]">
          <div />
        </BoneYardSkeleton>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 mb-2">
        <Lock className="h-5 w-5 text-emerald" />
        <h3 className="font-display text-base font-semibold text-text">Single Sign-On</h3>
      </div>

      <div className="rounded-md border border-border bg-surface-2 p-5">
        <div className="flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <span className="text-sm font-semibold text-text">SSO / SAML</span>
              <Badge variant={isEnabled ? "connected" : "inactive"}>{isEnabled ? "Enabled" : "Disabled"}</Badge>
            </div>
            <p className="text-xs text-text-3">
              {isEnabled ? `Provider: ${ssoConfig.provider || "SAML"}` : "Configure SAML-based Single Sign-On for your organization."}
            </p>
          </div>
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" onClick={() => setConfigOpen(true)}>Configure</Button>
            {isEnabled && <Button variant="danger" size="sm" onClick={() => setDisableOpen(true)}>Disable</Button>}
          </div>
        </div>
      </div>

      <Modal open={configOpen} onClose={() => setConfigOpen(false)} title="Configure SSO" wide>
        <div className="space-y-4">
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Provider</label>
            <Select value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })} aria-label="SSO provider">
              <option value="saml">SAML</option>
              <option value="oidc">OIDC</option>
            </Select>
          </div>
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Entity ID / Issuer</label>
            <input value={form.entity_id} onChange={(e) => setForm({ ...form, entity_id: e.target.value })} className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div>
            <label className="mb-1.5 block text-sm text-text-2">SSO URL</label>
            <input value={form.sso_url} onChange={(e) => setForm({ ...form, sso_url: e.target.value })} className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 text-sm text-text outline-none focus:border-accent" />
          </div>
          <div>
            <label className="mb-1.5 block text-sm text-text-2">Certificate (PEM)</label>
            <textarea value={form.certificate} onChange={(e) => setForm({ ...form, certificate: e.target.value })} rows={4} className="w-full rounded-sm border border-border bg-bg px-3 py-2.5 font-mono text-xs text-text outline-none focus:border-accent" />
          </div>
          <div className="flex justify-end gap-3 pt-2">
            <Button variant="secondary" onClick={() => setConfigOpen(false)}>Cancel</Button>
            <Button onClick={handleConfigure} loading={saving}>Save</Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={disableOpen}
        onClose={() => setDisableOpen(false)}
        onConfirm={handleDisable}
        title="Disable SSO?"
        message="Members using SSO will need to use email/password login. This can be re-enabled later."
        confirmLabel="Disable SSO"
        danger
        loading={disabling}
      />
    </div>
  );
}
