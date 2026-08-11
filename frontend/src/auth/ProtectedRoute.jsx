import React from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./useAuth.js";
import { BoneYardSkeleton } from "../components/Skeleton.jsx";

/**
 * @param {boolean} [requireOrg=false] When true, users without an active organization
 *   are redirected to /onboarding. Use for all org-scoped app surfaces (dashboard, settings,
 *   integrations, etc.) so API calls that require org context are not fired spuriously
 *   (those routes return 403 from the backend otherwise).
 */
export default function ProtectedRoute({ children, requireOrg = false }) {
  const { user, ready } = useAuth();
  const loc = useLocation();

  if (!ready) {
    return (
      <div className="min-h-screen bg-bg">
        <BoneYardSkeleton name="protected-auth" loading className="min-h-screen">
          <div className="p-8" />
        </BoneYardSkeleton>
      </div>
    );
  }

  if (!user) {
    // redirect to unified /auth instead of /login
    return <Navigate to="/auth" replace state={{ from: loc }} />;
  }

  // Enforce password change before letting the user access any page.
  // The change-password route itself is exempt to avoid a redirect loop.
  if (user.mustChangePassword && loc.pathname !== "/change-password") {
    return <Navigate to="/change-password" replace state={{ from: loc }} />;
  }

  if (requireOrg && !user.orgId) {
    return <Navigate to="/onboarding" replace state={{ from: loc }} />;
  }

  return children;
}
