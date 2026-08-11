/**
 * Permission management hooks for role-based UI visibility.
 *
 * This module re-exports from the centralized PermissionContext
 * for backward compatibility while providing a unified permission system.
 */

import {
  usePermissionContext,
  PermissionGate,
  AgentGate,
  AgentRunGate,
  AGENT_PERMISSIONS,
  REPO_PERMISSIONS,
  ORG_PERMISSIONS,
} from '../contexts/PermissionContext.jsx';

// Re-export constants and components from PermissionContext
export {
  AGENT_PERMISSIONS,
  REPO_PERMISSIONS,
  ORG_PERMISSIONS,
  PermissionGate,
  AgentGate,
  AgentRunGate,
};

/**
 * Main permission hook - provides permission checking utilities.
 * This is a wrapper around usePermissionContext for backward compatibility.
 */
export function usePermissions() {
  const ctx = usePermissionContext();

  return {
    // User context
    user: ctx.user,
    roles: ctx.roles,
    orgContext: ctx.orgContext,

    // Role checks
    hasRole: ctx.hasRole,
    isPlatformAdmin: ctx.isPlatformAdmin,
    isOrgAdmin: ctx.isOrgAdmin,
    isOrgOwner: ctx.isOrgOwner,

    // Permission checks
    hasPermission: ctx.hasPermission,
    canAccessAgent: ctx.canAccessAgent,
    canRunAgent: ctx.canRunAgent,
    canOnboardRepos: ctx.canOnboardRepos,
    canManageOrg: ctx.canManageOrg,
    canInviteMembers: ctx.canInviteMembers,
    canManageUsage: ctx.canManageUsage,

    // Usage limits
    usageLimits: ctx.usageLimits,
    currentUsage: ctx.currentUsage,

    // Computed values
    accessibleAgents: ctx.accessibleAgents,

    // Actions
    refreshPermissions: ctx.refreshPermissions,
    refreshUsage: ctx.refreshUsage,
    updateUsageAfterRun: ctx.updateUsageAfterRun,

    // Constants
    AGENT_PERMISSIONS: ctx.AGENT_PERMISSIONS,
    REPO_PERMISSIONS: ctx.REPO_PERMISSIONS,
    ORG_PERMISSIONS: ctx.ORG_PERMISSIONS,
  };
}

export default usePermissions;
