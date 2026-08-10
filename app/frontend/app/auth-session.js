import { liveState } from "./state.js";
import { AUTH_TOKEN_KEY, AUTH_ROLE_KEY } from "./config.js";

export function isAdmin() {
  return liveState.authRole === "admin";
}

export function isJudgeViewer() {
  return liveState.authRole === "judge_viewer";
}

export function clearAuthSession() {
  liveState.authToken = "";
  liveState.authRole = "";
  window.localStorage.removeItem(AUTH_TOKEN_KEY);
  window.localStorage.removeItem(AUTH_ROLE_KEY);
}

export function redirectToLogin(reason = "session_expired") {
  clearAuthSession();
  const suffix = reason ? `?reason=${encodeURIComponent(reason)}` : "";
  window.location.replace(`/${suffix}`);
}

export function logoutApp() {
  redirectToLogin("logged_out");
}

export function requireAdminAction(renderCallback) {
  if (isAdmin()) return true;
  liveState.technicalError = "Tài khoản Judge Viewer chỉ có quyền xem dữ liệu và kết quả đã lưu.";
  if (typeof renderCallback === "function") {
    renderCallback();
  } else if (typeof window.renderRoom === "function") {
    window.renderRoom();
  }
  return false;
}
