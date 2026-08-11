import React, { useEffect, useState, useCallback } from "react";
import { useSearchParams, Link } from "react-router-dom";
import { getRouterBasename, joinUrlPath } from "../lib/joinPath.js";
import { API_BASE_URL, buildApiUrl } from "../services/api";
import { Terminal, CheckCircle, XCircle, Loader2 } from "lucide-react";

function GitHubIcon({ className = "h-5 w-5" }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className}>
      <path d="M12 .297C5.37.297 0 5.667 0 12.297a12 12 0 008.21 11.44c.6.11.82-.26.82-.58v-2.02c-3.34.73-4.04-1.61-4.04-1.61-.55-1.38-1.34-1.75-1.34-1.75-1.09-.74.08-.73.08-.73 1.21.08 1.84 1.25 1.84 1.25 1.07 1.83 2.8 1.3 3.48.99.11-.78.42-1.3.76-1.6-2.67-.3-5.48-1.34-5.48-5.95 0-1.31.47-2.38 1.25-3.22-.13-.3-.54-1.52.12-3.17 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 016 0c2.29-1.55 3.3-1.23 3.3-1.23.66 1.65.25 2.87.12 3.17.78.84 1.25 1.91 1.25 3.22 0 4.62-2.82 5.65-5.5 5.95.43.37.82 1.1.82 2.22v3.29c0 .32.22.7.83.58A12 12 0 0024 12.297C24 5.667 18.63.297 12 .297z" />
    </svg>
  );
}

function GoogleIcon({ className = "h-5 w-5" }) {
  return (
    <svg viewBox="0 0 48 48" className={className}>
      <path fill="#FFC107" d="M43.611 20.083H42V20H24v8h11.303C33.915 31.91 29.329 36 24 36c-6.627 0-12-5.373-12-12S17.373 12 24 12c3.059 0 5.842 1.156 7.961 3.039l5.657-5.657C33.959 6.053 29.246 4 24 4 12.955 4 4 12.955 4 24s8.955 20 20 20s20-8.955 20-20c0-1.337-.138-2.642-.389-3.917z" />
      <path fill="#FF3D00" d="M6.306 14.691l6.571 4.819C14.47 15.083 18.848 12 24 12c3.059 0 5.842 1.156 7.961 3.039l5.657-5.657C33.959 6.053 29.246 4 24 4c-7.906 0-14.651 4.566-17.694 10.691z" />
      <path fill="#4CAF50" d="M24 44c5.243 0 9.953-1.995 13.534-5.252l-6.243-5.289C29.28 35.256 26.79 36 24 36c-5.31 0-9.88-3.56-11.292-8.43l-6.551 5.044C9.138 39.371 16.002 44 24 44z" />
      <path fill="#1976D2" d="M43.611 20.083H42V20H24v8h11.303c-1.128 3.482-3.613 6.217-6.742 7.459l.001.001 6.243 5.289C37.9 38.348 44 33.2 44 24c0-1.337-.138-2.642-.389-3.917z" />
    </svg>
  );
}

function AzureIcon({ className = "h-5 w-5" }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className}>
      <path d="M22.379 23.546H11.88l5.818-6.873-4.613-7.698L22.379 1.5v22.046zM7.21 18.062L1.621 23.5h10.102l-4.513-5.438zm5.155-6.089L8.593 4.956l-7.093 13.1h5.755l5.11-6.083z" />
    </svg>
  );
}

const NONCE_KEY = "ct_ide_nonce";
const IDE_KEY = "ct_ide_type";

function PageShell({ children }) {
  return (
    <div className="min-h-screen bg-bg flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        {children}
      </div>
    </div>
  );
}

const AUTOCLOSE_SECONDS = 5;

