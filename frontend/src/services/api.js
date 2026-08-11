/**
 * Centralized API Service
 *
 * All backend API calls go through this service.
 * Organized by feature domain matching the backend structure.
 */

import axios from 'axios';
import * as Sentry from '@sentry/react';
import { getRouterBasename, joinUrlPath } from '../lib/joinPath.js';
import { VITE_API_BASE_URL } from '../runtime-env';

const API_BASE = VITE_API_BASE_URL;

// Export base URL for direct fetch usage
export const API_BASE_URL = API_BASE;

/**
 * Build a full navigable URL from an API path.
 *
 * Handles every deployment shape:
 *   API_BASE = "https://api.example.com"        → https://api.example.com/v1/…
 *   API_BASE = "https://1.2.3.4/api"            → https://1.2.3.4/api/v1/…
 *   API_BASE = "/api"                           → {origin}/api/v1/…
 *   API_BASE = "http://localhost/api"             → http://localhost/api/v1/…
 */
export function buildApiUrl(path) {
  const cleanPath = path.startsWith('/') ? path : `/${path}`;

  try {
    const base = new URL(API_BASE);
    const prefix = base.pathname.replace(/\/+$/, '');
    return new URL(`${prefix}${cleanPath}`, base.origin);
  } catch {
    const origin = window.location.origin;
    const prefix = API_BASE.replace(/\/+$/, '');
    return new URL(`${prefix}${cleanPath}`, origin);
  }
}

/**
 * Build a full navigable URL for a frontend app route.
 *
 * Respects the Vite base path (VITE_APP_BASE_PATH / import.meta.env.BASE_URL)
 * so the link is correct in every deployment shape:
 *   BASE_URL = "/app/"  → https://localhost/app/invitations/…
 *   BASE_URL = "/"      → https://dev-app.cognitivtrust.com/invitations/…
 */
export function buildAppUrl(path) {
  const segment = path.startsWith('/') ? path.slice(1) : path;
  const base = getRouterBasename(import.meta.env.BASE_URL);
  return `${window.location.origin}${joinUrlPath(base, segment)}`;
}

// Session ID used for cross-platform correlation (Sentry ct.session_id ↔ PostHog session).
// Priority: PostHog session ID (canonical) → stable tab UUID (fallback before PH initialises).
function getSessionId() {
  try {
    const ph = window.posthog;
    if (ph && typeof ph.get_session_id === 'function') {
      const sid = ph.get_session_id();
      if (sid) {
        // Keep sessionStorage in sync so non-axios code can read the same ID.
        sessionStorage.setItem('ct_session_id', sid);
        return sid;
      }
    }
  } catch {
    // PostHog not ready yet — fall through to UUID fallback below.
  }

  // Fallback: random UUID stable for the browser tab lifetime.
  let sid = sessionStorage.getItem('ct_session_id');
  if (!sid) {
    sid = crypto.randomUUID();
    sessionStorage.setItem('ct_session_id', sid);
  }
  return sid;
}

