import { liveState } from "../state.js";
import { apiBase } from "../config.js";
import { authenticatedFetch, apiHeaders, apiErrorMessage } from "../api-client.js";
import { requireAdminAction, isAdmin } from "../auth-session.js";
import { escapeAttribute, humanize, listItems, founderGateLabel, activeRunId } from "../formatters.js";
import {
  openRevisionComposer,
  startRevisionConversation,
} from "./revision-controller.js?v=77";

function reportVersionFromLocation() {
  const query = window.location.hash.split("?")[1] || "";
  const version = Number(new URLSearchParams(query).get("report"));
  return Number.isInteger(version) && version > 0 ? version : null;
}

function persistReportVersionInLocation(version) {
  const room = window.location.hash.replace(/^#\/?/, "").split("?")[0] || "overview";
  const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
  params.set("report", String(version));
  window.history.replaceState(null, "", `#${room}?${params.toString()}`);
}

export function updateApprovalNote(value) {
  liveState.approvalNote = value;
}

export async function ensureDecisionReportHistory(caseId) {
  if (!caseId || liveState.decisionReportHistoryCaseId === caseId) return;
  if (liveState.decisionReportHistoryBusy) return;
  const caseChanged = liveState.decisionReportHistoryCaseId !== caseId;
  liveState.decisionReportHistoryBusy = true;
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(caseId)}/decision-reports`,
      { headers: apiHeaders(false) },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const body = await response.json();
    const items = Array.isArray(body.items) ? body.items : [];
    liveState.decisionReportHistory = items;
    liveState.decisionReportHistoryCaseId = caseId;
    if (caseChanged && items.length) {
      const requestedVersion = reportVersionFromLocation();
      liveState.selectedDecisionReportVersion = items.some(
        (item) => Number(item.decision_version) === requestedVersion,
      )
        ? requestedVersion
        : Number(items[0].decision_version);
    }
  } catch (error) {
    liveState.approvalError = `Không thể tải lịch sử Decision Report: ${error.message}`;
  } finally {
    liveState.decisionReportHistoryBusy = false;
    // Do not replace the Decision Report while a Founder is opening a source
    // drawer. The refreshed history is retained and appears on the next
    // deliberate render (for example, drawer close or version selection).
    if (!liveState.decisionDrawerOpen && typeof window.renderRoom === "function") window.renderRoom();
  }
}

export function selectDecisionReportVersion(version) {
  const selected = liveState.decisionReportHistory.find(
    (item) => Number(item.decision_version) === Number(version),
  );
  if (!selected) return;
  liveState.selectedDecisionReportVersion = Number(version);
  liveState.decisionDrawerOpen = "";
  persistReportVersionInLocation(version);
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function beginFounderApprovalAction(action) {
  if (!requireAdminAction() || liveState.approvalBusy) return;
  liveState.approvalActionDraft = {
    action,
    note: "",
  };
  liveState.approvalError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function cancelFounderApprovalAction() {
  liveState.approvalActionDraft = null;
  liveState.approvalError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function updateFounderApprovalActionNote(value) {
  if (!liveState.approvalActionDraft) return;
  liveState.approvalActionDraft = {
    ...liveState.approvalActionDraft,
    note: value,
  };
}

export function confirmFounderApprovalAction(requestedRunId = "") {
  const draft = liveState.approvalActionDraft;
  if (!draft) return;
  if (["request_revision", "post_approval_revision"].includes(draft.action)) {
    return startRevisionConversation({
      caseId:
        liveState.activeWorkflowCaseId
        || liveState.rawCase?.case_submission_id
        || liveState.selectedCase,
      runId:
        requestedRunId
        || liveState.selectedWorkflowRunId
        || activeRunId(liveState.events),
      message: draft.note,
      preserveApproval: draft.action === "post_approval_revision",
    });
  }
  return submitFounderApproval(draft.action, requestedRunId, draft.note);
}

export async function submitFounderApproval(action, requestedRunId = "", actionNote = null) {
  if (!requireAdminAction() || liveState.approvalBusy) return;
  const runId = requestedRunId || liveState.selectedWorkflowRunId || activeRunId(liveState.events);
  if (!runId) {
    liveState.approvalError = "Không tìm thấy Run ID để ghi quyết định.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  const note = String(
    actionNote === null
      ? liveState.approvalActionDraft?.note || liveState.approvalNote
      : actionNote
  ).trim();
  if (action === "reject" && !note) {
    liveState.approvalError = "Cần ghi lý do từ chối.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  liveState.approvalBusy = true;
  liveState.approvalError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const response = await authenticatedFetch(`${apiBase}/founder-approval`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({ run_id: runId, action, note: note || null }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const result = await response.json();
    liveState.payload = result.payload;
    liveState.approvalHistory = result.approval_history || [];
    liveState.approvalNote = "";
    liveState.approvalActionDraft = null;
    if (result.revision_composer) {
      await openRevisionComposer(result.revision_composer);
    }
    const eventsResponse = await authenticatedFetch(`${apiBase}/runs/${encodeURIComponent(runId)}/events`, {
      headers: apiHeaders(false),
    });
    if (eventsResponse.ok) liveState.events = (await eventsResponse.json()).items || liveState.events;
  } catch (error) {
    liveState.approvalError = `Không thể ghi quyết định Founder: ${error.message}`;
  } finally {
    liveState.approvalBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export function renderFounderApprovalPanel(payload) {
  const approval = payload.zone_decision_dashboard?.approval_panel || {};
  const pending = approval.approval_status === "pending_founder_approval";
  const reasonCodes = approval.approval_reason_codes || approval.approval_reason || [];
  const conditions = approval.approval_conditions || [];
  const recordedNote = approval.founder_note || liveState.approvalHistory.at(-1)?.note;
  const draft = liveState.approvalActionDraft;
  const actionFlow = draft
    ? `
        <section class="founder-action-flow" data-founder-action-flow="${escapeAttribute(draft.action)}">
          <strong>${
            draft.action === "approve_with_conditions"
              ? "Xác nhận phê duyệt có điều kiện"
              : draft.action === "reject"
                ? "Ghi lý do từ chối"
                : "Trao đổi yêu cầu điều chỉnh với Decision Agent"
          }</strong>
          ${
            draft.action === "reject"
              ? `<textarea aria-label="Lý do từ chối" placeholder="Nêu lý do để lưu cùng quyết định" oninput="window.OPCMISRoomContext().actions.updateFounderApprovalActionNote(this.value)">${escapeAttribute(draft.note)}</textarea>`
              : draft.action === "approve_with_conditions"
                ? `<p>Các điều kiện bảo vệ trong báo cáo sẽ được lưu cùng quyết định này.</p><textarea aria-label="Ghi chú phê duyệt không bắt buộc" placeholder="Ghi chú thêm (không bắt buộc)" oninput="window.OPCMISRoomContext().actions.updateFounderApprovalActionNote(this.value)">${escapeAttribute(draft.note)}</textarea>`
                : `<textarea aria-label="Mô tả yêu cầu điều chỉnh" placeholder="Ví dụ: kéo dài thanh toán thành Net 60 và mở rộng thêm Đà Nẵng" oninput="window.OPCMISRoomContext().actions.updateFounderApprovalActionNote(this.value)">${escapeAttribute(draft.note)}</textarea>`
          }
          <div class="approval-actions">
            <button class="primary-action" type="button" onclick="window.OPCMISRoomContext().actions.confirmFounderApprovalAction()" ${liveState.approvalBusy ? "disabled" : ""}>Xác nhận</button>
            <button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.cancelFounderApprovalAction()">Hủy</button>
          </div>
        </section>
      `
    : "";
  const controls = pending && isAdmin()
    ? `
        <div class="approval-actions">
          <button class="primary-action" type="button" onclick="window.OPCMISRoomContext().actions.beginFounderApprovalAction('approve_with_conditions')" ${liveState.approvalBusy ? "disabled" : ""}>Phê duyệt có điều kiện</button>
          <button class="secondary-action approval-action-danger" type="button" onclick="window.OPCMISRoomContext().actions.beginFounderApprovalAction('reject')" ${liveState.approvalBusy ? "disabled" : ""}>Từ chối</button>
          <button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.beginFounderApprovalAction('request_revision')" ${liveState.approvalBusy ? "disabled" : ""}>Yêu cầu điều chỉnh</button>
        </div>
        ${actionFlow}
      `
    : pending
      ? `<div class="rail-callout neutral">Judge Viewer có thể xem đầy đủ lý do và điều kiện, nhưng không thể ghi quyết định Founder.</div>`
      : recordedNote
        ? `<div class="rail-callout neutral"><strong>Ghi chú Founder</strong><br>${escapeAttribute(recordedNote)}</div>`
        : "";

  // Helper row renderer inline to avoid layout dependency
  const rowHelper = (label, val) => `<div class="row"><span>${label}</span><strong>${val}</strong></div>`;
  const rowsHtml = [
    ["Trạng thái", humanize(approval.approval_status || "not_required")],
    ["Yêu cầu phê duyệt", approval.requires_human_approval ? "Có" : "Không"],
    ["Run ID", activeRunId(liveState.events) || "Chưa có"],
  ].map(([lbl, val]) => rowHelper(lbl, val)).join("");

  return `
    <section class="mini-card">
      <div class="zone-summary-head">
        <h3>Founder Approval Gate</h3>
        <strong class="tag ${pending ? "warning" : "good"}">${founderGateLabel(payload)}</strong>
      </div>
      ${rowsHtml}
      <h3>Mã lý do</h3>
      ${listItems(reasonCodes, "Không có governance blocker")}
      <h3>Điều kiện đề xuất</h3>
      ${listItems(conditions, "Không có điều kiện bổ sung")}
      ${liveState.approvalError ? `<div class="rail-callout">${escapeAttribute(liveState.approvalError)}</div>` : ""}
      ${controls}
    </section>
  `;
}
