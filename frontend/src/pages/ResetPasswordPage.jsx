import React, { useState } from "react";
import { useSearchParams, useNavigate, Link } from "react-router-dom";
import { authAPI } from "../services/api.js";
import { KeyRound, CheckCircle, XCircle, Eye, EyeOff } from "lucide-react";

const logoUrl = "/ct_logo_icon.svg";

export default function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const token = searchParams.get("token") || "";

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  const mismatch = confirm && password !== confirm;
  const weak = password && password.length < 8;
  const canSubmit = password.length >= 8 && password === confirm && !loading && token;

  async function handleSubmit(e) {
    e.preventDefault();
    if (!canSubmit) return;
    setError("");
    setLoading(true);
    try {
      await authAPI.resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(err.message || "Failed to reset password. The link may have expired.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center justify-center gap-2">
          <img src={logoUrl} alt="" className="h-8 w-8" />
          <span className="font-display text-xl font-bold text-text">CognitivTrust</span>
        </div>

        <div className="rounded-lg border border-border bg-surface p-8">
          {!token ? (
            <div className="text-center space-y-4">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-rose/15">
                <XCircle className="h-7 w-7 text-rose" />
              </div>
              <h2 className="font-display text-lg font-bold text-text">Invalid Link</h2>
              <p className="text-sm text-text-2">
                This password reset link is missing a token. Please request a new reset link.
              </p>
              <Link
                to="/auth"
                className="inline-block rounded-md bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
              >
                Back to Sign In
              </Link>
            </div>
          ) : done ? (
            <div className="text-center space-y-4">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-emerald/15">
                <CheckCircle className="h-7 w-7 text-emerald" />
              </div>
              <h2 className="font-display text-lg font-bold text-text">Password Updated</h2>
              <p className="text-sm text-text-2">
                Your password has been reset successfully. You can now sign in with your new password.
              </p>
              <button
                onClick={() => navigate("/auth")}
                className="w-full rounded-md bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
              >
                Sign In
              </button>
            </div>
          ) : (
            <>
              <div className="mb-6 flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-accent/10 text-accent">
                  <KeyRound size={20} />
                </div>
                <div>
                  <h2 className="font-display text-lg font-bold text-text">Set New Password</h2>
                  <p className="text-xs text-text-2">Choose a strong password you haven't used before.</p>
                </div>
              </div>

              {error && (
                <div className="mb-4 rounded-md border border-rose/30 bg-rose/10 px-4 py-3 text-sm text-rose">
                  {error}
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                  <label className="mb-1.5 block text-sm font-medium text-text-2">
                    New Password
                  </label>
                  <div className="relative">
                    <input
                      type={showPassword ? "text" : "password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="At least 8 characters"
                      className="w-full rounded-md border border-border bg-bg px-3 py-2.5 pr-10 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                      required
                      autoFocus
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((v) => !v)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-text-3 hover:text-text"
                      tabIndex={-1}
                    >
                      {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                  {weak && (
                    <p className="mt-1 text-xs text-rose">Password must be at least 8 characters.</p>
                  )}
                </div>

                <div>
                  <label className="mb-1.5 block text-sm font-medium text-text-2">
                    Confirm Password
                  </label>
                  <input
                    type="password"
                    value={confirm}
                    onChange={(e) => setConfirm(e.target.value)}
                    placeholder="Repeat your new password"
                    className={`w-full rounded-md border bg-bg px-3 py-2.5 text-sm text-text placeholder:text-text-3 outline-none transition-colors focus:ring-1 ${
                      mismatch
                        ? "border-rose focus:border-rose focus:ring-rose/30"
                        : "border-border focus:border-accent focus:ring-accent/30"
                    }`}
                    required
                  />
                  {mismatch && (
                    <p className="mt-1 text-xs text-rose">Passwords don't match.</p>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={!canSubmit}
                  className="w-full rounded-md bg-accent px-4 py-3 text-sm font-medium text-white transition-colors hover:bg-accent-2 disabled:opacity-50"
                >
                  {loading ? "Updating…" : "Update Password"}
                </button>
              </form>

              <p className="mt-4 text-center text-xs text-text-3">
                Remembered your password?{" "}
                <Link to="/auth" className="text-accent-2 hover:underline">
                  Sign in
                </Link>
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
