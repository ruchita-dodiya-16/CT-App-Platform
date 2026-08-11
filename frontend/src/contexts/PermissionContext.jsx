/**
 * Centralized Permission Context for scalable RBAC management.
 *
 * This context provides:
 * - Centralized permission state management
 * - Permission caching and refresh
 * - Organization-aware permission resolution
 * - Usage limits and subscription awareness
 */

import React, { createContext, useContext, useState, useCallback, useEffect, useMemo } from 'react';
import { useAuth } from '../auth/useAuth.js';
import { authAPI, usageAPI } from '../services/api';

const PermissionContext = createContext(null);

// Agent permission definitions
export const AGENT_PERMISSIONS = {
  CAA: {
    id: 'caa',
    name: 'Code Analysis',
    description: 'Security code review and vulnerability analysis',
    icon: 'Shield',
    read: 'caa:read',
    write: 'caa:write',
    run: 'caa:run',
  },
  PEA: {
    id: 'pea',
    name: 'Prompt Enrichment',
    description: 'AI-powered security prompt enhancement',
    icon: 'Sparkles',
    read: 'pea:read',
    write: 'pea:write',
    run: 'pea:run',
  },
  TAA: {
    id: 'taa',
    name: 'Threat Analysis',
    description: 'Threat modeling and risk assessment',
    icon: 'AlertTriangle',
    read: 'taa:read',
    write: 'taa:write',
    run: 'taa:run',
  },
};

// Repository permissions
export const REPO_PERMISSIONS = {
  read: 'repositories:read',
  write: 'repositories:write',
  onboard: 'repositories:onboard',
  delete: 'repositories:delete',
};

// Organization permission mappings
export const ORG_PERMISSIONS = {
  read: 'organization:read',
  write: 'organization:write',
  manage: 'organization:manage',
  members: {
    read: 'members:read',
    write: 'members:write',
    invite: 'members:invite',
  },
  settings: {
    read: 'settings:read',
    write: 'settings:write',
  },
  usage: {
    read: 'usage:read',
    write: 'usage:write',
  },
  notifications: {
    read: 'notification:read',
    write: 'notification:write',
    manage: 'notification:manage', // Org admin can manage member notification settings
  },
};