// Create axios instance with default config
const axiosInstance = axios.create({
  baseURL: API_BASE,
  withCredentials: true, // Include cookies for session-based auth
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor to add auth token, X-Request-ID, and X-Session-ID
axiosInstance.interceptors.request.use(
  (config) => {
    config.headers['X-Request-ID'] = crypto.randomUUID();
    config.headers['X-Session-ID'] = getSessionId();
    // Only inject the stored token if the request has not already provided
    // its own Authorization header (e.g. getUserWithToken passes a specific
    // token that must not be overridden by the still-stale localStorage value).
    if (!config.headers.Authorization) {
      try {
        const auth = JSON.parse(localStorage.getItem('ct_auth') || '{}');
        if (auth.token) {
          config.headers.Authorization = `Bearer ${auth.token}`;
        }
      } catch (e) {
        console.error('Failed to parse auth from localStorage:', e);
      }
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Response interceptor to handle errors and report to Sentry
axiosInstance.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const status = error.response?.status;
    const requestId = error.config?.headers?.['X-Request-ID'];
    let message = error.response?.data?.detail || error.message || 'Request failed';

    // Defense-in-depth: sanitize any remaining internal permission patterns
    // that may have slipped through backend sanitization (e.g. older cached
    // responses or not-yet-updated endpoints).
    if (status === 403) {
      const raw = message || '';
      if (/^Missing permission:/i.test(raw) || /^Requires role:/i.test(raw)) {
        message = 'You do not have permission to perform this action';
      }
    }
    // Never show Python stack traces or raw exception messages for 5xx errors.
    if (status && status >= 500) {
      const raw = message || '';
      const looksLikeServerInternal =
        raw.includes('Traceback') ||
        raw.includes('Exception') ||
        raw.includes('Error:') ||
        raw.includes('psycopg') ||
        raw.includes('sqlalchemy');
      if (looksLikeServerInternal) {
        message = 'An unexpected server error occurred. Please try again.';
      }
    }

    // Global 401 handler — dispatch custom event so AuthContext can log the user out
    // gracefully instead of letting every component handle expired sessions independently.
    //
    // Guard: do NOT fire auth:expired for VCS/plugin integration endpoints.
    // Those can return 401 when the *external* service (GitHub, etc.) is
    // disconnected — that is not a platform session expiry and must not
    // clear the user's login state.
    const requestUrl = error.config?.url || '';
    const isVcsEndpoint =
      /\/v1\/plugins\/[^/]+\/(repos|branches|pulls|organizations|projects|test|connect|disconnect)/.test(requestUrl) ||
      requestUrl.includes('/live-prs');
    if (status === 401 && !isVcsEndpoint) {
      window.dispatchEvent(new CustomEvent('auth:expired', { detail: { message } }));
    }

    if (status && status >= 500) {
      Sentry.captureException(error, {
        tags: {
          'ct.request_id': requestId,
          'http.status_code': status,
          'http.url': error.config?.url,
        },
      });
    } else {
      Sentry.addBreadcrumb({
        category: 'http',
        message: `${error.config?.method?.toUpperCase()} ${error.config?.url} → ${status || 'network error'}`,
        level: status && status >= 400 ? 'warning' : 'error',
        data: { request_id: requestId, status },
      });
    }

    const err = new Error(message);
    err.response = error.response;
    err.status = status;
    throw err;
  }
);

/**
 * Make API request (wrapper for backward compatibility)
 */
export const apiRequest = async (endpoint, options = {}) => {
  const { method = 'GET', params, body, data, ...rest } = options;

  const config = {
    url: endpoint,
    method,
    params,
    data: body ? JSON.parse(body) : data,
    ...rest,
  };

  return axiosInstance.request(config);
};

// ========== Health Check ==========

const healthAPI = {
  check: () => apiRequest('/health'),
};

// ========== Authentication API (/v1/auth/*) ==========

export const authAPI = {
  signup: (email, password, user_name) =>
    apiRequest('/v1/auth/signup', {
      method: 'POST',
      body: JSON.stringify({ email, password, user_name })
    }),
  login: (email, password, orgSlug = null) =>
    apiRequest('/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password, org_slug: orgSlug })
    }),

  getCurrentUser: () => apiRequest('/v1/auth/me'),

  updateProfile: (data) =>
    apiRequest('/v1/auth/me', {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  switchOrg: (orgSlug) =>
    apiRequest('/v1/auth/switch-org', {
      method: 'POST',
      body: JSON.stringify({ org_slug: orgSlug })
    }),

  leaveOrg: () =>
    apiRequest('/v1/auth/leave-org', { method: 'POST' }),

  getMyOrganizations: () => apiRequest('/v1/auth/my-organizations'),

  getPermissions: () => apiRequest('/v1/auth/me/permissions'),

  logout: () =>
    apiRequest('/v1/auth/logout', { method: 'POST' }),

  forgotPassword: (email) =>
    apiRequest('/v1/auth/forgot-password', {
      method: 'POST',
      body: JSON.stringify({ email }),
    }),

  resetPassword: (token, password) =>
    apiRequest('/v1/auth/reset-password', {
      method: 'POST',
      body: JSON.stringify({ token, password }),
    }),

  changePassword: (currentPassword, newPassword) =>
    apiRequest('/v1/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),

  getUserWithToken: (token) =>
    axiosInstance.get('/v1/auth/me', {
      headers: { 'Authorization': `Bearer ${token}` }
    }),

  logoutWithToken: (token) =>
    axiosInstance.post('/v1/auth/logout', null, {
      headers: { 'Authorization': `Bearer ${token}` }
    }),

  // OAuth
  githubLogin: (redirectUri) => {
    const url = buildApiUrl('/v1/auth/oauth/github/login');
    if (redirectUri) url.searchParams.set('redirect_uri', redirectUri);
    window.location.href = url.toString();
  },

  googleLogin: (redirectUri) => {
    const url = buildApiUrl('/v1/auth/oauth/google/login');
    if (redirectUri) url.searchParams.set('redirect_uri', redirectUri);
    window.location.href = url.toString();
  },

  azureDevOpsLogin: (redirectUri) => {
    const url = buildApiUrl('/v1/auth/oauth/azure_devops/login');
    if (redirectUri) url.searchParams.set('redirect_uri', redirectUri);
    window.location.href = url.toString();
  },

  linkGitHub: async (redirectUri) => {
    await apiRequest('/v1/auth/oauth/github/prepare-link', {
      method: 'POST',
    });
    const url = buildApiUrl('/v1/auth/oauth/github/login');
    url.searchParams.set('mode', 'link');
    if (redirectUri) url.searchParams.set('redirect_uri', redirectUri);
    return url.toString();
  },

  linkGoogle: async (redirectUri) => {
    await apiRequest('/v1/auth/oauth/google/prepare-link', { method: 'POST' });
    const url = buildApiUrl('/v1/auth/oauth/google/login');
    url.searchParams.set('mode', 'link');
    if (redirectUri) url.searchParams.set('redirect_uri', redirectUri);
    return url.toString();
  },

  linkAzureDevOps: async (redirectUri) => {
    await apiRequest('/v1/auth/oauth/azure_devops/prepare-link', {
      method: 'POST',
    });
    const url = buildApiUrl('/v1/auth/oauth/azure_devops/login');
    url.searchParams.set('mode', 'link');
    if (redirectUri) url.searchParams.set('redirect_uri', redirectUri);
    return url.toString();
  },

  /**
   * Generic OAuth install for any plugin that supports the
   * GET /v1/plugins/{plugin_id}/oauth/install endpoint.
   * Returns the provider authorization URL string.
   */
  linkOAuth: async (pluginId, redirectUri, { orgId } = {}) => {
    const params = new URLSearchParams({ org_id: orgId });
    if (redirectUri) params.set('redirect_uri', redirectUri);
    const res = await apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/oauth/install?${params}`);
    return res?.url ?? null;
  },

  getOAuthConfig: (provider) =>
    apiRequest(`/v1/auth/oauth/${encodeURIComponent(provider)}/config`),

  getProviders: () => apiRequest('/v1/auth/providers'),

  getLinkedProviders: () => apiRequest('/v1/auth/providers/linked'),

  unlinkProvider: (provider) =>
    apiRequest(`/v1/auth/providers/${encodeURIComponent(provider)}/unlink`, { method: 'DELETE' }),
};

// ========== Admin API (/v1/admin/*) ==========

export const adminAPI = {
  // API version
  getVersion: () => apiRequest('/v1/admin/version'),
};

// ========== Repository API (/repos/*) ==========

const repositoryAPI = {
  // List repositories
  list: (provider = null) => {
    const params = provider ? `?provider=${provider}` : '';
    return apiRequest(`/repos/${params}`);
  },

  // Get single repository
  get: (repoId) => apiRequest(`/repos/${repoId}`),

  // Onboard repository
  onboard: (repoData) =>
    apiRequest('/repos/onboard', {
      method: 'POST',
      body: JSON.stringify(repoData)
    }),

  // Bulk onboard; purposes: ['code_assessment'], ['triage'], or ['code_assessment', 'triage'] for both
  bulkOnboard: (provider, repositories, purposes = ['code_assessment', 'triage']) =>
    apiRequest('/repos/onboard/bulk', {
      method: 'POST',
      body: JSON.stringify({ provider, repositories, purposes })
    }),

  // Deboard repository from specific purposes (removes repo if no purposes left)
  deboard: (repoId, options = {}) => {
    const params = new URLSearchParams();
    if (options.codeAssessment) params.append('deboard_code_assessment', 'true');
    if (options.triage) params.append('deboard_triage', 'true');
    if (options.cleanupData !== false) params.append('cleanup_data', 'true');
    const queryString = params.toString();
    return apiRequest(`/repos/${repoId}${queryString ? `?${queryString}` : ''}`, {
      method: 'DELETE'
    });
  },

  // Legacy remove (deboard from all purposes)
  remove: (repoId) => apiRequest(`/repos/${repoId}?deboard_code_assessment=true&deboard_triage=true`, {
    method: 'DELETE'
  }),

  // List available repos from provider
  listAvailable: (provider) =>
    apiRequest(`/repos/provider/${provider}/available`),

  // List branches
  listBranches: (repoId) => apiRequest(`/repos/${repoId}/branches`),
};

// ========== GitHub API (/github/*) ==========

// Legacy GitHub/AzureDevOps APIs removed — use pluginAPI instead:
//   pluginAPI.connect('github', { access_token: '...' })
//   pluginAPI.listRepos('github')
//   pluginAPI.listBranches('github', repoData)
//   pluginAPI.connect('azure_devops', { access_token: '...' })
//   pluginAPI.listRepos('azure_devops', { organization, project })

const githubAPI = {
  /**
   * Initiate GitHub App installation flow.
   * Redirects the browser to GitHub where the user selects which org and
   * repos to grant access. GitHub redirects back to /v1/github/app/setup.
   *
   * @param {number} orgId - Platform organization ID to link the installation
   */
  install: () => {
    window.location.href = pluginAPI.getAppInstallUrl('github');
  },

  /**
   * Connect a GitHub App installation that was completed via the setup
   * callback (explicit linking path). Called after /v1/github/app/setup
   * redirects back to the frontend with ?installation_id=...
   *
   * @param {number} installationId - Installation ID from GitHub callback
   */
  connect: (installationId) =>
    pluginAPI.connect('github', { installation_id: installationId }),

  getStatus: () => pluginAPI.test('github'),
  disconnect: (installationId) =>
    installationId
      ? pluginAPI.connect('github', { installation_id: installationId, _action: 'disconnect' })
      : pluginAPI.disconnect('github'),
  disconnectGitHub: () => pluginAPI.disconnect('github'),
  listRepos: () => pluginAPI.listRepos('github'),
  listBranches: (owner, repo) =>
    pluginAPI.listBranches('github', JSON.stringify({ owner, name: repo })),
  listPulls: (owner, repo, base = null, state = 'open') =>
    apiRequest(`/v1/plugins/github/pulls?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}&state=${state}${base ? `&base=${encodeURIComponent(base)}` : ''}`),
};

export const azuredevopsAPI = {
  setToken: (token) => pluginAPI.connect('azure_devops', { access_token: token }),
  getTokenStatus: () => pluginAPI.test('azure_devops'),
  disconnectADO: () => pluginAPI.disconnect('azure_devops'),
  listOrganizations: () =>
    apiRequest('/v1/plugins/azure_devops/organizations'),
  listProjects: (organization) =>
    apiRequest(`/v1/plugins/azure_devops/projects?organization_name=${encodeURIComponent(organization)}`),
  listRepos: (organization, project) =>
    pluginAPI.listRepos('azure_devops', { organization, project }),
  listBranches: (organization, project, repoId) =>
    pluginAPI.listBranches('azure_devops', JSON.stringify({ organization, project_name: project, external_id: repoId })),
};

// ========== Assessment API (/pea/*, /security/*) ==========

const assessmentAPI = {
  // Code Analysis Agent (CAA)
  readCAA: (owner, repo_name, branch) =>
    apiRequest('/assessment/caa', {
      method: 'GET',
      params: { owner, repo_name, branch }
    }),

  // List PR analyses for a repository/branch
  listPRAnalyses: (owner, repo_name, branch) =>
    apiRequest(`/assessment/caa/pr-analyses?owner=${encodeURIComponent(owner)}&repo_name=${encodeURIComponent(repo_name)}&branch=${encodeURIComponent(branch)}`),

  // List build analyses for a repository/branch
  listBuildAnalyses: (owner, repo_name, branch, provider = null) => {
    let url = `/assessment/caa/build-analyses?owner=${encodeURIComponent(owner)}&repo_name=${encodeURIComponent(repo_name)}&branch=${encodeURIComponent(branch)}`;
    if (provider) url += `&provider=${encodeURIComponent(provider)}`;
    return apiRequest(url);
  },
};

// ========== Chat API (/chats/*) ==========
// Note: user_id is extracted from JWT token on backend

const chatAPI = {
  // List chats for authenticated user
  list: () => apiRequest('/chats/'),

  // Get or create the single chat for this project (project analysis). Same chat across canvas, results, architecture, PR analysis.
  getOrCreateForProject: (projectId) =>
    apiRequest(`/chats/by-project/${projectId}`),

  // Get chat
  get: (chatId) => apiRequest(`/chats/${chatId}`),

  // Create chat
  create: (title = 'New chat', initial_messages = []) =>
    apiRequest('/chats/', {
      method: 'POST',
      body: JSON.stringify({ title, initial_messages })
    }),

  // Add messages
  addMessages: (chatId, messages, update_title_if_empty = null) =>
    apiRequest(`/chats/${chatId}/messages`, {
      method: 'POST',
      body: JSON.stringify({ messages, update_title_if_empty })
    }),

  // Send user message and get AI reply (Claude); backend appends both to chat. Pass projectId so the latest scan result is used as context.
  complete: (chatId, message, projectId = null) =>
    apiRequest(`/chats/${chatId}/complete`, {
      method: 'POST',
      body: JSON.stringify({ message, project_id: projectId ?? undefined })
    }),

  // Project chat without DB: send history from frontend (e.g. sessionStorage), get reply only. No persistence.
  completeForProject: (projectId, message, history = []) =>
    apiRequest('/chats/complete-for-project', {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId, message, history })
    }),

  // Delete a single chat
  delete: (chatId, userId) =>
    apiRequest(`/chats/${chatId}${userId ? `?user_id=${userId}` : ''}`, {
      method: 'DELETE'
    }),

  // Delete all chats for a user
  deleteAll: (userId) =>
    apiRequest(`/chats/${userId ? `?user_id=${userId}` : ''}`, {
      method: 'DELETE'
    }),
};

// ========== Filesystem API (/fs/*) ==========

const filesystemAPI = {
  // Get file tree
  getTree: (rootPath) =>
    apiRequest(`/fs/tree?root=${encodeURIComponent(rootPath)}`),

  // Read file
  readFile: (filePath) =>
    apiRequest(`/fs/read?path=${encodeURIComponent(filePath)}`),

  // Read JSON file
  readJSON: (filePath) =>
    apiRequest(`/fs/read-json?path=${encodeURIComponent(filePath)}`),
};

// ========== Jobs API (/jobs/*) ==========
// Note: user_id is extracted from JWT token on backend

const jobsAPI = {
  // Submit PEA job (initial wizard submission)
  submitPEA: (request) =>
    apiRequest('/jobs/pea', {
      method: 'POST',
      body: JSON.stringify(request)
    }),

  // Submit PEA conversational follow-up message
  submitPEAChat: (request) =>
    apiRequest('/jobs/pea-chat', {
      method: 'POST',
      body: JSON.stringify(request)
    }),

  // Submit CAA job
  submitCAA: (request) =>
    apiRequest('/jobs/caa', {
      method: 'POST',
      body: JSON.stringify(request)
    }),

  // Submit CAA build analysis job (build_ci mode)
  submitBuildAnalysis: (request) =>
    apiRequest('/jobs/caa/build', {
      method: 'POST',
      body: JSON.stringify(request)
    }),

  // Submit TAA job
  submitTAA: (request) =>
    apiRequest('/jobs/taa', {
      method: 'POST',
      body: JSON.stringify(request)
    }),

  // List jobs for authenticated user
  list: (options = {}) => {
    const { status = null, agentType = null, limit = 50 } = options;
    let url = `/jobs/?limit=${limit}`;
    if (status) url += `&status=${status}`;
    if (agentType) url += `&agent_type=${agentType}`;
    return apiRequest(url);
  },

  // Get job status
  get: (jobId) => apiRequest(`/jobs/${jobId}`),

  // Cancel job
  cancel: (jobId) =>
    apiRequest(`/jobs/${jobId}/cancel`, {
      method: 'POST'
    }),

  // Restart job
  restart: (jobId) =>
    apiRequest(`/jobs/${jobId}/restart`, {
      method: 'POST'
    }),

  // Delete job (clears results)
  delete: (jobId) =>
    apiRequest(`/jobs/${jobId}`, {
      method: 'DELETE'
    }),
};

// ========== Notifications API (/notifications/*) ==========
// Note: user_id is extracted from JWT token on backend for preference endpoints

const notificationsAPI = {
  // Get all available notification providers with their config schema
  getProviders: () =>
    apiRequest('/notifications/providers'),

  // Get a specific provider's config schema
  getProvider: (providerId) =>
    apiRequest(`/notifications/providers/${providerId}`),

  // Get authenticated user's notification preferences
  getPreferences: () =>
    apiRequest('/notifications/preferences'),

  // Save a notification preference
  savePreference: (preference) =>
    apiRequest('/notifications/preferences', {
      method: 'POST',
      body: JSON.stringify(preference)
    }),

  // Delete a notification preference
  deletePreference: (channel, agentType = null) =>
    apiRequest(`/notifications/preferences/${channel}${agentType ? `?agent_type=${agentType}` : ''}`, {
      method: 'DELETE'
    }),

  // Test a notification channel
  testNotification: (channel, agentType = null) =>
    apiRequest('/notifications/test', {
      method: 'POST',
      body: JSON.stringify({ channel, agent_type: agentType })
    }),
};

// ========== Organizations API (/organizations/*) ==========
// NOTE: Organization creation is now done exclusively through Platform Admin Panel

export const organizationsAPI = {
  list: (limit = 50, offset = 0) =>
    apiRequest(`/v1/organizations?limit=${limit}&offset=${offset}`),

  createOrganization: (data) =>
    apiRequest('/v1/organizations', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  get: (orgId) => apiRequest(`/v1/organizations/${orgId}`),

  update: (orgId, data) =>
    apiRequest(`/v1/organizations/${orgId}`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  delete: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}`, {
      method: 'DELETE'
    }),

  listMembers: (orgId, role = null) => {
    let url = `/v1/organizations/${orgId}/members`;
    if (role) url += `?role=${role}`;
    return apiRequest(url);
  },

  inviteMember: (orgId, data) =>
    apiRequest(`/v1/organizations/${orgId}/members/invite`, {
      method: 'POST',
      body: JSON.stringify(data)
    }),

  getInvitation: (token) =>
    apiRequest(`/v1/organizations/invitations/${token}`),

  acceptInvitation: (token) =>
    apiRequest(`/v1/organizations/invitations/${token}/accept`, {
      method: 'POST'
    }),

  listPendingInvitations: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}/invitations`),

  cancelInvitation: (orgId, invitationId) =>
    apiRequest(`/v1/organizations/${orgId}/invitations/${invitationId}`, {
      method: 'DELETE'
    }),

  updateMember: (orgId, userId, data) =>
    apiRequest(`/v1/organizations/${orgId}/members/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  removeMember: (orgId, userId) =>
    apiRequest(`/v1/organizations/${orgId}/members/${userId}`, {
      method: 'DELETE'
    }),

  getMemberPermissions: (orgId, userId) =>
    apiRequest(`/v1/organizations/${orgId}/members/${userId}/permissions`),

  // Roles
  listRoles: (orgId) => apiRequest(`/v1/organizations/${orgId}/roles`),

  getRole: (orgId, roleId) =>
    apiRequest(`/v1/organizations/${orgId}/roles/${roleId}`),

  createRole: (orgId, role) =>
    apiRequest(`/v1/organizations/${orgId}/roles`, {
      method: 'POST',
      body: JSON.stringify(role)
    }),

  updateRole: (orgId, roleId, role) =>
    apiRequest(`/v1/organizations/${orgId}/roles/${roleId}`, {
      method: 'PATCH',
      body: JSON.stringify(role)
    }),

  deleteRole: (orgId, roleId) =>
    apiRequest(`/v1/organizations/${orgId}/roles/${roleId}`, {
      method: 'DELETE'
    }),

  assignRoleToMember: (orgId, memberId, roleId, scope = {}) =>
    apiRequest(`/v1/organizations/${orgId}/members/${memberId}/roles`, {
      method: 'POST',
      body: JSON.stringify({ role_id: roleId, scope })
    }),

  removeRoleFromMember: (orgId, memberId, roleId) =>
    apiRequest(`/v1/organizations/${orgId}/members/${memberId}/roles/${roleId}`, {
      method: 'DELETE'
    }),

  assignRoleToGroup: (orgId, groupId, roleId, scope = {}) =>
    apiRequest(`/v1/organizations/${orgId}/groups/${groupId}/roles`, {
      method: 'POST',
      body: JSON.stringify({ role_id: roleId, scope })
    }),

  removeRoleFromGroup: (orgId, groupId, roleId) =>
    apiRequest(`/v1/organizations/${orgId}/groups/${groupId}/roles/${roleId}`, {
      method: 'DELETE'
    }),

  getMemberRoles: (orgId, userId) =>
    apiRequest(`/v1/organizations/${orgId}/members/${userId}/roles`),

  syncGlobalRole: (orgId, roleName) =>
    apiRequest(`/v1/organizations/${orgId}/roles/sync-global/${roleName}`, {
      method: 'POST'
    }),

  // Groups
  listGroups: (orgId) => apiRequest(`/v1/organizations/${orgId}/groups`),

  getGroup: (orgId, groupId) =>
    apiRequest(`/v1/organizations/${orgId}/groups/${groupId}`),

  createGroup: (orgId, data) =>
    apiRequest(`/v1/organizations/${orgId}/groups`, {
      method: 'POST',
      body: JSON.stringify(data)
    }),

  updateGroup: (orgId, groupId, data) =>
    apiRequest(`/v1/organizations/${orgId}/groups/${groupId}`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  deleteGroup: (orgId, groupId) =>
    apiRequest(`/v1/organizations/${orgId}/groups/${groupId}`, {
      method: 'DELETE'
    }),

  addGroupMember: (orgId, groupId, memberId, isLeader = false) =>
    apiRequest(`/v1/organizations/${orgId}/groups/${groupId}/members`, {
      method: 'POST',
      body: JSON.stringify({ member_id: memberId, is_leader: isLeader })
    }),

  // Member Usage Limits (for org admins)
  getMemberUsageLimits: (orgId, memberId) =>
    apiRequest(`/v1/organizations/${orgId}/members/${memberId}/usage-limits`),

  updateMemberUsageLimits: (orgId, memberId, data) =>
    apiRequest(`/v1/organizations/${orgId}/members/${memberId}/usage-limits`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  // Organization Subscription (for viewing current plan)
  getSubscription: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}/subscription`),
  // Organization usage (for subscription/usage view)
  getOrgUsage: (orgId, period = 'monthly') =>
    apiRequest(`/usage/org/${orgId}?period=${period}`),
  // Settings
  getSettings: (orgId) => apiRequest(`/v1/organizations/${orgId}/settings`),

  updateSettings: (orgId, settings) =>
    apiRequest(`/v1/organizations/${orgId}/settings`, {
      method: 'PATCH',
      body: JSON.stringify({ settings })
    }),

  getEffectiveSettings: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}/settings/effective`),

  // Environments
  listEnvironments: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}/environments`),

  updateEnvironments: (orgId, customEnvironments) =>
    apiRequest(`/v1/organizations/${orgId}/environments`, {
      method: 'PATCH',
      body: JSON.stringify({ custom_environments: customEnvironments }),
    }),

  reorderEnvironments: (orgId, customEnvironments, envOrder) =>
    apiRequest(`/v1/organizations/${orgId}/environments`, {
      method: 'PATCH',
      body: JSON.stringify({
        custom_environments: customEnvironments,
        env_order: envOrder,
      }),
    }),

  updateEnvironmentColor: (orgId, customEnvironments, envOrder, colorOverrides) =>
    apiRequest(`/v1/organizations/${orgId}/environments`, {
      method: 'PATCH',
      body: JSON.stringify({
        custom_environments: customEnvironments,
        env_order: envOrder,
        env_color_overrides: colorOverrides,
      }),
    }),

  // Documents
  listDocuments: (orgId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/v1/organizations/${orgId}/documents${qs ? '?' + qs : ''}`);
  },

  uploadDocument: async (orgId, file, category = 'Other') => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('category', category);
    return axiosInstance.post(`/v1/organizations/${orgId}/documents`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },

  processDocuments: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}/process-documents`, {
      method: 'POST',
    }),

  getProcessingStatus: (orgId, taskId) =>
    apiRequest(`/v1/organizations/${orgId}/process-documents/status/${taskId}`),

  getDocument: (orgId, docId) =>
    apiRequest(`/v1/organizations/${orgId}/documents/${docId}`),

  updateDocument: (orgId, docId, data) =>
    apiRequest(`/v1/organizations/${orgId}/documents/${docId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  deleteDocument: (orgId, docId) =>
    apiRequest(`/v1/organizations/${orgId}/documents/${docId}`, {
      method: 'DELETE',
    }),

  // SSO
  getSSOConfig: (orgId) => apiRequest(`/v1/organizations/${orgId}/sso`),

  getSsoMembersCount: (orgId) => apiRequest(`/v1/organizations/${orgId}/sso/members-count`),

  configureSso: (orgId, config) =>
    apiRequest(`/v1/organizations/${orgId}/sso`, {
      method: 'POST',
      body: JSON.stringify(config)
    }),

  disableSso: (orgId) =>
    apiRequest(`/v1/organizations/${orgId}/sso`, {
      method: 'DELETE'
    }),
};

