/**
 * Permission Constants — Central permission management for the RBAC system.
 *
 * Categories and actions here MUST match the backend require_org_permission()
 * calls.  Only resources that are actually enforced should appear.
 */

// ========== Permission Categories ==========

export const PERMISSION_CATEGORIES = {
  organization: {
    key: 'organization',
    label: 'Organization',
    description: 'Organization-level settings and management',
    icon: 'Building2',
    permissions: [
      { key: 'read', label: 'View organization details' },
      { key: 'write', label: 'Edit organization settings' },
    ],
  },

  members: {
    key: 'members',
    label: 'Members',
    description: 'Team member management',
    icon: 'Users',
    permissions: [
      { key: 'read', label: 'View members' },
      { key: 'write', label: 'Edit members' },
      { key: 'invite', label: 'Invite members' },
      { key: 'delete', label: 'Remove members' },
    ],
  },

  roles: {
    key: 'roles',
    label: 'Roles',
    description: 'Role and permission management',
    icon: 'Shield',
    permissions: [
      { key: 'read', label: 'View roles' },
      { key: 'write', label: 'Create & edit roles' },
      { key: 'delete', label: 'Delete roles' },
    ],
  },

  projects: {
    key: 'projects',
    label: 'Projects',
    description: 'Project management and analysis',
    icon: 'FolderOpen',
    permissions: [
      { key: 'read', label: 'View projects' },
      { key: 'write', label: 'Create & edit projects' },
      { key: 'delete', label: 'Delete projects' },
    ],
  },

  documents: {
    key: 'documents',
    label: 'Documents',
    description: 'Organization-level documents (SOPs, policies)',
    icon: 'FileText',
    permissions: [
      { key: 'read', label: 'View documents' },
      { key: 'write', label: 'Upload documents' },
      { key: 'delete', label: 'Remove documents' },
    ],
  },

  'documents:project': {
    key: 'documents:project',
    label: 'Project Documents',
    description: 'Project-level documents (PRDs, requirements)',
    icon: 'FolderOpen',
    permissions: [
      { key: 'read', label: 'View project documents' },
      { key: 'write', label: 'Upload project documents' },
      { key: 'delete', label: 'Remove project documents' },
    ],
  },

  governance: {
    key: 'governance',
    label: 'Governance',
    description: 'Security policies and telemetry',
    icon: 'Shield',
    permissions: [
      { key: 'read', label: 'View governance' },
      { key: 'write', label: 'Manage policies' },
      { key: 'delete', label: 'Delete policies' },
      { key: 'analyze', label: 'Run governance analysis' },
    ],
  },

  plugins: {
    key: 'plugins',
    label: 'Plugins',
    description: 'VCS and integration plugins',
    icon: 'Plug2',
    permissions: [
      { key: 'read', label: 'View plugins' },
      { key: 'connect', label: 'Connect plugins' },
      { key: 'disconnect', label: 'Disconnect plugins' },
      { key: 'admin', label: 'Administer plugins' },
    ],
  },

  api_keys: {
    key: 'api_keys',
    label: 'API Keys',
    description: 'API key management',
    icon: 'Key',
    permissions: [
      { key: 'read', label: 'View API keys' },
      { key: 'write', label: 'Create API keys' },
      { key: 'delete', label: 'Revoke API keys' },
    ],
  },

  settings: {
    key: 'settings',
    label: 'Settings',
    description: 'Organization settings',
    icon: 'Settings',
    permissions: [
      { key: 'read', label: 'View settings' },
      { key: 'write', label: 'Edit settings' },
    ],
  },

  sso: {
    key: 'sso',
    label: 'SSO',
    description: 'Single Sign-On configuration',
    icon: 'Key',
    permissions: [
      { key: 'read', label: 'View SSO config' },
      { key: 'write', label: 'Configure SSO' },
    ],
  },
};

// ========== Default Role Permissions ==========

