import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import * as Sentry from "@sentry/react";
import App from "./App.jsx";
import { AuthProvider } from "./auth/AuthContext.jsx";
import { PermissionProvider } from "./contexts/PermissionContext.jsx";
import "./index.css";
import { getRouterBasename } from "./lib/joinPath.js";
import {
  VITE_API_BASE_URL,
  VITE_SENTRY_DSN,
  VITE_SENTRY_ENVIRONMENT,
  VITE_APP_VERSION,
  VITE_SENTRY_TRACES_SAMPLE_RATE,
  VITE_SENTRY_PROFILES_SAMPLE_RATE,
  VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE,
  VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE,
  VITE_POSTHOG_API_KEY,
  VITE_POSTHOG_HOST,
  VITE_POSTHOG_ENABLED,
} from "./runtime-env";

// BoneYard skeleton loading — after running `npx boneyard-js build`,
// import the generated registry here: import "./bones/registry";

// ---------- Sentry error tracking (must init before React renders) ----------
if (VITE_SENTRY_DSN) {
  // Reuse the same session ID that api.js sends as X-Session-ID
  let sessionId = sessionStorage.getItem("ct_session_id");
  if (!sessionId) {
    sessionId = crypto.randomUUID();
    sessionStorage.setItem("ct_session_id", sessionId);
  }

  // Derive the API host from VITE_API_BASE_URL (same variable used everywhere
  // else for proxy/IP/domain routing) — no separate VITE_API_PUBLIC_HOST needed.
  let apiHost = "";
  try {
    if (VITE_API_BASE_URL) {
      const { hostname, port } = new URL(VITE_API_BASE_URL);
      apiHost = port ? `${hostname}:${port}` : hostname;
    }
  } catch {
    apiHost = VITE_API_BASE_URL;
  }

  Sentry.init({
    dsn: VITE_SENTRY_DSN,
    environment: VITE_SENTRY_ENVIRONMENT,
    release: VITE_APP_VERSION,
    integrations: [
      Sentry.browserTracingIntegration(),
      Sentry.replayIntegration({
        maskAllText: true,
        blockAllMedia: true,
      }),
    ],
    tracesSampleRate: parseFloat(VITE_SENTRY_TRACES_SAMPLE_RATE),
    profilesSampleRate: parseFloat(VITE_SENTRY_PROFILES_SAMPLE_RATE),
    replaysSessionSampleRate: parseFloat(VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE),
    replaysOnErrorSampleRate: parseFloat(VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE),
    // Sentry v8 auto-injects sentry-trace + baggage headers for matched URLs.
    // The "/" pattern covers same-origin API calls; apiHost covers cross-origin.
    tracePropagationTargets: [/^\//, ...(apiHost ? [apiHost] : [])],
    initialScope: {
      tags: { "ct.session_id": sessionId },
    },
  });
}

// ---------- PostHog product analytics ----------
const POSTHOG_ENABLED = VITE_POSTHOG_ENABLED.toLowerCase();
const POSTHOG_API_KEY = VITE_POSTHOG_API_KEY;
const POSTHOG_HOST = VITE_POSTHOG_HOST;

if (POSTHOG_API_KEY && ["1", "true", "yes"].includes(POSTHOG_ENABLED)) {
  import("posthog-js").then(({ default: posthog }) => {
    posthog.init(POSTHOG_API_KEY, {
      api_host: POSTHOG_HOST,
      capture_pageview: true,
      capture_pageleave: true,
      // Autocapture clicks/inputs/forms for richer session context.
      autocapture: true,
      // Always create person profiles so identified users are grouped correctly.
      person_profiles: 'always',
      // Session recording: mask inputs so no PII is captured.
      session_recording: {
        maskAllInputs: true,
        maskTextSelector: '[data-sensitive]',
      },
    });

    // --- Identify already-logged-in user ---
    // PostHog loads async; AuthContext may have already run setAuth() from
    // localStorage before window.posthog was ready, so identify() was skipped.
    // Re-identify here on every page load so person profiles are always linked.
    try {
      const stored = JSON.parse(localStorage.getItem('ct_auth') || 'null');
      if (stored?.user) {
        const { id, email, userName, orgId, orgName } = stored.user;
        const distinctId = id ? String(id) : email;
        if (distinctId) {
          posthog.identify(distinctId, {
            email: email || undefined,
            name: userName || undefined,
          });
          if (orgId) {
            posthog.group('organization', String(orgId), {
              name: orgName || undefined,
            });
          }
        }
      }
    } catch {
      // No stored auth — skip re-identify on this page load.
    }

    // --- Sentry ↔ PostHog linking ---
    // Once PostHog has a session ID, write it into Sentry tags so every
    // Sentry error carries ct.session_id = PostHog session ID. This lets
    // you jump straight from a Sentry error to the PostHog session replay.
    const linkToSentry = () => {
      try {
        const phSessionId = posthog.get_session_id?.();
        const replayUrl = posthog.get_session_replay_url?.({ withTimestamp: true });
        if (phSessionId) {
          // Keep sessionStorage in sync so api.js X-Session-ID matches.
          sessionStorage.setItem('ct_session_id', phSessionId);
          Sentry.setTag('ct.session_id', phSessionId);
        }
        if (replayUrl) {
          Sentry.setTag('posthog.session_replay_url', replayUrl);
        }
      } catch {
        // Sentry or PostHog not initialised — skip silently.
      }
    };

    linkToSentry();
    // Re-run if PostHog rotates the session (new tab, session timeout, etc.)
    if (typeof posthog.onSessionId === 'function') {
      posthog.onSessionId(linkToSentry);
    }
  });
}

// ---------- Render ----------
const appBasePath = getRouterBasename(import.meta.env.BASE_URL);

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter basename={appBasePath}>
      <AuthProvider>
        <PermissionProvider>
          <App />
        </PermissionProvider>
      </AuthProvider>
    </BrowserRouter>
  </React.StrictMode>
);