// ========== Platform Admin API (/platform-admin/*) ==========
// For CognitivTrust internal team (Admin/Sales/Support)

export const platformAdminAPI = {
  // Check if current user is platform admin
  getMyPermissions: () => apiRequest('/platform-admin/my-permissions'),

  // Get available platform admin roles
  getRoles: () => apiRequest('/platform-admin/roles'),


  // Organization management
  listOrganizations: (options = {}) => {
    const { status, tier, search, limit = 50, offset = 0 } = options;
    let url = `/platform-admin/organizations?limit=${limit}&offset=${offset}`;
    if (status) url += `&status=${status}`;
    if (tier) url += `&tier=${tier}`;
    if (search) url += `&search=${encodeURIComponent(search)}`;
    return apiRequest(url);
  },

  // Get organization details
  getOrganization: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}`),

  // Get available users who can be organization owners
  getAvailableOwners: (search = null) => {
    let url = '/platform-admin/available-owners?limit=50';
    if (search) url += `&search=${encodeURIComponent(search)}`;
    return apiRequest(url);
  },

  // Onboard new organization
  onboardOrganization: (data) =>
    apiRequest('/platform-admin/organizations/onboard', {
      method: 'POST',
      body: JSON.stringify(data)
    }),

  // Update organization
  updateOrganization: (orgId, data) =>
    apiRequest(`/platform-admin/organizations/${orgId}`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  // Delete organization
  deleteOrganization: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}`, {
      method: 'DELETE'
    }),

  // Demo login - get token to login as demo user
  getDemoLogin: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/demo-login`, {
      method: 'POST'
    }),


  // User management
  listUsers: (options = {}) => {
    const { search, role, limit = 50, offset = 0 } = options;
    let url = `/platform-admin/users?limit=${limit}&offset=${offset}`;
    if (search) url += `&search=${encodeURIComponent(search)}`;
    if (role) url += `&role=${role}`;
    return apiRequest(url);
  },

  getUser: (userId) => apiRequest(`/platform-admin/users/${userId}`),

  createUser: (data) =>
    apiRequest('/platform-admin/users', {
      method: 'POST',
      body: JSON.stringify(data)
    }),

  manageUserRole: (userId, role, action = 'add') =>
    apiRequest(`/platform-admin/users/${userId}/roles`, {
      method: 'POST',
      body: JSON.stringify({ role, action })
    }),

  // Update user platform role (PATCH)
  updateUserRoles: (userId, data) =>
    apiRequest(`/platform-admin/users/${userId}/roles`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  // Get all roles (optionally include custom role for specific user)
  getAllRoles: (userId = null) => {
    let url = '/platform-admin/all-roles';
    if (userId) url += `?user_id=${userId}`;
    return apiRequest(url);
  },

  // Audit log
  getAuditLog: (options = {}) => {
    const { organizationId, action, actorId, includeHidden = true, limit = 100, offset = 0 } = options;
    let url = `/platform-admin/audit-log?limit=${limit}&offset=${offset}&include_hidden=${includeHidden}`;
    if (organizationId) url += `&organization_id=${organizationId}`;
    if (action) url += `&action=${action}`;
    if (actorId) url += `&actor_id=${actorId}`;
    return apiRequest(url);
  },

  // Platform statistics
  getStats: () => apiRequest('/platform-admin/stats'),

  // User permissions (granular, separate from roles)
  getUserPermissions: (userId) =>
    apiRequest(`/platform-admin/users/${userId}/permissions`),

  updateUserPermissions: (userId, permissions) =>
    apiRequest(`/platform-admin/users/${userId}/permissions`, {
      method: 'PATCH',
      body: JSON.stringify({ permissions })
    }),

  // User subscription/limits
  getUserSubscription: (userId) =>
    apiRequest(`/platform-admin/users/${userId}/subscription`),

  updateUserSubscription: (userId, data) =>
    apiRequest(`/platform-admin/users/${userId}/subscription`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  // Organization subscription/limits
  getOrgSubscription: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/subscription`),

  updateOrgSubscription: (orgId, data) =>
    apiRequest(`/platform-admin/organizations/${orgId}/subscription`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),

  // Organization features
  getOrgFeatures: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/features`),

  updateOrgFeatures: (orgId, features, { enableTarget = 'all', selectedMemberIds = null } = {}) =>
    apiRequest(`/platform-admin/organizations/${orgId}/features`, {
      method: 'PATCH',
      body: JSON.stringify({
        features,
        enable_target: enableTarget,
        selected_member_ids: selectedMemberIds,
      })
    }),

  // Subscription plans
  getSubscriptionPlans: () =>
    apiRequest('/platform-admin/subscription-plans'),

  // Usage analytics
  getUsageAnalytics: (days = 30) =>
    apiRequest(`/platform-admin/usage-analytics?days=${days}`),

  getUserUsage: (userId, period = 'monthly') =>
    apiRequest(`/usage/admin/users/${userId}/usage?period=${period}`),

  getUserAnalytics: (userId, days = 30) =>
    apiRequest(`/usage/admin/users/${userId}/analytics?days=${days}`),

  // Bulk operations
  assignFreeTrialToAllUsers: () =>
    apiRequest('/platform-admin/assign-free-trial-all-users', { method: 'POST' }),

  // Demo login management
  enableDemoLogin: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/enable-demo`, { method: 'POST' }),

  disableDemoLogin: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/disable-demo`, { method: 'POST' }),

  getDemoLoginToken: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/demo-login`, { method: 'POST' }),

  regenerateDemoCredentials: (orgId) =>
    apiRequest(`/platform-admin/organizations/${orgId}/regenerate-demo`, { method: 'POST' }),
};

