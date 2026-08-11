import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Shield, Plus, Trash2 } from "lucide-react";

import { useAuth } from "../../auth/useAuth.js";
import { usePermissionContext } from "../../contexts/PermissionContext.jsx";
import { organizationsAPI, apiRequest } from "../../services/api.js";
import { showToast } from "../../components/Toast.jsx";
import { Button, Modal, DataTable } from "../../components/ui/index.js";

/**
 * Repo RBAC admin page (Plan §4.4 / Phase H).
 *
 * Allows org admins to view per-member repo allowlists and grant or
 * revoke individual ACL rows. The page is intentionally minimal — it
 * sits behind ``members:write`` so the same permission that lets you
 * change a member's role lets you change their repo allowlist.
 */
export default function SettingsRepoAccessPage() {
  const { user } = useAuth();
  const { hasPermission, isOrgAdmin } = usePermissionContext();
  const orgId = user?.org_id ?? user?.orgId;

  const canEdit = hasPermission("members:write") || isOrgAdmin;

  const [members, setMembers] = useState([]);
  const [repos, setRepos] = useState([]);
  const [selectedMember, setSelectedMember] = useState(null);
  const [memberAcl, setMemberAcl] = useState(null);
  const [loading, setLoading] = useState(false);
  const [assignOpen, setAssignOpen] = useState(false);
  const [assignRepoId, setAssignRepoId] = useState("");
  const [assignLevel, setAssignLevel] = useState("read");

  const loadMembers = useCallback(async () => {
    if (!orgId) return;
    setLoading(true);
    try {
      const data = await organizationsAPI.getMembers(orgId);
      setMembers(Array.isArray(data) ? data : data?.members || []);
    } catch (err) {
      showToast({
        type: "error",
        title: "Failed to load members",
        description: String(err?.message || err),
      });
    } finally {
      setLoading(false);
    }
  }, [orgId]);

  const loadRepos = useCallback(async () => {
    if (!orgId) return;
    try {
      const data = await apiRequest(`/v1/organizations/${orgId}/repositories`);
      setRepos(Array.isArray(data) ? data : data?.repositories || []);
    } catch (err) {
      // Older deployments may not have this listing endpoint — fall back
      // to an empty list and let the admin enter repo IDs directly.
      if (err?.response?.status && err.response.status !== 404) {
        showToast({
          type: "error",
          title: "Failed to load repositories",
          description: String(err?.message || err),
        });
      }
      setRepos([]);
    }
  }, [orgId]);

  const loadAclFor = useCallback(
    async (memberId) => {
      if (!orgId || !memberId) return;
      try {
        const data = await apiRequest(
          `/v1/organizations/${orgId}/members/${memberId}/repo-access`,
        );
        setMemberAcl(data);
      } catch (err) {
        showToast({
          type: "error",
          title: "Failed to load ACL",
          description: String(err?.message || err),
        });
      }
    },
    [orgId],
  );

  useEffect(() => {
    loadMembers();
    loadRepos();
  }, [loadMembers, loadRepos]);

  useEffect(() => {
    if (selectedMember) loadAclFor(selectedMember.user_id || selectedMember.id);
  }, [selectedMember, loadAclFor]);

  const memberColumns = useMemo(
    () => [
      { key: "name", label: "Name", render: (m) => m.full_name || m.email || m.user_name || "—" },
      { key: "email", label: "Email", render: (m) => m.email || "—" },
      { key: "role", label: "Role", render: (m) => m.role || "member" },
      {
        key: "actions",
        label: "",
        align: "right",
        render: (m) => (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setSelectedMember(m)}
          >
            Manage
          </Button>
        ),
      },
    ],
    [],
  );

  const handleAssign = async () => {
    if (!selectedMember || !assignRepoId) return;
    const memberId = selectedMember.user_id || selectedMember.id;
    try {
      await apiRequest(
        `/v1/organizations/${orgId}/members/${memberId}/repo-access`,
        {
          method: "POST",
          body: JSON.stringify({
            repo_id: Number(assignRepoId),
            permission_level: assignLevel,
          }),
        },
      );
      showToast({ type: "success", title: "Repo access granted" });
      setAssignOpen(false);
      setAssignRepoId("");
      setAssignLevel("read");
      loadAclFor(memberId);
    } catch (err) {
      showToast({
        type: "error",
        title: "Failed to grant access",
        description: String(err?.message || err),
      });
    }
  };

  const handleRevoke = async (repoId) => {
    if (!selectedMember || !repoId) return;
    const memberId = selectedMember.user_id || selectedMember.id;
    try {
      await apiRequest(
        `/v1/organizations/${orgId}/members/${memberId}/repo-access/${repoId}`,
        { method: "DELETE" },
      );
      showToast({ type: "success", title: "Repo access revoked" });
      loadAclFor(memberId);
    } catch (err) {
      showToast({
        type: "error",
        title: "Failed to revoke access",
        description: String(err?.message || err),
      });
    }
  };

  if (!canEdit) {
    return (
      <div className="p-6 text-sm text-text-2">
        You need <code>members:write</code> to manage repository access.
      </div>
    );
  }

  return (
    <div className="space-y-6 p-6">
      <header className="flex items-start gap-3">
        <Shield size={20} className="mt-0.5 text-accent" />
        <div>
          <h1 className="text-lg font-semibold text-text">Repository Access</h1>
          <p className="text-sm text-text-2">
            Grant individual members access to specific repositories. Owners,
            admins, and managers automatically have access to every repo.
            Members without explicit ACL rows fall back to org-wide access
            until you grant at least one row.
          </p>
        </div>
      </header>

      <section>
        <h2 className="mb-2 text-sm font-semibold text-text-2">Members</h2>
        <DataTable
          columns={memberColumns}
          rows={members}
          loading={loading}
          rowKey={(m) => m.user_id || m.id}
          empty="No members in this organization."
        />
      </section>

      {selectedMember && memberAcl && (
        <section className="rounded-md border border-border bg-surface p-4">
          <header className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-text">
                Access for{" "}
                {selectedMember.full_name || selectedMember.email || `user ${selectedMember.user_id}`}
              </h2>
              <p className="text-xs text-text-3">
                Mode:{" "}
                <span className="font-mono text-text-2">{memberAcl.repo_access_mode}</span>
                {memberAcl.repo_access_mode === "all" && (
                  <span className="ml-1">
                    (this member sees every repo in the org)
                  </span>
                )}
              </p>
            </div>
            <Button size="sm" onClick={() => setAssignOpen(true)} icon={<Plus size={14} />}>
              Grant access
            </Button>
          </header>
          {(memberAcl.rows || []).length === 0 ? (
            <p className="text-sm text-text-3">No ACL rows yet.</p>
          ) : (
            <ul className="divide-y divide-border">
              {memberAcl.rows.map((row) => (
                <li
                  key={row.repo_id}
                  className="flex items-center justify-between py-2 text-sm"
                >
                  <div>
                    <span className="font-mono text-text">{row.full_name}</span>
                    <span className="ml-2 rounded-full bg-accent/10 px-2 py-0.5 text-[10px] uppercase tracking-wide text-accent-2">
                      {row.permission_level}
                    </span>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    icon={<Trash2 size={14} />}
                    onClick={() => handleRevoke(row.repo_id)}
                    aria-label={`Revoke access to ${row.full_name}`}
                  >
                    Revoke
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <Modal open={assignOpen} onClose={() => setAssignOpen(false)} title="Grant repository access">
        <div className="space-y-3 p-4">
          <label className="block text-xs font-medium text-text-2">Repository</label>
          {repos.length > 0 ? (
            <select
              value={assignRepoId}
              onChange={(e) => setAssignRepoId(e.target.value)}
              className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
            >
              <option value="">Select a repo…</option>
              {repos.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.full_name || r.name || `repo ${r.id}`}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="number"
              placeholder="Repository ID"
              value={assignRepoId}
              onChange={(e) => setAssignRepoId(e.target.value)}
              className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
            />
          )}
          <label className="block text-xs font-medium text-text-2">Permission</label>
          <select
            value={assignLevel}
            onChange={(e) => setAssignLevel(e.target.value)}
            className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
          >
            <option value="read">read</option>
            <option value="write">write</option>
            <option value="admin">admin</option>
          </select>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" onClick={() => setAssignOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleAssign} disabled={!assignRepoId}>
              Grant
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
