import { liveState } from "../state.js";
import { apiBase } from "../config.js";
import { authenticatedFetch, apiHeaders, apiErrorMessage } from "../api-client.js";
import { requireAdminAction } from "../auth-session.js";
import { validateIntake } from "./input-controller.js?v=72";
import { providerLabel, payloadHeadline, founderGateLabel } from "../formatters.js";
import { setCurrentRoom } from "../router.js";

export const runtimeEventNames = new Set([
  "workflow_started",
  "intake_loaded",
  "match_started",
  "package_started",
  "agent_started",
  "workflow_progress",
  "match_completed",
  "package_completed",
  "readiness_blocked",
  "agent_completed",
  "approval_triggered",
  "approval_not_required",
  "decision_card_built",
  "payload_ready",
  "workflow_finished",
  "workflow_failed",
  "evidence_gate_started",
  "entity_resolution_started",
  "entity_candidate_found",
  "entity_match_confirmed",
  "entity_resolution_blocked",
  "evidence_completeness_checked",
  "evidence_gate_blocked",
  "case_package_built",
  "finance_started",
  "finance_completed",
  "finance_blocked",
  "risk_started",
  "risk_completed",
  "risk_blocked",
  "decision_started",
  "decision_completed",
  "decision_blocked",
  "approval_gate_started",
  "decision_card_started",
  "decision_card_finalized",
  "founder_approval_recorded",
  "founder_rejection_recorded",
  "revision_requested",
  "dashboard_payload_started",
  "dashboard_payload_completed",
  "openai_call_started",
  "openai_call_completed",
  "openai_call_failed",
  "evidence_tool_started",
  "evidence_tool_completed",
  "evidence_tool_failed",
]);

const semanticToolSummaries = {
  list_submission_documents: () =>
    "Đã kiểm kê danh sách tài liệu doanh nghiệp được cấp quyền.",
  read_submission_evidence: (activity) =>
    `Đã đọc ${activity.title || "tài liệu doanh nghiệp"} và đưa vào phạm vi đối chiếu.`,
  retrieve_risk_team_pack_context: () =>
    "Đã nạp Team Pack và Finance Assessment để đối chiếu rủi ro.",
  run_risk_controls: () =>
    "Đã hoàn tất các kiểm soát rủi ro xác định.",
  retrieve_decision_context: () =>
    "Đã nạp Finance Assessment, Risk Assessment và ngữ cảnh đối tác được phép.",
  run_decision_controls: () =>
    "Đã hoàn tất tổng hợp khuyến nghị và điều kiện thực thi.",
};

export function normalizeSemanticRuntimeEvent(event) {
  const activity = event?.semantic_activity || event?.activity;
  if (!activity || typeof activity !== "object") return event;
  const match = String(activity.summary || event.summary || "").match(
    /^([a-z_]+) completed\.$/,
  );
  const formatter = match ? semanticToolSummaries[match[1]] : null;
  if (!formatter) return event;
  const summary = formatter(activity);
  const normalizedActivity = { ...activity, summary };
  return {
    ...event,
    summary,
    semantic_activity: event.semantic_activity ? normalizedActivity : event.semantic_activity,
    activity: event.activity ? normalizedActivity : event.activity,
  };
}

export function mergeRuntimeEvents(currentEvents = [], incomingEvents = []) {
  const merged = new Map();
  [...currentEvents, ...incomingEvents].forEach((rawEvent, index) => {
    const event = normalizeSemanticRuntimeEvent(rawEvent);
    if (!event || typeof event !== "object") return;
    const key = event.event_id
      || (event.run_id && event.sequence_no ? `${event.run_id}:${event.sequence_no}` : "")
      || event.span_id
      || `event:${index}:${event.timestamp || ""}`;
    if (!merged.has(key)) merged.set(key, event);
  });
  return [...merged.values()].sort((left, right) => {
    const leftSequence = Number(left.sequence_no);
    const rightSequence = Number(right.sequence_no);
    if (Number.isFinite(leftSequence) && Number.isFinite(rightSequence)) return leftSequence - rightSequence;
    return Date.parse(left.timestamp || "") - Date.parse(right.timestamp || "");
  });
}

