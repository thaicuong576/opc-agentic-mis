export const requestTypeLabels = {
  opportunity_acceptance_review: "Xem xét tiếp nhận cơ hội",
  contract_acceptance_review: "Xem xét tiếp nhận hợp đồng",
  partner_precheck_review: "Kiểm tra điều kiện gửi đối tác",
  contract_continuation_review: "Xem xét tiếp tục hợp đồng",
};

export const evidenceLabels = {
  supplier_confirmation: "Xác nhận từ nhà cung cấp",
  document_release_clearance: "Xác nhận giải phóng chứng từ",
  external_submission_readiness: "Xác nhận sẵn sàng nộp hồ sơ đối tác",
  contract_scan: "Bản scan hợp đồng",
  opportunity_brief: "Hồ sơ tóm tắt cơ hội",
};

export const businessStateLabels = {
  accept: "Chấp nhận",
  accept_with_condition: "Chấp nhận kèm điều kiện",
  accept_with_conditions: "Chấp nhận kèm điều kiện",
  need_more_data: "Cần bổ sung dữ liệu",
  reject_or_no_recommendation: "Từ chối hoặc chưa khuyến nghị",
  approval_pending: "Chờ Founder phê duyệt",
  pending_founder_approval: "Chờ Founder phê duyệt",
  approved_with_conditions: "Đã phê duyệt kèm điều kiện",
  rejected_by_founder: "Founder đã từ chối",
  revision_requested: "Đã yêu cầu điều chỉnh",
  not_matched: "Chưa tìm thấy dữ liệu phù hợp",
  running: "Đang phân tích",
  processing: "Đang phân tích",
  completed: "Hoàn tất",
  decision_ready: "Sẵn sàng phân tích",
  ready: "Sẵn sàng phân tích",
  needs_review: "Cần xác nhận",
  unknown: "Cần bổ sung dữ liệu",
  "": "Cần bổ sung dữ liệu",
};

export const displayCopy = {
  "Phase rollout by province cluster": "Triển khai theo từng cụm tỉnh",
  "Confirm performance bond path": "Xác nhận phương án bảo lãnh thực hiện",
  "Prepare working capital support": "Chuẩn bị phương án vốn lưu động",
  "Move opportunity to contracting": "Chuyển cơ hội sang bước chuẩn bị hợp đồng",
  "Stop continuation under the current operating model": "Dừng tiếp tục theo mô hình vận hành hiện tại",
  "Reopen only with a new execution plan": "Chỉ mở lại khi có kế hoạch thực thi mới",
  "Review customer and contract identifiers before reopening the case.": "Rà soát mã khách hàng và hợp đồng trước khi mở lại hồ sơ.",
  "The opportunity is attractive but cannot be approved as a straight-through win.": "Cơ hội có tiềm năng nhưng chưa thể phê duyệt theo luồng thẳng.",
  "The case needs financing and phased execution discipline.": "Hồ sơ cần phương án tài chính và triển khai theo từng giai đoạn.",
  "The core problem is execution capacity, not lack of financing.": "Vấn đề cốt lõi là năng lực thực thi, không phải thiếu phương án tài chính.",
  "Current at-risk delivery signals make continuation unsafe.": "Các tín hiệu giao hàng có rủi ro khiến việc tiếp tục chưa an toàn.",
};

export function safeText(value, fallback = "Chưa có dữ liệu") {
  if (value === null || value === undefined || value === "") return fallback;
  return String(value);
}

export function formatMoney(value) {
  if (value === null || value === undefined || value === "") return "N/A";
  const number = Number(value);
  if (Number.isNaN(number)) return safeText(value);
  return new Intl.NumberFormat("vi-VN").format(number) + " VND";
}

