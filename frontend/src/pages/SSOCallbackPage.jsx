import React, { useEffect, useState, useRef } from "react";
import { useNavigate, useSearchParams, Link } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { API_BASE_URL } from "../services/api.js";
import { Loader2, XCircle, CheckCircle, ArrowLeft } from "lucide-react";

const IDE_NONCE_KEY = "ct_ide_nonce";
const IDE_TYPE_KEY = "ct_ide_type";
const REDIRECT_KEY = "ct_auth_redirect";

async function completeIdeSetup(token) {
  const savedNonce = sessionStorage.getItem(IDE_NONCE_KEY);
  const ideType = sessionStorage.getItem(IDE_TYPE_KEY) || "cursor";
  if (!savedNonce) return false;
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
}

export default function SSOCallbackPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { handleSSOCallback } = useAuth();
  const [error, setError] = useState(null);
  const [processing, setProcessing] = useState(true);
  const [ideSetupDone, setIdeSetupDone] = useState(false);
  const [ideLabel, setIdeLabel] = useState("IDE");
  const processedRef = useRef(false);

  useEffect(() => {
    if (processedRef.current) return;
    processedRef.current = true;

    const processCallback = async () => {
      const token = searchParams.get("token");
      const errorMsg = searchParams.get("message") || searchParams.get("error");
      const provider = searchParams.get("provider") || "sso";
      const redirectParam = searchParams.get("redirect");

      if (errorMsg) {
        setError(decodeURIComponent(errorMsg));
        setProcessing(false);
        return;
      }

      if (!token) {
        setError("No authentication token received");
        setProcessing(false);
        return;
      }

      try {
        // Read the saved invite/redirect URL BEFORE any navigation so it
        // survives the OAuth browser round-trip.  AuthForm stores it in
        // sessionStorage right before triggering the OAuth redirect.
        const savedRedirect = sessionStorage.getItem(REDIRECT_KEY);

        const result = await handleSSOCallback(token, provider);

        if (sessionStorage.getItem(IDE_NONCE_KEY)) {
          const ide = sessionStorage.getItem(IDE_TYPE_KEY);
          const names = { cursor: "Cursor", vscode: "VS Code", windsurf: "Windsurf", claude_code: "Claude Code" };
          setIdeLabel(names[ide] || ide || "IDE");
          await completeIdeSetup(token);
          setIdeSetupDone(true);
          setProcessing(false);
          return;
        }

        // Clear only after IDE check so the IDE flow isn't disrupted.
        sessionStorage.removeItem(REDIRECT_KEY);

        const hasOrg = result.user?.orgId || result.user?.org_id;
        // Honour explicit redirect destinations (e.g. invite URLs) even when
        // the user has no organisation yet.  Only fall back to /onboarding
        // when there is genuinely no org AND no saved redirect.
        const effectiveRedirect = redirectParam || savedRedirect;
        const hasExplicitRedirect = effectiveRedirect && effectiveRedirect !== "/dashboard";
        const redirectTo = hasOrg || hasExplicitRedirect
          ? (effectiveRedirect || "/dashboard")
          : "/onboarding";
        navigate(redirectTo, { replace: true });
      } catch (err) {
        setError(err.message || "Failed to process authentication token");
        setProcessing(false);
      }
    };

    processCallback();
  }, [searchParams, handleSSOCallback, navigate]);

  if (ideSetupDone) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <div className="w-full max-w-sm text-center">
          <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-full bg-emerald/15">
            <CheckCircle className="h-8 w-8 text-emerald" />
          </div>
          <h1 className="text-2xl font-bold text-text font-display mb-2">Connected!</h1>
          <p className="text-text-2 mb-6">
            Your {ideLabel} extension is now authenticated. You can close this tab and return to your editor.
          </p>
          <p className="text-xs text-text-3">This tab will close automatically...</p>
        </div>
      </div>
    );
  }

  if (processing) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center">
        <div className="text-center">
          <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-10 w-10 mx-auto mb-6" />
          <Loader2 className="animate-spin h-10 w-10 text-accent-2 mx-auto mb-4" />
          <h2 className="text-lg font-semibold text-text font-display">Completing sign in...</h2>
          <p className="text-text-2 text-sm mt-2">Please wait while we authenticate you.</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <div className="rounded-lg border border-border bg-surface p-8 max-w-md w-full text-center">
          <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-9 w-9 mx-auto mb-4" />
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-rose/15">
            <XCircle className="h-7 w-7 text-rose" />
          </div>
          <h2 className="text-lg font-semibold text-text font-display mb-2">Authentication Failed</h2>
          <p className="text-text-2 text-sm mb-6">{error}</p>
          <div className="space-y-3">
            <button
              onClick={() => navigate("/auth")}
              className="w-full rounded-md bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
            >
              Back to Login
            </button>
            <button
              onClick={() => window.history.back()}
              className="w-full rounded-md border border-border px-4 py-2.5 text-sm font-medium text-text-2 hover:bg-surface-2 transition-colors"
            >
              Try Again
            </button>
          </div>
        </div>
      </div>
    );
  }

  return null;
}