let runtimeViewUpdateTimer = null;

function scheduleRuntimeViewUpdate() {
  if (runtimeViewUpdateTimer !== null) return;
  runtimeViewUpdateTimer = window.setTimeout(() => {
    runtimeViewUpdateTimer = null;
    window.dispatchEvent(new CustomEvent("opc:runtime-batch", {
      detail: {
        events: [...liveState.events],
        selectedRunId: liveState.selectedWorkflowRunId,
        connectionStatus: liveState.runtimeConnectionStatus,
        hasLiveEvent: liveState.runtimeHasLiveEvent,
        running: liveState.running,
      },
    }));
  }, 250);
}

export function appendRuntimeEvent(runtimeEvent) {
  const previousCount = liveState.events.length;
  liveState.events = mergeRuntimeEvents(liveState.events, [runtimeEvent]);
  liveState.runtimeLastSequence = Math.max(liveState.runtimeLastSequence || 0, Number(runtimeEvent.sequence_no) || 0);
  if (runtimeEvent.run_id) liveState.selectedWorkflowRunId = runtimeEvent.run_id;
  if (liveState.running) {
    liveState.runtimeConnectionStatus = "live";
    liveState.runtimeHasLiveEvent = true;
  }
  if (liveState.events.length !== previousCount) scheduleRuntimeViewUpdate();
}

export function parseSseBlock(block) {
  const lines = block.split(/\r?\n/);
  const eventName = lines.find((line) => line.startsWith("event:"))?.slice(6).trim() || "message";
  const data = lines
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart())
    .join("\n");
  if (!data) return null;
  return { eventName, payload: JSON.parse(data) };
}

// A proxy is allowed to normalize SSE line endings to CRLF.  Splitting only on
// "\n\n" leaves the complete stream buffered in the browser until reconnect,
// at which point it looks as though all lifecycle events arrived at once.
export function splitSseFrames(buffer) {
  const frames = [];
  let remainder = String(buffer || "");
  let boundary = remainder.match(/\r?\n\r?\n/);
  while (boundary && typeof boundary.index === "number") {
    frames.push(remainder.slice(0, boundary.index));
    remainder = remainder.slice(boundary.index + boundary[0].length);
    boundary = remainder.match(/\r?\n\r?\n/);
  }
  return { frames, remainder };
}