export function humanize(value) {
  return safeText(value).replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function businessStateLabel(value, fallback = "Cần bổ sung dữ liệu") {
  const key = String(value ?? "").trim().toLowerCase();
  return businessStateLabels[key] || fallback;
}

export function decisionLabel(value) {
  return businessStateLabel(value, safeText(value, "Cần bổ sung dữ liệu"));
}

export function escapeAttribute(value) {
  return safeText(value, "")
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export function firstSentence(value, fallback) {
  const text = safeText(value, fallback).trim();
  const match = text.match(/^.*?[.!?](?:\s|$)/);
  const sentence = match ? match[0].trim() : text;
  return sentence.length > 180 ? `${sentence.slice(0, 177).trim()}...` : sentence;
}

export function formatOverviewDate(value) {
  if (!value) return "Chưa cập nhật";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return safeText(value);
  return new Intl.DateTimeFormat("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(date);
}

export function confidenceLabel(value) {
  const labels = { high: "Cao", medium: "Trung bình", low: "Thấp", not_applicable: "Không áp dụng" };
  return labels[value] || safeText(value, "Chưa có");
}

export function requestTypeLabel(value) {
  if (!value) return "Chưa có";
  return requestTypeLabels[value] || humanize(value);
}

export function evidenceLabel(value) {
  return evidenceLabels[value] || humanize(value || "Chưa có");
}

export function localizedDisplayText(value) {
  const text = safeText(value, "Chưa có");
  if (displayCopy[text]) return displayCopy[text];
  if (evidenceLabels[text]) return evidenceLabels[text];
  const missingCustomer = text.match(/^Customer id (.+?) was not found\.?$/i);
  if (missingCustomer) return `Không tìm thấy khách hàng ${missingCustomer[1]}.`;
  const missingContract = text.match(/^Contract id (.+?) was not found\.?$/i);
  if (missingContract) return `Không tìm thấy hợp đồng ${missingContract[1]}.`;
  const missingOpportunity = text.match(/^Opportunity id (.+?) was not found\.?$/i);
  if (missingOpportunity) return `Không tìm thấy cơ hội ${missingOpportunity[1]}.`;
  if (text.startsWith("Collect ")) return `Bổ sung ${evidenceLabel(text.slice(8)).toLowerCase()}`;
  if (text.startsWith("Review ")) return `Rà soát ${evidenceLabel(text.slice(7)).toLowerCase()}`;
  return text.includes("_") ? humanize(text) : text;
}

// ---------------------------------------------------------------------------
// Helpers needed by approval-controller, room-context, and app.js
// ---------------------------------------------------------------------------

export function listItems(items, emptyMessage = "Không có") {
  if (!Array.isArray(items) || !items.length) return `<p>${emptyMessage}</p>`;
  return `<ul>${items.map((item) => `<li>${safeText(item)}</li>`).join("")}</ul>`;
}

export function founderGateLabel(payload) {
  const status = payload?.zone_decision_dashboard?.approval_panel?.approval_status ||
    payload?.status?.dashboard_status || "";
  const labels = {
    pending_founder_approval: "Chờ Founder phê duyệt",
    approved_with_conditions: "Đã phê duyệt có điều kiện",
    approved: "Đã phê duyệt",
    rejected: "Đã từ chối",
    revision_requested: "Yêu cầu điều chỉnh",
    not_required: "Không cần phê duyệt",
  };
  return labels[status] || businessStateLabel(status, "Cần bổ sung dữ liệu");
}

export function payloadHeadline(payload) {
  const rec = payload?.zone_decision_dashboard?.decision_summary?.primary_recommendation;
  const value = rec || payload?.status?.recommended_decision;
  return value ? decisionLabel(value) : "Chưa có khuyến nghị";
}

export function providerLabel(provider) {
  const p = provider || "";
  if (p.toLowerCase() === "openai") return "OpenAI GPT-4o";
  return p || "Local Provider";
}

export function systemTone(payload) {
  const status = payload?.status?.dashboard_status || "";
  if (["decision_ready", "approved", "approved_with_conditions"].includes(status)) return "green";
  if (["pending_founder_approval", "need_more_data"].includes(status)) return "amber";
  if (["failed", "rejected", "blocked"].includes(status)) return "red";
  return "neutral";
}

export function attachedDocuments(payload) {
  return payload?.zone_input_data?.intake_summary?.attached_documents || [];
}

export function activeRunId(events) {
  const list = Array.isArray(events) ? events : [];
  return [...list].reverse().find((item) => item.run_id)?.run_id || "";
}

// IIFE room renderers use these only at render time, after the module bootstrap.
window.businessStateLabel = businessStateLabel;
window.decisionLabel = decisionLabel;
