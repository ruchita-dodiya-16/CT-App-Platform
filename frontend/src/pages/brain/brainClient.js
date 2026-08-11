/**
 * Tiny axios-based client for the brain-api. Reuses the platform's existing
 * JWT (stored in localStorage by the auth flow).
 */

import axios from "axios";
import { governanceAPI, projectAnalysisAPI } from "../../services/api.js";

// Prefer runtime injection (window._env_, written by docker-entrypoint.sh on
// container start) so flags can change without a rebuild. Fall back to
// build-time Vite env for `npm run dev`.
const _runtimeEnv = (typeof window !== "undefined" && window._env_) || {};
function _env(name) {
  return _runtimeEnv[name] ?? import.meta.env[name];
}

const APP_BASE_PATH = (import.meta.env.BASE_URL || "/").replace(/\/+$/, "");

/** Same-origin Brain API by default (see frontend/nginx.conf → brain-api). */
function _brainApiBaseUrl() {
  const raw = (_env("VITE_BRAIN_API_URL") || "").trim();
  if (raw) {
    const r = raw.replace(/\/$/, "");
    if (r.startsWith("http://") || r.startsWith("https://")) {
      return r;
    }
    if (r.startsWith("/")) {
      return `${window.location.origin}${r}`;
    }
    return r;
  }
  if (import.meta.env.DEV) {
    return "http://localhost:18080";
  }
  const prefix = APP_BASE_PATH ? `${APP_BASE_PATH}` : "";
  return `${window.location.origin}${prefix}/brain-api`;
}

const BRAIN_API_BASE = _brainApiBaseUrl();

function getJwt() {
  return (
    localStorage.getItem("ct_jwt") ||
    localStorage.getItem("jwt") ||
    sessionStorage.getItem("ct_jwt") ||
    ""
  );
}

const api = axios.create({
  baseURL: BRAIN_API_BASE,
  timeout: 8000,
});

api.interceptors.request.use((cfg) => {
  const jwt = getJwt();
  if (jwt) cfg.headers.Authorization = `Bearer ${jwt}`;
  return cfg;
});

export const FLAGS = {
  enabled: _env("VITE_BRAIN_ENABLED") === "true",
  changeView: _env("VITE_BRAIN_CHANGE_VIEW") !== "false",
  verifyAgent: _env("VITE_BRAIN_VERIFY_AGENT") === "true",
};

export async function listChanges({ orgId, status, limit = 50, offset = 0 } = {}) {
  const { data } = await api.get("/v1/changes", { params: { org_id: orgId, status, limit, offset } });
  return data;
}

export async function getChange(changeId, orgId) {
  const { data } = await api.get(`/v1/changes/${encodeURIComponent(changeId)}`, {
    params: { org_id: orgId },
  });
  return data;
}

export async function getChangeTimeline(changeId, orgId) {
  const { data } = await api.get(
    `/v1/changes/${encodeURIComponent(changeId)}/timeline`,
    { params: { org_id: orgId } },
  );
  return data;
}

export async function postFeedback(payload) {
  const { data } = await api.post("/v1/feedback", payload);
  return data;
}

export async function listReviewQueue({ orgId, status = "pending", limit = 100 } = {}) {
  const { data } = await api.get("/v1/review-queue", {
    params: { org_id: orgId, status, limit },
  });
  return data;
}

export async function decideReview(atomId, { orgId, status, reviewer }) {
  const { data } = await api.post(`/v1/review-queue/${encodeURIComponent(atomId)}/decide`, {
    org_id: orgId,
    status,
    reviewer,
  });
  return data;
}

export async function uploadConnectorYaml({ orgId, configId, yaml, mode = "dry_run" }) {
  const { data } = await api.post("/v1/admin/connectors", {
    org_id: orgId,
    config_id: configId,
    yaml,
    mode,
  });
  return data;
}

export async function listConnectors({ orgId } = {}) {
  const { data } = await api.get("/v1/admin/connectors", { params: { org_id: orgId } });
  return data;
}

export async function promoteConnector({ orgId, configId }) {
  const { data } = await api.post(
    `/v1/admin/connectors/${encodeURIComponent(configId)}/promote`,
    { org_id: orgId },
  );
  return data;
}

export async function getChangeGraph(changeId, orgId, limit = 120) {
  const { data } = await api.get(`/v1/changes/${encodeURIComponent(changeId)}/graph`, {
    params: { org_id: orgId, limit },
  });
  return data;
}

export async function getGraphOverview({ orgId, limit = 120 } = {}) {
  const data = await governanceAPI.getGraphOverview({ org_id: orgId, limit });
  if (data?.enabled === false) return { nodes: [], edges: [], _disabled: true };
  return data;
}

export async function getProjectGraph(projectId, { limit = 300, atomType } = {}) {
  const data = await governanceAPI.getProjectGraph(projectId, {
    limit,
    atom_type: atomType || undefined,
  });
  if (data?.enabled === false) return { nodes: [], edges: [], _disabled: true };
  return data;
}

export async function listProjects() {
  const data = await projectAnalysisAPI.listProjects();
  return data?.projects || data?.items || [];
}

export default api;