// Default permissions for org roles (client-side fallback)
const ORG_ROLE_PERMISSIONS = {
  owner: {
    organization: ['read', 'write', 'delete', 'manage'],
    members: ['read', 'write', 'delete', 'invite'],
    roles: ['read', 'write', 'delete'],
    repositories: ['read', 'write', 'delete', 'onboard'],
    settings: ['read', 'write'],
    billing: ['read', 'write'],
    sso: ['read', 'write'],
    usage: ['read', 'write'],
    notification: ['read', 'write', 'manage'],
    triage: ['read', 'write', 'run', 'admin'],
    integration: ['read', 'write', 'admin'],
    'integration:ticket': ['write'],
    plugins: ['read', 'connect', 'disconnect', 'admin'],
    ide: ['read', 'configure'],
    documents: ['read', 'write', 'delete'],
    'documents:project': ['read', 'write', 'delete'],
    governance: ['read', 'write', 'delete', 'analyze'],
    rate_limits: ['read', 'write'],
    api_keys: ['read', 'write', 'delete'],
    projects: ['read', 'write', 'delete'],
    caa: ['read', 'write', 'run'],
    pea: ['read', 'write', 'run'],
    taa: ['read', 'write', 'run'],
    project_analysis: ['read', 'write', 'run'],
    audit: ['read', 'export'],
    api: ['read', 'write'],
  },
  admin: {
    organization: ['read', 'write', 'manage'],
    members: ['read', 'write', 'delete', 'invite'],
    roles: ['read', 'write', 'delete'],
    repositories: ['read', 'write', 'delete', 'onboard'],
    settings: ['read', 'write'],
    billing: ['read', 'write'],
    sso: ['read', 'write'],
    usage: ['read', 'write'],
    notification: ['read', 'write', 'manage'],
    triage: ['read', 'write', 'run'],
    integration: ['read', 'write', 'admin'],
    'integration:ticket': ['write'],
    plugins: ['read', 'connect', 'disconnect', 'admin'],
    ide: ['read', 'configure'],
    documents: ['read', 'write', 'delete'],
    'documents:project': ['read', 'write', 'delete'],
    governance: ['read', 'write', 'delete', 'analyze'],
    rate_limits: ['read', 'write'],
    api_keys: ['read', 'write', 'delete'],
    projects: ['read', 'write', 'delete'],
    caa: ['read', 'write', 'run'],
    pea: ['read', 'write', 'run'],
    taa: ['read', 'write', 'run'],
    project_analysis: ['read', 'write', 'run'],
    audit: ['read', 'export'],
    api: ['read', 'write'],
  },
  manager: {
    organization: ['read'],
    members: ['read', 'write', 'invite'],
    roles: ['read'],
    repositories: ['read', 'write', 'onboard'],
    settings: ['read'],
    usage: ['read'],
    notification: ['read', 'write'],
    triage: ['read', 'write', 'run'],
    integration: ['read', 'write'],
    'integration:ticket': ['write'],
    plugins: ['read', 'connect'],
    ide: ['read'],
    documents: ['read', 'write'],
    'documents:project': ['read', 'write'],
    governance: ['read', 'write'],
    rate_limits: ['read'],
    api_keys: ['read'],
    projects: ['read', 'write'],
    caa: ['read', 'write', 'run'],
    pea: ['read', 'write', 'run'],
    taa: ['read', 'write', 'run'],
    project_analysis: ['read', 'write', 'run'],
    audit: ['read'],
  },
  developer: {
    organization: ['read'],
    members: ['read'],
    repositories: ['read', 'write'],
    notification: ['read', 'write'],
    triage: ['read', 'write', 'run'],
    integration: ['read', 'write'],
    'integration:ticket': ['write'],
    plugins: ['read'],
    ide: ['read'],
    documents: ['read'],
    'documents:project': ['read', 'write'],
    governance: ['read'],
    projects: ['read', 'write'],
    caa: ['read', 'run'],
    pea: ['read', 'run'],
    taa: ['read'],
    project_analysis: ['read', 'write', 'run'],
  },
  viewer: {
    organization: ['read'],
    members: ['read'],
    repositories: ['read'],
    notification: ['read'],
    triage: ['read'],
    integration: ['read'],
    plugins: ['read'],
    documents: ['read'],
    'documents:project': ['read'],
    governance: ['read'],
    projects: ['read'],
    caa: ['read'],
    pea: ['read'],
    taa: ['read'],
    project_analysis: ['read'],
  },
  guest: {
    organization: ['read'],
    project_analysis: ['read'],
  },
};