export const DEFAULT_ROLE_PERMISSIONS = {
  owner: {
    organization: ['read', 'write'],
    members: ['read', 'write', 'invite', 'delete'],
    roles: ['read', 'write', 'delete'],
    projects: ['read', 'write', 'delete'],
    documents: ['read', 'write', 'delete'],
    'documents:project': ['read', 'write', 'delete'],
    governance: ['read', 'write', 'delete', 'analyze'],
    plugins: ['read', 'connect', 'disconnect', 'admin'],
    // api_keys: present so permissions work when FEATURE_API_KEYS=true;
    // the roles page filters this out when the feature flag is off.
    api_keys: ['read', 'write', 'delete'],
    settings: ['read', 'write'],
    sso: ['read', 'write'],
  },

  admin: {
    organization: ['read', 'write'],
    members: ['read', 'write', 'invite', 'delete'],
    roles: ['read', 'write'],
    projects: ['read', 'write', 'delete'],
    documents: ['read', 'write', 'delete'],
    'documents:project': ['read', 'write', 'delete'],
    governance: ['read', 'write', 'delete', 'analyze'],
    plugins: ['read', 'connect', 'disconnect', 'admin'],
    // api_keys: present so permissions work when FEATURE_API_KEYS=true;
    // the roles page filters this out when the feature flag is off.
    api_keys: ['read', 'write', 'delete'],
    settings: ['read', 'write'],
    sso: ['read', 'write'],
  },

  manager: {
    organization: ['read'],
    members: ['read', 'write', 'invite'],
    roles: ['read'],
    projects: ['read', 'write'],
    documents: ['read', 'write'],
    'documents:project': ['read', 'write'],
    governance: ['read', 'write'],
    plugins: ['read', 'connect'],
    settings: ['read'],
    sso: ['read'],
  },

  developer: {
    organization: ['read'],
    members: ['read'],
    projects: ['read', 'write'],
    documents: ['read'],
    'documents:project': ['read', 'write'],
    governance: ['read'],
    plugins: ['read'],
    settings: ['read'],
  },

  viewer: {
    organization: ['read'],
    members: ['read'],
    projects: ['read'],
    documents: ['read'],
    'documents:project': ['read'],
    governance: ['read'],
    plugins: ['read'],
  },

  guest: {
    organization: ['read'],
    projects: ['read'],
  },
};

// ========== Role Display Configuration ==========

export const ROLE_DISPLAY_CONFIG = {
  owner: {
    label: 'Owner',
    description: 'Full organization control with all permissions',
    color: 'purple',
    priority: 100,
    isSystem: true,
    canAssign: false,
  },
  admin: {
    label: 'Admin',
    description: 'Administrative access with most permissions',
    color: 'red',
    priority: 90,
    isSystem: true,
    canAssign: true,
    assignableBy: ['owner'],
  },
  manager: {
    label: 'Manager',
    description: 'Team management and project access',
    color: 'orange',
    priority: 70,
    isSystem: true,
    canAssign: true,
    assignableBy: ['owner', 'admin'],
  },
  developer: {
    label: 'Developer',
    description: 'Project access and document management',
    color: 'blue',
    priority: 50,
    isSystem: true,
    canAssign: true,
    assignableBy: ['owner', 'admin', 'manager'],
  },
  viewer: {
    label: 'Viewer',
    description: 'Read-only access across the platform',
    color: 'slate',
    priority: 30,
    isSystem: true,
    canAssign: true,
    assignableBy: ['owner', 'admin', 'manager'],
  },
  guest: {
    label: 'Guest',
    description: 'Minimal access for external users',
    color: 'gray',
    priority: 10,
    isSystem: true,
    canAssign: true,
    assignableBy: ['owner', 'admin'],
  },
  custom: {
    label: 'Custom',
    description: 'Custom role with specific permissions',
    color: 'emerald',
    priority: 40,
    isSystem: false,
    canAssign: false,
  },
};

