import React, { useState } from "react";
import { useAuth } from "../../auth/useAuth.js";
import { useAPI } from "../../hooks/useAPI.js";
import { organizationsAPI, buildAppUrl } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import {
  Button,
  Checkbox,
  Modal,
  DataTable,
  ConfirmDialog,
  Select,
} from "../../components/ui/index.js";
import {
  Users,
  Plus,
  Trash2,
  Crown,
  Hash,
  Copy,
  Check,
  Link as LinkIcon,
  KeyRound,
  Clock,
  X,
  Pencil,
} from "lucide-react";
import { usePermissionContext } from "../../contexts/PermissionContext.jsx";
import { getAssignableRoles } from "../../constants/permissions.js";

function RoleBadge({ role }) {
  const styles = {
    owner: "bg-amber/10 text-amber border-amber/20",
    admin: "bg-accent/10 text-accent-2 border-accent/20",
    member: "bg-cyan/10 text-cyan border-cyan/20",
    developer: "bg-violet/10 text-violet border-violet/20",
    viewer: "bg-surface-3 text-text-3 border-border",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[11px] font-semibold capitalize ${styles[(role || "").toLowerCase()] || styles.member}`}
    >
      {(role || "").toLowerCase() === "owner" && <Crown className="h-3 w-3" />}
      {role}
    </span>
  );
}

function CopyField({ value, label }) {
  const [copied, setCopied] = useState(false);
  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard unavailable */
    }
  }
  return (
    <div>
      {label && <p className="mb-1 text-xs font-medium text-text-3">{label}</p>}
      <div className="flex items-center gap-2">
        <code className="flex-1 truncate rounded-sm border border-border bg-bg px-3 py-1.5 font-mono text-xs text-text">
          {value}
        </code>
        <button
          onClick={handleCopy}
          title="Copy"
          className="shrink-0 rounded-sm border border-border bg-surface-2 p-1.5 text-text-3 transition-colors hover:text-accent"
        >
          {copied ? <Check size={13} className="text-emerald" /> : <Copy size={13} />}
        </button>
      </div>
    </div>
  );
}

export default function SettingsMembersPage() {
  const { user } = useAuth();
  const { hasPermission } = usePermissionContext();
  const orgId = user?.orgId;
  const { data, loading, refetch } = useAPI(
    () => organizationsAPI.listMembers(orgId),
    [orgId],
  );
  const {
    data: invitationsData,
    loading: invitationsLoading,
    refetch: refetchInvitations,
  } = useAPI(
    () => organizationsAPI.listPendingInvitations(orgId).catch(() => ({ invitations: [] })),
    [orgId],
  );

  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const assignableRoles = getAssignableRoles(user?.orgRole || "viewer");
  const [inviteRole, setInviteRole] = useState(assignableRoles[0]?.value || "viewer");
  const [inviteMode, setInviteMode] = useState("email");
  const [invitePassword, setInvitePassword] = useState("");
  const [generatePassword, setGeneratePassword] = useState(true);
  const [inviting, setInviting] = useState(false);
  const [removeTarget, setRemoveTarget] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [cancelTarget, setCancelTarget] = useState(null);
  const [cancelling, setCancelling] = useState(false);

  // Role editing
  const [editRoleTarget, setEditRoleTarget] = useState(null); // member row being edited
  const [editRoleValue, setEditRoleValue] = useState("");
  const [savingRole, setSavingRole] = useState(false);

  // Admin password reset
  const [resetTarget, setResetTarget] = useState(null);
  const [resetting, setResetting] = useState(false);
  const [resetResult, setResetResult] = useState(null); // { email, password }

  // Invite result shown after creation
  const [inviteResult, setInviteResult] = useState(null); // { link, token, password, email }

  // Notification settings
  const [notifyVia, setNotifyVia] = useState("none");
  const [notifyTarget, setNotifyTarget] = useState("");

  const members = data?.members || data || [];
  const pendingInvitations = invitationsData?.invitations || [];

  if (!orgId)
    return (
      <div className="py-16 text-center text-sm text-text-3">
        No organization selected.
      </div>
    );

  function resetInviteModal() {
    setInviteEmail("");
    setInviteRole(assignableRoles[0]?.value || "viewer");
    setInviteMode("email");
    setInvitePassword("");
    setGeneratePassword(true);
    setNotifyVia("none");
    setNotifyTarget("");
  }

  async function handleInvite() {
    setInviting(true);
    try {
      const payload = { email: inviteEmail.trim(), role: inviteRole };
      if (inviteMode === "password") {
        payload.auth_provider = "password";
        payload.generate_password = generatePassword;
        if (!generatePassword && invitePassword.trim()) {
          payload.password = invitePassword.trim();
        }
      }
      // Always include Slack notification when selected; derive handle from email if target empty
      if (notifyVia !== "none") {
        payload.notify_via = notifyVia;
        payload.notify_target = notifyTarget.trim()
          || `@${inviteEmail.trim().split("@")[0]}`;
      }
      const res = await organizationsAPI.inviteMember(orgId, payload);

      // Build shareable link and store result for display
      const inviteLink = buildAppUrl(`/invitations/${res.invitation.token}/accept`);
      setInviteResult({
        link: inviteLink,
        token: res.invitation.token,
        password: res.password || null,
        email: inviteEmail.trim(),
      });

      const notifStatus = res?.notification?.status;
      if (notifStatus === "queued") {
        showToast("Invitation created — Slack notification queued", "success");
      } else if (notifStatus === "failed") {
        showToast("Invitation created but Slack notification failed", "warning");
      } else {
        showToast("Invitation created", "success");
      }
      setInviteOpen(false);
      resetInviteModal();
      refetch();
      refetchInvitations();
    } catch (err) {
      showToast(err.message || "Failed to invite", "error");
    } finally {
      setInviting(false);
    }
  }

  async function handleRemove() {
    if (!removeTarget) return;
    setRemoving(true);
    try {
      await organizationsAPI.removeMember(
        orgId,
        removeTarget.user_id || removeTarget.id,
      );
      showToast("Member removed", "success");
      setRemoveTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to remove", "error");
    } finally {
      setRemoving(false);
    }
  }

  async function handleCancelInvitation() {
    if (!cancelTarget) return;
    setCancelling(true);
    try {
      await organizationsAPI.cancelInvitation(orgId, cancelTarget.id);
      showToast("Invitation cancelled", "success");
      setCancelTarget(null);
      refetchInvitations();
    } catch (err) {
      showToast(err.message || "Failed to cancel invitation", "error");
    } finally {
      setCancelling(false);
    }
  }

  function openEditRole(member) {
    setEditRoleTarget(member);
    setEditRoleValue(member.role || member.org_role || "viewer");
  }

  async function handleSaveRole() {
    if (!editRoleTarget) return;
    setSavingRole(true);
    try {
      await organizationsAPI.updateMember(
        orgId,
        editRoleTarget.user_id || editRoleTarget.id,
        { role: editRoleValue },
      );
      showToast("Role updated", "success");
      setEditRoleTarget(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update role", "error");
    } finally {
      setSavingRole(false);
    }
  }

  async function handleAdminResetPassword() {
    if (!resetTarget) return;
    setResetting(true);
    try {
      // Generate a new random password and send it to the backend
      const chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*";
      const newPassword = Array.from({ length: 16 }, () =>
        chars[Math.floor(Math.random() * chars.length)]
      ).join("");
      await organizationsAPI.updateMember(orgId, resetTarget.user_id || resetTarget.id, {
        password: newPassword,
      });
      setResetResult({ email: resetTarget.email || resetTarget.user_email, password: newPassword });
      setResetTarget(null);
      showToast("Password reset — share the new credentials with the member", "success");
    } catch (err) {
      showToast(err.message || "Failed to reset password", "error");
    } finally {
      setResetting(false);
    }
  }

  // Mirror the backend EmailStr / login-form validation so a member can never
  // be invited with an address they'd be unable to log in with.
  const isValidEmail = (value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
  const inviteEmailInvalid = inviteEmail.trim().length > 0 && !isValidEmail(inviteEmail);

  const inviteDisabled =
    !inviteEmail.trim() ||
    !isValidEmail(inviteEmail) ||
    (inviteMode === "password" &&
      !generatePassword &&
      !invitePassword.trim());

  const columns = [
    {
      key: "name",
      label: "Name",
      render: (r) => (
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-surface-3 text-xs font-semibold text-text">
            {(r.user_name || r.name || r.email || "?")[0].toUpperCase()}
          </div>
          <span className="font-medium text-text">
            {r.user_name || r.name || "—"}
          </span>
        </div>
      ),
    },
    {
      key: "email",
      label: "Email",
      render: (r) => r.email || r.user_email || "—",
    },
    {
      key: "role",
      label: "Role",
      render: (r) => {
        const roleLower = (r.role || r.org_role || "").toLowerCase();
        const isOwner = roleLower === "owner";
        const canEdit =
          hasPermission("members:write") &&
          !isOwner &&
          (r.user_id || r.id) !== user?.id;
        if (!canEdit) return <RoleBadge role={r.role || r.org_role || "member"} />;
        return (
          <button
            type="button"
            title="Change role"
            onClick={() => openEditRole(r)}
            className="group flex items-center gap-1.5 rounded-md border border-transparent px-1 py-0.5 hover:border-border hover:bg-surface-2 transition-colors"
          >
            <RoleBadge role={r.role || r.org_role || "member"} />
            <Pencil size={11} className="text-text-3 opacity-0 group-hover:opacity-100 transition-opacity" />
          </button>
        );
      },
    },
    {
      key: "joined",
      label: "Joined",
      render: (r) =>
        r.joined_at
          ? new Date(r.joined_at).toLocaleDateString()
          : "—",
    },
    {
      key: "actions",
      label: "",
      render: (r) => {
        const roleLower = (r.role || r.org_role || "").toLowerCase();
        const isOwner = roleLower === "owner";
        const isPasswordUser = (r.auth_provider || "password") === "password";
        return (
          <div className="flex items-center justify-end gap-2">
            {hasPermission("members:write") && isPasswordUser && (
              <button
                type="button"
                onClick={() => setResetTarget(r)}
                className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface-2 px-2.5 py-1 text-xs font-medium text-text-2 hover:border-amber/50 hover:bg-amber/10 hover:text-amber transition-colors"
              >
                <KeyRound size={12} />
                Reset Password
              </button>
            )}
            <button
              type="button"
              disabled={isOwner}
              title={isOwner ? "Owner cannot be removed" : "Remove member"}
              onClick={() => !isOwner && setRemoveTarget(r)}
              className={`rounded-sm p-1.5 text-text-3 ${
                isOwner
                  ? "cursor-not-allowed opacity-40"
                  : "hover:bg-surface-2 hover:text-rose"
              }`}
            >
              <Trash2 size={14} />
            </button>
          </div>
        );
      },
    },
  ];

  return (
    <div className="space-y-6">
      {/* ── Members table header ── */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Users className="h-5 w-5 text-cyan" />
          <h3 className="font-display text-base font-semibold text-text">
            Members{" "}
            <span className="text-sm font-normal text-text-3">
              ({Array.isArray(members) ? members.length : 0})
            </span>
          </h3>
        </div>
        {hasPermission("members:invite") && (
          <Button size="sm" onClick={() => setInviteOpen(true)}>
            <Plus size={14} /> Invite
          </Button>
        )}
      </div>

      <DataTable
        columns={columns}
        data={Array.isArray(members) ? members : []}
        loading={loading}
        emptyTitle="No members"
      />

      {/* ── Pending Invitations ── */}
      {hasPermission("members:read") && (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-text-3" />
            <h4 className="text-sm font-semibold text-text">
              Pending Invitations
              {pendingInvitations.length > 0 && (
                <span className="ml-1.5 text-xs font-normal text-text-3">
                  ({pendingInvitations.length})
                </span>
              )}
            </h4>
          </div>

          {invitationsLoading ? (
            <div className="h-16 animate-pulse rounded-md border border-border bg-surface" />
          ) : pendingInvitations.length === 0 ? (
            <p className="text-xs text-text-3">No pending invitations.</p>
          ) : (
            <div className="overflow-hidden rounded-md border border-border">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs uppercase tracking-wider text-text-3">
                    <th className="px-4 py-2.5 text-left">Email</th>
                    <th className="px-4 py-2.5 text-left">Role</th>
                    <th className="px-4 py-2.5 text-left">Expires</th>
                    <th className="px-4 py-2.5 text-left">Invite Link</th>
                    {hasPermission("members:invite") && (
                      <th className="px-4 py-2.5 text-right">Action</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {pendingInvitations.map((inv) => {
                    const link = buildAppUrl(`/invitations/${inv.token}/accept`);
                    return (
                      <tr key={inv.id} className="hover:bg-surface-2/30">
                        <td className="px-4 py-2.5 text-xs text-text">{inv.email}</td>
                        <td className="px-4 py-2.5">
                          <RoleBadge role={inv.role} />
                        </td>
                        <td className="px-4 py-2.5 text-xs text-text-3">
                          {new Date(inv.expires_at).toLocaleDateString()}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="flex items-center gap-1">
                            <InlineCopyLink
                              value={link}
                              label="Copy Link"
                              title="Copy full invite link"
                            />
                            <InlineCopyLink
                              value={inv.token}
                              label="Copy Token"
                              title="Copy bare token (for the Join organization form)"
                            />
                          </div>
                        </td>
                        {hasPermission("members:invite") && (
                          <td className="px-4 py-2.5 text-right">
                            <button
                              onClick={() => setCancelTarget(inv)}
                              className="rounded-sm p-1.5 text-text-3 hover:bg-surface-2 hover:text-rose"
                              title="Cancel invitation"
                            >
                              <X size={13} />
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ── Invite Modal ── */}
      <Modal
        open={inviteOpen}
        onClose={() => {
          setInviteOpen(false);
          resetInviteModal();
        }}
        title="Invite Member"
        wide
      >
        <div className="space-y-5">
          <div>
            <label className="mb-1.5 block text-sm font-medium text-text">
              Email <span className="text-rose">*</span>
            </label>
            <input
              autoFocus
              type="email"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              placeholder="colleague@company.com"
              aria-invalid={inviteEmailInvalid}
              className={`w-full rounded-md border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:ring-1 ${
                inviteEmailInvalid
                  ? "border-rose focus:border-rose focus:ring-rose/30"
                  : "border-border focus:border-accent focus:ring-accent/30"
              }`}
            />
            {inviteEmailInvalid && (
              <p className="mt-1 text-xs text-rose">Enter a valid email address.</p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Role
              </label>
              <Select
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value)}
                aria-label="Member role"
              >
                {assignableRoles.map((r) => (
                  <option key={r.value} value={r.value}>{r.label}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-text">
                Account setup
              </label>
              <Select
                value={inviteMode}
                onChange={(e) => setInviteMode(e.target.value)}
                aria-label="Invite mode"
              >
                <option value="email">Invite link (SSO / OAuth)</option>
                <option value="password">Admin-provisioned password</option>
              </Select>
            </div>
          </div>

          {inviteMode === "password" && (
            <div className="space-y-3 rounded-md border border-border bg-surface-2/30 p-4">
              <Checkbox
                checked={generatePassword}
                onChange={(e) => setGeneratePassword(e.target.checked)}
                label="Auto-generate password (shown once after creation)"
              />
              {!generatePassword && (
                <div>
                  <label className="mb-1.5 block text-xs text-text-3">
                    Password
                  </label>
                  <input
                    type="password"
                    value={invitePassword}
                    onChange={(e) => setInvitePassword(e.target.value)}
                    className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm text-text outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                    placeholder="Set initial password"
                  />
                </div>
              )}
            </div>
          )}

          {/* Notification section */}
          <div className="border-t border-border pt-4">
            <label className="mb-1.5 block text-sm font-medium text-text">
              Notify the invitee
            </label>
            <p className="mb-3 text-xs text-text-3">
              Optionally send a notification through a connected integration so
              the user knows they've been invited.
            </p>
            <Select
              value={notifyVia}
              onChange={(e) => {
                const val = e.target.value;
                setNotifyVia(val);
                // Auto-fill target with @email-prefix as a default DM handle
                if (val === "slack" && !notifyTarget && inviteEmail.trim()) {
                  setNotifyTarget(`@${inviteEmail.trim().split("@")[0]}`);
                }
              }}
              aria-label="Notification channel"
            >
              <option value="none">No notification</option>
              <option value="slack">Slack</option>
            </Select>

            {notifyVia === "slack" && (
              <div className="mt-3">
                <label className="mb-1.5 block text-xs text-text-3">
                  Slack channel or user{" "}
                  <span className="text-text-4">(defaults to DM if left blank)</span>
                </label>
                <div className="relative">
                  <Hash
                    size={14}
                    className="absolute left-3 top-1/2 -translate-y-1/2 text-text-3"
                  />
                  <input
                    value={notifyTarget}
                    onChange={(e) => setNotifyTarget(e.target.value)}
                    placeholder="general  or  @john.doe"
                    className="w-full rounded-md border border-border bg-bg py-2.5 pl-8 pr-3 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                  />
                </div>
                <p className="mt-1.5 text-[11px] text-text-3">
                  Enter a channel (e.g.{" "}
                  <code className="text-text-2">general</code>) or user handle
                  (e.g. <code className="text-text-2">@john</code>). Leave
                  blank to send a direct message to the invitee.
                </p>
              </div>
            )}
          </div>

          <div className="flex justify-end gap-3 pt-2">
            <Button
              variant="secondary"
              onClick={() => {
                setInviteOpen(false);
                resetInviteModal();
              }}
            >
              Cancel
            </Button>
            <Button
              onClick={handleInvite}
              loading={inviting}
              disabled={inviteDisabled}
            >
              {notifyVia !== "none"
                ? "Send Invite & Notify"
                : "Send Invite"}
            </Button>
          </div>
        </div>
      </Modal>

      {/* ── Invite Result Modal (shows link + generated password) ── */}
      <Modal
        open={!!inviteResult}
        onClose={() => setInviteResult(null)}
        title="Invitation Created"
      >
        {inviteResult && (
          <div className="space-y-5">
            <p className="text-sm text-text-2">
              {inviteResult.password
                ? <>Share the credentials and invite link below with{" "}
                    <span className="font-medium text-text">{inviteResult.email}</span>.
                    They must open the invite link and log in to join the organization.</>
                : <>Share the link below with{" "}
                    <span className="font-medium text-text">{inviteResult.email}</span>{" "}
                    so they can join the organization.</>
              }
            </p>

            {inviteResult.password && (
              <div className="space-y-3 rounded-md border border-amber/30 bg-amber/5 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold text-amber">
                  <KeyRound size={13} />
                  Generated Credentials — save these now, they won't be shown again
                </div>
                <CopyField label="Email" value={inviteResult.email} />
                <CopyField label="Password" value={inviteResult.password} />
              </div>
            )}

            <div className="space-y-3 rounded-md border border-border bg-surface-2/30 p-4">
              <CopyField
                label={<><LinkIcon size={12} className="mr-1 inline" />Invite Link</>}
                value={inviteResult.link}
              />
            </div>

            <div className="flex justify-end">
              <Button onClick={() => setInviteResult(null)}>Done</Button>
            </div>
          </div>
        )}
      </Modal>

      {/* ── Remove Member Confirm ── */}
      <ConfirmDialog
        open={!!removeTarget}
        onClose={() => setRemoveTarget(null)}
        onConfirm={handleRemove}
        title="Remove member?"
        message={`${removeTarget?.user_name || removeTarget?.name || "This member"} will lose access to the organization.`}
        confirmLabel="Remove"
        danger
        loading={removing}
      />

      {/* ── Cancel Invitation Confirm ── */}
      <ConfirmDialog
        open={!!cancelTarget}
        onClose={() => setCancelTarget(null)}
        onConfirm={handleCancelInvitation}
        title="Cancel invitation?"
        message={`The invitation for ${cancelTarget?.email || "this user"} will be revoked. They will no longer be able to use the invite link.`}
        confirmLabel="Cancel Invitation"
        danger
        loading={cancelling}
      />

      {/* ── Admin Reset Password Confirm ── */}
      <ConfirmDialog
        open={!!resetTarget}
        onClose={() => setResetTarget(null)}
        onConfirm={handleAdminResetPassword}
        title="Reset member password?"
        message={`A new temporary password will be generated for ${resetTarget?.user_name || resetTarget?.email || "this member"}. They will be required to change it on next login.`}
        confirmLabel="Reset Password"
        loading={resetting}
      />

      {/* ── Edit Role Modal ── */}
      <Modal
        open={!!editRoleTarget}
        onClose={() => setEditRoleTarget(null)}
        title="Change Member Role"
        wide
      >
        {editRoleTarget && (
          <div className="space-y-6">
            {/* Member identity */}
            <div className="flex items-center gap-3 rounded-lg border border-border bg-surface-2/40 px-4 py-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-surface-3 text-sm font-semibold text-text">
                {(editRoleTarget.user_name || editRoleTarget.name || editRoleTarget.email || "?")[0].toUpperCase()}
              </div>
              <div className="min-w-0">
                <p className="truncate font-medium text-text">
                  {editRoleTarget.user_name || editRoleTarget.name || "—"}
                </p>
                <p className="truncate text-xs text-text-3">
                  {editRoleTarget.email || editRoleTarget.user_email || "—"}
                </p>
              </div>
              <div className="ml-auto shrink-0">
                <RoleBadge role={editRoleTarget.role || editRoleTarget.org_role} />
              </div>
            </div>

            {/* Role picker */}
            <div>
              <label className="mb-2 block text-sm font-medium text-text">
                New Role
              </label>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {assignableRoles.map((r) => {
                  const selected = editRoleValue === r.value;
                  return (
                    <button
                      key={r.value}
                      type="button"
                      onClick={() => setEditRoleValue(r.value)}
                      className={`flex flex-col gap-1 rounded-lg border px-4 py-3 text-left transition-colors ${
                        selected
                          ? "border-accent bg-accent/10 text-text"
                          : "border-border bg-surface hover:border-border-2 hover:bg-surface-2 text-text-2"
                      }`}
                    >
                      <span className="text-sm font-semibold capitalize">{r.label}</span>
                      {r.description && (
                        <span className="text-[11px] leading-snug text-text-3">
                          {r.description}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex items-center justify-between border-t border-border pt-4">
              <p className="text-xs text-text-3">
                {editRoleValue === (editRoleTarget.role || editRoleTarget.org_role)
                  ? "No change — select a different role above."
                  : <>
                      Changing from{" "}
                      <span className="font-medium text-text-2 capitalize">{editRoleTarget.role || editRoleTarget.org_role}</span>
                      {" → "}
                      <span className="font-medium text-accent-2 capitalize">{editRoleValue}</span>
                    </>
                }
              </p>
              <div className="flex gap-3">
                <Button variant="secondary" onClick={() => setEditRoleTarget(null)}>
                  Cancel
                </Button>
                <Button
                  onClick={handleSaveRole}
                  loading={savingRole}
                  disabled={editRoleValue === (editRoleTarget.role || editRoleTarget.org_role)}
                >
                  Save Role
                </Button>
              </div>
            </div>
          </div>
        )}
      </Modal>

      {/* ── Reset Password Result Modal ── */}
      <Modal
        open={!!resetResult}
        onClose={() => setResetResult(null)}
        title="Password Reset"
      >
        {resetResult && (
          <div className="space-y-5">
            <p className="text-sm text-text-2">
              The password for <span className="font-medium text-text">{resetResult.email}</span> has been reset.
              Share these temporary credentials with the member — they will be required to set a new password on next login.
            </p>
            <div className="space-y-3 rounded-md border border-amber/30 bg-amber/5 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-amber">
                <KeyRound size={13} />
                Temporary Credentials — save these now
              </div>
              <CopyField label="Email" value={resetResult.email} />
              <CopyField label="Temporary Password" value={resetResult.password} />
            </div>
            <div className="flex justify-end">
              <Button onClick={() => setResetResult(null)}>Done</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}

// Small inline copy button for table cells
function InlineCopyLink({ value, label = "Copy Link", title = "Copy invite link" }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* unavailable */
    }
  }
  return (
    <button
      onClick={copy}
      title={copied ? "Copied!" : title}
      className="inline-flex items-center gap-1.5 rounded-sm px-2 py-1 text-[11px] font-medium text-accent-2 transition-colors hover:bg-accent/10"
    >
      {copied ? (
        <><Check size={11} className="text-emerald" /> Copied</>
      ) : (
        <><Copy size={11} /> {label}</>
      )}
    </button>
  );
}
