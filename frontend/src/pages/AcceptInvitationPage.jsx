import React, { useState, useEffect, useCallback } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { organizationsAPI } from "../services/api.js";
import { showToast } from "../components/Toast.jsx";
import {
  Building2, Mail, Shield, CheckCircle, XCircle, AlertCircle,
  Loader2, LogIn, ArrowLeft, UserX, KeyRound,
} from "lucide-react";
import LimboHeader from "../components/LimboHeader.jsx";

export default function AcceptInvitationPage() {
  const { token } = useParams();
  const navigate = useNavigate();
  const { user, ready, switchOrganization, logout } = useAuth();

  const [loading, setLoading] = useState(true);
  const [accepting, setAccepting] = useState(false);
  const [invitation, setInvitation] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    const loadInvitation = async () => {
      try {
        const data = await organizationsAPI.getInvitation(token);
        setInvitation(data);
        setError(null);
      } catch (err) {
        setError(err.message || "Failed to load invitation");
      } finally {
        setLoading(false);
      }
    };
    if (token) {
      loadInvitation();
    } else {
      setError("Invalid invitation link");
      setLoading(false);
    }
  }, [token]);

  // Memoised so the auto-accept useEffect below does not re-schedule the
  // 1-second timer on every render (Bug F fix).
  const handleAccept = useCallback(async () => {
    if (!user) {
      const returnUrl = `/invitations/${token}/accept`;
      sessionStorage.setItem("ct_auth_redirect", returnUrl);
      navigate(`/auth?redirect=${encodeURIComponent(returnUrl)}`);
      return;
    }
    setAccepting(true);
    try {
      const result = await organizationsAPI.acceptInvitation(token);
      showToast("Invitation accepted!", "success");

      // Switch the active org context to the newly joined organization so the
      // user lands on the right dashboard, not their previous org.
      if (result.organization?.slug) {
        try {
          await switchOrganization(result.organization.slug);
        } catch {
          // Non-fatal: user can switch manually via the org switcher
        }
      }

      navigate("/dashboard", { replace: true });
    } catch (err) {
      showToast(err.message || "Failed to accept invitation", "error");
      setError(err.message || "Failed to accept invitation");
    } finally {
      setAccepting(false);
    }
  }, [user, token, navigate, switchOrganization]);

  useEffect(() => {
    if (
      ready && user && invitation &&
      !invitation.invitation.is_accepted && !invitation.invitation.is_expired &&
      !accepting && !user.mustChangePassword
    ) {
      const emailMatches = user.email === invitation.invitation.email;
      if (emailMatches) {
        const timer = setTimeout(() => handleAccept(), 1000);
        return () => clearTimeout(timer);
      }
    }
  }, [ready, user, invitation, accepting, handleAccept]);

  if (loading) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <LimboHeader />
        <div className="text-center">
          <Loader2 className="h-10 w-10 animate-spin text-accent-2 mx-auto mb-4" />
          <p className="text-text-2">Loading invitation...</p>
        </div>
      </div>
    );
  }

  if (error && !invitation) {
    return (
      <div className="min-h-screen bg-bg flex items-center justify-center p-4">
        <LimboHeader />
        <div className="max-w-md w-full rounded-lg border border-border bg-surface p-8 text-center">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-rose/15">
            <XCircle className="h-7 w-7 text-rose" />
          </div>
          <h1 className="text-xl font-bold text-text font-display mb-2">Invalid Invitation</h1>
          <p className="text-text-2 text-sm mb-6">{error}</p>
          <Link
            to="/"
            className="inline-flex items-center gap-2 rounded-md bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-2 transition-colors"
          >
            <ArrowLeft size={14} /> Back to Home
          </Link>
        </div>
      </div>
    );
  }

  if (!invitation) return null;

  const isExpired = invitation.invitation.is_expired;
  const isAccepted = invitation.invitation.is_accepted;
  const emailMatches = user && user.email === invitation.invitation.email;
  const mustChangePasswordFirst = !!(user && user.mustChangePassword && emailMatches && !isExpired && !isAccepted);

  return (
    <div className="min-h-screen bg-bg flex items-center justify-center p-4">
      <LimboHeader />
      <div className="max-w-lg w-full rounded-lg border border-border bg-surface overflow-hidden">
        {/* Header */}
        <div className="bg-gradient-to-r from-accent/20 to-violet/20 border-b border-border p-6">
          <div className="flex items-center gap-4">
            <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-10 w-10" />
            <div>
              <h1 className="text-xl font-bold text-text font-display">Organization Invitation</h1>
              <p className="text-sm text-text-2 mt-0.5">You've been invited to join an organization</p>
            </div>
          </div>
        </div>

        {/* Content */}
        <div className="p-6 space-y-5">
          {/* Org info */}
          {invitation.organization && (
            <div className="rounded-md border border-border bg-surface-2 p-4">
              <div className="flex items-start gap-3">
                <Building2 size={18} className="text-accent-2 mt-0.5 shrink-0" />
                <div>
                  <h2 className="font-semibold text-text">
                    {invitation.organization.display_name || invitation.organization.name}
                  </h2>
                  {invitation.organization.slug && (
                    <p className="text-xs text-text-3 mt-0.5 font-mono">/{invitation.organization.slug}</p>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Invitation details */}
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <Mail size={16} className="text-text-3 shrink-0" />
              <div>
                <p className="text-xs text-text-3">Invited Email</p>
                <p className="text-sm font-medium text-text">{invitation.invitation.email}</p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <Shield size={16} className="text-text-3 shrink-0" />
              <div>
                <p className="text-xs text-text-3">Role</p>
                <p className="text-sm font-medium text-text capitalize">{invitation.invitation.role}</p>
              </div>
            </div>
            {invitation.invitation.expires_at && (
              <div className="flex items-center gap-3">
                <AlertCircle size={16} className="text-text-3 shrink-0" />
                <div>
                  <p className="text-xs text-text-3">Expires</p>
                  <p className="text-sm font-medium text-text">
                    {new Date(invitation.invitation.expires_at).toLocaleDateString("en-US", {
                      year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit",
                    })}
                  </p>
                </div>
              </div>
            )}
          </div>

          {/* Status alerts */}
          {isExpired && (
            <div className="rounded-md border border-rose/30 bg-rose/10 p-4 flex items-start gap-3">
              <XCircle size={18} className="text-rose shrink-0 mt-0.5" />
              <div>
                <p className="text-sm font-medium text-rose">Invitation Expired</p>
                <p className="text-xs text-rose/80 mt-1">Contact the organization administrator for a new invitation.</p>
              </div>
            </div>
          )}

          {isAccepted && (
            <div className="rounded-md border border-emerald/30 bg-emerald/10 p-4 flex items-start gap-3">
              <CheckCircle size={18} className="text-emerald shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="text-sm font-medium text-emerald">Already a Member</p>
                <p className="text-xs text-emerald/80 mt-1">
                  You have already joined this organization.{" "}
                  {user ? (
                    <Link to="/dashboard" className="underline hover:no-underline">Go to your dashboard →</Link>
                  ) : (
                    <Link to="/auth" className="underline hover:no-underline">Log in to continue →</Link>
                  )}
                </p>
              </div>
            </div>
          )}

          {mustChangePasswordFirst && (
            <div className="rounded-md border border-amber/30 bg-amber/10 p-4 flex items-start gap-3">
              <KeyRound size={18} className="text-amber shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="text-sm font-medium text-amber">Password Change Required</p>
                <p className="text-xs text-amber/80 mt-1">
                  Your account was set up with a temporary password. Please change it before accepting this invitation.
                </p>
              </div>
            </div>
          )}

          {!isExpired && !isAccepted && user && !emailMatches && (
            <div className="rounded-md border border-amber/30 bg-amber/10 p-4 flex items-start gap-3">
              <AlertCircle size={18} className="text-amber shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="text-sm font-medium text-amber">Wrong Account</p>
                <p className="text-xs text-amber/80 mt-1">
                  You are signed in as <strong>{user.email}</strong>, but this invitation is for{" "}
                  <strong>{invitation.invitation.email}</strong>.
                </p>
                <p className="text-xs text-amber/80 mt-1">
                  Sign out and log in with the correct account to accept this invitation.
                </p>
              </div>
            </div>
          )}

          {/* Actions */}
          <div className="flex flex-col gap-3 pt-4 border-t border-border">
            {isAccepted && (
              <Link
                to={user ? "/dashboard" : "/auth"}
                className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-md bg-accent text-white text-sm font-medium hover:bg-accent-2 transition-colors"
              >
                {user ? <><CheckCircle size={16} /> Go to Dashboard</> : <><LogIn size={16} /> Log In</>}
              </Link>
            )}
            {!isExpired && !isAccepted && (
              <>
                {!user ? (
                  <div className="space-y-3">
                    <p className="text-sm text-text-2 text-center">You need to be logged in to accept this invitation</p>
                    <Link
                      to={`/auth?redirect=${encodeURIComponent(`/invitations/${token}/accept`)}`}
                      className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-md bg-accent text-white text-sm font-medium hover:bg-accent-2 transition-colors"
                    >
                      <LogIn size={16} /> Log In to Accept
                    </Link>
                  </div>
                ) : emailMatches ? (
                  mustChangePasswordFirst ? (
                    <button
                      onClick={() => {
                        navigate(`/change-password`, {
                          state: { from: { pathname: `/invitations/${token}/accept` } },
                          replace: true,
                        });
                      }}
                      className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-md bg-amber text-white text-sm font-medium hover:opacity-90 transition-colors"
                    >
                      <KeyRound size={16} /> Change Password to Accept
                    </button>
                  ) : (
                  <button
                    onClick={handleAccept}
                    disabled={accepting}
                    className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-md bg-accent text-white text-sm font-medium hover:bg-accent-2 transition-colors disabled:opacity-50"
                  >
                    {accepting ? <><Loader2 size={16} className="animate-spin" /> Accepting...</> : <><CheckCircle size={16} /> Accept Invitation</>}
                  </button>
                  )
                ) : (
                  // Logged in with wrong email — must sign out first so AuthForm
                  // doesn't immediately bounce them back to this page while still
                  // authenticated as the wrong user.
                  <button
                    onClick={async () => {
                      const returnUrl = `/invitations/${token}/accept`;
                      sessionStorage.setItem("ct_auth_redirect", returnUrl);
                      await logout?.();
                      navigate(`/auth?redirect=${encodeURIComponent(returnUrl)}`, { replace: true });
                    }}
                    className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-md bg-accent text-white text-sm font-medium hover:bg-accent-2 transition-colors"
                  >
                    <UserX size={16} /> Switch Account to Accept
                  </button>
                )}
              </>
            )}
            <Link
              to="/"
              className="w-full flex items-center justify-center gap-2 px-4 py-3 rounded-md border border-border text-text-2 text-sm hover:bg-surface-2 transition-colors"
            >
              <ArrowLeft size={14} /> Back to Home
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
