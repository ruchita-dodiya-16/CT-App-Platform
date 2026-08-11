import React from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import ProtectedRoute from "./auth/ProtectedRoute.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import { ToastContainer } from "./components/Toast.jsx";

import AuthForm from "./components/AuthForm.jsx";
import IdeSetupAuthPage from "./pages/IdeSetupAuthPage.jsx";
import SSOCallbackPage from "./pages/SSOCallbackPage.jsx";
import AcceptInvitationPage from "./pages/AcceptInvitationPage.jsx";
import OnboardingPage from "./pages/OnboardingPage.jsx";
import ResetPasswordPage from "./pages/ResetPasswordPage.jsx";
import ChangePasswordPage from "./pages/ChangePasswordPage.jsx";

import AppShell from "./components/AppShell.jsx";
import SettingsLayout from "./components/SettingsLayout.jsx";

import DashboardPage from "./pages/DashboardPage.jsx";
import GovernancePage from "./pages/GovernancePage.jsx";
import GovernanceTracesPage from "./pages/GovernanceTracesPage.jsx";
import ComplianceGapsPage from "./pages/governance/ComplianceGapsPage.jsx";
import DocsPage from "./pages/DocsPage.jsx";
import ProjectsPage from "./pages/ProjectsPage.jsx";
import ProjectOnboardingPage from "./pages/ProjectOnboardingPage.jsx";
import ProjectDetailPage from "./pages/ProjectDetailPage.jsx";
import ProjectReadinessPage from "./pages/ProjectReadinessPage.jsx";

import SettingsGeneralPage from "./pages/settings/SettingsGeneralPage.jsx";
import SettingsMembersPage from "./pages/settings/SettingsMembersPage.jsx";
import SettingsRolesPage from "./pages/settings/SettingsRolesPage.jsx";
import SettingsIntegrationsPage from "./pages/settings/SettingsIntegrationsPage.jsx";
import SettingsDocumentsPage from "./pages/settings/SettingsDocumentsPage.jsx";
import SettingsSSOPage from "./pages/settings/SettingsSSOPage.jsx";
import SettingsApiKeysPage from "./pages/settings/SettingsApiKeysPage.jsx";
import { FEATURE_API_KEYS, VITE_PRS_PROJECT_TAB_ENABLED } from "./runtime-env.js";
import IntegrationSetupPage from "./pages/IntegrationSetupPage.jsx";
import AdminLayout from "./pages/admin/AdminLayout.jsx";
import AdminOverviewPage from "./pages/admin/AdminOverviewPage.jsx";
import AdminOrganizationsPage from "./pages/admin/AdminOrganizationsPage.jsx";
import AdminUsersPage from "./pages/admin/AdminUsersPage.jsx";
import AdminPlansPage from "./pages/admin/AdminPlansPage.jsx";
import AdminAnalyticsPage from "./pages/admin/AdminAnalyticsPage.jsx";
import EngineeringMetricsPage from "./pages/EngineeringMetricsPage.jsx";
import MetricsDeveloperPage from "./pages/metrics/MetricsDeveloperPage.jsx";
import MetricsTeamPage from "./pages/metrics/MetricsTeamPage.jsx";
import MetricsFeaturePage from "./pages/metrics/MetricsFeaturePage.jsx";
import MetricsSessionPage from "./pages/metrics/MetricsSessionPage.jsx";
import MetricsPRLifecyclePage from "./pages/metrics/MetricsPRLifecyclePage.jsx";
// ── Brain (additive; gated by VITE_BRAIN_ENABLED) ──────────────────────────
import ChangesList from "./pages/brain/changes/ChangesList.jsx";
import ChangeView from "./pages/brain/changes/ChangeView.jsx";
import CytoscapeGraph from "./pages/brain/graph/CytoscapeGraph.jsx";
import ReviewQueue from "./pages/brain/review-queue/ReviewQueue.jsx";
import GenericConnectorAdmin from "./pages/brain/admin/GenericConnectorAdmin.jsx";
import SettingsRepoAccessPage from "./pages/settings/SettingsRepoAccessPage.jsx";

import { usePermissionContext } from "./contexts/PermissionContext.jsx";

const _runtimeEnv = (typeof window !== "undefined" && window._env_) || {};
const BRAIN_ENABLED =
  (_runtimeEnv.VITE_BRAIN_ENABLED ?? import.meta.env.VITE_BRAIN_ENABLED) === "true";

/**
 * Defense-in-depth gate around Brain routes.
 *
 * - Requires ``governance:read`` (the legacy permission for the Brain
 *   surface).
 * - Requires the caller has at least one allowed repo when running in
 *   ``repo_access_mode === 'allowlist'`` (Repo RBAC plan §4.4).
 *
 * Users without access see a small fallback instead of an empty page;
 * navigation is also hidden at the AppShell level so this is mostly a
 * paranoia check for deep-linked URLs.
 */
function BrainRouteGate({ children }) {
  const { hasPermission, hasAnyAllowedRepo } = usePermissionContext();
  if (!hasPermission("governance:read") || !hasAnyAllowedRepo) {
    return (
      <div className="p-8 text-text-muted text-sm">
        You do not have access to Brain views. Ask an org admin to grant
        you access from Settings → Repository Access.
      </div>
    );
  }
  return children;
}

