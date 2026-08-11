import React from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  ArrowLeft,
  Building2,
  Users,
  Shield,
  Link2,
  FileText,
  Lock,
  Key,
  GitBranch,
} from "lucide-react";
import { usePermissionContext } from "../contexts/PermissionContext.jsx";
import { FEATURE_API_KEYS } from "../runtime-env.js";

const SETTINGS_NAV = [
  { path: "general", label: "General", icon: Building2, permission: "organization:read" },
  { path: "members", label: "Members", icon: Users, permission: "members:read" },
  { path: "roles", label: "Roles", icon: Shield, permission: "roles:read" },
  // Plan §4.4 Repo RBAC — admin surface for per-member repo allowlists.
  { path: "repo-access", label: "Repository Access", icon: GitBranch, permission: "members:read" },
  { path: "integrations", label: "Integrations", icon: Link2, permission: "plugins:read" },
  { path: "documents", label: "Documents", icon: FileText, permission: "documents:read" },
  { path: "sso", label: "SSO", icon: Lock, permission: "sso:read" },
  // API Keys nav entry — only shown when VITE_FEATURE_API_KEYS=true
  { path: "api-keys", label: "API Keys", icon: Key, permission: "api_keys:read", featureEnabled: FEATURE_API_KEYS },
];

function SettingsNavItem({ item, active }) {
  const Icon = item.icon;
  return (
    <Link
      to={`/settings/${item.path}`}
      className={`group relative flex items-center gap-3 rounded-sm px-3 py-2 text-sm font-medium transition-colors ${
        active
          ? "bg-accent/10 text-accent-2"
          : "text-text-2 hover:bg-surface-2 hover:text-text"
      }`}
    >
      {active && (
        <span className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-accent-2" />
      )}
      <Icon className="h-[16px] w-[16px] shrink-0" />
      <span>{item.label}</span>
    </Link>
  );
}

export default function SettingsLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const { hasPermission } = usePermissionContext();
  const currentPath = location.pathname;

  const visibleItems = SETTINGS_NAV.filter(
    (item) =>
      (item.featureEnabled === undefined || item.featureEnabled) &&
      (!item.permission || hasPermission(item.permission))
  );

  return (
    <div className="grid grid-cols-[220px_1fr] -mx-10 -mt-8 -mb-12 h-full">
      <aside className="flex flex-col border-r border-border bg-bg-2 px-3 py-5">
        <button
          onClick={() => navigate("/dashboard")}
          className="mb-4 flex items-center gap-2 rounded-sm px-3 py-1.5 text-sm text-text-2 transition-colors hover:text-text"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back</span>
        </button>

        <div className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-widest text-text-3">
          Settings
        </div>

        <nav className="space-y-0.5">
          {visibleItems.map((item) => (
            <SettingsNavItem
              key={item.path}
              item={item}
              active={
                currentPath === `/settings/${item.path}` ||
                currentPath.startsWith(`/settings/${item.path}/`)
              }
            />
          ))}
        </nav>
      </aside>

      <div className="h-full overflow-y-auto px-8 py-6">
        <Outlet />
      </div>
    </div>
  );
}
