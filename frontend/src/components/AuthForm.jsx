import React, { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams, useLocation, Link } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { API_BASE_URL, authAPI, ssoAPI } from "../services/api.js";
import {
  Shield, GitPullRequest, Brain, Zap, Lock,
  Terminal, Eye, ArrowRight, CheckCircle,
} from "lucide-react";

const REDIRECT_KEY = "ct_auth_redirect";
const IDE_NONCE_KEY = "ct_ide_nonce";
const IDE_TYPE_KEY = "ct_ide_type";

const VALUE_PROPS = [
  {
    icon: Shield,
    color: "var(--accent2)",
    bg: "var(--accent-glow)",
    title: "Invisible SDLC Security",
    desc: "Security that disappears into your workflow. No dashboard fatigue, no context switches.",
  },
  {
    icon: Brain,
    color: "var(--cyan)",
    bg: "rgba(34,211,238,.12)",
    title: "AI Threat Modeling",
    desc: "Auto-generates STRIDE-based threat models that evolve with every PR and architecture change.",
  },
  {
    icon: GitPullRequest,
    color: "var(--emerald)",
    bg: "rgba(52,211,153,.12)",
    title: "PR Security Reviews",
    desc: "Every pull request analyzed for vulnerabilities, with inline comments and auto-fix suggestions.",
  },
  {
    icon: Eye,
    color: "var(--violet)",
    bg: "rgba(167,139,250,.12)",
    title: "AI Code Provenance",
    desc: "Track every line of AI-generated code. Know what Copilot wrote and what humans reviewed.",
  },
];

function GoogleG({ className = "h-4 w-4" }) {
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden="true">
      <path fill="#FFC107" d="M43.611 20.083H42V20H24v8h11.303C33.915 31.91 29.329 36 24 36c-6.627 0-12-5.373-12-12S17.373 12 24 12c3.059 0 5.842 1.156 7.961 3.039l5.657-5.657C33.959 6.053 29.246 4 24 4 12.955 4 4 12.955 4 24s8.955 20 20 20s20-8.955 20-20c0-1.337-.138-2.642-.389-3.917z" />
      <path fill="#FF3D00" d="M6.306 14.691l6.571 4.819C14.47 15.083 18.848 12 24 12c3.059 0 5.842 1.156 7.961 3.039l5.657-5.657C33.959 6.053 29.246 4 24 4c-7.906 0-14.651 4.566-17.694 10.691z" />
      <path fill="#4CAF50" d="M24 44c5.243 0 9.953-1.995 13.534-5.252l-6.243-5.289C29.28 35.256 26.79 36 24 36c-5.31 0-9.88-3.56-11.292-8.43l-6.551 5.044C9.138 39.371 16.002 44 24 44z" />
      <path fill="#1976D2" d="M43.611 20.083H42V20H24v8h11.303c-1.128 3.482-3.613 6.217-6.742 7.459l.001.001 6.243 5.289C37.9 38.348 44 33.2 44 24c0-1.337-.138-2.642-.389-3.917z" />
    </svg>
  );
}

function GitHubIcon({ className = "h-4 w-4" }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M12 .297C5.37.297 0 5.667 0 12.297a12 12 0 008.21 11.44c.6.11.82-.26.82-.58v-2.02c-3.34.73-4.04-1.61-4.04-1.61-.55-1.38-1.34-1.75-1.34-1.75-1.09-.74.08-.73.08-.73 1.21.08 1.84 1.25 1.84 1.25 1.07 1.83 2.8 1.3 3.48.99.11-.78.42-1.3.76-1.6-2.67-.3-5.48-1.34-5.48-5.95 0-1.31.47-2.38 1.25-3.22-.13-.3-.54-1.52.12-3.17 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 016 0c2.29-1.55 3.3-1.23 3.3-1.23.66 1.65.25 2.87.12 3.17.78.84 1.25 1.91 1.25 3.22 0 4.62-2.82 5.65-5.5 5.95.43.37.82 1.1.82 2.22v3.29c0 .32.22.7.83.58A12 12 0 0024 12.297C24 5.667 18.63.297 12 .297z" />
    </svg>
  );
}

function LoadingSpinner() {
  return (
    <svg className="animate-spin h-4 w-4" fill="none" viewBox="0 0 24 24">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
    </svg>
  );
}

