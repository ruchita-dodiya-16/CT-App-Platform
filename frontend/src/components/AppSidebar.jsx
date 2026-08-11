import React, { useState } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { usePermissions } from "../hooks/usePermissions.js";
import { ConfirmDialog } from "./ui/index.js";
import {
  Settings,
  Shield,
  Building2,
  Users,
  ShieldCheck,
  Sparkles,
  GitBranch,
  Wrench,
  LogOut,
  ChevronDown,
  ChevronRight,
  AlertCircle,
  AlertTriangle,
  TrendingUp,
  Server,
  Activity,
  LayoutDashboard,
  Network,
  BookOpen,
} from "lucide-react";
const logoUrl = "/ct_logo_icon.svg";

// Usage Indicator Component - handles data from PermissionContext
function UsageIndicator({ currentUsage, usageLimits }) {
  // Extract usage from the context structure (user_usage or org_usage)
  const userUsage = currentUsage?.user?.monthly_usage_usd || 0;
  const orgUsage = currentUsage?.organization?.monthly_usage_usd || 0;

  // Get limits from member, org, or user level
  const memberLimit = usageLimits?.member?.monthly_limit_usd;
  const orgLimit = usageLimits?.organization?.monthly_limit_usd;
  const userLimit = usageLimits?.user?.monthly_limit_usd;

  // Use the most specific limit available
  const monthlyLimit = memberLimit || orgLimit || userLimit || 10;
  const dailyLimit = monthlyLimit / 30;

  // Use user's personal usage for display
  const monthlyUsed = userUsage;
  const dailyUsed = currentUsage?.user?.daily_usage_usd != null
    ? currentUsage.user.daily_usage_usd
    : monthlyUsed / 30;


  const monthlyPercent = monthlyLimit > 0 ? Math.min((monthlyUsed / monthlyLimit) * 100, 100) : 0;
  const dailyPercent = dailyLimit > 0 ? Math.min((dailyUsed / dailyLimit) * 100, 100) : 0;

  const isMonthlyWarning = monthlyPercent >= 85 && monthlyPercent < 100;
  const isMonthlyError = monthlyPercent >= 100;
  const isDailyWarning = dailyPercent >= 85 && dailyPercent < 100;
  const isDailyError = dailyPercent >= 100;

  const hasWarning = isMonthlyWarning || isDailyWarning;
  const hasError = isMonthlyError || isDailyError;

  return (
    <div className={`mx-3 mt-2 px-3 py-2 rounded-xl border ${
      hasError ? 'bg-red-50 border-red-200' :
      hasWarning ? 'bg-amber-50 border-amber-200' :
      'bg-slate-50 border-slate-200'
    }`}>
      <div className="flex items-center gap-2 mb-2">
        {hasError ? (
          <AlertCircle className="h-4 w-4 text-red-500" />
        ) : hasWarning ? (
          <AlertTriangle className="h-4 w-4 text-amber-500" />
        ) : (
          <TrendingUp className="h-4 w-4 text-slate-400" />
        )}
        <span className={`text-xs font-medium ${
          hasError ? 'text-red-700' : hasWarning ? 'text-amber-700' : 'text-slate-700'
        }`}>
          Your Usage
        </span>
      </div>

      {/* Monthly Usage */}
      <div className="mb-1.5">
        <div className="flex items-center justify-between text-[10px] mb-0.5">
          <span className={isMonthlyError ? 'text-red-600 font-medium' : isMonthlyWarning ? 'text-amber-600' : 'text-slate-500'}>
            Monthly
          </span>
          <span className={isMonthlyError ? 'text-red-600 font-medium' : isMonthlyWarning ? 'text-amber-600' : 'text-slate-600'}>
            ${monthlyUsed.toFixed(2)} / ${monthlyLimit.toFixed(2)}
          </span>
        </div>
        <div className="w-full h-1.5 bg-slate-200 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full transition-all ${
              isMonthlyError ? 'bg-red-500' : isMonthlyWarning ? 'bg-amber-500' : 'bg-emerald-500'
            }`}
            style={{ width: `${monthlyPercent}%` }}
          />
        </div>
      </div>

      {/* Daily Usage */}
      <div>
        <div className="flex items-center justify-between text-[10px] mb-0.5">
          <span className={isDailyError ? 'text-red-600 font-medium' : isDailyWarning ? 'text-amber-600' : 'text-slate-500'}>
            Daily
          </span>
          <span className={isDailyError ? 'text-red-600 font-medium' : isDailyWarning ? 'text-amber-600' : 'text-slate-600'}>
            ${dailyUsed.toFixed(2)} / ${dailyLimit.toFixed(2)}
          </span>
        </div>
        <div className="w-full h-1.5 bg-slate-200 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full transition-all ${
              isDailyError ? 'bg-red-500' : isDailyWarning ? 'bg-amber-500' : 'bg-emerald-500'
            }`}
            style={{ width: `${dailyPercent}%` }}
          />
        </div>
      </div>

      {/* Status Messages */}
      {isDailyError && !isMonthlyError && (
        <div className="mt-1.5 text-[10px] text-red-600 font-medium">
          Daily limit reached. Resets tomorrow.
        </div>
      )}
      {isMonthlyError && (
        <div className="mt-1.5 text-[10px] text-red-600 font-medium">
          Monthly limit reached. Contact admin.
        </div>
      )}
    </div>
  );
}