export function PermissionProvider({ children }) {
  const { user, token, ready } = useAuth();

  // Permission state
  const [permissions, setPermissions] = useState({
    platform: {},
    organization: {},
    loaded: false,
    loading: false,
    error: null,
  });

  // Repo RBAC state (plan §4.4): canonical ``owner/repo`` allowlist plus
  // the "all"|"allowlist" mode flag mirrored from ``/v1/auth/me``. The
  // ``allowlist`` mode means every Brain-bound surface must filter on
  // ``allowedRepos`` — see ``canAccessRepo`` below.
  const [allowedRepos, setAllowedRepos] = useState([]);
  const [repoAccessMode, setRepoAccessMode] = useState('all');

  // Usage limits state
  const [usageLimits, setUsageLimits] = useState({
    user: null,
    organization: null,
    member: null,
    loaded: false,
  });

  // Current usage state
  const [currentUsage, setCurrentUsage] = useState({
    user: null,
    organization: null,
    loaded: false,
  });

  // Get user's platform roles
  const roles = useMemo(() => user?.roles || [], [user]);

  // Get organization context
  const orgContext = useMemo(() => ({
    orgId: user?.orgId || user?.org_id,
    orgRole: user?.orgRole || user?.org_role,
    orgPermissions: user?.orgPermissions || user?.org_permissions || {},
  }), [user]);

  // Check if user is platform admin
  const isPlatformAdmin = useMemo(() => {
    return roles.some(r => ['CTAdmin', 'CTSales', 'CTSupport'].includes(r));
  }, [roles]);

  // Check if user is org admin
  const isOrgAdmin = useMemo(() => {
    return ['owner', 'admin'].includes(orgContext.orgRole);
  }, [orgContext.orgRole]);

  // Check if user is org owner
  const isOrgOwner = useMemo(() => {
    return orgContext.orgRole === 'owner';
  }, [orgContext.orgRole]);

  // Fetch permissions from backend
  const fetchPermissions = useCallback(async () => {
    if (!user || !token) return;

    setPermissions(prev => ({ ...prev, loading: true, error: null }));

    try {
      // Fetch user permissions
      const data = await authAPI.getPermissions();
      setPermissions({
        platform: data.platform_permissions || {},
        organization: data.org_permissions || orgContext.orgPermissions || {},
        loaded: true,
        loading: false,
        error: null,
      });
    } catch (err) {
      console.warn('Failed to fetch permissions:', err);
      // Fallback to user object permissions
      setPermissions({
        platform: user.permissions || {},
        organization: orgContext.orgPermissions || {},
        loaded: true,
        loading: false,
        error: err.message,
      });
    }

    // Repo RBAC: surface the per-user allowlist + mode from ``/v1/auth/me``.
    // Best-effort — failures keep the legacy ``mode === "all"`` default,
    // so users with stale tokens never lose access in the UI.
    try {
      const me = await authAPI.getCurrentUser();
      const meUser = me?.user || me || {};
      const rawScopes = meUser.repo_scopes || me?.repo_scopes;
      const rawMode = meUser.repo_access_mode || me?.repo_access_mode;
      setAllowedRepos(Array.isArray(rawScopes) ? rawScopes.map(String) : []);
      setRepoAccessMode(
        typeof rawMode === 'string' && rawMode.toLowerCase() === 'allowlist'
          ? 'allowlist'
          : 'all',
      );
    } catch (err) {
      console.warn('Failed to fetch repo scopes:', err);
    }
  }, [user, token, orgContext.orgPermissions]);

  // Fetch usage limits
  const fetchUsageLimits = useCallback(async () => {
    if (!user || !token) return;

    try {
      const data = await usageAPI.getLimits();
      setUsageLimits({
        user: data.user_limit,
        organization: data.org_limit,
        member: data.member_limit,
        loaded: true,
      });
      setCurrentUsage({
        user: data.user_usage,
        organization: data.org_usage,
        loaded: true,
      });
    } catch (err) {
      console.warn('Failed to fetch usage limits:', err);
    }
  }, [user, token]);

  // Load permissions on mount and when user changes (wait for auth bootstrap to finish)
  useEffect(() => {
    if (ready && user && token) {
      fetchPermissions();
      fetchUsageLimits();
    } else {
      setPermissions({ platform: {}, organization: {}, loaded: false, loading: false, error: null });
      setUsageLimits({ user: null, organization: null, member: null, loaded: false });
      setCurrentUsage({ user: null, organization: null, loaded: false });
    }
  }, [ready, user, token, fetchPermissions, fetchUsageLimits]);

  // When tab/window becomes visible, refetch usage and limits (e.g. after changing limits in backend)
  useEffect(() => {
    if (!ready || !user || !token) return;
    const handleVisibility = () => {
      if (document.visibilityState === 'visible') fetchUsageLimits().then(() => {
        window.dispatchEvent(new CustomEvent('usage-updated'));
      });
    };
    document.addEventListener('visibilitychange', handleVisibility);
    return () => document.removeEventListener('visibilitychange', handleVisibility);
  }, [ready, user, token, fetchUsageLimits]);

  // Check if user has a specific role
  const hasRole = useCallback((role) => {
    return roles.includes(role);
  }, [roles]);

  /**
   * Check if user has a specific permission.
   * Uses explicit permissions from backend. No role-based bypasses except platform admin.
   */
  const hasPermission = useCallback((permission) => {
    if (!permission) return true;

    // Fail secure: If no permissions loaded yet, deny access
    const hasPlatformPerms = permissions.platform && Object.keys(permissions.platform).length > 0;
    const hasOrgPerms = permissions.organization && Object.keys(permissions.organization).length > 0;
    const hasRoles = roles.length > 0;

    if (!hasPlatformPerms && !hasOrgPerms && !hasRoles && !permissions.loaded) {
      return false;
    }

    // Platform admins (CT team) have all permissions
    if (isPlatformAdmin) return true;

    const lastColon = permission.lastIndexOf(':');
    const resource = permission.substring(0, lastColon);
    const action = permission.substring(lastColon + 1);

    // Check platform permissions (derived from user's assigned roles in DB)
    if (permissions.platform[resource]?.includes(action)) {
      return true;
    }

    // Check org permissions from backend
    if (permissions.organization[resource]?.includes(action)) {
      return true;
    }

    // Fallback to org role defaults only when backend returned no org permissions
    if (orgContext.orgRole && !hasOrgPerms) {
      const rolePermissions = ORG_ROLE_PERMISSIONS[orgContext.orgRole];
      if (rolePermissions?.[resource]?.includes(action)) {
        return true;
      }
    }

    return false;
  }, [isPlatformAdmin, permissions, orgContext, roles]);

  /**
   * Check if user can access a specific agent.
   */
  const canAccessAgent = useCallback((agentId, action = 'read') => {
    return hasPermission(`${agentId}:${action}`);
  }, [hasPermission]);

  /**
   * Check if user can run an agent (considering usage limits).
   * Uses same daily_limit and daily_usage as sidebar: user's usage vs effective limit, daily = monthly/30 when not provided.
   */
  const canRunAgent = useCallback((agentId) => {
    if (!hasPermission(`${agentId}:run`)) {
      return { allowed: false, reason: 'permission_denied' };
    }
    if (!usageLimits.loaded || !currentUsage.loaded) {
      return { allowed: true, reason: null };
    }
    // Same as sidebar: use user's usage for comparison
    const userMonthlyUsage = currentUsage.user?.monthly_usage_usd || 0;
    const userDailyUsage = currentUsage.user?.daily_usage_usd != null
      ? currentUsage.user.daily_usage_usd
      : userMonthlyUsage / 30;
    const memberMonthlyLimit = usageLimits.member?.monthly_limit_usd;
    const memberDailyLimit = usageLimits.member?.daily_limit_usd;
    const orgMonthlyLimit = usageLimits.organization?.monthly_limit_usd;
    const userMonthlyLimit = usageLimits.user?.monthly_limit_usd;
    const effectiveMonthlyLimit = memberMonthlyLimit ?? orgMonthlyLimit ?? userMonthlyLimit ?? 10;
    const effectiveDailyLimit = memberDailyLimit ?? (effectiveMonthlyLimit != null ? effectiveMonthlyLimit / 30 : null);
    let dailyExceeded = false;
    let monthlyExceeded = false;
    if (effectiveMonthlyLimit != null && userMonthlyUsage >= effectiveMonthlyLimit) {
      monthlyExceeded = true;
    }
    if (effectiveDailyLimit != null && userDailyUsage >= effectiveDailyLimit) {
      dailyExceeded = true;
    }
    if (dailyExceeded || monthlyExceeded) {
      const limitSource = memberMonthlyLimit != null ? 'member' : (orgMonthlyLimit != null ? 'org' : 'user');
      const reason = limitSource === 'member' ? 'member_limit_exceeded' : (limitSource === 'org' ? 'org_limit_exceeded' : 'user_limit_exceeded');
      return {
        allowed: false,
        reason,
        limit: effectiveMonthlyLimit,
        usage: userMonthlyUsage,
        dailyExceeded,
        monthlyExceeded,
      };
    }
    return { allowed: true, reason: null };
  }, [hasPermission, usageLimits, currentUsage]);

  /**
   * Repo RBAC: returns true when the caller is allowed to read ``repoName``.
   *
   * - ``repoAccessMode === 'all'`` → always allowed (legacy + admin).
   * - Missing/blank ``repoName`` → allowed (caller doesn't know yet).
   * - Otherwise the canonical lowercase form must appear in
   *   ``allowedRepos``. Both the bare ``name`` and ``owner/repo`` form
   *   are accepted so callers can pass either.
   */
  const canAccessRepo = useCallback((repoName) => {
    if (repoAccessMode !== 'allowlist') return true;
    if (!repoName) return true;
    const needle = String(repoName).toLowerCase();
    return allowedRepos.some((r) => {
      const v = String(r).toLowerCase();
      return v === needle || v.endsWith(`/${needle}`);
    });
  }, [allowedRepos, repoAccessMode]);

  /**
   * Returns true when the caller can read at least one repo. Used by
   * nav gating so users with zero allowlist entries see no Brain nav.
   */
  const hasAnyAllowedRepo = useMemo(() => {
    if (repoAccessMode !== 'allowlist') return true;
    return allowedRepos.length > 0;
  }, [allowedRepos, repoAccessMode]);

  /**
   * Check if user can onboard repositories.
   */
  const canOnboardRepos = useCallback(() => {
    return hasPermission('repositories:onboard') || isOrgAdmin;
  }, [hasPermission, isOrgAdmin]);

  /**
   * Check if user can manage organization settings.
   */
  const canManageOrg = useCallback(() => {
    return hasPermission('organization:write') || hasPermission('organization:manage');
  }, [hasPermission]);

  /**
   * Check if user can invite members.
   */
  const canInviteMembers = useCallback(() => {
    return hasPermission('members:invite');
  }, [hasPermission]);

  /**
   * Check if user can manage usage limits.
   */
  const canManageUsage = useCallback(() => {
    return hasPermission('usage:write') || isOrgAdmin || isPlatformAdmin;
  }, [hasPermission, isOrgAdmin, isPlatformAdmin]);

  /**
   * Get list of accessible agents for the user.
   */
  const accessibleAgents = useMemo(() => {
    return Object.values(AGENT_PERMISSIONS).filter(agent =>
      hasPermission(`${agent.id}:read`)
    );
  }, [hasPermission]);

  /**
   * Refresh usage/limits from backend and notify all usage views (sidebar, Settings, Org Settings).
   * Call after an agent run completes or whenever usage/limits may have changed.
   */
  const refreshUsage = useCallback(async () => {
    await fetchUsageLimits();
    window.dispatchEvent(new CustomEvent('usage-updated'));
  }, [fetchUsageLimits]);

  /**
   * Refresh permissions from backend.
   */
  const refreshPermissions = useCallback(async () => {
    await fetchPermissions();
    await refreshUsage();
  }, [fetchPermissions, refreshUsage]);

  /**
   * Update usage after an agent run.
   */
  const updateUsageAfterRun = useCallback((agentId, costUsd) => {
    setCurrentUsage(prev => ({
      ...prev,
      user: prev.user ? {
        ...prev.user,
        monthly_usage_usd: (prev.user.monthly_usage_usd || 0) + costUsd,
      } : null,
      organization: prev.organization ? {
        ...prev.organization,
        monthly_usage_usd: (prev.organization.monthly_usage_usd || 0) + costUsd,
      } : null,
    }));
  }, []);

  const value = {
    // User context
    user,
    roles,
    orgContext,

    // Permission state
    permissions,
    permissionsLoaded: permissions.loaded,
    permissionsLoading: permissions.loading,

    // Role checks
    hasRole,
    isPlatformAdmin,
    isOrgAdmin,
    isOrgOwner,

    // Permission checks
    hasPermission,
    canAccessAgent,
    canRunAgent,
    canAccessRepo,
    hasAnyAllowedRepo,
    allowedRepos,
    repoAccessMode,
    canOnboardRepos,
    canManageOrg,
    canInviteMembers,
    canManageUsage,

    // Usage limits
    usageLimits,
    currentUsage,

    // Computed values
    accessibleAgents,

    // Actions
    refreshPermissions,
    refreshUsage,
    updateUsageAfterRun,

    // Constants
    AGENT_PERMISSIONS,
    REPO_PERMISSIONS,
    ORG_PERMISSIONS,
  };

  return (
    <PermissionContext.Provider value={value}>
      {children}
    </PermissionContext.Provider>
  );
}

/**
 * Hook to access permission context.
 */
export function usePermissionContext() {
  const ctx = useContext(PermissionContext);
  if (!ctx) {
    throw new Error('usePermissionContext must be used inside <PermissionProvider/>');
  }
  return ctx;
}

/**
 * Component wrapper for permission-based rendering.
 */
export function PermissionGate({ permission, children, fallback = null }) {
  const { hasPermission } = usePermissionContext();

  if (!hasPermission(permission)) {
    return fallback;
  }

  return children;
}

/**
 * Component wrapper for agent-based rendering.
 */
export function AgentGate({ agent, action = 'read', children, fallback = null }) {
  const { canAccessAgent } = usePermissionContext();

  if (!canAccessAgent(agent, action)) {
    return fallback;
  }

  return children;
}

/**
 * Component wrapper for usage-aware agent access.
 */
export function AgentRunGate({ agent, children, fallback = null, onLimitExceeded = null }) {
  const { canRunAgent } = usePermissionContext();

  const result = canRunAgent(agent);

  if (!result.allowed) {
    if (onLimitExceeded && result.reason !== 'permission_denied') {
      onLimitExceeded(result);
    }
    return fallback;
  }

  return children;
}

export default PermissionContext;