export function applyRuntimeStreamMessage(eventName, payload) {
  if (runtimeEventNames.has(eventName) || (payload?.run_id && payload?.sequence_no)) {
    appendRuntimeEvent(payload);
    return;
  }
  if (eventName === "run_result") {
    liveState.payload = payload.payload;
    liveState.events = mergeRuntimeEvents(liveState.events, payload.events || []);
    liveState.runtimeConnectionStatus = "replay";
    liveState.runtimeHasLiveEvent = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  if (eventName === "stream_error") {
    throw new Error(payload.user_safe_message || "Runtime stream không thể hoàn tất.");
  }
}

async function consumeRuntimeResponse(response) {
  if (!response.body) throw new Error("Runtime stream has no response body.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    const parsed = splitSseFrames(buffer);
    buffer = parsed.remainder;
    for (const frame of parsed.frames) {
      const message = parseSseBlock(frame);
      if (message) applyRuntimeStreamMessage(message.eventName, message.payload);
    }
    if (done) break;
  }
}

function waitForRuntimePoll() {
  return new Promise((resolve) => window.setTimeout(resolve, 350));
}

async function mirrorPersistedRuntimeEvents(runId, signal) {
  // This is not synthetic progress: it reads the same persisted lifecycle
  // events by sequence. It keeps the console live when a proxy buffers a POST
  // SSE response body even though its headers have already reached the browser.
  while (!signal.aborted && liveState.running) {
    try {
      const response = await authenticatedFetch(
        `${apiBase}/runs/${encodeURIComponent(runId)}/events?after_sequence=${liveState.runtimeLastSequence || 0}`,
        { headers: apiHeaders(false), signal },
      );
      if (response.ok) {
        const data = await response.json();
        (data.items || []).forEach(appendRuntimeEvent);
      }
    } catch (error) {
      if (signal.aborted) return;
      // A run is created inside the worker, so the first read can legitimately
      // precede persistence. The primary stream remains the source of errors.
    }
    await waitForRuntimePoll();
  }
}

async function followPersistedRun(runId, signal) {
  while (!signal.aborted && liveState.running) {
    await mirrorPersistedRuntimeEventsOnce(runId, signal);
    try {
      const response = await authenticatedFetch(`${apiBase}/runs/${encodeURIComponent(runId)}`, {
        headers: apiHeaders(false),
        signal,
      });
      if (response.ok) {
        const data = await response.json();
        liveState.events = mergeRuntimeEvents(liveState.events, data.events || []);
        if (data.payload) {
          liveState.payload = data.payload;
          await refreshCompletedCaseProjection(
            data.case_id || data.payload?.meta?.case_id || liveState.activeWorkflowCaseId,
            data.payload,
          );
          liveState.runtimeConnectionStatus = "replay";
          liveState.runtimeHasLiveEvent = false;
          if (typeof window.renderRoom === "function") window.renderRoom();
          return;
        }
        if (data.run_status === "failed") {
          throw new Error("OpenAI không thể hoàn tất một bước phân tích. Xem event lỗi để biết mã an toàn.");
        }
      }
    } catch (error) {
      if (signal.aborted) return;
      if (error?.message?.startsWith("OpenAI không thể")) throw error;
    }
    await waitForRuntimePoll();
  }
}

async function mirrorPersistedRuntimeEventsOnce(runId, signal) {
  try {
    const response = await authenticatedFetch(
      `${apiBase}/runs/${encodeURIComponent(runId)}/events?after_sequence=${liveState.runtimeLastSequence || 0}`,
      { headers: apiHeaders(false), signal },
    );
    if (!response.ok) return;
    const data = await response.json();
    (data.items || []).forEach(appendRuntimeEvent);
  } catch (error) {
    if (signal.aborted) return;
  }
}

async function reconnectRuntimeStream(runId) {
  if (!runId) throw new Error("Missing run ID for reconnect.");
  liveState.runtimeConnectionStatus = "reconnecting";
  if (typeof window.renderRoom === "function") window.renderRoom();
  const response = await authenticatedFetch(
    `${apiBase}/runs/${encodeURIComponent(runId)}/stream?after_sequence=${liveState.runtimeLastSequence || 0}`,
    { headers: apiHeaders(false) },
  );
  if (!response.ok) throw new Error(await apiErrorMessage(response));
  await consumeRuntimeResponse(response);
  await loadPersistedRun(runId, { preserveConnectionStatus: true });
  liveState.runtimeConnectionStatus = "replay";
  liveState.runtimeHasLiveEvent = false;
}

export async function runCaseWithPostStream(requestBody, endpoint = `${apiBase}/run-case/stream`) {
  const controller = new AbortController();
  liveState.streamController = controller;
  liveState.runtimeConnectionStatus = "connecting";
  liveState.runtimeHasLiveEvent = false;
  let persistedEventMirror = null;
  try {
    const requestOptions = {
      method: "POST",
      headers: apiHeaders(Boolean(requestBody)),
      signal: controller.signal,
    };
    if (requestBody) requestOptions.body = JSON.stringify(requestBody);
    const response = await authenticatedFetch(endpoint, requestOptions);
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    if (!response.body && requestBody) return runCaseWithPostFallback(requestBody);
    const announcedRunId = response.headers.get("x-run-id");
    if (announcedRunId) {
      liveState.selectedWorkflowRunId = announcedRunId;
      persistedEventMirror = mirrorPersistedRuntimeEvents(announcedRunId, controller.signal);
      if (typeof window.renderRoom === "function") window.renderRoom();
    }

    try {
      await consumeRuntimeResponse(response);
    } catch (error) {
      const runId = liveState.selectedWorkflowRunId || liveState.events.at(-1)?.run_id;
      if (!runId || controller.signal.aborted) throw error;
      await reconnectRuntimeStream(runId);
    }
    if (!liveState.payload) {
      const runId = liveState.selectedWorkflowRunId || liveState.events.at(-1)?.run_id;
      if (runId) await reconnectRuntimeStream(runId);
      else throw new Error("Runtime stream kết thúc trước khi có DashboardPayload.");
    }
  } finally {
    controller.abort();
    if (persistedEventMirror) await persistedEventMirror.catch(() => {});
    if (liveState.streamController === controller) liveState.streamController = null;
  }
}

export async function runCaseWithPostFallback(requestBody) {
  const response = await authenticatedFetch(`${apiBase}/run-case`, {
    method: "POST",
    headers: apiHeaders(true),
    body: JSON.stringify(requestBody),
  });
  if (!response.ok) throw new Error(await apiErrorMessage(response));
  const data = await response.json();
  liveState.payload = data.payload;
  liveState.events = mergeRuntimeEvents(liveState.events, data.events || []);
  liveState.runtimeConnectionStatus = "replay";
  liveState.runtimeHasLiveEvent = false;
}

export async function runConfirmedRawCase(caseId) {
  const controller = new AbortController();
  liveState.streamController = controller;
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(caseId)}/run`, {
      method: "POST",
      headers: apiHeaders(false),
      signal: controller.signal,
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const started = await response.json();
    liveState.selectedWorkflowRunId = started.run_id;
    liveState.activeWorkflowCaseId = started.case_id || caseId;
    if (typeof window.renderRoom === "function") window.renderRoom();
    await followPersistedRun(started.run_id, controller.signal);
  } finally {
    controller.abort();
    if (liveState.streamController === controller) liveState.streamController = null;
  }
}

async function refreshCompletedCaseProjection(caseId, payload) {
  // The live run is authoritative for the visible decision. Refresh its case
  // summary and report history before allowing a room transition to Overview.
  // Without this, a V2 result could be persisted correctly but the UI would
  // select a cached V1 report until a browser refresh.
  if (!caseId) return;
  try {
    const [casesResponse, reportsResponse] = await Promise.all([
      authenticatedFetch(`${apiBase}/cases`, { headers: apiHeaders(false) }),
      payload?.zone_decision_dashboard?.decision_report
        ? authenticatedFetch(
          `${apiBase}/cases/${encodeURIComponent(caseId)}/decision-reports`,
          { headers: apiHeaders(false) },
        )
        : Promise.resolve(null),
    ]);
    if (casesResponse?.ok) {
      const body = await casesResponse.json();
      liveState.persistedCases = Array.isArray(body.items) ? body.items : liveState.persistedCases;
    }
    if (reportsResponse?.ok) {
      const body = await reportsResponse.json();
      const items = Array.isArray(body.items) ? body.items : [];
      liveState.decisionReportHistory = items;
      liveState.decisionReportHistoryCaseId = caseId;
      const decisionVersion = Number(payload?.zone_decision_dashboard?.decision_report?.decision_version);
      liveState.selectedDecisionReportVersion = items.some(
        (item) => Number(item.decision_version) === decisionVersion,
      )
        ? decisionVersion
        : Number(items[0]?.decision_version) || null;
    }
  } catch (_error) {
    // A history refresh improves the immediate view but never invalidates a
    // completed, persisted workflow result already received from the backend.
  }
}

export async function runConfirmedRevisionStream(caseId, revisionId) {
  if (!caseId || !revisionId) throw new Error("Thiếu case hoặc revision cần chạy.");
  const controller = new AbortController();
  liveState.streamController = controller;
  liveState.running = true;
  liveState.technicalError = "";
  // A revision is a new immutable evaluation of this dossier. Do not let the
  // previous Decision Report or intake draft win the room header while its
  // durable run is being created.
  liveState.payload = null;
  liveState.events = [];
  liveState.selectedWorkflowNode = "all";
  liveState.selectedWorkflowRunId = "";
  liveState.workflowRuns = [];
  liveState.runtimeLastSequence = 0;
  liveState.runtimeConnectionStatus = "connecting";
  liveState.runtimeHasLiveEvent = false;
  liveState.runtimeAutoScroll = true;
  liveState.selectedCase = caseId;
  liveState.selectedOverviewKey = caseId;
  liveState.activeWorkflowCaseId = caseId;
  liveState.decisionReportHistory = [];
  liveState.decisionReportHistoryCaseId = "";
  liveState.selectedDecisionReportVersion = null;
  liveState.decisionDrawerOpen = "";
  setCurrentRoom("agents");
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    // Use the durable asynchronous run contract rather than relying on a
    // POST-SSE response. Some production proxies buffer a POST stream until
    // completion; the run endpoint exposes its ID immediately, then this
    // function renders the same persisted events the backend writes.
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(caseId)}/revisions/${encodeURIComponent(revisionId)}/run`,
      {
        method: "POST",
        headers: apiHeaders(false),
        signal: controller.signal,
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const started = await response.json();
    liveState.selectedWorkflowRunId = started.run_id;
    liveState.selectedCase = caseId;
    liveState.selectedOverviewKey = caseId;
    liveState.activeWorkflowCaseId = caseId;
    if (typeof window.renderRoom === "function") window.renderRoom();
    await followPersistedRun(started.run_id, controller.signal);
  } finally {
    controller.abort();
    if (liveState.streamController === controller) liveState.streamController = null;
    liveState.running = false;
    liveState.runtimeConnectionStatus = liveState.payload ? "replay" : "disconnected";
    liveState.runtimeHasLiveEvent = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export function buildRunCaseRequestFromMode() {
  if (liveState.inputMode === "raw") {
    if (!liveState.rawCase || !liveState.rawConfirmedIntake) {
      throw new Error("Cần xác nhận intake trước khi chạy agent workflow.");
    }
    return {
      body: null,
      streamMode: "raw",
      caseLabel: liveState.rawCase.case_title,
      rawCaseId: liveState.rawCase.case_submission_id,
    };
  }
  if (liveState.inputMode === "preset") {
    if (!liveState.selectedCase) throw new Error("Chưa chọn case mẫu.");
    return { body: { case_id: liveState.selectedCase }, streamMode: "get", caseLabel: liveState.selectedCase };
  }
  const source = liveState.inputMode === "manual" ? liveState.manualIntakeDraft : liveState.uploadedIntake;
  const validation = validateIntake(source);
  if (!validation.valid) throw new Error(validation.error);
  return {
    body: { intake: validation.intake },
    streamMode: "post",
    caseLabel: validation.intake.case_id,
  };
}

export async function runSelectedCase() {
  if (!requireAdminAction()) return;
  let runConfig;
  try {
    runConfig = buildRunCaseRequestFromMode();
  } catch (error) {
    liveState.inputError = error.message;
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  if (liveState.eventSource) {
    liveState.eventSource.close();
    liveState.eventSource = null;
  }
  if (liveState.streamController) {
    liveState.streamController.abort();
    liveState.streamController = null;
  }
  liveState.running = true;
  liveState.technicalError = "";
  liveState.inputError = "";
  liveState.payload = null;
  liveState.events = [];
  liveState.selectedWorkflowNode = "all";
  liveState.selectedWorkflowRunId = "";
  liveState.workflowRuns = [];
  liveState.runtimeLastSequence = 0;
  liveState.runtimeConnectionStatus = "connecting";
  liveState.runtimeHasLiveEvent = false;
  liveState.runtimeAutoScroll = true;
  const liveCaseId = runConfig.rawCaseId || runConfig.body?.intake?.case_id || liveState.selectedCase;
  if (liveCaseId) {
    liveState.selectedCase = liveCaseId;
    liveState.selectedOverviewKey = liveCaseId;
    liveState.activeWorkflowCaseId = liveCaseId;
    liveState.decisionReportHistory = [];
    liveState.decisionReportHistoryCaseId = "";
    liveState.selectedDecisionReportVersion = null;
    liveState.decisionDrawerOpen = "";
  }
  // Enter the console before the request opens. The five-node pipeline then
  // reflects only lifecycle events arriving from the backend stream.
  setCurrentRoom("agents");
  if (typeof window.renderCaseControls === "function") window.renderCaseControls();
  if (typeof window.renderRoom === "function") window.renderRoom();

  if (runConfig.streamMode === "get" && window.EventSource && !liveState.accessControlEnabled) {
    const streamUrl = `${apiBase}/run-case/stream?case_id=${encodeURIComponent(liveState.selectedCase)}`;
    const source = new EventSource(streamUrl);
    liveState.eventSource = source;
    liveState.runtimeConnectionStatus = "connecting";
    runtimeEventNames.forEach((eventName) => {
      source.addEventListener(eventName, (event) => {
        appendRuntimeEvent(JSON.parse(event.data));
      });
    });
    source.addEventListener("run_result", (event) => {
      const data = JSON.parse(event.data);
      liveState.payload = data.payload;
      liveState.events = mergeRuntimeEvents(liveState.events, data.events || []);
      liveState.running = false;
      liveState.runtimeConnectionStatus = "replay";
      liveState.runtimeHasLiveEvent = false;
      source.close();
      if (liveState.eventSource === source) liveState.eventSource = null;
      if (typeof window.renderCaseControls === "function") window.renderCaseControls();
      if (typeof window.renderRoom === "function") window.renderRoom();
    });
    source.onerror = async () => {
      source.close();
      if (liveState.eventSource === source) liveState.eventSource = null;
      if (liveState.payload) return;
      liveState.runtimeConnectionStatus = "reconnecting";
      try {
        await runCaseWithPostFallback(runConfig.body);
      } catch (error) {
        liveState.technicalError = `Lỗi kỹ thuật khi chạy case: ${error.message}`;
      } finally {
        liveState.running = false;
        if (!liveState.payload) liveState.runtimeConnectionStatus = "disconnected";
        if (typeof window.renderCaseControls === "function") window.renderCaseControls();
        if (typeof window.renderRoom === "function") window.renderRoom();
      }
    };
    return;
  }

  try {
    if (runConfig.streamMode === "raw") await runConfirmedRawCase(runConfig.rawCaseId);
    else if (runConfig.streamMode === "post") await runCaseWithPostStream(runConfig.body);
    else await runCaseWithPostFallback(runConfig.body);
  } catch (error) {
    liveState.technicalError = `Lỗi kỹ thuật khi chạy case: ${error.message}`;
  } finally {
    liveState.running = false;
    if (liveState.payload) liveState.runtimeConnectionStatus = "replay";
    else if (liveState.runtimeConnectionStatus !== "reconnecting") liveState.runtimeConnectionStatus = "disconnected";
    if (typeof window.renderCaseControls === "function") window.renderCaseControls();
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function loadPersistedRun(runId, options = {}) {
  const generation = ++liveState.runLoadGeneration;
  // A replay selection supersedes any dossier hydration started beforehand.
  ++liveState.caseLoadGeneration;
  const isCurrent = () => generation === liveState.runLoadGeneration;
  liveState.technicalError = "";
  try {
    const response = await authenticatedFetch(`${apiBase}/runs/${encodeURIComponent(runId)}`, {
      headers: apiHeaders(false),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const data = await response.json();
    if (!isCurrent()) return null;
    liveState.payload = data.payload;
    liveState.events = mergeRuntimeEvents([], data.events || []);
    liveState.selectedWorkflowRunId = runId;
    liveState.runtimeLastSequence = Math.max(0, ...liveState.events.map((event) => Number(event.sequence_no) || 0));
    liveState.runtimeHasLiveEvent = false;
    if (!options.preserveConnectionStatus) liveState.runtimeConnectionStatus = "replay";
    const matchingCase = liveState.persistedCases.find((item) => item.latest_run?.run_id === runId);
    if (matchingCase) {
      const caseId = matchingCase.case_submission_id || matchingCase.case_id || data.case_id;
      liveState.selectedCase = caseId || liveState.selectedCase;
      liveState.activeWorkflowCaseId = caseId || liveState.activeWorkflowCaseId;
      liveState.selectedOverviewKey = runId;
    }
    if (typeof window.renderRoom === "function") window.renderRoom();
  } catch (error) {
    if (!isCurrent()) return null;
    liveState.technicalError = `Không thể đọc run đã lưu: ${error.message}`;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export function isPersistedRunHydrated(runId) {
  return Boolean(
    runId
    && liveState.selectedWorkflowRunId === runId
    && liveState.payload
  );
}

export async function loadDemoCases() {
  try {
    const healthResponse = await authenticatedFetch(`${apiBase}/health`, { headers: apiHeaders(false) });
    if (!healthResponse.ok) throw new Error(`GET /health ${healthResponse.status}`);
    const health = await healthResponse.json();
    liveState.accessControlEnabled = Boolean(health.access_control_enabled);
    liveState.provider = health.provider || "";
    liveState.providerModel = health.model || "";
    liveState.demoMode = false;
    liveState.providerReady = Boolean(health.provider_ready);
    liveState.providerMessage = health.provider_message
      || `Không đọc được trạng thái provider ${liveState.provider || "runtime"}.`;
    
    liveState.cases = [];
    liveState.selectedCase = liveState.activeWorkflowCaseId || liveState.rawCase?.case_submission_id || liveState.selectedCase;

    const casesResponse = await authenticatedFetch(`${apiBase}/cases`, { headers: apiHeaders(false) });
    if (!casesResponse.ok) throw new Error(`GET /cases ${casesResponse.status}`);
    liveState.persistedCases = (await casesResponse.json()).items || [];
    // The overview only needs the compact case index above.  Loading the first
    // dossier here made every Dashboard visit wait for documents, extraction
    // preview, security review, and complete run history of an unrelated case.
    // Hydration is deliberately deferred until Founder opens Input Data or
    // Agent Workflow for a specific case.
    const sidebarWorkbook = document.querySelector("#sidebar-workbook");
    if (sidebarWorkbook) {
      sidebarWorkbook.textContent = health.workbook_path?.split(/[\\/]/).pop() || "MISTalent2026_OPC_v3.xlsx";
    }
  } catch (error) {
    liveState.technicalError = `Không kết nối được backend demo (${error.message}). Mở bằng uvicorn để chạy live.`;
  }
  if (typeof window.renderCaseControls === "function") window.renderCaseControls();
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function renderRuntimeLog(events) {
  const filtered = events.filter((item) => {
    if (liveState.runtimeEventFilter === "all") return true;
    if (liveState.runtimeEventFilter === "openai") return item.openai_used || item.event_type?.startsWith("openai_");
    if (liveState.runtimeEventFilter === "tool") return (item.tool_calls || []).length || item.event_type?.includes("tool");
    if (liveState.runtimeEventFilter === "gate") return item.stage?.includes("gate") || item.event_type?.includes("gate") || item.event_type?.includes("approval");
    return !item.event_type?.includes("started") || ["finance_started", "risk_started", "decision_started"].includes(item.event_type);
  });
  if (!filtered.length) return `<p style="margin:0;color:var(--muted)">Chưa có runtime event phù hợp bộ lọc.</p>`;
  return `
    <div class="runtime-log">
      ${filtered
        .map(
          (item) => `
            <div class="runtime-event">
              <strong>${item.label}<em class="${item.openai_used ? "tag good" : "tag"}">${item.openai_used ? providerLabel() : item.status}</em></strong>
              <span>${item.stage} · ${item.event_type}</span>
              <p>${item.summary}</p>
            </div>
          `
        )
        .join("")}
    </div>
  `;
}