export default function AppSidebar() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, logout } = useAuth();
  const {
    isPlatformAdmin,
    isOrgAdmin,
    isOrgOwner,
    canAccessAgent,
    canOnboardRepos,
    canManageOrg,
    hasPermission,
    usageLimits,
    currentUsage
  } = usePermissions();

  const [expandedSections, setExpandedSections] = useState({
    security: true,
    management: false,
    triage: false,
  });
  const [logoutOpen, setLogoutOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logout();
      window.location.href = "/";
    } finally {
      setLoggingOut(false);
      setLogoutOpen(false);
    }
  };

  // Map nested routes to their parent nav items
  const getActiveNavPath = (pathname) => {
    // Assessment pages belong to Code Analysis
    if (pathname.startsWith('/assessment/')) return '/code-analysis';
    // Build analysis detail pages belong to Build Analysis
    if (pathname.startsWith('/build-analysis/')) return '/build-analysis';
    // Repos pages belong to Repositories
    if (pathname.startsWith('/repos/')) return '/repos/onboarding';
    // Project Analysis canvas/detail belongs to Project Analysis
    if (pathname.startsWith('/project-analysis/')) return '/project-analysis';
    // Chat pages belong to Prompt Enrichment
    if (pathname.startsWith('/chat/')) return '/prompt-enrichment';
    // Triage pages belong to Triage section
    if (pathname.startsWith('/vulnerability-triage/')) {
      if (pathname === '/vulnerability-triage/dashboard') return '/vulnerability-triage/dashboard';
      if (pathname === '/vulnerability-triage/repositories') return '/vulnerability-triage/repositories';
      if (pathname.match(/^\/vulnerability-triage\/\d+$/)) return '/vulnerability-triage';
      return '/vulnerability-triage';
    }
    return pathname;
  };

  // For section sub-items: only the exact route is active (no "starts with" so only one item is highlighted)
  const isActive = (path, isSectionItem = false) => {
    const currentPath = location.pathname;
    // Section submenu: exact match only so switching between Dashboard and Vulnerability Triage clears the other
    if (isSectionItem) {
      if (currentPath === path) return true;
      // Detail page /vulnerability-triage/123 is active for parent /vulnerability-triage
      if (path === '/vulnerability-triage' && currentPath.startsWith('/vulnerability-triage/') && !currentPath.startsWith('/vulnerability-triage/dashboard') && !currentPath.startsWith('/vulnerability-triage/repositories')) return true;
      return false;
    }
    const mappedPath = getActiveNavPath(currentPath);
    if (currentPath === path) return true;
    if (currentPath.startsWith(path + '/')) return true;
    if (mappedPath === path) return true;
    return false;
  };

  const toggleSection = (section) => {
    setExpandedSections(prev => ({
      ...prev,
      [section]: !prev[section]
    }));
  };

  // Build navigation structure based on permissions
  const buildNavigation = () => {
    const nav = [];

    // Prompt Enrichment (PEA) - main entry point for chat/AI assistance
    if (canAccessAgent('pea', 'read')) {
      nav.push({
        type: 'item',
        path: '/prompt-enrichment',
        label: 'Prompt Enrichment',
        icon: Sparkles,
      });
    }

    // Code Analysis (CAA) - run and view security assessments
    if (canAccessAgent('caa', 'read')) {
      nav.push({
        type: 'item',
        path: '/code-analysis',
        label: 'Code Analysis',
        icon: ShieldCheck,
      });
    }

    // Executive Dashboard - requires caa:read (same as Code Analysis)
    if (canAccessAgent('caa', 'read')) {
      nav.push({
        type: 'item',
        path: '/executive-dashboard',
        label: 'Executive Dashboard',
        icon: LayoutDashboard,
      });
    }

    // Build Analysis - Azure DevOps build-time security analysis
    if (canAccessAgent('caa', 'read')) {
      nav.push({
        type: 'item',
        path: '/build-analysis',
        label: 'Build Analysis',
        icon: Server,
      });
    }

    // Project Analysis - requires project_analysis:read permission
    if (hasPermission('project_analysis:read')) {
      nav.push({
        type: 'item',
        path: '/project-analysis',
        label: 'Project Analysis',
        icon: Network,
      });
    }

    // Triage - dashboard, repos list, findings
    if (hasPermission('triage:read')) {
      nav.push({
        type: 'section',
        id: 'triage',
        label: 'Triage',
        icon: Activity,
        items: [
          {
            path: '/vulnerability-triage/dashboard',
            label: 'Triage Dashboard',
            icon: TrendingUp,
          },
          {
            path: '/vulnerability-triage/repositories',
            label: 'Triage Repositories',
            icon: GitBranch,
          },
          {
            path: '/vulnerability-triage',
            label: 'Triage Findings',
            icon: AlertTriangle,
          },
        ],
      });
    }

    // Repositories - connect GitHub and manage repos
    if (canOnboardRepos() || hasPermission('repository:read')) {
      nav.push({
        type: 'item',
        path: '/repos/onboarding',
        label: 'Repositories',
        icon: GitBranch,
      });
    }

    // Organization Settings - visible if user has any active organization membership
    // Backend /auth/me only returns active orgs with active memberships in user.organizations
    const hasActiveOrg = user?.organizations?.length > 0;

    if (hasActiveOrg) {
      nav.push({
        type: 'item',
        path: '/organization',
        label: 'Organization Settings',
        icon: Building2,
      });
    }

    // MCP Server Setup - visible when user has any agent read permission
    if (canAccessAgent('caa', 'read') || canAccessAgent('pea', 'read') || hasPermission('project_analysis:read')) {
      nav.push({
        type: 'item',
        path: '/mcp-setup',
        label: 'MCP Setup',
        icon: Server,
      });
    }

    // Documentation - always visible
    nav.push({
      type: 'item',
      path: '/docs',
      label: 'Documentation',
      icon: BookOpen,
    });

    // Personal Settings - always visible
    nav.push({
      type: 'item',
      path: '/settings',
      label: 'My Settings',
      icon: Settings,
    });

    // API Keys - only visible if user has api_key:read permission
    if (hasPermission('api_key:read')) {
      nav.push({
        type: 'item',
        path: '/api-keys',
        label: 'API Keys',
        icon: ShieldCheck,
      });
    }

    // Admin section - only for users with admin role (not CT team)
    if (user?.roles?.includes('Admin') && !isPlatformAdmin) {
      nav.push({
        type: 'item',
        path: '/admin',
        label: 'Admin Panel',
        icon: Users,
        highlight: 'admin',
      });
    }

    // Platform Admin - visible to users with platform:read permission or CT team roles
    if (isPlatformAdmin || hasPermission('platform:read')) {
      nav.push({
        type: 'item',
        path: '/platform-admin',
        label: 'Platform Admin',
        icon: Shield,
        highlight: 'platform',
      });
    }

    return nav;
  };

  const navigation = buildNavigation();

  const getButtonClass = (item, active) => {
    if (active) {
      if (item.highlight === 'platform') return 'bg-emerald-600 text-white';
      if (item.highlight === 'admin') return 'bg-purple-600 text-white';
      return 'bg-slate-900 text-white';
    }
    if (item.highlight === 'platform') {
      return 'text-emerald-600 hover:bg-emerald-50 border border-emerald-200';
    }
    if (item.highlight === 'admin') {
      return 'text-purple-600 hover:bg-purple-50 border border-purple-200';
    }
    return 'text-slate-700 hover:bg-slate-100';
  };

  const renderNavItem = (item) => {
    const Icon = item.icon;
    const active = isActive(item.path);

    return (
      <button
        key={item.path}
        onClick={() => navigate(item.path)}
        className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-colors ${getButtonClass(item, active)}`}
      >
        <Icon className="h-5 w-5 flex-shrink-0" />
        <span className="truncate">{item.label}</span>
      </button>
    );
  };

  const renderSection = (section) => {
    const isExpanded = expandedSections[section.id];
    const hasActiveItem = section.items?.some(item => isActive(item.path, true));
    const Icon = section.icon;

    return (
      <div key={section.id} className="space-y-1">
        <button
          onClick={() => toggleSection(section.id)}
          className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm font-medium transition-colors ${
            hasActiveItem
              ? 'bg-slate-100 text-slate-900'
              : 'text-slate-600 hover:bg-slate-50'
          }`}
        >
          <Icon className="h-5 w-5 flex-shrink-0" />
          <span className="flex-1 text-left truncate">{section.label}</span>
          {isExpanded ? (
            <ChevronDown className="h-4 w-4 text-slate-400" />
          ) : (
            <ChevronRight className="h-4 w-4 text-slate-400" />
          )}
        </button>

        {isExpanded && (
          <div className="ml-4 pl-4 border-l border-slate-200 space-y-1">
            {section.items.map(item => {
              const ItemIcon = item.icon;
              const active = isActive(item.path, true);

              return (
                <button
                  key={item.path}
                  onClick={() => navigate(item.path)}
                  className={`w-full flex items-center gap-2 px-3 py-2 rounded-xl text-sm transition-colors ${
                    active
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <ItemIcon className="h-4 w-4 flex-shrink-0" />
                  <div className="flex-1 text-left">
                    <div className="truncate">{item.label}</div>
                    {item.description && !active && (
                      <div className="text-xs text-slate-400 truncate">
                        {item.description}
                      </div>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <aside className="flex h-screen w-64 shrink-0 flex-col border-r border-slate-200 bg-white min-w-[16rem]">
      {/* Header with Logo */}
      <div className="flex shrink-0 h-14 items-center gap-2 px-4 border-b border-slate-200">
        <img src={logoUrl} alt="CognitivTrust" className="h-7 w-auto" />
      </div>

      {/* Organization Context Banner - if in org */}
      {(user?.currentOrgName || user?.orgName || user?.org_name || (user?.organizations && user.organizations.length > 0)) && (
        <div className="shrink-0 mx-3 mt-3 px-3 py-2 bg-slate-50 rounded-xl border border-slate-200">
          <div className="flex items-center gap-2">
            {/* Show org logo if available, otherwise show Building2 icon */}
            {(user?.org_logo || user?.organizations?.[0]?.logo_url) ? (
              <img
                src={user.org_logo || user.organizations?.[0]?.logo_url}
                alt="Org"
                className="h-6 w-6 rounded object-cover"
              />
            ) : (
              <Building2 className="h-4 w-4 text-slate-400" />
            )}
            <div className="flex-1 min-w-0">
              <div className="text-xs font-medium text-slate-900 truncate">
                {user.currentOrgName || user.orgName || user.org_name || user.organizations?.[0]?.name || 'Organization'}
              </div>
              <div className="text-[10px] text-slate-500 capitalize">
                {user.currentOrgRole || user.orgRole || user.org_role || user.organizations?.[0]?.role || 'Member'}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Navigation Items - min-h-0 allows flex shrink so scroll only when needed */}
      <nav className="flex-1 min-h-0 px-3 py-3 space-y-1 overflow-y-auto overflow-x-hidden">
        {navigation.map((item) => {
          if (item.type === 'section') {
            return renderSection(item);
          }
          return renderNavItem(item);
        })}
      </nav>

      {/* Usage Indicator - at bottom above user section */}
      {user && (
        <UsageIndicator
          currentUsage={currentUsage}
          usageLimits={usageLimits}
        />
      )}

      {/* User Section */}
      <div className="shrink-0 border-t border-slate-200 p-3">
        <button
          onClick={() => navigate('/settings')}
          className="w-full flex items-center gap-3 px-3 py-2 rounded-xl bg-slate-50 hover:bg-slate-100 mb-2 transition-colors text-left"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-full bg-slate-900 text-white text-sm font-semibold">
            {(user?.userName || user?.email || 'U')[0].toUpperCase()}
          </div>
          <div className="flex-1 min-w-0">
            <div className="truncate text-sm font-medium text-slate-900">
              {user?.userName || user?.email?.split('@')[0] || 'User'}
            </div>
            <div className="text-xs text-slate-500 truncate">
              {user?.email}
            </div>
            {/* Show organization membership count if user has orgs */}
            {user?.organizations && user.organizations.length > 0 && (
              <div className="mt-1 flex items-center gap-1.5">
                <Building2 className="h-3 w-3 text-slate-400" />
                <span className="text-xs text-slate-500">
                  {user.organizations.length} organization{user.organizations.length !== 1 ? 's' : ''}
                </span>
              </div>
            )}
          </div>
        </button>

        <button
          onClick={() => setLogoutOpen(true)}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-xl text-sm font-medium text-slate-700 hover:bg-slate-100 transition-colors"
        >
          <LogOut className="h-4 w-4" />
          <span>Logout</span>
        </button>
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
  );
}
