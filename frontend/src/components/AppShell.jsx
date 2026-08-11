import React, { useState, useRef, useEffect } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Shield,
  Settings,
  Search,
  Bell,
  ChevronDown,
  LogOut,
  Check,
  FolderOpen,
  ShieldCheck,
  Brain,
  BarChart2,
} from "lucide-react";
import { useAuth } from "../auth/useAuth.js";
import { ConfirmDialog } from "./ui/index.js";
const logoUrl = "/ct_logo_icon.svg";

const _runtimeEnv = (typeof window !== "undefined" && window._env_) || {};
const BRAIN_ENABLED =
  (_runtimeEnv.VITE_BRAIN_ENABLED ?? import.meta.env.VITE_BRAIN_ENABLED) === "true";

const NAV_ITEMS = [
  { path: "/dashboard", label: "Dashboard", icon: BarChart2 },
  { path: "/projects", label: "Projects", icon: FolderOpen },
  { path: "/governance", label: "Governance", icon: Shield },
  ...(BRAIN_ENABLED ? [{ path: "/brain/changes", label: "Brain", icon: Brain }] : []),
  { path: "/settings", label: "Settings", icon: Settings },
];

const PAGE_META = {
  "/dashboard": { title: "Dashboard", description: "AI-native engineering analytics — productivity, cost, quality, and delivery insights." },
  "/dashboard/security": { title: "Executive Dashboard", description: "Decision-first security posture overview — answers \"So what?\" in seconds." },
  "/projects": { title: "Projects", description: "Manage code analysis projects and repositories" },
  "/projects/new": { title: "New Project", description: "Create and configure a new analysis project" },
  "/governance": { title: "Governance", description: "Manage security policies that govern AI agent behavior" },
  "/governance/traces": { title: "Governance Traces", description: "Audit trail of all AI agent actions evaluated against your policies" },
  "/settings": { title: "Settings", description: "Manage your organization, team members, and security configuration" },
  "/brain/changes": { title: "Brain — Changes", description: "Every Change in flight, with readiness, owners, and timeline" },
  "/brain/graph": { title: "Brain — Graph", description: "Atom subgraph for the selected Change" },
  "/brain/review-queue": { title: "Brain — Review Queue", description: "Atoms quarantined by the confidence layer; admin reviewer accepts / rejects" },
  "/brain/admin/connectors": { title: "Brain — Connectors", description: "Upload generic-connector YAML, dry-run, and promote" },
};

function OrgInitials({ name }) {
  const initials = (name || "?")
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  return (
    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-gradient-to-br from-accent to-violet text-[11px] font-mono font-bold text-white">
      {initials}
    </div>
  );
}

function UserAvatar({ name }) {
  const initial = (name || "U")[0].toUpperCase();
  return (
    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent to-cyan text-xs font-bold text-white">
      {initial}
    </div>
  );
}

function NavItem({ item, active }) {
  const Icon = item.icon;
  return (
    <Link
      to={item.path}
      className={`group relative flex items-center gap-3 rounded-sm px-3 py-2 text-sm font-medium transition-colors ${
        active
          ? "bg-accent/10 text-accent-2"
          : "text-text-2 hover:bg-surface-2 hover:text-text"
      }`}
    >
      {active && (
        <span className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-accent-2" />
      )}
      <Icon className="h-[18px] w-[18px] shrink-0" />
      <span>{item.label}</span>
      {item.badge && (
        <span className="ml-auto inline-flex items-center rounded-full bg-emerald/15 px-1.5 py-0.5 text-[10px] font-semibold leading-none text-emerald">
          {item.badge}
        </span>
      )}
    </Link>
  );
}

