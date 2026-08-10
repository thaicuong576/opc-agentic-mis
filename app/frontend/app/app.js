import { liveState } from "./state.js";
import { isJudgeViewer, logoutApp, redirectToLogin } from "./auth-session.js";
// Keep one router module identity across the app.  Appending a cache-busting
// query only here created a second router singleton: action handlers updated
// one instance while this renderer read the other.
import { getCurrentRoom, onRoomChange, rooms, setCurrentRoom } from "./router.js";
import {
  isPersistedRunHydrated,
  loadDemoCases,
  loadPersistedRun,
} from "./controllers/runtime-controller.js?v=71";
import { authenticatedFetch, apiHeaders } from "./api-client.js";
import { apiBase, AUTH_ROLE_KEY } from "./config.js";
import { escapeAttribute } from "./formatters.js";

// Import room-context so window.OPCMISRoomContext is registered as a side-effect
import "./room-context.js?v=82";
import { initializeSidebarControls } from "./controllers/sidebar-controller.js";
import { loadAuditEvents, loadFinancialPartners, loadGovernanceRules } from "./controllers/configuration-controller.js";

// Make globally available functions for simple HTML inline buttons
window.logoutApp = logoutApp;
// The static documents link calls this bridge directly. It keeps a fragment
// navigation from leaving the shell rendered on the previous room.
window.OPCMISNavigateToRoom = (roomName) => setCurrentRoom(roomName);