// ========== Helper Functions ==========

export function getCategoryPermissions(categoryKey) {
  const category = PERMISSION_CATEGORIES[categoryKey];
  return category ? category.permissions : [];
}

export function getPermissionKeys(categoryKey) {
  return getCategoryPermissions(categoryKey).map(p => p.key);
}

export function getAllCategoryKeys() {
  return Object.keys(PERMISSION_CATEGORIES);
}

export function getPermissionLabel(categoryKey, permissionKey) {
  const category = PERMISSION_CATEGORIES[categoryKey];
  if (!category) return permissionKey;
  const permission = category.permissions.find(p => p.key === permissionKey);
  return permission ? permission.label : permissionKey;
}

export function roleHasPermission(roleName, categoryKey, permissionKey) {
  const rolePerms = DEFAULT_ROLE_PERMISSIONS[roleName];
  if (!rolePerms) return false;
  const categoryPerms = rolePerms[categoryKey];
  if (!categoryPerms) return false;
  return categoryPerms.includes('*') || categoryPerms.includes(permissionKey);
}

export function getAssignableRoles(userRole) {
  return Object.entries(ROLE_DISPLAY_CONFIG)
    .filter(([_, config]) =>
      config.canAssign &&
      config.assignableBy?.includes(userRole)
    )
    .map(([key, config]) => ({
      value: key,
      label: config.label,
      description: config.description,
    }));
}

export function getRoleDisplayInfo(roleName) {
  return ROLE_DISPLAY_CONFIG[roleName] || ROLE_DISPLAY_CONFIG.custom;
}

export function mergePermissions(...permissionSets) {
  const merged = {};
  for (const perms of permissionSets) {
    if (!perms) continue;
    for (const [category, actions] of Object.entries(perms)) {
      if (!merged[category]) {
        merged[category] = new Set();
      }
      if (Array.isArray(actions)) {
        actions.forEach(a => merged[category].add(a));
      }
    }
  }
  return Object.fromEntries(
    Object.entries(merged).map(([k, v]) => [k, Array.from(v)])
  );
}

export function hasPermission(permissions, categoryKey, actionKey) {
  if (!permissions) return false;
  const categoryPerms = permissions[categoryKey];
  if (!categoryPerms) return false;
  return categoryPerms.includes('*') || categoryPerms.includes(actionKey);
}

export function countPermissions(permissions) {
  if (!permissions) return 0;
  let count = 0;
  for (const actions of Object.values(permissions)) {
    if (Array.isArray(actions)) {
      count += actions.length;
    }
  }
  return count;
}

export function getAllPermissionsFlat() {
  const result = [];
  for (const [catKey, category] of Object.entries(PERMISSION_CATEGORIES)) {
    for (const perm of category.permissions) {
      result.push({
        category: catKey,
        categoryLabel: category.label,
        key: perm.key,
        label: perm.label,
        fullKey: `${catKey}:${perm.key}`,
      });
    }
  }
  return result;
}

/**
 * Return PERMISSION_CATEGORIES filtered by active feature flags.
 * Pass `featureApiKeys=true` when FEATURE_API_KEYS is enabled so that the
 * api_keys category appears in the role permission matrix.
 */
export function getVisiblePermissionCategories(featureApiKeys = false) {
  if (featureApiKeys) return PERMISSION_CATEGORIES;
  const { api_keys: _omit, ...rest } = PERMISSION_CATEGORIES;
  return rest;
}

export default {
  PERMISSION_CATEGORIES,
  DEFAULT_ROLE_PERMISSIONS,
  ROLE_DISPLAY_CONFIG,
  getCategoryPermissions,
  getPermissionKeys,
  getAllCategoryKeys,
  getPermissionLabel,
  roleHasPermission,
  getAssignableRoles,
  getRoleDisplayInfo,
  mergePermissions,
  hasPermission,
  countPermissions,
  getAllPermissionsFlat,
};
