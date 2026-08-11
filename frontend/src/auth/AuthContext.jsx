import React, { useEffect, useState, useCallback } from "react";
import { AuthCtx } from "./authContext.js";
import * as Sentry from "@sentry/react";
import { getRouterBasename, joinUrlPath } from "../lib/joinPath.js";
import { authAPI, ssoAPI } from '../services/api';

// PostHog is loaded lazily in main.jsx; grab the singleton if available.
function getPostHog() {
  try {
    // posthog-js attaches itself to window after init
    return window.posthog || null;
  } catch {
    return null;
  }
}

// Helper to derive a friendly fallback name from email
const nameFromEmail = (email) => (email ? email.split("@")[0] : "");

// Normalize any incoming user object to include all auth fields
function normalizeUser(u) {
  if (!u) return null;
  const email = u.email ?? "";
  // Accept both snake_case and camelCase, plus legacy first/last
  const userName = (
    u.userName ??
    u.user_name ??
    ([u.firstName, u.lastName].filter(Boolean).join(" ").trim() || nameFromEmail(email))
  );
  return {
    id: u.id ?? null,
    email,
    userName,
    authProvider: u.auth_provider ?? u.authProvider ?? "password",
    roles: u.roles ?? [],  // Platform roles
    permissions: u.permissions ?? {},  // Platform role permissions
    platformRole: u.platform_role ?? u.platformRole ?? null,
    mustChangePassword: u.must_change_password ?? u.mustChangePassword ?? false,
    // Organization context (if logged in via org or switched to org)
    orgId: u.org_id ?? u.orgId ?? null,
    orgRole: u.org_role ?? u.orgRole ?? null,
    orgName: u.org_name ?? u.orgName ?? null,
    orgPermissions: u.org_permissions ?? u.orgPermissions ?? {},  // Org role permissions
    // All organization memberships
    organizations: u.organizations ?? [],  // Array of {id, name, slug, role, ...}
    // For sidebar display - prioritize org_name from backend, then orgName, then currentOrgName
    currentOrgName: u.org_name ?? u.orgName ?? u.currentOrgName ?? null,
    currentOrgRole: u.org_role ?? u.orgRole ?? u.currentOrgRole ?? null,
  };
}

// Storage key for auth (localStorage so login persists across tab/browser close and PC restart)
const AUTH_STORAGE_KEY = 'ct_auth';

// Helper to save auth to localStorage
const saveAuth = (user, token) => {
  const authData = { user: normalizeUser(user), token };
  localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(authData));
};

// Helper to load auth from localStorage
const loadAuth = () => {
  try {
    const raw = localStorage.getItem(AUTH_STORAGE_KEY);
    if (raw) {
      return JSON.parse(raw);
    }
  } catch (e) {
    console.warn('Failed to parse auth from localStorage:', e);
  }
  return null;
};