// ========== SSO API (/auth/sso/*) ==========

export const ssoAPI = {
  // Check SSO status for an organization
  getStatus: (orgSlug) => apiRequest(`/v1/auth/sso/status/${orgSlug}`),

  // Discover SSO by email domain
  discoverByEmail: (email) =>
    apiRequest(`/v1/auth/sso/discover?email=${encodeURIComponent(email)}`),

  // Get login URL (redirects to IdP)
  getLoginUrl: (orgSlug, redirectUri = null) => {
    let url = `${API_BASE}/v1/auth/sso/login/${orgSlug}`;
    if (redirectUri) {
      url += `?redirect_uri=${encodeURIComponent(redirectUri)}`;
    }
    return url;
  },

  // Initiate SSO login (redirect)
  login: (orgSlug, redirectUri = null) => {
    window.location.href = ssoAPI.getLoginUrl(orgSlug, redirectUri);
  },

  // Get SP metadata URL
  getMetadataUrl: (orgSlug) => `${API_BASE}/v1/auth/sso/${orgSlug}/metadata`,
};

// ========== Users API (/users/*) ==========

const usersAPI = {
  update: (userId, data) =>
    apiRequest(`/users/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify(data)
    }),
};

// ========== Usage & Subscription API (/v1/usage/*) ==========

export const usageAPI = {
  // Get current user's usage limits
  getLimits: () => apiRequest('/usage/limits'),

  // Get current user's usage
  getMyUsage: (period = 'monthly') =>
    apiRequest(`/usage/my-usage?period=${period}`),

  // Check if user can run an agent
  checkAllowed: (agentType) =>
    apiRequest(`/usage/check/${agentType}`),

  // Organization usage
  getOrgUsage: (orgId, period = 'monthly') =>
    apiRequest(`/usage/org/${orgId}?period=${period}`),

  getOrgAnalytics: (orgId, days = 30) =>
    apiRequest(`/usage/org/${orgId}/analytics?days=${days}`),

  // Member limits (org admin)
  setMemberLimit: (orgId, data) =>
    apiRequest(`/usage/org/${orgId}/member-limit`, {
      method: 'POST',
      body: JSON.stringify(data)
    }),

  getMemberLimits: (orgId) =>
    apiRequest(`/usage/org/${orgId}/member-limits`),

  // Platform admin endpoints
  admin: {
    getPlans: (includeInactive = false) =>
      apiRequest(`/usage/admin/plans?include_inactive=${includeInactive}`),

    createPlan: (data) =>
      apiRequest('/usage/admin/plans', {
        method: 'POST',
        body: JSON.stringify(data)
      }),

    assignUserSubscription: (userId, data) =>
      apiRequest(`/v1/usage/admin/users/${userId}/subscription`, {
        method: 'POST',
        body: JSON.stringify(data)
      }),

    assignOrgSubscription: (orgId, data) =>
      apiRequest(`/v1/usage/admin/orgs/${orgId}/subscription`, {
        method: 'POST',
        body: JSON.stringify(data)
      }),

    getPlatformAnalytics: (days = 30) =>
      apiRequest(`/v1/usage/admin/analytics?days=${days}`),

    getUserUsage: (userId, period = 'monthly') =>
      apiRequest(`/v1/usage/admin/users/${userId}/usage?period=${period}`),

    getUserAnalytics: (userId, days = 30) =>
      apiRequest(`/v1/usage/admin/users/${userId}/analytics?days=${days}`),
  },
};

// ========== Project Analysis API (/v1/project-analysis/*) ==========

export const projectAnalysisAPI = {
  listProjects: () => apiRequest('/project-analysis/projects'),

  createProject: (data) =>
    apiRequest('/project-analysis/projects', {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  getProject: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}`),

  deleteProject: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}`, { method: 'DELETE' }),

  updateProject: (projectId, data) =>
    apiRequest(`/project-analysis/projects/${projectId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),

  saveCanvas: (projectId, canvas) =>
    apiRequest(`/project-analysis/projects/${projectId}/canvas`, {
      method: 'PUT',
      data: canvas,
      timeout: 600000, // 10 min for local/slow environments
    }),

  upsertRepos: (projectId, repos) =>
    apiRequest(`/project-analysis/projects/${projectId}/repos`, {
      method: 'PUT',
      data: { repos },
      timeout: 600000, // 10 min for local/slow environments
    }),

  listRuntimeConfigs: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}/runtime-configs`),

  uploadRuntimeConfig: async (projectId, file) => {
    const formData = new FormData();
    formData.append('file', file);
    return axiosInstance.post(`/v1/project-analysis/projects/${projectId}/runtime-configs`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },

  deleteRuntimeConfig: (projectId, configId) =>
    apiRequest(`/project-analysis/projects/${projectId}/runtime-configs/${configId}`, {
      method: 'DELETE',
    }),

  updateConfigStatus: (projectId, configId, status) =>
    apiRequest(`/project-analysis/projects/${projectId}/runtime-configs/${configId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),

  updateRepoBranch: (projectId, repoId, defaultBranch) =>
    apiRequest(`/project-analysis/projects/${projectId}/repos/${repoId}/branch`, {
      method: 'PATCH',
      body: JSON.stringify({ default_branch: defaultBranch }),
    }),

  run: (projectId, payload = {}) =>
    apiRequest(`/project-analysis/projects/${projectId}/run`, {
      method: 'POST',
      data: payload,
      timeout: 600000, // 10 min for local/slow environments
    }),

  triggerAutofix: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}/autofix/run`, {
      method: 'POST',
    }),

  getAutofixStatus: (projectId, jobId) =>
    apiRequest(
      `/v1/project-analysis/projects/${projectId}/autofix/status${jobId ? `?job_id=${jobId}` : ''}`,
    ),

  getJobStatus: (projectId, jobId) =>
    apiRequest(`/project-analysis/projects/${projectId}/jobs/${jobId}/status`),

  restartJob: (jobId, payload = {}) =>
    apiRequest(`/project-analysis/jobs/${jobId}/restart`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Legacy filesystem-based result endpoint (kept for backward compat but likely empty)
  getLatestResult: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}/results/latest`),

  // Canonical DB-backed baseline endpoint — use this for Analysis Results tab
  getLatestBaseline: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}/baseline/latest`),

  // PR Analysis REST endpoints (now backed by real DB routes)
  listPRAnalysisPRs: (projectId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/project-analysis/projects/${projectId}/pr-analysis/prs${qs ? '?' + qs : ''}`);
  },
  getPRAnalysis: (projectId, prNumber) =>
    apiRequest(`/project-analysis/projects/${projectId}/pr-analysis/prs/${prNumber}`),
  getPRAnalysisSummary: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}/pr-analysis/summary`),

  // ── PR Analysis Runs (full lifecycle tracking) ────────────────────────────

  /**
   * List all PR analysis run rows (includes NOT_RUN, IN_PROGRESS, OUTDATED etc.)
   */
  listPRs: (projectId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/project-analysis/projects/${projectId}/prs${qs ? '?' + qs : ''}`);
  },

  /**
   * Trigger PR analysis from the platform UI.
   * @param {number} projectId
   * @param {number} prNumber
   * @param {{ repo_full_name, pr_url, pr_title, pr_author, base_branch, head_sha }} payload
   */
  triggerPRAnalysis: (projectId, prNumber, payload) =>
    apiRequest(`/project-analysis/projects/${projectId}/prs/${prNumber}/analyze`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  /**
   * Lightweight polling endpoint — returns only status fields.
   * Designed for 5s polling intervals.
   */
  getPRsStatus: (projectId) =>
    apiRequest(`/project-analysis/projects/${projectId}/prs/status`),

  /**
   * Poll baseline run status by job_id.
   */
  getBaselineRunStatus: (projectId, jobId) =>
    apiRequest(`/project-analysis/projects/${projectId}/run/status?job_id=${jobId}`),

  /**
   * Fetch live open PRs directly from the connected VCS provider (GitHub,
   * Azure DevOps, etc.) and merge them with stored analysis status.
   * Provider-agnostic — the backend delegates to whichever plugin is connected.
   *
   * @param {number} projectId
   * @param {{ state?: 'open'|'closed'|'all' }} params
   */
  listLivePRs: (projectId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(
      `/project-analysis/projects/${projectId}/live-prs${qs ? '?' + qs : ''}`,
    );
  },

  // ── Unified Runs tab ─────────────────────────────────────────────────────

  /**
   * Paginated unified list of PR + baseline runs for a project.
   * @param {number} projectId
   * @param {{ category?, q?, status?, date_from?, date_to?, sort?, limit?, offset? }} params
   */
  listRuns: (projectId, params = {}) => {
    const qs = new URLSearchParams(
      Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== '' && v !== null))
    ).toString();
    return apiRequest(`/project-analysis/projects/${projectId}/runs${qs ? '?' + qs : ''}`);
  },

  /**
   * Severity chip totals + 7-day trend for the Runs summary strip.
   * @param {number} projectId
   * @param {{ days? }} params
   */
  getRunsSummary: (projectId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/project-analysis/projects/${projectId}/runs/summary${qs ? '?' + qs : ''}`);
  },
};

// ========== Contact API (/api/contact) ==========

const contactAPI = {
  /**
   * Submit a contact form inquiry
   * @param {Object} data - Contact form data
   * @param {string} data.name - Contact name
   * @param {string} data.email - Contact email
   * @param {string} [data.company] - Company name (optional)
   * @param {string} data.plan - Interested plan (starter, professional, enterprise, other)
   * @param {string} data.message - Message content
   */
  submit: (data) =>
    apiRequest('/api/contact', {
      method: 'POST',
      body: JSON.stringify(data)
    }),
};

// ========== API Keys API (/api/api-keys) ==========

export const apiKeysAPI = {
  /**
   * Get available scopes for API key creation
   */
  getScopes: () => apiRequest('/api/api-keys/scopes'),

  /**
   * List all API keys for the current user
   */
  list: () => apiRequest('/api/api-keys'),

  /**
   * Create a new API key
   * @param {Object} data - API key data
   * @param {string} data.name - Key name
   * @param {string[]} data.scopes - Permission scopes
   * @param {number} [data.expires_in_days] - Expiration in days
   */
  create: (data) =>
    apiRequest('/api/api-keys', {
      method: 'POST',
      body: JSON.stringify(data)
    }),

  /**
   * Get a specific API key
   * @param {number} keyId - API key ID
   */
  get: (keyId) => apiRequest(`/api/api-keys/${keyId}`),

  /**
   * Revoke an API key
   * @param {number} keyId - API key ID
   */
  revoke: (keyId) =>
    apiRequest(`/api/api-keys/${keyId}`, {
      method: 'DELETE'
    }),
};

// ========== Plugins API (/v1/plugins/*) ==========

async function resolvePrimaryPluginIdForCategory(category) {
  const data = await apiRequest('/v1/plugins');
  const plugins = data?.plugins || data || [];
  const connected = Array.isArray(plugins)
    ? plugins.find((p) => p?.category === category && p?.connection?.connected)
    : null;
  return connected?.id || connected?.plugin_id || null;
}

async function resolveChatPluginIdOrThrow(pluginId) {
  if (pluginId) return pluginId;
  const resolved = await resolvePrimaryPluginIdForCategory('chat');
  if (!resolved) {
    throw new Error('No chat integration is connected. Please connect a chat plugin first.');
  }
  return resolved;
}

const pluginAPI = {
  /**
   * Return the browser redirect URL that starts the App installation flow
   * for any APP_INSTALL plugin (e.g. GitHub App, future GitLab App, …).
   * The backend redirects the browser to the provider's install page, which
   * then bounces back to GET /v1/plugins/{id}/app/setup after the user approves.
   *
   * This is a plain URL string — call `window.location.href = url` to redirect.
   */
  getAppInstallUrl: (pluginId) =>
    buildApiUrl(`/v1/plugins/${encodeURIComponent(pluginId)}/app/install`).toString(),

  /**
   * List App installations already linked to the current org.
   * Returns `{ plugin_id, installations: [...], total }` where each
   * installation includes `installation_id`, `account_login`, `account_type`,
   * `manage_url`, `repository_selection`, etc.
   */
  listLinkedInstallations: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/installations`),

  /**
   * List ALL App installations visible to the platform (from the provider).
   * Used as a fallback linking flow when the Setup URL callback did not fire.
   * Each entry includes `linked_to_current_org` so the UI can annotate
   * already-linked rows.
   */
  listAvailableAppInstallations: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/app/installations`),

  /**
   * Unlink a specific App installation from the current org.
   * Does NOT uninstall the App on the provider — users do that via the
   * provider's App settings page (see `manage_url`).
   */
  unlinkInstallation: (pluginId, installationId) =>
    apiRequest(
      `/v1/plugins/${encodeURIComponent(pluginId)}/installations/${encodeURIComponent(installationId)}`,
      { method: 'DELETE' },
    ),

  /**
   * Fetch the provider authorize URL for any OAuth plugin (Bearer auth required).
   * Replaces per-plugin helpers (Slack, Azure DevOps, etc.) — all OAuth plugins
   * share the same GET /v1/plugins/{id}/oauth/install endpoint.
   */
  startOAuthConnect: (pluginId, orgId, redirectUri) => {
    const params = new URLSearchParams({ org_id: orgId });
    if (redirectUri) params.set('redirect_uri', redirectUri);
    return apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/oauth/install?${params}`)
      .then((res) => res?.url ?? null);
  },
  list: () => apiRequest('/v1/plugins'),
  get: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}`),
  connect: (pluginId, config = {}) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/connect`, {
      method: 'POST',
      body: JSON.stringify({ config }),
    }),
  disconnect: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/disconnect`, {
      method: 'DELETE',
    }),
  test: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/test`, {
      method: 'POST',
    }),
  listRepos: (pluginId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/repos${qs ? '?' + qs : ''}`);
  },
  listBranches: (pluginId, repoData) => {
    const qs = repoData ? `?repo_data=${encodeURIComponent(typeof repoData === 'string' ? repoData : JSON.stringify(repoData))}` : '';
    return apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/branches${qs}`);
  },
  repos: (pluginId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/repos${qs ? '?' + qs : ''}`);
  },
  branches: (pluginId, repoData) => {
    const qs = repoData ? `?repo_data=${encodeURIComponent(JSON.stringify(repoData))}` : '';
    return apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/branches${qs}`);
  },
  listChannels: async (pluginId = null) => {
    const resolved = await resolveChatPluginIdOrThrow(pluginId);
    return apiRequest(`/v1/plugins/${encodeURIComponent(resolved)}/channels`);
  },
  sendMessage: async (pluginId = null, { channel, text, blocks = null, thread_ts = null } = {}) => {
    const resolved = await resolveChatPluginIdOrThrow(pluginId);
    return apiRequest(`/v1/plugins/${encodeURIComponent(resolved)}/send-message`, {
      method: 'POST',
      body: JSON.stringify({ channel, text, blocks, thread_ts }),
    });
  },
  sendNotification: async (pluginId = null, { text, channel = null, blocks = null } = {}) => {
    const resolved = await resolveChatPluginIdOrThrow(pluginId);
    return apiRequest(`/v1/plugins/${encodeURIComponent(resolved)}/send-notification`, {
      method: 'POST',
      body: JSON.stringify({ text, channel, blocks }),
    });
  },
  getChatConfig: async (pluginId = null) => {
    const resolved = await resolveChatPluginIdOrThrow(pluginId);
    return apiRequest(`/v1/plugins/${encodeURIComponent(resolved)}/chat-config`);
  },
  updateChatConfig: async (pluginId = null, config = {}) => {
    const resolved = await resolveChatPluginIdOrThrow(pluginId);
    return apiRequest(`/v1/plugins/${encodeURIComponent(resolved)}/chat-config`, {
      method: 'PATCH',
      body: JSON.stringify(config),
    });
  },
  // TODO: add category-aware default resolution for non-chat integrations
  // once customer-configurable primary plugin selection is implemented.
  getChecklist: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/checklist`),

  /**
   * Fetch setup assets for on-prem / BYO wizard flows.
   * Returns plugin-defined JSON (e.g. Slack manifest, GitHub PAT scopes).
   */
  fetchSetupAssets: (pluginId, params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/setup-assets${qs ? '?' + qs : ''}`);
  },

  /**
   * Test the live connection for a plugin (on-prem BYO or cloud OAuth).
   * Returns { ok: boolean, checked_at: string, details: string }.
   */
  testConnection: (pluginId) =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/test-connection`, {
      method: 'POST',
    }),
};

// ========== Governance API (/v1/governance/*) ==========

function governanceQuery(params = {}) {
  const qs = new URLSearchParams(
    Object.fromEntries(Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== ''))
  ).toString();
  return qs ? `?${qs}` : '';
}

export const governanceAPI = {
  listChanges: (params = {}) =>
    apiRequest(`/v1/governance/changes${governanceQuery(params)}`),
  listRecentChanges: (params = {}) =>
    apiRequest(`/v1/governance/changes/recent${governanceQuery(params)}`),
  // Backward-compatible alias used by PRPicker and older dashboard widgets.
  getRecentChanges: (params = { limit: 25 }) =>
    apiRequest(`/v1/governance/changes/recent${governanceQuery(params)}`),
  getChange: (changeId, params = {}) =>
    apiRequest(`/v1/governance/changes/${encodeURIComponent(changeId)}${governanceQuery(params)}`),
  getChangeTimeline: (changeId, params = {}) =>
    apiRequest(`/v1/governance/changes/${encodeURIComponent(changeId)}/timeline${governanceQuery(params)}`),
  getChangeGraph: (changeId, params = {}) =>
    apiRequest(`/v1/governance/changes/${encodeURIComponent(changeId)}/graph${governanceQuery(params)}`),
  getGraphOverview: (params = {}) =>
    apiRequest(`/v1/governance/changes/graph/overview${governanceQuery(params)}`),
  getProjectGraph: (projectId, params = {}) =>
    apiRequest(`/v1/governance/projects/${encodeURIComponent(projectId)}/graph${governanceQuery(params)}`),
  listReviewQueue: (params = {}) =>
    apiRequest(`/v1/governance/review-queue${governanceQuery(params)}`),
  listPolicies: () => apiRequest('/v1/governance/policies'),
  getPolicy: (policyId) => apiRequest(`/v1/governance/policies/${policyId}`),
  createPolicy: (data) =>
    apiRequest('/v1/governance/policies', { method: 'POST', body: JSON.stringify(data) }),
  updatePolicy: (policyId, data) =>
    apiRequest(`/v1/governance/policies/${policyId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deletePolicy: (policyId) =>
    apiRequest(`/v1/governance/policies/${policyId}`, { method: 'DELETE' }),
  getConfig: () => apiRequest('/v1/governance/config'),
  updateConfig: (data) =>
    apiRequest('/v1/governance/config', { method: 'PATCH', body: JSON.stringify(data) }),
  getTraces: (params = {}) => {
    // Translate frontend naming conventions → backend expected query params:
    //   limit/offset  → page/page_size  (backend uses cursor-style pagination)
    //   agent         → agent_name
    //   verdict=monitor → verdict=warn  (backend stores HookVerdict.WARN = "warn")
    const backendParams = {};
    const pageSize = params.page_size || params.limit || 50;
    backendParams.page_size = pageSize;
    if (params.page) {
      backendParams.page = params.page;
    } else if (params.offset) {
      backendParams.page = Math.floor(Number(params.offset) / Number(pageSize)) + 1;
    } else {
      backendParams.page = 1;
    }
    if (params.agent_name || params.agent) backendParams.agent_name = params.agent_name || params.agent;
    if (params.verdict) backendParams.verdict = params.verdict === 'monitor' ? 'warn' : params.verdict;
    if (params.event_type) backendParams.event_type = params.event_type;
    if (params.repo_name) backendParams.repo_name = params.repo_name;
    if (params.branch_name) backendParams.branch_name = params.branch_name;
    if (params.user_email) backendParams.user_email = params.user_email;
    const qs = new URLSearchParams(backendParams).toString();
    return apiRequest(`/v1/governance/telemetry/traces${qs ? '?' + qs : ''}`);
  },
  getRealtime: () => apiRequest('/v1/governance/telemetry/realtime'),
  getAnalytics: () => apiRequest('/v1/governance/telemetry/analytics'),
  getCogs: () => apiRequest('/v1/governance/telemetry/cogs'),
  getIdeConfig: (ideName = null) =>
    ideName
      ? apiRequest(`/v1/governance/ide-config/${encodeURIComponent(ideName)}`)
      : apiRequest('/v1/governance/ide-config'),
};

