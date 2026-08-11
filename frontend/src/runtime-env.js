/**
 * Runtime environment configuration.
 *
 * Priority order:
 *   1. window._env_   – injected by docker-entrypoint.sh at container start
 *                       (available in every Docker environment: local, dev, prod)
 *   2. import.meta.env – Vite reads .env files; used only during `npm run dev`
 *   3. Hardcoded defaults
 *
 * This is the ONLY place that reads environment variables. All other modules
 * must import from here instead of reading import.meta.env directly.
 *
 * Why this pattern?
 *   Vite inlines VITE_* values at build time, producing an environment-specific
 *   bundle. By reading window._env_ first we decouple config from the build,
 *   letting the same image run in local, dev, and prod just by passing different
 *   env vars to `docker run` / docker-compose.
 */

// window._env_ is populated by env.js (path from joinUrlPath in vite.config.js)
// which index.html loads before the
// app bundle. During `npm run dev` the public/env.js placeholder leaves it
// as an empty object, so the fallback to import.meta.env takes effect.
const _w = (typeof globalThis.window !== 'undefined' && globalThis.window._env_) || {};

/** @param {string} key @param {string} [fallback] @returns {string} */
function get(key, fallback = '') {
  return _w[key] || import.meta.env[key] || fallback;
}

/** @param {unknown} value @returns {boolean} */
export function flagEnabledUnlessExplicitlyFalse(value) {
  return String(value ?? '').trim().toLowerCase() !== 'false';
}

// ---------- API ---------------------------------------------------------
// Default to a same-origin relative path. The bundle is served by nginx
// which already routes `/api/*` to the backend in every deployment shape
// (local docker, IP-only VM, custom domain). An absolute URL like
// `http://localhost/api` would hard-pin the bundle to one host and break
// any deployment whose origin isn't `localhost` — which is exactly what
// happens when this fallback gets hit on a remote VM.
export const VITE_API_BASE_URL = get('VITE_API_BASE_URL', '/api');

// ---------- Sentry ------------------------------------------------------
export const VITE_SENTRY_DSN = get('VITE_SENTRY_DSN', '');
export const VITE_SENTRY_ENVIRONMENT = get('VITE_SENTRY_ENVIRONMENT', 'production');
export const VITE_APP_VERSION = get('VITE_APP_VERSION', 'ct-frontend@dev');
export const VITE_SENTRY_TRACES_SAMPLE_RATE = get('VITE_SENTRY_TRACES_SAMPLE_RATE', '0.1');
export const VITE_SENTRY_PROFILES_SAMPLE_RATE = get('VITE_SENTRY_PROFILES_SAMPLE_RATE', '0.05');
export const VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE = get('VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE', '0.1');
export const VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE = get('VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE', '1.0');

// ---------- PostHog -----------------------------------------------------
export const VITE_POSTHOG_API_KEY = get('VITE_POSTHOG_API_KEY', '');
export const VITE_POSTHOG_HOST = get('VITE_POSTHOG_HOST', 'https://app.posthog.com');
export const VITE_POSTHOG_ENABLED = get('VITE_POSTHOG_ENABLED', 'true');

// ---------- Feature Flags -----------------------------------------------
// Set VITE_FEATURE_API_KEYS=true in .env / window._env_ to enable the API
// Keys section. Disabled by default until the feature is production-ready.
export const FEATURE_API_KEYS = get('VITE_FEATURE_API_KEYS', 'false') === 'true';
// PRS surfaces are GA on this build: the readiness tab and v2 routes are part
// of the product. Operators can still flip them off explicitly via
// VITE_PRS_*_ENABLED=false in env.js, but missing / empty / null-ish values
// all keep PRS enabled. This keeps the UI working even if runtime env
// injection is missing, blocked, or stale.
export const VITE_PRS_V2_ENABLED = flagEnabledUnlessExplicitlyFalse(get('VITE_PRS_V2_ENABLED', 'true'));
export const VITE_PRS_PROJECT_TAB_ENABLED = flagEnabledUnlessExplicitlyFalse(get('VITE_PRS_PROJECT_TAB_ENABLED', 'true'));