export default function AuthForm() {
  const nav = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const { user, ready, loginWithPassword, loginWithOAuth, loginWithSSO, handleOAuthCallback } = useAuth();
  const [ideSetupDone, setIdeSetupDone] = useState(false);
  const [ideSetupError, setIdeSetupError] = useState("");
  const [closeSecondsLeft, setCloseSecondsLeft] = useState(5);
  const closeTimersRef = useRef([]);
  const [ideLabel, setIdeLabel] = useState("IDE");

  const isIdeLogin = () => !!(sessionStorage.getItem(IDE_NONCE_KEY));

  const getRedirectUrl = useCallback(() => {
    const redirectParam = searchParams.get("redirect");
    if (redirectParam) return decodeURIComponent(redirectParam);
    const fromState = location.state?.from?.pathname;
    if (fromState && fromState !== "/auth") {
      return fromState + (location.state?.from?.search || "");
    }
    return sessionStorage.getItem(REDIRECT_KEY) || "/dashboard";
  }, [searchParams, location.state]);

  useEffect(() => {
    const ideNonce = searchParams.get("ide_nonce");
    const ide = searchParams.get("ide");
    if (ideNonce) sessionStorage.setItem(IDE_NONCE_KEY, ideNonce);
    if (ide) sessionStorage.setItem(IDE_TYPE_KEY, ide);
  }, [searchParams]);

  async function completeIdeSetup(token) {
    const savedNonce = sessionStorage.getItem(IDE_NONCE_KEY);
    const ideType = sessionStorage.getItem(IDE_TYPE_KEY) || "cursor";
    if (!savedNonce) return false;

    const names = { cursor: "Cursor", vscode: "VS Code", windsurf: "Windsurf", claude_code: "Claude Code" };
    setIdeLabel(names[ideType] || ideType || "IDE");

    try {
      const resp = await fetch(`${API_BASE_URL}/v1/plugins/${encodeURIComponent(ideType)}/setup/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ nonce: savedNonce }),
      });
      if (!resp.ok) {
        const data = await resp.json().catch(() => ({}));
        throw new Error(data.detail || `Server error ${resp.status}`);
      }
      sessionStorage.removeItem(IDE_NONCE_KEY);
      sessionStorage.removeItem(IDE_TYPE_KEY);
      return true;
    } catch (err) {
      setIdeSetupError(err.message || "Failed to complete IDE setup");
      return false;
    }
  }

  useEffect(() => {
    if (ready && user && !ideSetupDone) {
      if (isIdeLogin()) return;
      const hasOrg = user.org_id || user.orgId;
      const redirectUrl = getRedirectUrl();
      const hasExplicitRedirect = redirectUrl !== "/dashboard";
      nav(hasOrg || hasExplicitRedirect ? redirectUrl : "/onboarding", { replace: true });
    }
  }, [ready, user, nav, ideSetupDone, getRedirectUrl]);

  useEffect(() => {
    const fromState = location.state?.from?.pathname;
    if (fromState && fromState !== "/auth") {
      sessionStorage.setItem(REDIRECT_KEY, fromState + (location.state?.from?.search || ""));
    }
  }, [location.state]);

  useEffect(() => { window.scrollTo(0, 0); }, []);

  useEffect(() => {
    if (!ideSetupDone) return undefined;
    const SECS = 5;
    setCloseSecondsLeft(SECS);
    const tick = setInterval(() => setCloseSecondsLeft((s) => (s > 0 ? s - 1 : 0)), 1000);
    const closer = setTimeout(() => {
      try { window.close(); } catch { /* browser policy */ }
    }, SECS * 1000);
    closeTimersRef.current = [tick, closer];
    return () => {
      clearInterval(tick);
      clearTimeout(closer);
    };
  }, [ideSetupDone]);

  const [mode, setMode] = useState("oauth");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgSlug, setOrgSlug] = useState(searchParams.get("org") || "");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [ssoInfo, setSsoInfo] = useState(null);
  const [forgotMode, setForgotMode] = useState(false);
  const [forgotSent, setForgotSent] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get("token");
    const paramEmail = params.get("email");
    const user_name = params.get("user_name");
    const user_id = params.get("user_id");
    const provider = params.get("provider");

    if (token && paramEmail) {
      // Read the stored redirect URL BEFORE clearing it so the invite URL
      // survives the OAuth browser round-trip (Google/GitHub redirect back
      // to /auth?token=… which no longer has the original ?redirect= param).
      const savedRedirect = sessionStorage.getItem(REDIRECT_KEY);
      handleOAuthCallback(token, paramEmail, user_name, user_id, provider)
        .then(async (result) => {
          if (isIdeLogin()) {
            const ok = await completeIdeSetup(token);
            if (ok) setIdeSetupDone(true);
            return;
          }
          sessionStorage.removeItem(REDIRECT_KEY);
          const hasOrg = result?.user?.org_id || result?.user?.orgId;
          // If there is an explicit saved redirect (e.g. an invite URL), always
          // honour it. Only fall back to /onboarding when there is no org AND
          // no explicit redirect destination.
          const redirectUrl = savedRedirect || "/dashboard";
          const hasExplicitRedirect = redirectUrl !== "/dashboard";
          nav(hasOrg || hasExplicitRedirect ? redirectUrl : "/onboarding", { replace: true });
        })
        .catch((err) => setError(err.message || "OAuth authentication failed"));
    }
  }, [handleOAuthCallback, nav]);

  useEffect(() => {
    const checkSSO = async () => {
      if (email && email.includes("@") && mode === "password") {
        try {
          const result = await ssoAPI.discoverByEmail(email);
          setSsoInfo(result.sso_available ? result : null);
        } catch {
          setSsoInfo(null);
        }
      }
    };
    const timer = setTimeout(checkSSO, 500);
    return () => clearTimeout(timer);
  }, [email, mode]);

  // Store the current redirect URL before handing off to the OAuth provider so
  // it survives the browser round-trip back to /auth?token=… (Bug B fix).
  function handleGoogleLogin() {
    sessionStorage.setItem(REDIRECT_KEY, getRedirectUrl());
    loginWithOAuth("google");
  }
  function handleGithubLogin() {
    sessionStorage.setItem(REDIRECT_KEY, getRedirectUrl());
    loginWithOAuth("github");
  }

  async function handleForgotPassword(e) {
    e.preventDefault();
    if (!email.trim()) return;
    setError("");
    setLoading(true);
    try {
      await authAPI.forgotPassword(email.trim());
      setForgotSent(true);
    } catch (err) {
      setError(err.message || "Something went wrong");
    } finally {
      setLoading(false);
    }
  }

  async function handlePasswordLogin(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const result = await loginWithPassword(email, password, orgSlug || null);
      if (isIdeLogin() && result.token) {
        const ok = await completeIdeSetup(result.token);
        if (ok) { setIdeSetupDone(true); return; }
      }
      const redirectUrl = getRedirectUrl();
      sessionStorage.removeItem(REDIRECT_KEY);
      const hasOrg = result.user?.org_id || result.user?.orgId;
      // Always honour an explicit redirect (e.g. invite URL). Only fall back to
      // /onboarding when there is genuinely no org AND no destination stored.
      const hasExplicitRedirect = redirectUrl !== "/dashboard";
      nav(hasOrg || hasExplicitRedirect ? redirectUrl : "/onboarding", { replace: true });
    } catch (err) {
      setError(err.message || "Login failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleSSOLogin() {
    setError("");
    setLoading(true);
    const targetOrg = ssoInfo?.organization || orgSlug;
    if (!targetOrg) {
      setError("Please enter an organization slug");
      setLoading(false);
      return;
    }
    try {
      await loginWithSSO(targetOrg);
    } catch (err) {
      if (err.message?.includes("404") || err.message?.includes("not found")) {
        setError(`Organization "${targetOrg}" not found.`);
      } else {
        setError(err.message || "Failed to initiate SSO login");
      }
      setLoading(false);
    }
  }

  const modeClass = (m) =>
    `flex-1 py-2.5 text-sm font-medium transition-colors border-b-2 ${
      mode === m
        ? "text-accent-2 border-accent"
        : "text-text-3 border-transparent hover:text-text-2"
    }`;

  if (ideSetupDone) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <div className="w-full max-w-sm text-center">
          <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-full bg-emerald/15">
            <CheckCircle className="h-8 w-8 text-emerald" />
          </div>
          <h1 className="text-2xl font-bold text-text font-display mb-2">Connected!</h1>
          <p className="text-text-2 mb-6">
            Your {ideLabel} extension is now authenticated. You can return to your editor.
          </p>
          <p className="text-xs text-text-3">
            {closeSecondsLeft > 0
              ? `This tab will close automatically in ${closeSecondsLeft}s…`
              : "If this tab didn't close, you can close it manually."}
          </p>
          <button
            onClick={() => { try { window.close(); } catch { /* no-op */ } }}
            className="mt-4 text-xs text-accent-2 hover:underline"
          >
            Close now
          </button>
        </div>
      </div>
    );
  }

  if (ideSetupError) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <div className="w-full max-w-sm text-center">
          <h1 className="text-xl font-bold text-text font-display mb-2">Setup Failed</h1>
          <p className="text-sm text-rose mb-6">{ideSetupError}</p>
          <button
            onClick={() => { setIdeSetupError(""); }}
            className="rounded-md bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
          >
            Try Again
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-bg flex">
      {/* ── Left panel — value props ── */}
      <div className="hidden lg:flex lg:w-[48%] flex-col justify-between p-12 relative overflow-hidden">
        {/* Ambient glow */}
        <div className="pointer-events-none absolute top-16 left-8 w-80 h-80 rounded-full bg-accent/10 blur-[120px]" />
        <div className="pointer-events-none absolute bottom-16 right-8 w-96 h-96 rounded-full bg-violet/10 blur-[120px]" />

        <div className="relative z-10">
          <Link to="/" className="flex items-center gap-3 mb-14 hover:opacity-80 transition-opacity">
            <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-9 w-9" />
            <span className="font-display text-lg font-bold text-text tracking-tight">CognitivTrust</span>
          </Link>

          <h1 className="text-3xl font-bold text-text leading-tight">
            Security that{" "}
            <span className="bg-gradient-to-r from-accent-2 to-cyan bg-clip-text text-transparent">
              disappears into your workflow
            </span>
          </h1>
          <p className="mt-4 text-base text-text-2 leading-relaxed max-w-md">
            The invisible security layer for modern engineering teams. No dashboards, no context switches — just ship secure code.
          </p>

          <div className="mt-12 space-y-6">
            {VALUE_PROPS.map((vp) => {
              const Icon = vp.icon;
              return (
                <div key={vp.title} className="flex items-start gap-4">
                  <div
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg"
                    style={{ background: vp.bg }}
                  >
                    <Icon size={20} style={{ color: vp.color }} />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold text-text">{vp.title}</h3>
                    <p className="mt-0.5 text-sm text-text-3 leading-relaxed">{vp.desc}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="relative z-10 flex items-center gap-6 text-xs text-text-3">
          <span className="flex items-center gap-1.5"><Lock size={12} /> SOC 2 Type II</span>
          <span className="flex items-center gap-1.5"><Shield size={12} /> Enterprise SSO</span>
          <span className="flex items-center gap-1.5"><Zap size={12} /> 3-Minute Setup</span>
        </div>
      </div>

      {/* ── Right panel — auth form ── */}
      <div className="flex-1 flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-[420px]">
          <div className="rounded-lg border border-border bg-surface p-8">
            {/* Mobile-only logo */}
            <div className="mb-4 flex items-center justify-center gap-2 lg:hidden">
              <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-8 w-8" />
              <span className="font-display text-base font-bold text-text">CognitivTrust</span>
            </div>

            <h2 className="text-xl font-bold text-text text-center font-display">
              Sign in
            </h2>
            <p className="mt-2 text-center text-sm text-text-2">
              Welcome back — sign in to start shipping secure code.
            </p>

            {/* Mode tabs */}
            <div className="mt-6 flex border-b border-border">
              <button onClick={() => setMode("oauth")} className={modeClass("oauth")}>Social</button>
              <button onClick={() => setMode("password")} className={modeClass("password")}>Email</button>
              <button onClick={() => setMode("sso")} className={modeClass("sso")}>SSO</button>
            </div>

            {error && (
              <div className="mt-4 rounded-md border border-rose/30 bg-rose/10 px-4 py-3 text-sm text-rose">
                {error}
              </div>
            )}

            {/* OAuth */}
            {mode === "oauth" && (
              <div className="mt-6 space-y-3">
                <button
                  type="button"
                  onClick={handleGoogleLogin}
                  className="w-full flex items-center justify-center gap-3 rounded-md border border-border bg-surface-2 px-4 py-3 text-sm font-medium text-text transition-colors hover:bg-surface-3 hover:border-border-hover"
                >
                  <GoogleG />
                  Continue with Google
                </button>
                <button
                  type="button"
                  onClick={handleGithubLogin}
                  className="w-full flex items-center justify-center gap-3 rounded-md border border-border bg-surface-2 px-4 py-3 text-sm font-medium text-text transition-colors hover:bg-surface-3 hover:border-border-hover"
                >
                  <GitHubIcon />
                  Continue with GitHub
                </button>
                <p className="pt-2 text-center text-xs text-text-3">
                  We never store your credentials — only scoped OAuth tokens.
                </p>
              </div>
            )}

            {/* Password */}
            {mode === "password" && !forgotMode && (
              <form onSubmit={handlePasswordLogin} className="mt-6 space-y-4">
                <div>
                  <label className="block text-sm font-medium mb-1.5 text-text-2">Email</label>
                  <input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@company.com"
                    className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                    required
                  />
                </div>
                {ssoInfo && (
                  <div className="rounded-md border border-accent/30 bg-accent/5 p-3">
                    <p className="text-sm text-accent-2">
                      SSO is available for <strong>{ssoInfo.organization_name}</strong>
                    </p>
                    <button type="button" onClick={handleSSOLogin} className="mt-1.5 text-sm font-medium text-accent-2 hover:underline">
                      Sign in with SSO instead <ArrowRight size={12} className="inline" />
                    </button>
                  </div>
                )}
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="block text-sm font-medium text-text-2">Password</label>
                    <button
                      type="button"
                      onClick={() => { setForgotMode(true); setForgotSent(false); setError(""); }}
                      className="text-xs text-accent-2 hover:underline"
                    >
                      Forgot password?
                    </button>
                  </div>
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="********"
                    className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                    required
                  />
                </div>
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full rounded-md bg-accent px-4 py-3 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50 flex items-center justify-center gap-2"
                >
                  {loading && <LoadingSpinner />}
                  {loading ? "Signing in…" : "Sign in"}
                </button>
              </form>
            )}

            {/* Forgot password sub-form */}
            {mode === "password" && forgotMode && (
              <div className="mt-6">
                {forgotSent ? (
                  <div className="space-y-4 text-center">
                    <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald/15">
                      <CheckCircle className="h-7 w-7 text-emerald" />
                    </div>
                    <p className="text-sm text-text-2">
                      If <strong>{email}</strong> is registered, you'll receive a reset link shortly. Check your inbox (and spam).
                    </p>
                    <button
                      onClick={() => { setForgotMode(false); setForgotSent(false); }}
                      className="text-sm text-accent-2 hover:underline"
                    >
                      Back to sign in
                    </button>
                  </div>
                ) : (
                  <form onSubmit={handleForgotPassword} className="space-y-4">
                    <p className="text-sm text-text-2">
                      Enter your email and we'll send you a link to reset your password.
                    </p>
                    <div>
                      <label className="block text-sm font-medium mb-1.5 text-text-2">Email</label>
                      <input
                        type="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@company.com"
                        className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                        required
                        autoFocus
                      />
                    </div>
                    <button
                      type="submit"
                      disabled={loading || !email.trim()}
                      className="w-full rounded-md bg-accent px-4 py-3 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50 flex items-center justify-center gap-2"
                    >
                      {loading && <LoadingSpinner />}
                      {loading ? "Sending…" : "Send Reset Link"}
                    </button>
                    <button
                      type="button"
                      onClick={() => { setForgotMode(false); setError(""); }}
                      className="w-full text-sm text-text-3 hover:text-text transition-colors"
                    >
                      Back to sign in
                    </button>
                  </form>
                )}
              </div>
            )}

            {/* SSO */}
            {mode === "sso" && (
              <div className="mt-6 space-y-4">
                <div>
                  <label className="block text-sm font-medium mb-1.5 text-text-2">Organization Slug</label>
                  <input
                    type="text"
                    value={orgSlug}
                    onChange={(e) => { setOrgSlug(e.target.value); setError(""); }}
                    placeholder="your-org-slug"
                    className="w-full rounded-md border border-border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                  />
                  <p className="mt-1.5 text-xs text-text-3">
                    Enter your organization's slug to sign in via SAML or OIDC
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleSSOLogin}
                  disabled={!orgSlug || loading}
                  className="w-full rounded-md bg-accent px-4 py-3 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50 flex items-center justify-center gap-2"
                >
                  {loading && <LoadingSpinner />}
                  {loading ? "Checking…" : "Continue with SSO"}
                </button>
                <p className="text-xs text-center text-text-3">
                  SSO must be configured by your organization admin.{" "}
                  <button type="button" onClick={() => setMode("password")} className="text-accent-2 hover:underline">
                    Use email instead
                  </button>
                </p>
              </div>
            )}

            <p className="mt-8 text-center text-xs text-text-3">
              By continuing, you agree to our{" "}
              <a
                className="text-text-2 hover:underline"
                href="https://cognitivtrust.com/terms"
                target="_blank"
                rel="noopener noreferrer"
              >
                Terms
              </a>{" "}
              and{" "}
              <a
                className="text-text-2 hover:underline"
                href="https://cognitivtrust.com/privacy"
                target="_blank"
                rel="noopener noreferrer"
              >
                Privacy Policy
              </a>
              .
            </p>
          </div>

          <div className="mt-6 text-center">
            <p className="text-sm text-text-3">
              New to CognitivTrust?{" "}
              <a
                href="https://cognitivtrust.com"
                target="_blank"
                rel="noopener noreferrer"
                className="text-accent-2 font-medium hover:underline"
              >
                Learn more
              </a>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
