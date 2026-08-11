import { buildApiUrl } from "./api.js";

function authHeaders() {
  let token = "";
  try {
    const auth = JSON.parse(localStorage.getItem("ct_auth") || "{}");
    token = auth.token || "";
  } catch {
    token = "";
  }
  return {
    "Content-Type": "application/json",
    "X-Request-ID": crypto.randomUUID(),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

async function prsRequest(path, options = {}) {
  const headers = authHeaders();
  if (options.headers) {
    Object.assign(headers, options.headers);
  }
  const response = await fetch(buildApiUrl(path), {
    credentials: "include",
    ...options,
    headers,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    // Mirror the axios interceptor's behaviour: a 401 from any platform call
    // should trigger the global session-expired handler so the user is
    // signed out instead of seeing a silent "Request failed" toast.
    if (response.status === 401 && typeof window !== "undefined") {
      window.dispatchEvent(
        new CustomEvent("auth:expired", {
          detail: { message: data?.detail || "Session expired" },
        }),
      );
    }
    const error = new Error(data?.detail || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return data;
}

export const prsApi = {
  getProjectReadiness(projectId, window = "14d") {
    return prsRequest(`/v2/projects/${projectId}/readiness?window=${window}`);
  },

  getProjectTimeseries(projectId, { view = "day", from, to }) {
    const params = new URLSearchParams({ view, from, to });
    return prsRequest(`/v2/projects/${projectId}/readiness/timeseries?${params.toString()}`);
  },

  getProjectChanges(projectId, { status = "open", limit = 50, cursor } = {}) {
    const params = new URLSearchParams({ status, limit: String(limit) });
    if (cursor) params.set("cursor", cursor);
    return prsRequest(`/v2/projects/${projectId}/readiness/changes?${params.toString()}`);
  },

  getPresentation(payload) {
    return prsRequest("/v2/prs/presentation", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};
