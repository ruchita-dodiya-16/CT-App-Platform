import React, { useState, useEffect } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../../auth/useAuth.js";
import { useAPI } from "../../hooks/useAPI.js";
import { organizationsAPI } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import { Button, Badge, Checkbox, Select } from "../../components/ui/index.js";
import { Skeleton } from "../../components/Skeleton.jsx";
import { Building2, Globe, Users, KeyRound } from "lucide-react";
import { usePermissionContext } from "../../contexts/PermissionContext.jsx";

export default function SettingsGeneralPage() {
  const { user } = useAuth();
  const { hasPermission } = usePermissionContext();
  const navigate = useNavigate();
  const location = useLocation();
  const orgId = user?.orgId;
  const canWrite = hasPermission("organization:write");

  // organizationsAPI.get returns { organization: {...}, member_role: "..." }
  const { data: rawOrg, loading } = useAPI(() => organizationsAPI.get(orgId), [orgId]);
  const { data: rawSettings, refetch: refetchSettings } = useAPI(
    () => organizationsAPI.getSettings(orgId).catch(() => null),
    [orgId],
  );

  // Unwrap the organisation object from the wrapper response
  const org = rawOrg?.organization ?? rawOrg;
  const orgSettings = rawSettings?.settings ?? rawSettings;

  const [editName, setEditName] = useState("");
  const [saving, setSaving] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);

  // Local copies of settings fields for controlled inputs
  const [allowOverride, setAllowOverride] = useState(false);
  const [require2fa, setRequire2fa] = useState(false);
  const [defaultRole, setDefaultRole] = useState("developer");
  const [allowedEmailDomains, setAllowedEmailDomains] = useState("");
  const [maxDeveloperSeats, setMaxDeveloperSeats] = useState("");

  useEffect(() => {
    if (org) setEditName(org.display_name || org.name || "");
  }, [org]);

  useEffect(() => {
    if (orgSettings) {
      setAllowOverride(Boolean(orgSettings.allow_member_override));
      setRequire2fa(Boolean(orgSettings.require_2fa));
      setDefaultRole(orgSettings.default_member_role || "developer");
      setAllowedEmailDomains(orgSettings.allowed_email_domains || "");
      setMaxDeveloperSeats(
        orgSettings.max_developer_seats != null
          ? String(orgSettings.max_developer_seats)
          : "",
      );
    }
  }, [orgSettings]);

  async function handleSave() {
    setSaving(true);
    try {
      await organizationsAPI.update(orgId, { display_name: editName });
      showToast("Organization updated", "success");
    } catch (err) {
      showToast(err.message || "Update failed", "error");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveSettings() {
    setSavingSettings(true);
    try {
      const maxSeats = maxDeveloperSeats.trim();
      await organizationsAPI.updateSettings(orgId, {
        allow_member_override: allowOverride,
        require_2fa: require2fa,
        default_member_role: defaultRole,
        allowed_email_domains: allowedEmailDomains.trim() || null,
        max_developer_seats: maxSeats ? parseInt(maxSeats, 10) : null,
      });
      showToast("Settings saved", "success");
      refetchSettings();
    } catch (err) {
      showToast(err.message || "Failed to save settings", "error");
    } finally {
      setSavingSettings(false);
    }
  }

  if (!orgId) {
    return <div className="py-16 text-center text-sm text-text-3">No organization selected.</div>;
  }

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="flex items-center gap-3 mb-2">
          <Skeleton className="h-5 w-5 rounded" />
          <Skeleton className="h-5 w-24 rounded" />
        </div>
        <div className="grid gap-6 sm:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <div key={i}>
              <Skeleton className="mb-1.5 h-3 w-20 rounded" />
              <Skeleton className="h-9 w-full rounded-sm" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (!org) {
    return <div className="py-12 text-center text-sm text-text-3">Unable to load organization details.</div>;
  }

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex items-center gap-3">
        <Building2 className="h-5 w-5 text-accent-2" />
        <h3 className="font-display text-base font-semibold text-text">General</h3>
      </div>

      {/* Org identity fields */}
      <div className="rounded-md border border-border bg-surface p-6 space-y-6">
        <h4 className="text-sm font-medium text-text">Organization Identity</h4>
        <div className="grid gap-6 sm:grid-cols-3">
          <div>
            <label className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-text-3">
              Display Name
            </label>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              disabled={!canWrite}
              className="w-full rounded-sm border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent disabled:opacity-60"
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-text-3">Slug</label>
            <p className="py-2 font-mono text-sm text-text-2">{org.slug || "—"}</p>
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-text-3">Tier</label>
            <Badge variant="info">{org.tier || org.subscription_tier || "free"}</Badge>
          </div>
        </div>
        {canWrite && (
          <Button
            onClick={handleSave}
            loading={saving}
            disabled={saving || editName === (org.display_name || org.name || "")}
          >
            Save Display Name
          </Button>
        )}
      </div>

      {/* Organization settings */}
      {orgSettings !== null && orgSettings !== undefined && (
        <div className="rounded-md border border-border bg-surface p-6 space-y-5">
          <h4 className="text-sm font-medium text-text">Organization Settings</h4>
          <div className="grid gap-5 sm:grid-cols-2">
            <Checkbox
              id="allow-override"
              checked={allowOverride}
              onChange={(e) => setAllowOverride(e.target.checked)}
              disabled={!canWrite}
              label="Allow member override"
              description="Members can override organization-level governance policies."
            />
            <Checkbox
              id="require-2fa"
              checked={require2fa}
              onChange={(e) => setRequire2fa(e.target.checked)}
              disabled={!canWrite}
              label="Require 2FA"
              description="All members must enable two-factor authentication."
            />
          </div>
          <div className="max-w-xs">
            <label className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-text-3">
              Default Member Role
            </label>
            <Select
              value={defaultRole}
              onChange={(e) => setDefaultRole(e.target.value)}
              disabled={!canWrite}
              aria-label="Default member role"
            >
              <option value="developer">Developer</option>
              <option value="viewer">Viewer</option>
              <option value="admin">Admin</option>
            </Select>
          </div>
          {canWrite && (
            <Button onClick={handleSaveSettings} loading={savingSettings} disabled={savingSettings}>
              Save Settings
            </Button>
          )}
        </div>
      )}

      {/* Access control — email domains & seat limits */}
      {orgSettings !== null && orgSettings !== undefined && (
        <div className="rounded-md border border-border bg-surface p-6 space-y-6">
          <div className="flex items-center gap-2">
            <Globe className="h-4 w-4 text-accent-2" />
            <h4 className="text-sm font-medium text-text">Access Control</h4>
          </div>

          {/* Allowed email domains */}
          <div>
            <label className="mb-1 block text-xs font-medium uppercase tracking-wider text-text-3">
              Allowed Email Domains
            </label>
            <input
              value={allowedEmailDomains}
              onChange={(e) => setAllowedEmailDomains(e.target.value)}
              disabled={!canWrite}
              placeholder="company.com, subsidiary.org"
              className="w-full rounded-sm border border-border bg-bg px-3 py-2 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent disabled:opacity-60"
            />
            <p className="mt-1.5 text-xs text-text-3">
              Comma-separated list. Only users with these email domains can be invited.
              Leave blank to allow any domain.
            </p>
          </div>

          {/* Developer seat limit */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium uppercase tracking-wider text-text-3">
                <Users className="mr-1 inline h-3 w-3" />
                Max Developer Seats
              </label>
              <input
                type="number"
                min="0"
                value={maxDeveloperSeats}
                onChange={(e) => setMaxDeveloperSeats(e.target.value)}
                disabled={!canWrite}
                placeholder="0 = unlimited"
                className="w-full rounded-sm border border-border bg-bg px-3 py-2 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent disabled:opacity-60"
              />
              <p className="mt-1.5 text-xs text-text-3">
                Maximum number of active members with the Developer role. 0 or blank = unlimited.
              </p>
            </div>
          </div>

          {canWrite && (
            <Button onClick={handleSaveSettings} loading={savingSettings} disabled={savingSettings}>
              Save Access Control
            </Button>
          )}
        </div>
      )}

      {/* Account Security */}
      <div className="rounded-md border border-border bg-surface p-6 space-y-4">
        <div className="flex items-center gap-3">
          <KeyRound className="h-4 w-4 text-accent-2" />
          <h4 className="text-sm font-medium text-text">Account Security</h4>
        </div>
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm text-text">Password</p>
            <p className="text-xs text-text-3 mt-0.5">Update your account password.</p>
          </div>
          <Button
            variant="secondary"
            onClick={() =>
              navigate("/change-password", { state: { from: location } })
            }
          >
            Change Password
          </Button>
        </div>
      </div>
    </div>
  );
}