function syncRoomFromLocationHash() {
  const roomName = window.location.hash.replace(/^#\/?/, "").split("?")[0];
  if (rooms[roomName]) setCurrentRoom(roomName);
}

window.addEventListener("hashchange", syncRoomFromLocationHash);
window.addEventListener("popstate", syncRoomFromLocationHash);

export function renderRoom() {
  const currentRoom = getCurrentRoom();

  const room = rooms[currentRoom] || rooms.overview;

  const kickerEl = document.querySelector("#room-kicker");
  const headingEl = document.querySelector("#room-heading");
  const subtitleEl = document.querySelector("#room-subtitle");
  if (kickerEl) kickerEl.textContent = room.kicker;
  if (headingEl) headingEl.textContent = room.title;
  if (subtitleEl) subtitleEl.textContent = room.intro;

  // Render current room content via IIFE room modules
  const focusPanel = document.querySelector("#focus-panel");
  if (focusPanel) {
    const ctx = typeof window.OPCMISRoomContext === "function" ? window.OPCMISRoomContext() : null;
    if (!ctx) {
      console.warn("[renderRoom] OPCMISRoomContext not yet available");
    } else {
      focusPanel.innerHTML = window.OPCMISRooms?.[currentRoom]?.render(ctx) || "";
      window.OPCMISRooms?.[currentRoom]?.bindInteractions?.(ctx);
    }
  }

  // Update navbar active state
  document.querySelectorAll("#room-navigation .nav-button").forEach((button) => {
    button.classList.toggle("active", button.dataset.room === currentRoom);
  });

  applyRolePresentation();
  renderCaseControls();
}

// Expose to window so controllers and IIFE rooms can call re-render
window.renderRoom = renderRoom;

// Controllers can navigate from any async boundary (raw intake confirmation,
// revision stream, or workflow completion).  The router is the one place that
// must repaint the shell so those transitions cannot depend on a stale DOM
// event handler also remembering to call renderRoom().
onRoomChange((roomName) => {
  renderRoom();
  void ensureRoomData(roomName);
});

function applyRolePresentation() {
  document.body.classList.toggle("judge-viewer-role", liveState.authRole === "judge_viewer");
  document.body.classList.toggle("admin-role", liveState.authRole === "admin");
}

function renderCaseControls() {
  const stateSwitcher = document.querySelector("#state-switcher");
  const sidebarAccount = document.querySelector("#sidebar-account");
  if (!stateSwitcher && !sidebarAccount) return;
  const roleLabel =
    liveState.authRole === "judge_viewer" ? "Judge Viewer · Chỉ xem" : "Admin · Toàn quyền";

  // Derive labels inline to avoid shadowing the imported providerLabel formatter
  const modelLabel = String(liveState.providerModel || "")
    .replace(/^gpt-/i, "GPT-");
  const runtimeLabel = liveState.provider === "openai"
    ? `OpenAI ${modelLabel || "API"}`
    : liveState.provider || "Local Provider";
  const providerStatusLabel = liveState.providerReady ? "Ready" : "Unavailable";
  const workflowStatusLabel = liveState.running ? "Running" : "Idle";
  const streamStatusLabel = {
    live: "Live",
    connecting: "Connecting",
    reconnecting: "Reconnecting",
    replay: "Replay",
    disconnected: "Disconnected",
    idle: "Idle",
  }[liveState.runtimeConnectionStatus] || "Idle";

  if (stateSwitcher) stateSwitcher.innerHTML = `
    <span class="sidebar-provider">
      <span>Provider runtime</span>
      <strong title="${escapeAttribute(liveState.providerMessage)}">${runtimeLabel} · ${providerStatusLabel}</strong>
      <small>Workflow ${workflowStatusLabel} · Stream ${streamStatusLabel}</small>
    </span>
  `;
  if (sidebarAccount) sidebarAccount.innerHTML = `
    <span class="access-role-chip" id="auth-role-label">${roleLabel}</span>
    <button class="logout-action" id="logout-button" type="button">Đăng xuất</button>
  `;
  sidebarAccount?.querySelector("#logout-button")?.addEventListener("click", logoutApp);
}

// Navigation is delegated from document rather than bound once to the current
// sidebar buttons.  The shell can be re-rendered by async room transitions;
// delegation keeps every sidebar item (including the technical documents
// library) navigable after those transitions.
document.addEventListener("click", (event) => {
  const button = event.target.closest?.("#room-navigation .nav-button[data-room]");
  if (!button) return;
  setCurrentRoom(button.dataset.room);
});

// Bootstrap the application after the static shell has finished parsing.
document.addEventListener("DOMContentLoaded", () => {
  initializeSidebarControls();
  void bootstrapAuthenticatedApp();
});

async function ensureRoomData(roomName) {
  if (roomName === "agents") {
    // A newly requested V2/V3 has no run id for a short moment. Loading the
    // case's previous persisted run in that window overwrites the cleared live
    // pipeline and makes the new workflow look as if it never started.
    if (liveState.running) return;
    const selectedRunId = liveState.selectedWorkflowRunId
      || liveState.persistedCases.find(
        (item) => (item.case_submission_id || item.case_id)
          === liveState.activeWorkflowCaseId,
      )?.latest_run?.run_id
      || "";
    if (selectedRunId && !isPersistedRunHydrated(selectedRunId)) {
      await loadPersistedRun(selectedRunId);
    }
  }
  if (roomName === "governance" && !liveState.governanceRules && !liveState.governanceBusy) await loadGovernanceRules();
  if (roomName === "partners" && !liveState.financialPartners && !liveState.partnersBusy) await loadFinancialPartners();
  if (roomName === "audit" && !liveState.auditBusy && !liveState.auditEvents.length) await loadAuditEvents();
}

async function bootstrapAuthenticatedApp() {
  // Guard: no token → redirect to login page
  if (!liveState.authToken) {
    redirectToLogin("");
    return;
  }

  // --- Auth verification (isolated try/catch: only network/auth errors → logout) ---
  let principal;
  try {
    const response = await authenticatedFetch(`${apiBase}/auth/me`, {
      headers: apiHeaders(false),
    });
    if (!response.ok) {
      redirectToLogin("session_expired");
      return;
    }
    principal = await response.json();
  } catch (_err) {
    // Network error during auth check → redirect
    redirectToLogin("session_expired");
    return;
  }

  if (!["admin", "judge_viewer"].includes(principal.role)) {
    redirectToLogin("session_expired");
    return;
  }

  // Auth passed — update state and show dashboard
  liveState.authRole = principal.role;
  window.localStorage.setItem(AUTH_ROLE_KEY, principal.role);
  document.body.classList.remove("auth-pending");

  // Render and load cases — errors here should NOT log the user out
  try {
    renderRoom();
  } catch (err) {
    console.error("[bootstrapAuthenticatedApp] renderRoom failed:", err);
  }

  try {
    await loadDemoCases();
  } catch (err) {
    console.error("[bootstrapAuthenticatedApp] loadDemoCases failed:", err);
    liveState.technicalError = `Không kết nối được backend (${err.message}).`;
    renderRoom();
  }

  await ensureRoomData(getCurrentRoom());

  const latestRun = liveState.persistedCases.find((item) => item.latest_run)?.latest_run;
  const shouldHydrateAgentRoom = getCurrentRoom() === "agents" && latestRun?.run_id;
  const shouldHydrateJudge = isJudgeViewer() && !liveState.payload && latestRun?.run_id;
  if (
    (shouldHydrateAgentRoom || shouldHydrateJudge)
    && !isPersistedRunHydrated(latestRun.run_id)
  ) {
    try {
      await loadPersistedRun(latestRun.run_id);
    } catch (err) {
      console.error("[bootstrapAuthenticatedApp] loadPersistedRun failed:", err);
    }
  }
}
