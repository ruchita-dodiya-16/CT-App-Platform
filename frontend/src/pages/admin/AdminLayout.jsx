import React from "react";
import { Link, Outlet, useLocation, Navigate } from "react-router-dom";
import {
  LayoutDashboard,
  Building2,
  Users,
  CreditCard,
  BarChart3,
  ArrowLeft,
  ShieldCheck,
} from "lucide-react";
import { useAuth } from "../../auth/useAuth.js";

const CT_ROLES = ["CTAdmin", "CTSales", "CTSupport"];

const NAV = [
  { path: "/admin/overview", label: "Overview", icon: LayoutDashboard },
  { path: "/admin/organizations", label: "Organizations", icon: Building2 },
  { path: "/admin/users", label: "Users", icon: Users },
  { path: "/admin/plans", label: "Plans", icon: CreditCard },
  { path: "/admin/analytics", label: "Analytics", icon: BarChart3 },
];

function isPlatformAdmin(user) {
  if (!user) return false;
  const roles = user.roles || [];
  if (roles.some((r) => CT_ROLES.includes(r))) return true;
  if (CT_ROLES.includes(user.platformRole)) return true;
  return false;
}

export default function AdminLayout() {
  const { user } = useAuth();
  const location = useLocation();

  if (!isPlatformAdmin(user)) {
    return <Navigate to="/dashboard" replace />;
  }

  return (
    <div className="flex min-h-screen bg-bg">
      {/* Sidebar */}
      <aside className="flex w-60 shrink-0 flex-col border-r border-border bg-surface">
        <div className="flex items-center gap-3 border-b border-border px-5 py-4">
          <ShieldCheck className="h-5 w-5 text-accent-2" />
          <span className="font-display text-sm font-bold text-text">
            Platform Admin
          </span>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-4">
          {NAV.map((item) => {
            const Icon = item.icon;
            const active = location.pathname.startsWith(item.path);
            return (
              <Link
                key={item.path}
                to={item.path}
                className={`group relative flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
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
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-border px-3 py-3">
          <Link
            to="/dashboard"
            className="flex items-center gap-2 rounded-md px-3 py-2 text-sm text-text-3 hover:bg-surface-2 hover:text-text"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to Platform
          </Link>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-auto">
        <div className="mx-auto max-w-6xl px-8 py-8">
          <Outlet />
        </div>
      </main>
    </div>
  );
}

export { isPlatformAdmin };
