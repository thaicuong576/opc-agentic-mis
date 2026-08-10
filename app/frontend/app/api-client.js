import { apiBase } from "./config.js";
import { liveState } from "./state.js";
import { redirectToLogin } from "./auth-session.js";

export function apiHeaders(includeJson = false) {
  const headers = {};
  if (includeJson) headers["Content-Type"] = "application/json";
  if (liveState.authToken && liveState.authToken !== "local-development") {
    headers.Authorization = `Bearer ${liveState.authToken}`;
  }
  return headers;
}

export async function apiErrorMessage(response) {
  try {
    const body = await response.json();
    const detail = body.detail;
    if (typeof detail === "string") return detail;
    if (detail?.user_safe_message) return detail.user_safe_message;
    if (Array.isArray(detail)) return detail.map((item) => item.msg).filter(Boolean).join("; ");
  } catch (_error) {
    // Fall back to the HTTP status when the response is not JSON.
  }
  return `Runtime request failed (${response.status})`;
}

export async function authenticatedFetch(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    redirectToLogin("session_expired");
    throw new Error("Phiên truy cập không còn hợp lệ.");
  }
  return response;
}

export async function requestJson(path, options = {}) {
  const response = await authenticatedFetch(`${apiBase}${path}`, {
    ...options,
    headers: { ...apiHeaders(Boolean(options.body)), ...(options.headers || {}) },
  });
  if (!response.ok) throw new Error(await apiErrorMessage(response));
  return response.json();
}

export const configurationApi = {
  governanceRules: () => requestJson("/configuration/governance-rules"),
  governanceVersions: () => requestJson("/configuration/governance-rules/versions"),
  validateGovernanceRules: (rules) => requestJson("/configuration/governance-rules/validate", {
    method: "POST",
    body: JSON.stringify({ rules }),
  }),
  publishGovernanceRules: (payload) => requestJson("/configuration/governance-rules", {
    method: "PUT",
    body: JSON.stringify(payload),
  }),
  financialPartners: () => requestJson("/configuration/financial-partners"),
};

export function auditQuery(filters = {}) {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== "" && value !== null && value !== undefined) params.set(key, String(value));
  });
  return params.toString();
}

export const auditApi = {
  list: (filters) => requestJson(`/audit-events?${auditQuery(filters)}`),
  detail: (eventId) => requestJson(`/audit-events/${encodeURIComponent(eventId)}`),
};