export default function App() {
  return (
    <div className="min-h-screen bg-bg text-text">
      <ToastContainer />
      <ErrorBoundary>
        <Routes>
          {/* ── Public routes ─────────────────── */}
          {/* Root redirects to dashboard; ProtectedRoute handles unauthenticated users → /auth */}
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="/auth" element={<AuthForm />} />
          <Route path="/auth/callback" element={<SSOCallbackPage />} />
          <Route path="/invitations/:token/accept" element={<AcceptInvitationPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />

          {/* IDE one-click flow endpoint (extension opens this in browser) */}
          <Route path="/ide-setup" element={<IdeSetupAuthPage />} />

          {/* ── Onboarding (login required, no org yet) ─── */}
          <Route
            path="/onboarding"
            element={
              <ProtectedRoute>
                <OnboardingPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/change-password"
            element={
              <ProtectedRoute>
                <ChangePasswordPage />
              </ProtectedRoute>
            }
          />

          {/* ── Authenticated platform routes (org-scoped) ── */}
          <Route
            element={
              <ProtectedRoute requireOrg>
                <AppShell />
              </ProtectedRoute>
            }
          >
            {/* Primary dashboard — Engineering Metrics */}
            <Route path="/dashboard" element={<EngineeringMetricsPage />} />
            {/* Legacy executive security posture dashboard */}
            <Route path="/dashboard/security" element={<DashboardPage />} />
            {/* Backward-compat redirect from old /metrics route */}
            <Route path="/metrics" element={<Navigate to="/dashboard" replace />} />
            <Route path="/governance" element={<GovernancePage />} />
            <Route path="/governance/traces" element={<GovernanceTracesPage />} />
            <Route path="/governance/compliance/gaps" element={<ComplianceGapsPage />} />
            <Route path="/projects" element={<ProjectsPage />} />
            <Route path="/projects/new" element={<ProjectOnboardingPage />} />
            <Route path="/projects/:projectId" element={<ProjectDetailPage />} />
            <Route
              path="/projects/:projectId/readiness"
              element={
                VITE_PRS_PROJECT_TAB_ENABLED ? (
                  <ProjectReadinessPage />
                ) : (
                  <Navigate to="/projects" replace />
                )
              }
            />
            <Route path="/docs" element={<DocsPage />} />
            <Route path="/docs/*" element={<DocsPage />} />

            {/* ── Nested Settings routes ── */}
            <Route path="/settings" element={<SettingsLayout />}>
              <Route index element={<Navigate to="general" replace />} />
              <Route path="general" element={<SettingsGeneralPage />} />
              <Route path="members" element={<SettingsMembersPage />} />
              <Route path="roles" element={<SettingsRolesPage />} />
              <Route path="repo-access" element={<SettingsRepoAccessPage />} />
              <Route path="integrations" element={<SettingsIntegrationsPage />} />
              <Route path="integrations/:provider/setup" element={<IntegrationSetupPage />} />
              <Route path="documents" element={<SettingsDocumentsPage />} />
              <Route path="sso" element={<SettingsSSOPage />} />
              <Route
                path="api-keys"
                element={FEATURE_API_KEYS ? <SettingsApiKeysPage /> : <Navigate to="/settings/general" replace />}
              />
            </Route>

            {/* ── Engineering Metrics detail routes ── */}
            <Route path="/metrics/developer/:userId" element={<MetricsDeveloperPage />} />
            <Route path="/metrics/team/:groupId" element={<MetricsTeamPage />} />
            <Route path="/metrics/feature/:tag" element={<MetricsFeaturePage />} />
            <Route path="/metrics/session/:conversationId" element={<MetricsSessionPage />} />
            <Route path="/metrics/pr/:id" element={<MetricsPRLifecyclePage />} />

            {/* Legacy redirects */}
            <Route path="/integrations" element={<Navigate to="/settings/integrations" replace />} />
            <Route path="/integrations/:provider/setup" element={<Navigate to="/settings/integrations" replace />} />
            <Route path="/extensions" element={<Navigate to="/settings/integrations" replace />} />

            {/* ── Brain routes (additive; behind VITE_BRAIN_ENABLED) ── */}
            {BRAIN_ENABLED && (
              <>
                <Route path="/brain" element={<Navigate to="/brain/changes" replace />} />
                <Route
                  path="/brain/changes"
                  element={<BrainRouteGate><ChangesList /></BrainRouteGate>}
                />
                <Route
                  path="/brain/changes/:changeId"
                  element={<BrainRouteGate><ChangeView /></BrainRouteGate>}
                />
                <Route
                  path="/brain/graph"
                  element={<BrainRouteGate><CytoscapeGraph /></BrainRouteGate>}
                />
                <Route
                  path="/brain/review-queue"
                  element={<BrainRouteGate><ReviewQueue /></BrainRouteGate>}
                />
                <Route
                  path="/brain/admin/connectors"
                  element={<BrainRouteGate><GenericConnectorAdmin /></BrainRouteGate>}
                />
              </>
            )}
          </Route>

          {/* ── Platform Admin Panel (CT team only) ── */}
          <Route
            element={
              <ProtectedRoute>
                <AdminLayout />
              </ProtectedRoute>
            }
          >
            <Route path="/admin" element={<Navigate to="/admin/overview" replace />} />
            <Route path="/admin/overview" element={<AdminOverviewPage />} />
            <Route path="/admin/organizations" element={<AdminOrganizationsPage />} />
            <Route path="/admin/users" element={<AdminUsersPage />} />
            <Route path="/admin/plans" element={<AdminPlansPage />} />
            <Route path="/admin/analytics" element={<AdminAnalyticsPage />} />
          </Route>

          {/* ── Fallback ─── */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </ErrorBoundary>
    </div>
  );
}
