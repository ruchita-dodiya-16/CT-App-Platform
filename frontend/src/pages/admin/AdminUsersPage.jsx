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
} from "../../components/ui/index.js";
import { Users, Plus, Search, ShieldCheck, Building2 } from "lucide-react";

const CT_ROLES = [
  { value: "", label: "None" },
  { value: "CTAdmin", label: "CT Admin" },
  { value: "CTSales", label: "CT Sales" },
  { value: "CTSupport", label: "CT Support" },
];

function PlatformRoleBadge({ role }) {
  if (!role) return null;
  const colors = {
    CTAdmin: "bg-rose/10 text-rose border-rose/20",
    CTSales: "bg-amber/10 text-amber border-amber/20",
    CTSupport: "bg-cyan/10 text-cyan border-cyan/20",
  };
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[11px] font-semibold ${colors[role] || "bg-surface-3 text-text-3 border-border"}`}
    >
      <ShieldCheck size={10} />
      {role}
    </span>
  );
}

function CreateUserModal({ open, onClose, onCreated }) {
  const [email, setEmail] = useState("");
  const [userName, setUserName] = useState("");
  const [password, setPassword] = useState("");
  const [saving, setSaving] = useState(false);

  function reset() {
    setEmail("");
    setUserName("");
    setPassword("");
  }

  async function handleCreate() {
    if (!email.trim() || !userName.trim()) return;
    setSaving(true);
    try {
      await platformAdminAPI.createUser({
        email: email.trim(),
        user_name: userName.trim(),
        password: password.trim() || undefined,
      });
      showToast("User created", "success");
      reset();
      onClose();
      onCreated?.();
    } catch (err) {
      showToast(err.message || "Failed to create user", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Create User">
      <div className="space-y-4">
        <div>
          <label className="mb-1 block text-sm font-medium text-text">
            Email <span className="text-rose">*</span>
          </label>
          <input
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="user@example.com"
            className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-text">
            Name <span className="text-rose">*</span>
          </label>
          <input
            value={userName}
            onChange={(e) => setUserName(e.target.value)}
            placeholder="Jane Doe"
            className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-text">
            Password
          </label>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Leave empty for SSO-only"
            className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
          />
        </div>
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={handleCreate}
            loading={saving}
            disabled={!email.trim() || !userName.trim()}
          >
            Create
          </Button>
        </div>
      </div>
    </Modal>
  );
}

export default function AdminUsersPage() {
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [roleEditUser, setRoleEditUser] = useState(null);
  const [selectedRole, setSelectedRole] = useState("");
  const [savingRole, setSavingRole] = useState(false);

  const fetchUsers = useCallback(
    () =>
      platformAdminAPI.listUsers({
        search: search || undefined,
        limit: 100,
      }),
    [search],
  );

  const { data, loading, refetch } = useAPI(fetchUsers, [search]);
  const users = data?.users || [];

  async function handleSaveRole() {
    if (!roleEditUser) return;
    setSavingRole(true);
    try {
      await platformAdminAPI.updateUserRoles(roleEditUser.id, {
        platform_role: selectedRole || null,
      });
      showToast("Role updated", "success");
      setRoleEditUser(null);
      refetch();
    } catch (err) {
      showToast(err.message || "Failed to update role", "error");
    } finally {
      setSavingRole(false);
    }
  }

  const columns = [
    {
      key: "user",
      label: "User",
      render: (r) => (
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-surface-3 text-xs font-semibold text-text">
            {(r.user_name || r.email || "?")[0].toUpperCase()}
          </div>
          <div>
            <div className="font-medium text-text">
              {r.user_name || "—"}
            </div>
            <div className="text-xs text-text-3">{r.email}</div>
          </div>
        </div>
      ),
    },
    {
      key: "auth",
      label: "Auth",
      render: (r) => (
        <span className="text-xs text-text-3">
          {r.auth_provider || "password"}
        </span>
      ),
    },
    {
      key: "platform_role",
      label: "Platform Role",
      render: (r) =>
        r.platform_role ? (
          <PlatformRoleBadge role={r.platform_role} />
        ) : (
          <span className="text-xs text-text-3">—</span>
        ),
    },
    {
      key: "orgs",
      label: "Organizations",
      render: (r) =>
        r.memberships?.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {r.memberships.slice(0, 3).map((m, i) => (
              <span
                key={i}
                className="inline-flex items-center gap-1 rounded-sm bg-surface-3 px-1.5 py-0.5 text-[10px] text-text-3"
              >
                <Building2 size={10} />
                {m.org_name || `Org #${m.org_id}`}
              </span>
            ))}
            {r.memberships.length > 3 && (
              <span className="text-[10px] text-text-3">
                +{r.memberships.length - 3} more
              </span>
            )}
          </div>
        ) : (
          <span className="text-xs text-text-3">—</span>
        ),
    },
    {
      key: "status",
      label: "Status",
      render: (r) =>
        r.is_active ? (
          <Badge variant="connected">Active</Badge>
        ) : (
          <Badge variant="warning">Inactive</Badge>
        ),
    },
    {
      key: "actions",
      label: "",
      render: (r) => (
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            setRoleEditUser(r);
            setSelectedRole(r.platform_role || "");
          }}
        >
          Roles
        </Button>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-display text-xl font-bold text-text">Users</h1>
          <p className="mt-1 text-sm text-text-3">
            Manage platform users and CT team roles
          </p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus size={14} /> Create User
        </Button>
      </div>

      <div className="flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2">
        <Search size={14} className="text-text-3" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search by name or email..."
          className="flex-1 bg-transparent text-sm text-text placeholder:text-text-3 outline-none"
        />
      </div>

      <DataTable
        columns={columns}
        data={users}
        loading={loading}
        emptyTitle="No users"
      />

      <CreateUserModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={refetch}
      />

      <Modal
        open={!!roleEditUser}
        onClose={() => setRoleEditUser(null)}
        title={`Manage Role — ${roleEditUser?.user_name || ""}`}
      >
        <div className="space-y-4">
          <p className="text-sm text-text-3">
            Assign a CognitivTrust platform role to this user. This determines
            access to the admin panel.
          </p>
          <Select
            value={selectedRole}
            onChange={(e) => setSelectedRole(e.target.value)}
            aria-label="Platform role"
          >
            {CT_ROLES.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </Select>
          <div className="flex justify-end gap-3 pt-2">
            <Button
              variant="secondary"
              onClick={() => setRoleEditUser(null)}
            >
              Cancel
            </Button>
            <Button onClick={handleSaveRole} loading={savingRole}>
              Save
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