export default function IdeSetupAuthPage() {
  const [searchParams] = useSearchParams();
  const [phase, setPhase] = useState("init");
  const [error, setError] = useState("");
  const [ideName, setIdeName] = useState("IDE");
  const [secondsLeft, setSecondsLeft] = useState(AUTOCLOSE_SECONDS);

  const nonce = searchParams.get("nonce");
  const ide = searchParams.get("ide");

  useEffect(() => {
    if (ide) {
      const names = { cursor: "Cursor", vscode: "VS Code", windsurf: "Windsurf", claude_code: "Claude Code" };
      setIdeName(names[ide] || ide);
    }
  }, [ide]);

  useEffect(() => {
    if (nonce) sessionStorage.setItem(NONCE_KEY, nonce);
    if (ide) sessionStorage.setItem(IDE_KEY, ide);
  }, [nonce, ide]);

  const storedNonce = nonce || sessionStorage.getItem(NONCE_KEY);

  const handleOAuthReturn = useCallback(async () => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get("token");
    const errorParam = params.get("error");
    const savedNonce = sessionStorage.getItem(NONCE_KEY);

    if (errorParam) {
      setError(decodeURIComponent(errorParam));
      setPhase("error");
      return;
    }

    if (token && savedNonce) {
      setPhase("completing");
      try {
        const ideType = sessionStorage.getItem(IDE_KEY) || "cursor";
        const resp = await fetch(`${API_BASE_URL}/v1/plugins/${encodeURIComponent(ideType)}/setup/complete`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ nonce: savedNonce }),
        });
        if (!resp.ok) {
          const data = await resp.json().catch(() => ({}));
          throw new Error(data.detail || `Server error ${resp.status}`);
        }
        sessionStorage.removeItem(NONCE_KEY);
        sessionStorage.removeItem(IDE_KEY);
        setPhase("done");
      } catch (err) {
        setError(err.message || "Failed to complete setup");
        setPhase("error");
      }
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("token")) {
      handleOAuthReturn();
    } else if (storedNonce) {
      setPhase("init");
    } else {
      setError("Missing nonce parameter. Please start the login from your IDE extension.");
      setPhase("error");
    }
  }, [storedNonce, handleOAuthReturn]);

  useEffect(() => {
    if (phase !== "done") return undefined;

    // Browser policy: window.close() only works when the tab/window was
    // opened by script (window.open). Tabs opened by `open` / `xdg-open`
    // from the CLI are often treated as script-opened in practice, so we
    // attempt it — if the browser refuses, the user still sees the manual
    // "You can close this tab" message below.
    setSecondsLeft(AUTOCLOSE_SECONDS);
    const tick = setInterval(() => {
      setSecondsLeft((s) => (s > 0 ? s - 1 : 0));
    }, 1000);
    const closer = setTimeout(() => {
      try {
        window.close();
      } catch (_) {
        // Safari / strict policies — fall through to manual close.
      }
    }, AUTOCLOSE_SECONDS * 1000);

    return () => {
      clearInterval(tick);
      clearTimeout(closer);
    };
  }, [phase]);

  function startOAuth(provider) {
    setPhase("authenticating");
    const savedNonce = sessionStorage.getItem(NONCE_KEY);
    const url = buildApiUrl(`/v1/auth/oauth/${provider}/login`);
    const redirectUri = `${window.location.origin}${joinUrlPath(getRouterBasename(import.meta.env.BASE_URL), 'ide-setup')}?nonce=${savedNonce}`;
    url.searchParams.set("redirect_uri", redirectUri);
    window.location.href = url.toString();
  }

  if (phase === "done") {
    return (
      <PageShell>
        <div className="text-center">
          <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-full bg-emerald/15">
            <CheckCircle className="h-8 w-8 text-emerald" />
          </div>
          <h1 className="text-2xl font-bold text-text font-display mb-2">Connected!</h1>
          <p className="text-text-2 mb-6">
            Your {ideName} extension is now authenticated. You can return to your editor.
          </p>
          <p className="text-xs text-text-3">
            {secondsLeft > 0
              ? `This tab will close automatically in ${secondsLeft}s…`
              : "If this tab didn't close, you can close it manually."}
          </p>
          <button
            onClick={() => { try { window.close(); } catch (_) { /* no-op */ } }}
            className="mt-4 text-xs text-accent-2 hover:underline"
          >
            Close now
          </button>
        </div>
      </PageShell>
    );
  }

  if (phase === "completing" || phase === "authenticating") {
    return (
      <PageShell>
        <div className="text-center">
          <Loader2 className="mx-auto mb-4 h-10 w-10 animate-spin text-accent-2" />
          <p className="text-text-2">
            {phase === "completing" ? "Completing setup..." : "Redirecting to sign in..."}
          </p>
        </div>
      </PageShell>
    );
  }

  if (phase === "error") {
    return (
      <PageShell>
        <div className="text-center">
          <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-full bg-rose/15">
            <XCircle className="h-8 w-8 text-rose" />
          </div>
          <h1 className="text-xl font-bold text-text font-display mb-2">Setup Failed</h1>
          <p className="text-sm text-rose mb-6">{error}</p>
          <button
            onClick={() => { setError(""); setPhase("init"); }}
            className="rounded-md bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
          >
            Try Again
          </button>
        </div>
      </PageShell>
    );
  }

  return (
    <PageShell>
      <div className="rounded-lg border border-border bg-surface p-8">
        <div className="text-center mb-6">
          <div className="mx-auto mb-4 flex items-center justify-center gap-3">
            <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-10 w-10" />
          </div>
          <h1 className="text-xl font-bold text-text font-display">CognitivTrust</h1>
          <p className="mt-1.5 text-sm text-text-2">
            Sign in to connect <span className="font-medium text-text">{ideName}</span>
          </p>
        </div>

        <div className="space-y-3">
          <button
            onClick={() => startOAuth("github")}
            className="w-full flex items-center justify-center gap-3 rounded-md border border-border bg-surface-2 px-4 py-3 text-sm font-medium text-text transition-colors hover:bg-surface-3 hover:border-border-hover"
          >
            <GitHubIcon />
            Continue with GitHub
          </button>
          <button
            onClick={() => startOAuth("google")}
            className="w-full flex items-center justify-center gap-3 rounded-md border border-border bg-surface-2 px-4 py-3 text-sm font-medium text-text transition-colors hover:bg-surface-3 hover:border-border-hover"
          >
            <GoogleIcon />
            Continue with Google
          </button>
          <button
            onClick={() => startOAuth("azure_devops")}
            className="w-full flex items-center justify-center gap-3 rounded-md border border-border bg-surface-2 px-4 py-3 text-sm font-medium text-text transition-colors hover:bg-surface-3 hover:border-border-hover"
          >
            <AzureIcon className="h-5 w-5 text-cyan" />
            Continue with Azure DevOps
          </button>
        </div>

        <div className="mt-6 flex items-center gap-2 justify-center">
          <Terminal size={14} className="text-text-3" />
          <p className="text-center text-xs text-text-3">
            Signing in grants your IDE extension a secure session token.
          </p>
        </div>
      </div>
      <p className="mt-4 text-center text-xs text-text-3">
        <Link to="/" className="text-accent-2 hover:underline">CognitivTrust</Link> — invisible AI security for your workflow.
      </p>
    </PageShell>
  );
}
