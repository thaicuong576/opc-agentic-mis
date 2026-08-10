const SIDEBAR_COLLAPSED_KEY = "opc_mis_sidebar_collapsed";
const SIDEBAR_WIDTH_KEY = "opc_mis_sidebar_width";
const DEFAULT_WIDTH = 288;
const MIN_WIDTH = 240;
const MAX_WIDTH = 420;
const DESKTOP_BREAKPOINT = 1181;

function clampWidth(value) {
  const viewportLimit = Math.max(MIN_WIDTH, Math.floor(window.innerWidth * 0.42));
  return Math.min(Math.max(Number(value) || DEFAULT_WIDTH, MIN_WIDTH), Math.min(MAX_WIDTH, viewportLimit));
}

function readCollapsedPreference() {
  return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true";
}

function readWidthPreference() {
  return clampWidth(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
}

function applySidebarState(workspace, toggle, resizeHandle, { collapsed, width }) {
  const desktop = window.innerWidth >= DESKTOP_BREAKPOINT;
  const effectiveCollapsed = desktop && collapsed;
  workspace.style.setProperty("--sidebar-width", `${width}px`);
  workspace.classList.toggle("is-sidebar-collapsed", effectiveCollapsed);
  toggle.setAttribute("aria-expanded", String(!effectiveCollapsed));
  toggle.setAttribute("aria-label", effectiveCollapsed ? "Mở sidebar" : "Thu gọn sidebar");
  toggle.querySelector("span").textContent = effectiveCollapsed ? "›" : "‹";
  resizeHandle.setAttribute("aria-valuenow", String(Math.round(width)));
}

export function initializeSidebarControls() {
  const workspace = document.querySelector(".workspace");
  const toggle = document.querySelector("#sidebar-toggle");
  const resizeHandle = document.querySelector("#sidebar-resize-handle");
  if (!workspace || !toggle || !resizeHandle || workspace.dataset.sidebarReady === "true") return;
  workspace.dataset.sidebarReady = "true";

  let collapsed = readCollapsedPreference();
  let width = readWidthPreference();
  let resizing = false;

  const render = () => applySidebarState(workspace, toggle, resizeHandle, { collapsed, width });
  const saveWidth = () => window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(Math.round(width)));

  toggle.addEventListener("click", () => {
    collapsed = !collapsed;
    window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(collapsed));
    render();
  });

  resizeHandle.addEventListener("pointerdown", (event) => {
    if (window.innerWidth < DESKTOP_BREAKPOINT || collapsed) return;
    resizing = true;
    workspace.classList.add("is-sidebar-resizing");
    resizeHandle.setPointerCapture(event.pointerId);
    event.preventDefault();
  });

  resizeHandle.addEventListener("pointermove", (event) => {
    if (!resizing) return;
    width = clampWidth(event.clientX);
    render();
  });

  const stopResize = (event) => {
    if (!resizing) return;
    resizing = false;
    workspace.classList.remove("is-sidebar-resizing");
    if (resizeHandle.hasPointerCapture(event.pointerId)) resizeHandle.releasePointerCapture(event.pointerId);
    saveWidth();
  };
  resizeHandle.addEventListener("pointerup", stopResize);
  resizeHandle.addEventListener("pointercancel", stopResize);

  resizeHandle.addEventListener("keydown", (event) => {
    if (window.innerWidth < DESKTOP_BREAKPOINT || collapsed) return;
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    if (event.key === "ArrowLeft") width = clampWidth(width - 16);
    if (event.key === "ArrowRight") width = clampWidth(width + 16);
    if (event.key === "Home") width = MIN_WIDTH;
    if (event.key === "End") width = clampWidth(MAX_WIDTH);
    saveWidth();
    render();
  });

  resizeHandle.addEventListener("dblclick", () => {
    width = clampWidth(DEFAULT_WIDTH);
    saveWidth();
    render();
  });

  window.addEventListener("resize", render, { passive: true });
  render();
}