// Helper to clear auth from localStorage and sessionStorage (so next login is fresh)
const clearAuth = () => {
  try {
    localStorage.removeItem(AUTH_STORAGE_KEY);
    sessionStorage.removeItem(AUTH_STORAGE_KEY);
    const keysToRemove = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && (key.startsWith('ct_') || key === 'ct_auth' || key.includes('auth') || key.includes('token'))) {
        keysToRemove.push(key);
      }
    }
    keysToRemove.forEach((k) => localStorage.removeItem(k));
  } catch (e) {
    console.warn('Clear auth storage keys:', e);
  }
};

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);     // { id, email, userName }
  const [token, setToken] = useState(null);   // JWT if present
  const [ready, setReady] = useState(false);

  // Fetch full user data from backend and update state
  const fetchAndSetUser = useCallback(async (tokenToUse) => {
    try {
      const data = await authAPI.getUserWithToken(tokenToUse);
      // Handle both direct user object and wrapped { user: {...} } response
      const userData = data.user || data;
      if (!userData) {
        throw new Error('Invalid response: user data not found');
      }
      const normalizedUser = normalizeUser(userData);
      setToken(tokenToUse);
      setUser(normalizedUser);
      saveAuth(normalizedUser, tokenToUse);
      return normalizedUser;
    } catch (err) {
      console.error('Failed to fetch user data:', err);
      throw err;
    }
  }, []);

  // Restore from localStorage on mount, show user immediately, then validate in background
  useEffect(() => {
    const initializeAuth = async () => {
      const stored = loadAuth();
      if (stored?.token && stored?.user) {
        const restoredUser = normalizeUser(stored.user);
        setUser(restoredUser);
        setToken(stored.token);
        if (restoredUser) {
          Sentry.setUser({
            id: restoredUser.id ? String(restoredUser.id) : undefined,
            email: restoredUser.email || undefined,
          });
          Sentry.setTag("ct.org_id", restoredUser.orgId ?? undefined);
          // Re-identify returning user so PostHog session is linked
          const ph = getPostHog();
          if (ph) {
            const distinctId = restoredUser.id
              ? String(restoredUser.id)
              : restoredUser.email;
            if (distinctId) {
              ph.identify(distinctId, { email: restoredUser.email || undefined });
              if (restoredUser.orgId) {
                ph.group("organization", String(restoredUser.orgId));
              }
            }
          }
        }
        try {
          // Validate token in background and refresh user data
          await fetchAndSetUser(stored.token);
        } catch (err) {
          // Only clear auth on 401 (token invalid/expired); keep session on network/5xx errors
          const status = err?.response?.status;
          if (status === 401) {
            console.warn('Stored token invalid or expired, clearing auth:', err);
            clearAuth();
            setUser(null);
            setToken(null);
          }
        }
      }
      setReady(true);
    };

    initializeAuth();
  }, [fetchAndSetUser]);

  // Global 401 handler — triggered by the Axios interceptor in api.js when any
  // API response returns 401. Clears session so the user is redirected to login.
  useEffect(() => {
    const handleSessionExpired = () => {
      clearAuth();
      setUser(null);
      setToken(null);
    };
    window.addEventListener('auth:expired', handleSessionExpired);
    return () => window.removeEventListener('auth:expired', handleSessionExpired);
  }, []);

  // Internal login method - sets user and token, saves to localStorage
  const setAuth = useCallback((userData, tokenData, { isNewUser = false } = {}) => {
    const normalizedUser = normalizeUser(userData);
    setUser(normalizedUser);
    if (tokenData) {
      setToken(tokenData);
      saveAuth(normalizedUser, tokenData);
    }
    if (normalizedUser) {
      // Sentry scope
      Sentry.setUser({
        id: normalizedUser.id ? String(normalizedUser.id) : undefined,
        email: normalizedUser.email || undefined,
      });
      Sentry.setTag("ct.org_id", normalizedUser.orgId ?? undefined);

      // PostHog identity — link anonymous events to the authenticated user
      const ph = getPostHog();
      if (ph) {
        const distinctId = normalizedUser.id
          ? String(normalizedUser.id)
          : normalizedUser.email;
        if (distinctId) {
          if (isNewUser) {
            // Stitch the anonymous pre-signup trail to the new user ID
            ph.alias(distinctId);
          }
          ph.identify(distinctId, {
            email: normalizedUser.email || undefined,
            name: normalizedUser.userName || undefined,
          });
          if (normalizedUser.orgId) {
            ph.group("organization", String(normalizedUser.orgId), {
              name: normalizedUser.orgName || undefined,
            });
          }
        }
      }
    }
  }, []);

  // Public login method - accepts user and token, fetches full user data
  const login = useCallback(async ({ user: u, token: t }) => {
    if (!t) {
      // If no token provided, just set user (shouldn't happen in normal flow)
      setAuth(u, null);
      return;
    }

    // First set basic user data from what we have
    setAuth(u, t);

    // Then fetch full user data including permissions from backend
    try {
      await fetchAndSetUser(t);
    } catch (err) {
      console.warn('Could not fetch full user data after login:', err);
      // Continue with basic user data we have
    }
  }, [setAuth, fetchAndSetUser]);

  // Password login
  const loginWithPassword = useCallback(async (email, password, orgSlug = null) => {
    try {
      const result = await authAPI.login(email, password, orgSlug);
      const token = result.token;

      // Login with initial user data
      await login({ user: result.user, token });

      return { token, user: result.user };
    } catch (err) {
      console.error('Password login failed:', err);
      throw err;
    }
  }, [login]);

  // OAuth login (Google/GitHub) — initiates OAuth flow
  const loginWithOAuth = useCallback((provider, redirectUri = null) => {
    const redirect =
      redirectUri ||
      `${window.location.origin}${joinUrlPath(getRouterBasename(import.meta.env.BASE_URL), 'auth/callback')}`;
    if (provider === 'google') {
      authAPI.googleLogin(redirect);
    } else if (provider === 'github') {
      authAPI.githubLogin(redirect);
    } else {
      throw new Error(`Unsupported OAuth provider: ${provider}`);
    }
  }, []);

  // Handle OAuth callback - processes token from URL params
  const handleOAuthCallback = useCallback(async (token, email, userName, userId, provider) => {
    if (!token || !email) {
      throw new Error('Missing authentication data');
    }

    // Create initial user object from callback params
    const initialUser = {
      id: userId ? Number(userId) : undefined,
      email: decodeURIComponent(email),
      userName: userName ? decodeURIComponent(userName) : email.split('@')[0],
      auth_provider: provider || 'oauth',
    };

    // Login with token - this will fetch full user data
    await login({ user: initialUser, token });

    return { token, user: initialUser };
  }, [login]);

  // SSO login - initiates SSO flow
  const loginWithSSO = useCallback(async (orgSlug, redirectUri = null) => {
    // Check SSO status before redirecting
    const status = await ssoAPI.getStatus(orgSlug);

    if (!status.enabled) {
      throw new Error(`SSO is not enabled for "${orgSlug}". Please use email and password to sign in.`);
    }

    // SSO is enabled, proceed with redirect
    ssoAPI.login(orgSlug, redirectUri);
  }, []);

  // Handle SSO callback - processes token from URL params
  const handleSSOCallback = useCallback(async (token, provider = 'sso') => {
    if (!token) {
      throw new Error('No authentication token received');
    }

    try {
      // Decode JWT to get basic user info
      const payload = JSON.parse(atob(token.split('.')[1]));

      const initialUser = {
        id: parseInt(payload.sub, 10),
        email: payload.email,
        userName: payload.user_name,
        roles: payload.roles || [],
        orgId: payload.org_id,
        orgRole: payload.org_role,
        authProvider: provider,
      };

      // Login with token - this will fetch full user data
      await login({ user: initialUser, token });

      return { token, user: initialUser };
    } catch (err) {
      console.error('Failed to process SSO token:', err);
      throw new Error('Failed to process authentication token');
    }
  }, [login]);

  // Switch organization context
  const switchOrganization = useCallback(async (orgSlug) => {
    if (!token) {
      throw new Error('Not authenticated');
    }

    try {
      const result = await authAPI.switchOrg(orgSlug);
      const newToken = result.token;

      // Update auth with new token and org context
      await fetchAndSetUser(newToken);

      return {
        token: newToken,
        organization: result.organization,
      };
    } catch (err) {
      console.error('Failed to switch organization:', err);
      throw err;
    }
  }, [token, fetchAndSetUser]);

  // Leave organization context
  const leaveOrganization = useCallback(async () => {
    if (!token) {
      throw new Error('Not authenticated');
    }

    try {
      const result = await authAPI.leaveOrg();
      const newToken = result.token;

      // Update auth with new token (no org context)
      await fetchAndSetUser(newToken);

      return { token: newToken };
    } catch (err) {
      console.error('Failed to leave organization:', err);
      throw err;
    }
  }, [token, fetchAndSetUser]);

  // Logout
  const logout = useCallback(async () => {
    try {
      // Call backend logout to clear server-side session
      if (token) {
        try {
          await authAPI.logoutWithToken(token);
        } catch (err) {
          // Continue with frontend cleanup even if backend call fails
          console.warn('Backend logout failed:', err);
        }
      }
    } catch (err) {
      // Continue with frontend cleanup even if backend call fails
      console.warn('Logout error:', err);
    } finally {
      setUser(null);
      setToken(null);
      clearAuth();
      sessionStorage.clear();
      Sentry.setUser(null);
      // Reset PostHog to stop associating future events with the logged-out user
      const ph = getPostHog();
      if (ph) ph.reset();
    }
  }, [token]);

  // Update user with new org context (after switching orgs) - kept for backward compatibility
  const updateOrgContext = useCallback((orgData, newToken) => {
    setUser(prevUser => {
      const updatedUser = {
        ...prevUser,
        orgId: orgData?.id ?? null,
        orgRole: orgData?.role ?? null,
        orgName: orgData?.display_name ?? orgData?.name ?? null,
      };
      const finalToken = newToken ?? token;
      if (finalToken) {
        setToken(finalToken);
        saveAuth(updatedUser, finalToken);
      }
      return updatedUser;
    });
  }, [token]);

  // Immediately clear the mustChangePassword flag in local state + localStorage.
  // Called after a successful password change so ProtectedRoute stops redirecting
  // before the async /me re-fetch completes.
  const clearMustChangePassword = useCallback(() => {
    setUser((prev) => {
      if (!prev) return prev;
      const updated = { ...prev, mustChangePassword: false };
      saveAuth(updated, token);
      return updated;
    });
  }, [token]);

  // Refresh user data from backend
  const refreshUser = useCallback(async () => {
    if (!token) {
      return;
    }
    try {
      await fetchAndSetUser(token);
    } catch (err) {
      console.error('Failed to refresh user data:', err);
      // If token is invalid, logout
      if (err.status === 401) {
        await logout();
      }
    }
  }, [token, fetchAndSetUser, logout]);

  // Check if user has a specific platform role
  const hasRole = useCallback((roleName) => {
    return user?.roles?.includes(roleName) ?? false;
  }, [user?.roles]);

  // Check if user is in an organization context
  const isInOrg = useCallback(() => {
    return !!user?.orgId;
  }, [user?.orgId]);

  return (
    <AuthCtx.Provider value={{
      user,
      token,
      ready,
      login,
      loginWithPassword,
      loginWithOAuth,
      handleOAuthCallback,
      loginWithSSO,
      handleSSOCallback,
      switchOrganization,
      leaveOrganization,
      logout,
      updateOrgContext,
      refreshUser,
      fetchAndSetUser,
      clearMustChangePassword,
      hasRole,
      isInOrg,
    }}>
      {children}
    </AuthCtx.Provider>
  );
}