// ========== IDE API (via /v1/plugins/{pluginId}/*) ==========
// All IDE operations go through the unified plugin router.
// pluginId examples: "cursor", "claude_code", "vscode", etc.

export const ideAPI = {
  setupComplete: (nonce, pluginId = 'cursor') =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/setup/complete`, {
      method: 'POST',
      body: JSON.stringify({ nonce }),
    }),
  setupPoll: (nonce, pluginId = 'cursor') =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/setup/poll?nonce=${encodeURIComponent(nonce)}`),
  refreshToken: (pluginId = 'cursor') =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/token/refresh`, {
      method: 'POST',
    }),
  heartbeat: (pluginId = 'cursor', extensionVersion = '1.0.0') =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/heartbeat`, {
      method: 'POST',
      body: JSON.stringify({ extension_version: extensionVersion }),
    }),
  listSessions: (pluginId = 'cursor') =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/sessions`),
  getHooks: (pluginId = 'cursor') =>
    apiRequest(`/v1/plugins/${encodeURIComponent(pluginId)}/hooks`),
  getAllHooks: () =>
    apiRequest('/v1/plugins/ide/all-hooks'),
};

export { pluginAPI };

// ========== Executive Dashboard API (/v1/dashboard) ==========

export const dashboardAPI = {
  /**
   * Fetch all tiered dashboard widget data in one call.
   * @param {{ period_days?: number }} params
   */
  getExecutiveMetrics: (params = {}) => {
    const qs = new URLSearchParams(params).toString();
    return apiRequest(`/v1/dashboard/executive-metrics${qs ? '?' + qs : ''}`);
  },
};

// ========== AI Engineering Metrics API (/v1/metrics) — Phase 3 ==========

function _qs(params) {
  if (!params) return '';
  const p = new URLSearchParams(
    Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
  ).toString();
  return p ? '?' + p : '';
}

export const metricsAPI = {
  // ── Metric endpoints ──────────────────────────────────────────
  getEngineering: (params) => apiRequest(`/v1/metrics/engineering${_qs(params)}`),
  getSpendSeries: (params) => apiRequest(`/v1/metrics/spend-series${_qs(params)}`),
  getWasteReport: (params) => apiRequest(`/v1/metrics/waste-report${_qs(params)}`),
  getDeveloper: (userId, params) => apiRequest(`/v1/metrics/developer/${userId}${_qs(params)}`),
  getDevelopers: (params) => apiRequest(`/v1/metrics/developers${_qs(params)}`),
  getTeam: (groupId, params) => apiRequest(`/v1/metrics/team/${groupId}${_qs(params)}`),
  getTeams: (params) => apiRequest(`/v1/metrics/teams${_qs(params)}`),
  getFeature: (tag, params) => apiRequest(`/v1/metrics/feature/${encodeURIComponent(tag)}${_qs(params)}`),
  getSession: (convId) => apiRequest(`/v1/metrics/session/${encodeURIComponent(convId)}`),
  getPrePR: (params) => apiRequest(`/v1/metrics/pre-pr${_qs(params)}`),
  getPostPR: (params) => apiRequest(`/v1/metrics/post-pr${_qs(params)}`),
  getPRLifecycle: (id) => apiRequest(`/v1/metrics/pr-lifecycle/${id}`),
  getPRLineage: (prNum) => apiRequest(`/v1/metrics/pr-lineage/${prNum}`),
  getRecentPRs: (params) => apiRequest(`/v1/metrics/pr-lineage/recent${_qs(params)}`),
  getLeadTime: (params) => apiRequest(`/v1/metrics/lead-time${_qs(params)}`),
  getCodeAttribution: (params) => apiRequest(`/v1/metrics/code-attribution${_qs(params)}`),

  // ── Compliance / governance intelligence ───────────────────────
  getComplianceSummary: (params) => apiRequest(`/v1/metrics/compliance/summary${_qs(params)}`),
  getComplianceGaps: (params) => apiRequest(`/v1/metrics/compliance/gaps${_qs(params)}`),
  getComplianceByTeam: (params) => apiRequest(`/v1/metrics/compliance/by-team${_qs(params)}`),
  getComplianceByDeveloper: (params) => apiRequest(`/v1/metrics/compliance/by-developer${_qs(params)}`),
  getComplianceByPR: (params) => apiRequest(`/v1/metrics/compliance/by-pr${_qs(params)}`),
  getTrustScore: (params) => apiRequest(`/v1/metrics/governance/trust-score${_qs(params)}`),
  getAgentRollbackRate: (params) => apiRequest(`/v1/metrics/governance/agent-rollback-rate${_qs(params)}`),
  getRiskHeatmap: (params) => apiRequest(`/v1/metrics/governance/risk-heatmap${_qs(params)}`),
  getPolicyViolations: (params) => apiRequest(`/v1/metrics/governance/policy-violations${_qs(params)}`),
  getDeploymentOutcomes: (params) => apiRequest(`/v1/metrics/governance/deployment-outcomes${_qs(params)}`),
  getVerificationForChange: (changeId) =>
    apiRequest(`/v1/metrics/governance/verification/${encodeURIComponent(changeId)}`),

  // ── Dashboard preferences ─────────────────────────────────────
  getPreferences: (key = 'engineering_metrics') =>
    apiRequest(`/v1/metrics/dashboard/preferences?dashboard_key=${encodeURIComponent(key)}`),
  savePreferences: (body) =>
    apiRequest('/v1/metrics/dashboard/preferences', { method: 'PUT', data: body }),
  resetPreferences: (key = 'engineering_metrics', templateKey = 'engineering') =>
    apiRequest(
      `/v1/metrics/dashboard/preferences/reset?dashboard_key=${encodeURIComponent(key)}&template_key=${templateKey}`,
      { method: 'POST' }
    ),
  getWidgetCatalog: () => apiRequest('/v1/metrics/dashboard/widget-catalog'),

  // ── Dashboard views (dynamic view categories) ─────────────────
  getViews: () => apiRequest('/v1/metrics/dashboard/views'),
  createView: (body) => apiRequest('/v1/metrics/dashboard/views', { method: 'POST', data: body }),
  updateView: (id, body) => apiRequest(`/v1/metrics/dashboard/views/${id}`, { method: 'PUT', data: body }),
  deleteView: (id) => apiRequest(`/v1/metrics/dashboard/views/${id}`, { method: 'DELETE' }),
  getTemplates: () => apiRequest('/v1/metrics/dashboard/templates'),

  // ── Metrics page access settings ──────────────────────────────
  getAccessSettings: () => apiRequest('/v1/metrics/settings/access'),
  updateAccessSettings: (body) =>
    apiRequest('/v1/metrics/settings/access', { method: 'PUT', data: body }),
};

// ========== Compliance API (/v1/compliance) ==========

export const complianceAPI = {
  /** Collect compliance evidence for a framework and period. */
  getEvidence: (body) =>
    apiRequest('/v1/compliance/evidence', { method: 'POST', body: JSON.stringify(body) }),

  /** Export a signed compliance evidence package. */
  exportEvidence: (body) =>
    apiRequest('/v1/compliance/export', { method: 'POST', body: JSON.stringify(body) }),

  /** Per-control coverage dashboard. */
  getCoverage: (params = {}) => {
    const qs = new URLSearchParams(
      Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
    ).toString();
    return apiRequest(`/v1/compliance/coverage${qs ? '?' + qs : ''}`);
  },

  /** Natural language compliance query. */
  ask: (body) =>
    apiRequest('/v1/compliance/ask', { method: 'POST', body: JSON.stringify(body) }),

  /** Verify the audit evidence chain integrity. */
  verifyChain: (params = {}) => {
    const qs = new URLSearchParams(
      Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null))
    ).toString();
    return apiRequest(`/v1/compliance/verify-chain${qs ? '?' + qs : ''}`);
  },
};
