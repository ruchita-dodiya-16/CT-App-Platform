import React, { useState } from "react";
import { flushSync } from "react-dom";
import { useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { authAPI } from "../services/api.js";
import { showToast } from "../components/Toast.jsx";
import { KeyRound, Shield, Eye, EyeOff, ArrowLeft } from "lucide-react";
import LimboHeader from "../components/LimboHeader.jsx";

const logoUrl = "/ct_logo_icon.svg";

export default function ChangePasswordPage() {
  const { user, clearMustChangePassword } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  // staleForced: set to true when the backend reports the forced-change flag is
  // no longer active in the DB but the frontend state is stale. Switching this
  // shows the current-password field so the user can complete a voluntary change.
  const [staleForced, setStaleForced] = useState(false);
  const isForced = !staleForced && user?.mustChangePassword === true;

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const mismatch = confirm && newPassword !== confirm;
  const weak = newPassword && newPassword.length < 8;
  const canSubmit =
    (!isForced ? currentPassword.trim() : true) &&
    newPassword.length >= 8 &&
    newPassword === confirm &&
    !loading;

  async function handleSubmit(e) {
    e.preventDefault();
    if (!canSubmit) return;
    setError("");
    setLoading(true);
    try {
      await authAPI.changePassword(isForced ? "" : currentPassword, newPassword);
      showToast("Password updated successfully", "success");

      // flushSync forces React to commit the clearMustChangePassword state update
      // synchronously before navigate() is called. Without this, the ProtectedRoute
      // wrapping the destination can re-evaluate with mustChangePassword still true
      // (pending state update) and immediately redirect back to /change-password.
      flushSync(() => clearMustChangePassword());

      const from = location.state?.from?.pathname;
      // Never return to non-app pages (onboarding, auth, change-password itself).
      // This handles the case where ProtectedRoute redirected the user through
      // /onboarding (when orgId was not yet available) before landing here.
      const SKIP_DESTINATIONS = ["/change-password", "/onboarding", "/auth"];
      const safeDest =
        from && !SKIP_DESTINATIONS.some((d) => from === d || from.startsWith(d + "/"))
          ? from
          : "/dashboard";
      navigate(safeDest, { replace: true });
      // Do NOT re-fetch user here — a background fetchAndSetUser that returns
      // must_change_password:true (e.g. due to DB read-after-write lag) would
      // overwrite clearMustChangePassword and instantly bounce the user back.
    } catch (err) {
      const msg = err.message || "Failed to change password";

      // Stale-state detection: the frontend thinks this is a forced change (no
      // current-password field shown), but the backend says current_password is
      // required — meaning the DB flag was already cleared in a previous session.
      // Switch to voluntary mode so the user can enter their current password.
      if (isForced && msg.toLowerCase().includes("current_password is required")) {
        setStaleForced(true);
        clearMustChangePassword();
        setError(
          "Your password has already been updated once. Please enter your current password to set a new one."
        );
      } else {
        setError(msg);
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg px-4">
      <LimboHeader />
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center justify-center gap-2">
          <img src={logoUrl} alt="" className="h-8 w-8" />
          <span className="font-display text-xl font-bold text-text">CognitivTrust</span>
        </div>

        <div className="rounded-lg border border-border bg-surface p-8">
          <div className="mb-6 flex items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-amber/10 text-amber">
              {isForced ? <Shield size={20} /> : <KeyRound size={20} />}
            </div>
            <div>
              <h2 className="font-display text-lg font-bold text-text">
                {isForced ? "Password Change Required" : "Change Password"}
              </h2>
              <p className="text-xs text-text-2">
                {isForced
                  ? "Your admin set a temporary password. Please choose your own before continuing."
                  : "Update your account password."}
              </p>
            </div>
          </div>

          {isForced && (
            <div className="mb-4 rounded-md border border-amber/30 bg-amber/5 px-4 py-3 text-xs text-amber">
              You must set a personal password to access the platform.
            </div>
          )}

          {error && (
            <div className="mb-4 rounded-md border border-rose/30 bg-rose/10 px-4 py-3 text-sm text-rose">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {!isForced && (
              <div>
                <label className="mb-1.5 block text-sm font-medium text-text-2">
                  Current Password
                </label>
                <div className="relative">
                  <input
                    type={showCurrent ? "text" : "password"}
                    value={currentPassword}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                    placeholder="Your current password"
                    className="w-full rounded-md border border-border bg-bg px-3 py-2.5 pr-10 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                    required
                    autoFocus
                  />
                  <button
                    type="button"
                    onClick={() => setShowCurrent((v) => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-text-3 hover:text-text"
                    tabIndex={-1}
                  >
                    {showCurrent ? <EyeOff size={15} /> : <Eye size={15} />}
                  </button>
                </div>
              </div>
            )}

            <div>
              <label className="mb-1.5 block text-sm font-medium text-text-2">
                New Password
              </label>
              <div className="relative">
                <input
                  type={showNew ? "text" : "password"}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="At least 8 characters"
                  className="w-full rounded-md border border-border bg-bg px-3 py-2.5 pr-10 text-sm text-text placeholder:text-text-3 outline-none focus:border-accent transition-colors"
                  required
                  autoFocus={isForced}
                />
                <button
                  type="button"
                  onClick={() => setShowNew((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-text-3 hover:text-text"
                  tabIndex={-1}
                >
                  {showNew ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
              {weak && (
                <p className="mt-1 text-xs text-rose">Password must be at least 8 characters.</p>
              )}
            </div>

            <div>
              <label className="mb-1.5 block text-sm font-medium text-text-2">
                Confirm New Password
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
              {loading ? "Updating…" : "Set New Password"}
            </button>
          </form>

          {!isForced && (
            <div className="mt-5 text-center">
              <button
                type="button"
                onClick={() => {
                  const from = location.state?.from?.pathname;
                  const safe = from && from !== "/auth" && from !== "/app/auth";
                  navigate(safe ? from : "/dashboard", { replace: true });
                }}
                className="inline-flex items-center gap-1.5 text-sm text-text-3 hover:text-text transition-colors"
              >
                <ArrowLeft size={14} />
                Back
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
