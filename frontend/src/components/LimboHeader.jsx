/**
 * Minimal header shown on full-screen "limbo" pages (onboarding, change-password,
 * accept-invitation) that are rendered outside AppShell and therefore have no
 * nav bar or user menu.  Provides logo + user email + logout button so the user
 * is never trapped without an escape.
 */
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/useAuth.js";
import { LogOut, ChevronDown } from "lucide-react";

export default function LimboHeader() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  if (!user) return null;

  const displayName = user.userName || user.user_name || user.email?.split("@")[0] || "Account";
  const email = user.email || "";

  const handleLogout = async () => {
    await logout?.();
    navigate("/auth", { replace: true });
  };

  return (
    <header className="fixed top-0 inset-x-0 z-50 flex h-12 items-center justify-between border-b border-border bg-surface/90 backdrop-blur-sm px-4">
      {/* Logo */}
      <div className="flex items-center gap-2">
        <img src="/ct_logo_icon.svg" alt="CognitivTrust" className="h-6 w-6" />
        <span className="font-display text-sm font-semibold text-text hidden sm:block">CognitivTrust</span>
      </div>

      {/* User menu */}
      <div className="relative">
        <button
          onClick={() => setOpen((o) => !o)}
          className="flex items-center gap-1.5 rounded-md px-2 py-1.5 text-sm text-text-2 hover:bg-surface-2 transition-colors"
        >
          <span className="max-w-[160px] truncate hidden sm:block">{displayName}</span>
          <ChevronDown size={14} className="text-text-3 shrink-0" />
        </button>

        {open && (
          <>
            {/* Backdrop */}
            <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
            <div className="absolute right-0 top-full mt-1 z-20 w-52 rounded-md border border-border bg-surface shadow-lg py-1">
              <div className="px-3 py-2 border-b border-border">
                <p className="text-xs font-medium text-text truncate">{displayName}</p>
                <p className="text-xs text-text-3 truncate">{email}</p>
              </div>
              <button
                onClick={handleLogout}
                className="flex w-full items-center gap-2 px-3 py-2 text-sm text-rose hover:bg-rose/10 transition-colors"
              >
                <LogOut size={14} />
                Sign out
              </button>
            </div>
          </>
        )}
      </div>
    </header>
  );
}