function OrgSwitcher({ user, switchOrganization }) {
  const [open, setOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const ref = useRef(null);
  const navigate = useNavigate();

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const orgs = user?.organizations ?? [];
  const orgName = user?.orgName || user?.currentOrgName || "No organization";
  const orgRole = user?.orgRole || user?.currentOrgRole || "";

  return (
    <div className="relative px-3" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((p) => !p)}
        className="flex w-full items-center gap-3 rounded-md border border-border bg-surface px-3 py-2.5 text-left transition-colors hover:border-border-hover"
      >
        <OrgInitials name={orgName} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium text-text">{orgName}</div>
          <div className="text-xs text-text-3 capitalize">{orgRole || "Member"}</div>
        </div>
        <ChevronDown className={`h-4 w-4 shrink-0 text-text-3 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

        {open && orgs.length > 1 && (
          <div className="absolute left-3 right-3 top-full z-50 mt-1 overflow-hidden rounded-md border border-border bg-surface-2 shadow-lg">
            {orgs.map((org) => {
              const isCurrent = org.id === user?.orgId;
              return (
                <button
                  key={org.slug || org.id}
                  disabled={isCurrent || switching}
                  onClick={async () => {
                    if (isCurrent) return;
                    setOpen(false);
                    setSwitching(true);
                    try {
                      await switchOrganization(org.slug);
                      navigate("/dashboard", { replace: true });
                    } catch {
                      /* error already logged in context */
                    } finally {
                      setSwitching(false);
                    }
                  }}
                  className={`flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm transition-colors ${
                    isCurrent
                      ? "cursor-default opacity-60"
                      : "hover:bg-surface-3"
                  }`}
                >
                  <OrgInitials name={org.display_name || org.name || org.slug} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium text-text">{org.display_name || org.name || org.slug}</div>
                    <div className="text-xs text-text-3 capitalize">{org.role || "member"}</div>
                  </div>
                  {isCurrent && <Check className="h-4 w-4 text-emerald shrink-0" />}
                </button>
              );
            })}
          </div>
        )}
    </div>
  );
}

export default function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout, switchOrganization } = useAuth();
  const currentPath = location.pathname;

  const metaKey = Object.keys(PAGE_META).find(
    (p) => currentPath === p || currentPath.startsWith(p + "/")
  );
  const meta = PAGE_META[metaKey] || { title: "CognitivTrust", description: "" };

  const [logoutOpen, setLogoutOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logout();
      navigate("/auth", { replace: true });
    } finally {
      setLoggingOut(false);
      setLogoutOpen(false);
    }
  };

  return (
    <div className="grid h-screen grid-cols-[288px_1fr] bg-bg">
      <aside className="flex h-full flex-col border-r border-border bg-bg-2">
        <div className="flex shrink-0 items-center gap-2.5 px-5 pt-6 pb-5">
          <img src={logoUrl} alt="" className="h-7 w-7" />
          <span className="font-display text-[15px] font-bold tracking-tight text-text">
            CognitivTrust
          </span>
        </div>

        <OrgSwitcher user={user} switchOrganization={switchOrganization} />

        <nav className="mt-5 flex-1 space-y-0.5 overflow-y-auto px-3">
          {NAV_ITEMS.map((item) => (
            <NavItem
              key={item.path}
              item={item}
              active={currentPath === item.path || currentPath.startsWith(item.path + "/")}
            />
          ))}
          {(user?.roles?.some((r) => ["CTAdmin", "CTSales", "CTSupport"].includes(r)) ||
            ["CTAdmin", "CTSales", "CTSupport"].includes(user?.platformRole)) && (
            <NavItem
              item={{ path: "/admin", label: "Admin", icon: ShieldCheck }}
              active={currentPath.startsWith("/admin")}
            />
          )}
        </nav>

        <div className="shrink-0 border-t border-border px-4 py-4">
          <div className="flex items-center gap-3">
            <UserAvatar name={user?.userName} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium text-text">{user?.userName || "User"}</div>
              <div className="truncate text-xs text-text-3">{user?.email || ""}</div>
            </div>
            <button
              onClick={() => setLogoutOpen(true)}
              title="Sign out"
              className="flex h-8 w-8 items-center justify-center rounded-md text-text-3 transition-colors hover:bg-surface-2 hover:text-rose"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>

        <ConfirmDialog
          open={logoutOpen}
          onClose={() => setLogoutOpen(false)}
          onConfirm={handleLogout}
          title="Sign out?"
          message="Please ensure you have saved all your work before logging out. Any unsaved changes will be lost."
          confirmLabel="Log out"
          danger
          loading={loggingOut}
        />
      </aside>

      <main className="flex flex-col overflow-hidden">
        <header className="flex shrink-0 items-center justify-between border-b border-border px-10 py-5">
          <div>
            <h1 className="font-display text-2xl font-bold text-text">{meta.title}</h1>
            {meta.description && (
              <p className="mt-0.5 text-sm text-text-2">{meta.description}</p>
            )}
          </div>
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-1.5">
              <Search className="h-4 w-4 text-text-3" />
              <input
                type="text"
                placeholder="Search…"
                className="w-48 bg-transparent text-sm text-text placeholder:text-text-3 outline-none"
              />
            </div>
            <button
              type="button"
              className="flex h-9 w-9 items-center justify-center rounded-md border border-border text-text-2 transition-colors hover:border-border-hover hover:text-text"
            >
              <Bell className="h-[18px] w-[18px]" />
            </button>
            <Link
              to="/settings"
              className="flex h-9 w-9 items-center justify-center rounded-md border border-border text-text-2 transition-colors hover:border-border-hover hover:text-text"
            >
              <Settings className="h-[18px] w-[18px]" />
            </Link>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto px-10 pt-8 pb-12">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
