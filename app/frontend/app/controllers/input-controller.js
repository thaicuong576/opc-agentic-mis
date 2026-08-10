import { liveState } from "../state.js";
import { apiBase } from "../config.js";
import { authenticatedFetch, apiHeaders, apiErrorMessage } from "../api-client.js";
import { requireAdminAction, isJudgeViewer } from "../auth-session.js";
import { safeText, escapeAttribute, formatMoney, requestTypeLabel, evidenceLabel } from "../formatters.js";

// Helper functions for rendering
export function renderSelectOptions(options, selected) {
  return options
    .map(([value, label]) => `<option value="${value}" ${value === selected ? "selected" : ""}>${label}</option>`)
    .join("");
}

export function conflictCandidateValue(candidate) {
  if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) {
    return candidate.value ?? candidate.label ?? candidate.text ?? "";
  }
  return candidate;
}

function formatConflictValue(field, candidate) {
  const value = conflictCandidateValue(candidate);
  if (field === "estimated_contract_value") return formatMoney(value);
  return safeText(value, "Chưa xác định");
}

export function conflictEvidenceSources(conflict, documents = []) {
  const candidateIds = (conflict.values || [])
    .flatMap((candidate) => candidate && typeof candidate === "object" ? [candidate.evidence_id, ...(candidate.evidence_ids || [])] : [])
    .filter(Boolean);
  const evidenceIds = [...new Set([...(conflict.evidence_ids || []), ...candidateIds])];
  return evidenceIds.map((evidenceId) => {
    const document = documents.find((item) => (item.blocks || []).some((block) => block.evidence_id === evidenceId));
    return { evidenceId, filename: document?.filename || "Tài liệu nguồn" };
  });
}

export function unresolvedRawConflicts(conflicts = [], correctionReasons = {}) {
  return conflicts.filter((conflict) => (
    conflict.requires_resolution !== false
    && !correctionReasons[conflict.field]
  ));
}

export function normalizeIntake(intake) {
  if (!intake || typeof intake !== "object" || Array.isArray(intake)) return null;
  const documents = Array.isArray(intake.attached_documents)
    ? intake.attached_documents
    : safeText(intake.attached_documents, "").split(",");
  const normalized = {
    case_id: safeText(intake.case_id, "").trim(),
    request_type: safeText(intake.request_type, "").trim(),
    requested_action: safeText(intake.requested_action, "").trim(),
    submission_channel: safeText(intake.submission_channel, "").trim(),
    attached_documents: documents.map((item) => safeText(item, "").trim()).filter(Boolean),
  };
  [
    "customer_id", "contract_id", "opportunity_id", "operator_note", "case_title",
    "customer_name", "tax_code", "contact_information", "opportunity_description",
    "location_scope", "expected_start_date", "payment_terms", "financing_requirements",
  ].forEach((field) => {
    const value = safeText(intake[field], "").trim();
    if (value) normalized[field] = value;
  });
  if (intake.estimated_contract_value !== null && intake.estimated_contract_value !== undefined && intake.estimated_contract_value !== "") {
    normalized.estimated_contract_value = Number(intake.estimated_contract_value);
  }
  ["performance_bond_required", "lc_required"].forEach((field) => {
    if (typeof intake[field] === "boolean") normalized[field] = intake[field];
  });
  return normalized;
}

export function validateIntake(intake) {
  const normalized = normalizeIntake(intake);
  if (!normalized) return { valid: false, error: "Intake phải là một JSON object.", intake: null };
  const requiredLabels = {
    case_id: "case_id",
    request_type: "request_type",
    requested_action: "requested_action",
    customer_id: "customer_id",
    submission_channel: "submission_channel",
  };
  const missing = Object.entries(requiredLabels)
    .filter(([field]) => !normalized[field])
    .map(([, label]) => label);
  if (missing.length) {
    return { valid: false, error: `Thiếu field bắt buộc: ${missing.join(", ")}.`, intake: normalized };
  }
  if (!normalized.contract_id && !normalized.opportunity_id) {
    return { valid: false, error: "Cần nhập contract_id hoặc opportunity_id.", intake: normalized };
  }
  return { valid: true, error: "", intake: normalized };
}

export function currentInputValidation() {
  if (liveState.inputMode === "raw") {
    return liveState.rawConfirmedIntake
      ? { valid: true, error: "" }
      : { valid: false, error: "Cần tạo hồ sơ, chuẩn hóa và xác nhận intake trước khi chạy." };
  }
  if (liveState.inputMode === "preset") {
    return liveState.selectedCase
      ? { valid: true, error: "" }
      : { valid: false, error: "Chưa chọn case mẫu." };
  }
  if (liveState.inputMode === "manual") return validateIntake(liveState.manualIntakeDraft);
  if (liveState.uploadError) return { valid: false, error: liveState.uploadError };
  if (!liveState.uploadedIntake) return { valid: false, error: "Chưa chọn file intake JSON." };
  return validateIntake(liveState.uploadedIntake);
}

export function setInputMode(mode) {
  if (!requireAdminAction()) return;
  if (!["raw", "preset", "manual", "upload"].includes(mode) || liveState.running) return;
  liveState.inputMode = mode;
  liveState.inputError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function updateManualIntakeField(field, value) {
  liveState.manualIntakeDraft[field] = value;
  liveState.inputError = "";
  syncInputRunButton();
}

export function syncInputRunButton() {
  const validation = currentInputValidation();
  const button = document.querySelector("#run-case-button");
  if (button) button.disabled = liveState.running || !validation.valid;
  const message = document.querySelector("#input-validation-message");
  if (message) {
    message.textContent = validation.valid ? "Intake đã đủ dữ liệu để chạy." : validation.error;
    message.className = `input-validation-message${validation.valid ? " valid" : ""}`;
  }
}

export function updateRawCaseField(field, value) {
  liveState.rawCaseDraft[field] = value;
  liveState.rawError = "";
  
  // Dynamically update the validation state in UI to avoid losing input focus
  const hasTitle = !!(liveState.rawCaseDraft.case_title && liveState.rawCaseDraft.case_title.trim());
  const hasDocuments = liveState.rawDocumentFiles.length > 0;
  const valid = hasTitle && hasDocuments;
  const btn = document.querySelector(".raw-actions button.primary-action");
  if (btn) btn.disabled = !valid || liveState.rawBusy;
  const msg = document.querySelector(".raw-actions .input-validation-message");
  if (msg) {
    msg.textContent = liveState.rawError || (valid
      ? `${liveState.rawDocumentFiles.length} tài liệu sẵn sàng tải lên.`
      : hasTitle ? "Chọn ít nhất một tài liệu hồ sơ." : "Điền tên hồ sơ và chọn tài liệu.");
    msg.className = `input-validation-message${valid ? " valid" : ""}`;
  }
}

export function updateRawDraftField(field, value) {
  if (!liveState.rawDraft) return;
  const previous = liveState.rawDraft.normalized_intake[field];
  liveState.rawDraft.normalized_intake[field] =
    field === "attached_documents"
      ? value.split(",").map((item) => item.trim()).filter(Boolean)
      : value;
  if (previous !== liveState.rawDraft.normalized_intake[field]) {
    liveState.rawCorrectionReasons[field] = "Founder corrected the normalized extraction to match the original dossier.";
    void refreshRawReadiness();
  }
  liveState.rawError = "";
}

export function attachRawOpportunityScopeEvidence(evidenceId) {
  attachRawDraftEvidence("opportunity_description", evidenceId, "Operator attached existing case evidence to the reviewed opportunity scope.");
}

export function attachRawDraftEvidence(field, evidenceId, reason = "Operator attached existing case evidence to the reviewed field.") {
  if (!liveState.rawDraft || !evidenceId) return;
  const knownReferences = new Set((liveState.rawDocuments || []).flatMap((document) =>
    (document.blocks || []).map((block) => block.evidence_id).filter(Boolean),
  ));
  if (!knownReferences.has(evidenceId)) {
    liveState.rawError = "Bằng chứng được chọn không thuộc hồ sơ hiện tại.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  if (!field) return;
  liveState.rawDraft.evidence_map = { ...(liveState.rawDraft.evidence_map || {}), [field]: [evidenceId] };
  liveState.rawCorrectionReasons[field] = reason;
  void refreshRawReadiness();
  liveState.rawError = "";
}

export function acceptRawConflict(field) {
  const conflict = (liveState.rawDraft?.conflicting_fields || []).find((item) => item.field === field);
  if (!conflict) return;
  liveState.rawCorrectionReasons[field] = "Operator reviewed conflicting evidence and accepted the displayed normalized value.";
  void refreshRawReadiness();
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function openConflictDetail(field) {
  liveState.activeConflictField = field;
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function closeConflictDetail() {
  liveState.activeConflictField = null;
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export async function resolveConflict(field, resolutionType, selectedValue, reason, evidenceIds) {
  if (!requireAdminAction()) return;
  if (!liveState.rawCase) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/intake/conflicts/resolve`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({
        field,
        resolution_type: resolutionType,
        selected_value: selectedValue,
        reason,
        evidence_ids: evidenceIds || [],
      }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const payload = await response.json();
    liveState.rawDraft = payload.draft;
    if (resolutionType !== "request_documents") {
      liveState.rawCorrectionReasons[field] = reason;
    }
    liveState.activeConflictField = null;
  } catch (error) {
    liveState.rawError = `Không thể lưu kết quả xử lý mâu thuẫn: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function refreshRawReadiness() {
  if (!liveState.rawCase || !liveState.rawDraft) return;
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/readiness`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({
        intake: normalizeIntake(liveState.rawDraft.normalized_intake),
        correction_reasons: liveState.rawCorrectionReasons,
        evidence_map: liveState.rawDraft.evidence_map || {},
      }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawDraft.readiness = await response.json();
    if (typeof window.renderRoom === "function") window.renderRoom();
  } catch (error) {
    liveState.rawError = `Không thể cập nhật mức độ sẵn sàng: ${error.message}`;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export function resetRawFlow() {
  if (liveState.rawBusy || liveState.running) return;
  liveState.rawCase = null;
  liveState.rawDocuments = [];
  liveState.rawDocumentFiles = [];
  liveState.rawExtractionPreview = null;
  liveState.rawSecurityReview = null;
  liveState.rawDraft = null;
  liveState.rawCorrectionReasons = {};
  liveState.rawConfirmedIntake = null;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export async function loadPersistedCase(caseId) {
  if (!caseId) return null;
  const generation = ++liveState.caseLoadGeneration;
  ++liveState.runLoadGeneration;
  const isCurrent = () => generation === liveState.caseLoadGeneration;
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(caseId)}`, {
      headers: apiHeaders(false),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const data = await response.json();
    if (!isCurrent()) return null;
    liveState.inputMode = "raw";
    liveState.selectedCase = caseId;
    liveState.selectedOverviewKey = caseId;
    liveState.activeWorkflowCaseId = caseId;
    liveState.payload = null;
    liveState.events = [];
    liveState.rawCase = data.case;
    liveState.rawDocuments = data.documents || [];
    liveState.rawDocumentFiles = [];
    liveState.rawExtractionPreview = null;
    liveState.rawSecurityReview = null;
    liveState.rawDraft = data.latest_draft || null;
    liveState.rawCorrectionReasons = {};
    // A confirmation applies only to the exact draft it confirmed. An older
    // confirmation must not unlock a newer re-normalized draft after reload.
    liveState.rawConfirmedIntake = data.confirmed_intake?.draft_id === data.latest_draft?.draft_id
      ? data.confirmed_intake
      : null;
    liveState.rawIntakeWorkflow = data.intake_workflow || null;
    if (liveState.rawIntakeWorkflow?.requires_renormalization) {
      // Keep the persisted prior draft/revision in backend history, but do not
      // present it as the working copy for newly supplemented documents.
      liveState.rawDraft = null;
      liveState.rawConfirmedIntake = null;
    }
    liveState.workflowRuns = data.runs || [];
    liveState.selectedWorkflowRunId = data.runs?.[0]?.run_id || "";
    await loadDefaultExtractionPreview(caseId);
    if (!isCurrent()) return null;
    // Rehydrate only an already-persisted review. Opening a case must not
    // silently invoke Qwen or create a lifecycle/audit event for either role.
    await loadSecurityReview({ suppressNotStarted: true, existingOnly: true, expectedCaseId: caseId });
    if (!isCurrent()) return null;
    if (data.revision_conversation) {
      const { restoreRevisionConversation } = await import("./revision-controller.js?v=77");
      restoreRevisionConversation(data.revision_conversation);
    } else if (data.revision_candidate) {
      const { openUploadRevisionCandidate } = await import("./revision-controller.js?v=77");
      await openUploadRevisionCandidate({
        ...(data.confirmed_intake || {}),
        revision_candidate: data.revision_candidate,
      });
    } else if (data.revision_composer) {
      const { openRevisionComposer } = await import("./revision-controller.js?v=77");
      await openRevisionComposer(data.revision_composer);
    }
    return data;
  } catch (error) {
    if (!isCurrent()) return null;
    liveState.rawError = `Không thể tải lại hồ sơ đã lưu: ${error.message}`;
    return null;
  } finally {
    if (!isCurrent()) return null;
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function createRawCase() {
  if (!requireAdminAction()) return;
  const caseTitle = liveState.rawCaseDraft.case_title?.trim();
  if (!caseTitle || !liveState.rawDocumentFiles.length) {
    liveState.rawError = "Điền tên hồ sơ và chọn ít nhất một tài liệu.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const response = await authenticatedFetch(`${apiBase}/cases`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({ case_title: caseTitle }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawCase = await response.json();
    liveState.selectedCase = liveState.rawCase.case_submission_id;
    liveState.selectedOverviewKey = liveState.rawCase.case_submission_id;
    liveState.activeWorkflowCaseId = "";
    await uploadSelectedRawDocuments();
  } catch (error) {
    liveState.rawError = liveState.rawCase
      ? `Đã tạo hồ sơ nhưng không thể tải tài liệu: ${error.message}`
      : `Không thể tạo hồ sơ: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export function handleRawDocumentFiles(event) {
  liveState.rawDocumentFiles = Array.from(event.target.files || []);
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
}

async function uploadSelectedRawDocuments() {
  for (const file of liveState.rawDocumentFiles) {
    const form = new FormData();
    form.append("file", file);
    form.append("uploaded_by", "operator");
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/documents`, {
      method: "POST",
      headers: apiHeaders(false),
      body: form
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawDocuments.push(await response.json());
    liveState.rawSecurityReview = null;
  }
  if (liveState.rawDocumentFiles.length) {
    liveState.rawDraft = null;
    liveState.rawConfirmedIntake = null;
    liveState.rawCase = {
      ...liveState.rawCase,
      current_status: "documents_uploaded",
    };
    liveState.rawIntakeWorkflow = {
      ...(liveState.rawIntakeWorkflow || {}),
      resume_available: Boolean(liveState.rawIntakeWorkflow?.resume_available),
      supplement_received: true,
      requires_renormalization: true,
      resume_from: "evidence_gate",
    };
  }
  liveState.rawDocumentFiles = [];
  await loadDefaultExtractionPreview();
  window.OPCMISRooms?.input?.dispatch?.("switchScreen", 2);
}

export async function uploadRawDocuments() {
  if (!requireAdminAction()) return;
  if (!liveState.rawCase || !liveState.rawDocumentFiles.length) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    await uploadSelectedRawDocuments();
  } catch (error) {
    liveState.rawError = `Không thể tải tài liệu: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

async function loadExtractionPreview(documentId, expectedCaseId = liveState.rawCase?.case_submission_id) {
  if (!expectedCaseId || !documentId) return null;
  const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(expectedCaseId)}/documents/${encodeURIComponent(documentId)}/extraction`, {
    headers: apiHeaders(false)
  });
  if (!response.ok) {
    throw new Error(await apiErrorMessage(response));
  }
  const preview = await response.json();
  if (liveState.rawCase?.case_submission_id !== expectedCaseId) return null;
  liveState.rawExtractionPreview = preview;
  return liveState.rawExtractionPreview;
}

async function loadDefaultExtractionPreview(expectedCaseId = liveState.rawCase?.case_submission_id) {
  if (liveState.rawExtractionPreview || !expectedCaseId || liveState.rawCase?.case_submission_id !== expectedCaseId) return;
  const first = liveState.rawDocuments.find((document) => ["extracted", "completed"].includes(String(document.extraction_status || document.status || "").toLowerCase()));
  if (!first) return;
  try {
    await loadExtractionPreview(first.document_id, expectedCaseId);
  } catch (error) {
    liveState.rawError = `Không thể tải nội dung trích xuất: ${error.message}`;
  }
}

export async function openRawExtraction(documentId) {
  try {
    await loadExtractionPreview(documentId);
  } catch (error) {
    liveState.rawError = `Không thể tải nội dung trích xuất: ${error.message}`;
  }
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export async function openOriginalDocument(documentId) {
  if (!liveState.rawCase || !documentId) return;
  const viewer = window.open("", "_blank");
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/documents/${encodeURIComponent(documentId)}/original`,
      { headers: apiHeaders(false) },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const objectUrl = URL.createObjectURL(await response.blob());
    if (viewer) {
      viewer.location.replace(objectUrl);
    } else {
      window.open(objectUrl, "_blank", "noopener,noreferrer");
    }
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
  } catch (error) {
    viewer?.close();
    liveState.rawError = `Không thể mở tài liệu gốc: ${error.message}`;
    window.renderRoom?.();
  }
}

export async function retryRawDocumentExtraction(documentId) {
  if (!requireAdminAction() || !liveState.rawCase || !documentId) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/documents/${encodeURIComponent(documentId)}/retry-extraction`,
      { method: "POST", headers: apiHeaders(false) },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const updated = await response.json();
    liveState.rawDocuments = liveState.rawDocuments.map((document) => (
      document.document_id === documentId ? updated : document
    ));
    liveState.rawExtractionPreview = null;
    liveState.rawSecurityReview = null;
    liveState.rawDraft = null;
    liveState.rawConfirmedIntake = null;
    liveState.rawCorrectionReasons = {};
    await loadExtractionPreview(documentId);
  } catch (error) {
    liveState.rawError = `Không thể trích xuất lại tài liệu: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function loadSecurityReview({ suppressNotStarted = false, existingOnly = false, expectedCaseId = liveState.rawCase?.case_submission_id } = {}) {
  if (!expectedCaseId || liveState.rawCase?.case_submission_id !== expectedCaseId) return null;
  liveState.rawBusy = true;
  liveState.rawError = "";
  window.renderRoom?.();
  try {
    const reviewUrl = `${apiBase}/cases/${encodeURIComponent(expectedCaseId)}/security-review${existingOnly ? "?existing_only=true" : ""}`;
    const response = await authenticatedFetch(reviewUrl, {
      headers: apiHeaders(false),
    });
    if (response.status === 404 && suppressNotStarted) {
      if (liveState.rawCase?.case_submission_id !== expectedCaseId) return null;
      liveState.rawSecurityReview = null;
      return null;
    }
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const review = await response.json();
    if (liveState.rawCase?.case_submission_id !== expectedCaseId) return null;
    liveState.rawSecurityReview = review;
    return liveState.rawSecurityReview;
  } catch (error) {
    if (liveState.rawCase?.case_submission_id !== expectedCaseId) return null;
    liveState.rawError = `Không thể kiểm tra bản an toàn: ${error.message}`;
    return null;
  } finally {
    if (liveState.rawCase?.case_submission_id !== expectedCaseId) return null;
    liveState.rawBusy = false;
    window.renderRoom?.();
  }
}

export async function confirmSecurityReview() {
  if (!requireAdminAction() || !liveState.rawCase) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const review = liveState.rawSecurityReview || await loadSecurityReview();
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/security-review/confirm`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({
        redaction_version_id: review.redaction_version_id,
        manual_full_review_complete: review?.detection_summary?.qwen_status === "unavailable",
      }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawSecurityReview = await response.json();
  } catch (error) {
    liveState.rawError = `Không thể xác nhận bản an toàn: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function addManualSecurityRedaction(documentId, evidenceId) {
  if (!requireAdminAction() || !liveState.rawCase) return;
  const suffix = `${documentId}-${evidenceId}`.replace(/[^A-Za-z0-9_-]/g, "_");
  const start = Number(document.getElementById(`security-redaction-start-${suffix}`)?.value);
  const end = Number(document.getElementById(`security-redaction-end-${suffix}`)?.value);
  const classification = document.getElementById(`security-redaction-class-${suffix}`)?.value || "restricted";
  const suggestedField = document.getElementById(`security-redaction-field-${suffix}`)?.value || null;
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start) {
    liveState.rawError = "Nhập vị trí bắt đầu/kết thúc hợp lệ cho vùng cần che.";
    window.renderRoom?.();
    return;
  }
  liveState.rawBusy = true;
  liveState.rawError = "";
  window.renderRoom?.();
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/security-review/redactions`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({ document_id: documentId, evidence_id: evidenceId, start, end, classification, suggested_field: suggestedField }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawSecurityReview = await response.json();
  } catch (error) {
    liveState.rawError = `Không thể che bổ sung: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    window.renderRoom?.();
  }
}

export async function previewPhraseRedaction(value) {
  if (!requireAdminAction() || !liveState.rawCase) return;
  const phrase = String(value || "").trim();
  if (phrase.length < 2) {
    liveState.rawError = "Nhập cụm cần che gồm ít nhất 2 ký tự.";
    window.renderRoom?.();
    return;
  }
  liveState.rawBusy = true;
  liveState.rawError = "";
  liveState.rawPhraseRedactionPreview = null;
  window.renderRoom?.();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/security-review/redaction-previews`,
      {
        method: "POST",
        headers: apiHeaders(true),
        body: JSON.stringify({ text: phrase }),
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawPhraseRedactionPreview = await response.json();
  } catch (error) {
    liveState.rawError = `Không thể xem trước vùng cần che: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    window.renderRoom?.();
  }
}

export async function applyPhraseRedaction(previewId, redactionVersionId) {
  if (!requireAdminAction() || !liveState.rawCase || !previewId || !redactionVersionId) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  window.renderRoom?.();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/security-review/redactions/by-text`,
      {
        method: "POST",
        headers: apiHeaders(true),
        body: JSON.stringify({
          preview_id: previewId,
          redaction_version_id: redactionVersionId,
        }),
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawSecurityReview = await response.json();
    liveState.rawPhraseRedactionPreview = null;
  } catch (error) {
    liveState.rawError = `Không thể che bổ sung: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    window.renderRoom?.();
  }
}

export async function deferSecurityReview() {
  if (!requireAdminAction() || !liveState.rawCase || !liveState.rawSecurityReview) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  window.renderRoom?.();
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/security-review/defer`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({ redaction_version_id: liveState.rawSecurityReview.redaction_version_id }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawSecurityReview = await response.json();
  } catch (error) {
    liveState.rawError = `Không thể lưu trạng thái rà soát: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    window.renderRoom?.();
  }
}

export async function normalizeRawCase() {
  if (!requireAdminAction()) return;
  if (!liveState.rawCase) return;
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    if (!liveState.rawSecurityReview) await loadSecurityReview();
    if (liveState.rawSecurityReview?.status !== "confirmed") {
      liveState.rawError = "Xác nhận Founder Security Review trước khi chuẩn hóa bằng OpenAI.";
      return;
    }
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/normalize`, {
      method: "POST",
      headers: apiHeaders(false)
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const data = await response.json();
    liveState.rawDraft = data.draft;
    liveState.rawConfirmedIntake = null;
    liveState.rawIntakeWorkflow = {
      ...(liveState.rawIntakeWorkflow || {}),
      requires_renormalization: false,
      supplement_received: true,
    };
    // The normalized draft is the explicit handoff from extraction/security
    // review to human confirmation. Move the visible step immediately rather
    // than leaving the user on the completed extraction screen.
    window.OPCMISRooms?.input?.dispatch?.("switchScreen", 3);
  } catch (error) {
    if (String(error.message || "").includes("Security Review")) {
      await loadSecurityReview({ suppressNotStarted: true });
      window.OPCMISRooms?.input?.dispatch?.("switchScreen", 2);
    }
    liveState.rawError = `Không thể chuẩn hóa hồ sơ: ${error.message}`;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function confirmRawIntake() {
  if (!requireAdminAction()) return;
  if (!liveState.rawCase || !liveState.rawDraft) return;
  const unresolvedConflicts = unresolvedRawConflicts(
    liveState.rawDraft.conflicting_fields || [],
    liveState.rawCorrectionReasons,
  );
  if (unresolvedConflicts.length) {
    liveState.rawError = `Cần xử lý ${unresolvedConflicts.length} xung đột dữ liệu trước khi xác nhận intake.`;
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  const readiness = liveState.rawDraft.readiness;
  if (!readiness?.can_start_analysis) {
    liveState.rawError = "Hồ sơ chưa đạt điều kiện sẵn sàng. Hãy xử lý các điều kiện được backend đánh dấu.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  liveState.rawBusy = true;
  liveState.rawError = "";
  if (typeof window.renderRoom === "function") window.renderRoom();
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(liveState.rawCase.case_submission_id)}/confirm-intake`, {
      method: "POST",
      headers: apiHeaders(true),
      body: JSON.stringify({ intake: normalizeIntake(liveState.rawDraft.normalized_intake), confirmed_by: "founder", correction_reasons: liveState.rawCorrectionReasons, evidence_map: liveState.rawDraft.evidence_map || {} }),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    liveState.rawConfirmedIntake = await response.json();
    if (liveState.rawConfirmedIntake.revision_candidate) {
      const { openUploadRevisionCandidate } = await import("./revision-controller.js?v=77");
      await openUploadRevisionCandidate(liveState.rawConfirmedIntake);
    }
    return liveState.rawConfirmedIntake;
  } catch (error) {
    liveState.rawError = `Không thể xác nhận intake: ${error.message}`;
    return null;
  } finally {
    liveState.rawBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function handleIntakeFile(event) {
  const file = event.target.files?.[0];
  liveState.uploadedIntake = null;
  liveState.uploadFileName = file?.name || "";
  liveState.uploadError = "";
  liveState.inputError = "";
  if (!file) {
    liveState.uploadError = "Chưa chọn file intake JSON.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  if (!file.name.toLowerCase().endsWith(".json")) {
    liveState.uploadError = "Chỉ hỗ trợ file .json ở phiên bản hiện tại.";
    if (typeof window.renderRoom === "function") window.renderRoom();
    return;
  }
  try {
    const parsed = JSON.parse(await file.text());
    const candidate = parsed?.intake && typeof parsed.intake === "object" ? parsed.intake : parsed;
    const validation = validateIntake(candidate);
    if (!validation.valid) throw new Error(validation.error);
    liveState.uploadedIntake = validation.intake;
  } catch (error) {
    liveState.uploadError = `File intake không hợp lệ: ${error.message}`;
  }
  if (typeof window.renderRoom === "function") window.renderRoom();
}

// Markup generation methods
export function renderInputModeSwitcher() {
  const modes = [
    ["raw", "Tài liệu hồ sơ"],
  ];
  if (liveState.demoMode || liveState.devMode) {
    modes.push(["manual", "Nhập intake"]);
    modes.push(["upload", "Tải file"]);
    modes.push(["preset", "Hồ sơ mẫu"]);
  }
  if (!modes.some(([m]) => m === liveState.inputMode)) {
    liveState.inputMode = "raw";
  }
  return `
    <div class="input-mode-switcher" id="input-mode-switcher" role="tablist" aria-label="Nguồn dữ liệu đầu vào">
      ${modes
        .map(
          ([mode, label]) => `
            <button
              class="input-mode-button${liveState.inputMode === mode ? " active" : ""}"
              type="button"
              role="tab"
              aria-selected="${liveState.inputMode === mode}"
              data-input-mode="${mode}"
              onclick="window.OPCMISRoomContext().actions.setInputMode('${mode}')"
            >${label}</button>
          `
        )
        .join("")}
    </div>
  `;
}

export function renderPresetCaseControls() {
  const options = liveState.cases
    .map(
      (item) =>
        `<option value="${item.case_id}" ${item.case_id === liveState.selectedCase ? "selected" : ""}>${item.recommended_demo_order}. ${item.label}</option>`
    )
    .join("");
  return `
    <div class="preset-controls" data-input-panel="preset">
      <select class="case-select" id="case-selector" aria-label="Chọn case mẫu" onchange="liveState.selectedCase = this.value; window.OPCMISRoomContext().actions.syncInputRunButton ? window.OPCMISRoomContext().actions.syncInputRunButton() : null">
        ${options || `<option value="decision_ready">decision_ready</option>`}
      </select>
      <button class="primary-action" id="run-case-button" type="button" onclick="window.OPCMISRoomContext().actions.runCase()" ${liveState.running ? "disabled" : ""}>
        ${liveState.running ? "Đang chạy..." : "Chạy hồ sơ mẫu"}
      </button>
    </div>
  `;
}

export function renderManualIntakeControls() {
  const draft = liveState.manualIntakeDraft;
  return `
    <div data-input-panel="manual">
      <div class="manual-intake-grid">
        <div class="intake-field">
          <label for="manual-case-id">Mã hồ sơ *</label>
          <input id="manual-case-id" value="${escapeAttribute(draft.case_id)}" placeholder="CASE-NEW-001" oninput="window.OPCMISRoomContext().actions.updateManualIntakeField('case_id', this.value)" />
        </div>
        <div class="intake-field">
          <label for="manual-request-type">Loại yêu cầu *</label>
          <select id="manual-request-type" onchange="window.OPCMISRoomContext().actions.updateManualIntakeField('request_type', this.value)">
            ${renderSelectOptions(
              [
                ["contract_acceptance_review", "Xem xét tiếp nhận hợp đồng"],
                ["opportunity_acceptance_review", "Xem xét tiếp nhận cơ hội"],
                ["partner_precheck_review", "Kiểm tra điều kiện gửi đối tác"],
                ["contract_continuation_review", "Xem xét tiếp tục hợp đồng"],
              ],
              draft.request_type
            )}
          </select>
        </div>
        <div class="intake-field">
          <label for="manual-requested-action">Hành động cần xem xét *</label>
          <select id="manual-requested-action" onchange="window.OPCMISRoomContext().actions.updateManualIntakeField('requested_action', this.value)">
            ${renderSelectOptions(
              [
                ["decide_accept_or_conditional_accept", "Quyết định nhận hoặc nhận có điều kiện"],
                ["decide_go_to_contracting", "Quyết định chuyển sang hợp đồng"],
                ["decide_external_precheck_or_hold", "Quyết định gửi đối tác hoặc giữ hồ sơ"],
                ["decide_continue_or_stop", "Quyết định tiếp tục hoặc dừng"],
              ],
              draft.requested_action
            )}
          </select>
        </div>
        <div class="intake-field">
          <label for="manual-customer-id">Mã khách hàng *</label>
          <input id="manual-customer-id" value="${escapeAttribute(draft.customer_id)}" placeholder="CUS-005" oninput="window.OPCMISRoomContext().actions.updateManualIntakeField('customer_id', this.value)" />
        </div>
        <div class="intake-field">
          <label for="manual-contract-id">Mã hợp đồng</label>
          <input id="manual-contract-id" value="${escapeAttribute(draft.contract_id)}" placeholder="CON-004" oninput="window.OPCMISRoomContext().actions.updateManualIntakeField('contract_id', this.value)" />
        </div>
        <div class="intake-field">
          <label for="manual-opportunity-id">Mã cơ hội</label>
          <input id="manual-opportunity-id" value="${escapeAttribute(draft.opportunity_id)}" placeholder="OPP-001" oninput="window.OPCMISRoomContext().actions.updateManualIntakeField('opportunity_id', this.value)" />
        </div>
        <div class="intake-field">
          <label for="manual-submission-channel">Kênh tiếp nhận *</label>
          <select id="manual-submission-channel" onchange="window.OPCMISRoomContext().actions.updateManualIntakeField('submission_channel', this.value)">
            ${renderSelectOptions(
              [
                ["operator_form", "Founder nhập trực tiếp"],
                ["internal_dashboard", "Dashboard nội bộ"],
                ["email_intake", "Hồ sơ nhận qua email"],
              ],
              draft.submission_channel
            )}
          </select>
        </div>
        <div class="intake-field wide">
          <label for="manual-documents">Tài liệu đính kèm</label>
          <input id="manual-documents" value="${escapeAttribute(draft.attached_documents)}" placeholder="phu_luc_hop_dong.pdf, de_nghi_danh_gia.docx" oninput="window.OPCMISRoomContext().actions.updateManualIntakeField('attached_documents', this.value)" />
        </div>
        <div class="intake-field wide">
          <label for="manual-operator-note">Ghi chú hồ sơ</label>
          <textarea id="manual-operator-note" placeholder="Ghi chú ngắn cho hồ sơ" oninput="window.OPCMISRoomContext().actions.updateManualIntakeField('operator_note', this.value)">${escapeAttribute(draft.operator_note)}</textarea>
        </div>
      </div>
      <div class="input-run-row">
        <p class="input-validation-message" id="input-validation-message" aria-live="polite">
          Hồ sơ đã đủ dữ liệu để chạy.
        </p>
        <button class="primary-action" id="run-case-button" type="button" onclick="window.OPCMISRoomContext().actions.runCase()">
          Chạy hồ sơ
        </button>
      </div>
    </div>
  `;
}

export function renderFileUploadControls() {
  const validation = liveState.uploadedIntake
    ? validateIntake(liveState.uploadedIntake)
    : { valid: false, error: liveState.uploadError || "Chưa chọn file hồ sơ JSON." };
  return `
    <div data-input-panel="upload">
      <div class="upload-controls">
        <div class="upload-dropzone">
          <strong>Tải file hồ sơ JSON</strong>
          <p>File cần có đầy đủ thông tin hồ sơ và ít nhất mã hợp đồng hoặc mã cơ hội.</p>
          <input class="upload-file-input" id="intake-file-input" type="file" accept=".json,application/json" onchange="window.OPCMISRoomContext().actions.handleIntakeFile(event)" />
        </div>
        <div class="upload-preview">
          <strong>${liveState.uploadFileName ? escapeAttribute(liveState.uploadFileName) : "Xem trước hồ sơ"}</strong>
          ${uploadPreviewRows(liveState.uploadedIntake)}
        </div>
      </div>
      <div class="input-run-row">
        <p class="input-validation-message${validation.valid ? " valid" : ""}" id="input-validation-message" aria-live="polite">
          ${liveState.inputError || (validation.valid ? "File JSON hợp lệ và sẵn sàng chạy." : validation.error)}
        </p>
        <button class="primary-action" id="run-case-button" type="button" onclick="window.OPCMISRoomContext().actions.runCase()" ${liveState.running || !validation.valid ? "disabled" : ""}>
          ${liveState.running ? "Đang chạy..." : "Chạy hồ sơ"}
        </button>
      </div>
    </div>
  `;
}

function uploadPreviewRows(intake) {
  if (!intake) return `<p>Chưa có file hợp lệ để preview.</p>`;
  return `
    <div class="upload-preview-list">
      <div><span>Hồ sơ</span><strong>${escapeAttribute(intake.case_id)}</strong></div>
      <div><span>Loại yêu cầu</span><strong>${escapeAttribute(requestTypeLabel(intake.request_type))}</strong></div>
      <div><span>Khách hàng</span><strong>${escapeAttribute(intake.customer_id)}</strong></div>
      <div><span>Đối tượng</span><strong>${escapeAttribute(intake.contract_id || intake.opportunity_id)}</strong></div>
      <div><span>Tài liệu</span><strong>${intake.attached_documents?.length || 0}</strong></div>
    </div>
  `;
}

export function renderReadOnlyCaseBrowser() {
  const cases = liveState.persistedCases || [];
  return `
    <div data-input-panel="case-history">
      <div class="raw-actions">
        <div>
          <strong>Kho hồ sơ đã lưu</strong>
          <p class="input-validation-message valid">Chọn một run để xem DashboardPayload, agent workflow và runtime events trên dashboard chính.</p>
        </div>
        <span class="read-only-note">Judge Viewer · Chỉ xem</span>
      </div>
      <div class="raw-document-list">
        ${cases.length
          ? cases.map((item) => `
              <div class="raw-document-item">
                <span><strong>${escapeAttribute(item.case_title)}</strong><br>${item.current_status}</span>
                ${item.latest_run
                  ? `<button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.loadPersistedRun('${item.latest_run.run_id}')">Xem quyết định</button>`
                  : `<span>Chưa có run</span>`}
              </div>
            `).join("")
          : `<p>Chưa có run đã lưu. Admin cần chạy ít nhất một hồ sơ trước khi bàn giao chế độ xem.</p>`}
      </div>
    </div>
  `;
}

export function rawFlowSteps() {
  const created = Boolean(liveState.rawCase);
  const normalized = Boolean(liveState.rawDraft);
  const confirmed = Boolean(liveState.rawConfirmedIntake);
  return `
    <div class="raw-flow-steps" aria-label="Quy trình chuẩn hóa hồ sơ">
      <div class="raw-flow-step ${created ? "done" : "active"}">1. Tạo case & tải tài liệu</div>
      <div class="raw-flow-step ${normalized ? "done" : created ? "active" : ""}">2. OpenAI tạo intake draft</div>
      <div class="raw-flow-step ${confirmed ? "done" : normalized ? "active" : ""}">3. Kiểm tra & xác nhận</div>
    </div>
  `;
}

export function renderRawCaseCreate() {
  const draft = liveState.rawCaseDraft;
  const hasTitle = !!(draft.case_title && draft.case_title.trim());
  const hasDocuments = liveState.rawDocumentFiles.length > 0;
  const valid = hasTitle && hasDocuments;
  return `
    <div class="manual-intake-grid">
      <div class="intake-field wide">
        <label for="raw-case-title">Tên hồ sơ *</label>
        <input id="raw-case-title" value="${escapeAttribute(draft.case_title)}" oninput="window.OPCMISRoomContext().actions.updateRawCaseField('case_title', this.value)" placeholder="Ví dụ: Cơ hội hỗ trợ vận hành định kỳ" />
      </div>
      <div class="intake-field wide raw-case-document-picker">
        <span class="raw-case-document-label">Tài liệu hồ sơ *</span>
        <label class="raw-case-document-trigger" for="raw-case-documents">
          <span class="secondary-action">Chọn tài liệu</span>
          <span>${hasDocuments ? `${liveState.rawDocumentFiles.length} tài liệu đã chọn` : "Chưa chọn tài liệu"}</span>
          <input id="raw-case-documents" type="file" multiple hidden accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.json,application/pdf,text/csv,application/csv,text/plain,text/markdown,application/json,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onchange="window.OPCMISRoomContext().actions.handleRawDocumentFiles(event)" />
        </label>
        <small>Chọn toàn bộ hồ sơ liên quan. OpenAI sẽ đọc từng file và tạo intake draft để bạn kiểm tra.</small>
        ${hasDocuments ? `<div class="raw-document-selection"><span>${liveState.rawDocumentFiles.map((file) => escapeAttribute(file.name)).join(" · ")}</span></div>` : ""}
      </div>
    </div>
    <div class="raw-actions">
      <p class="input-validation-message${valid ? " valid" : ""}">${liveState.rawError || (valid ? `${liveState.rawDocumentFiles.length} tài liệu sẵn sàng tải lên.` : hasTitle ? "Chọn ít nhất một tài liệu hồ sơ." : "Điền tên hồ sơ và chọn tài liệu.")}</p>
      <button class="primary-action" type="button" onclick="window.OPCMISRoomContext().actions.createRawCase()" ${!valid || liveState.rawBusy ? "disabled" : ""}>${liveState.rawBusy ? "Đang tạo và tải lên..." : "Tạo hồ sơ và tải lên"}</button>
    </div>
  `;
}

export function renderRawDocumentStage() {
  const documents = liveState.rawDocuments;
  return `
    <div class="upload-controls">
      <div class="upload-dropzone">
        <strong>Tải tài liệu gốc</strong>
        <p>Chọn thêm tài liệu nếu hồ sơ chưa đầy đủ. OpenAI sẽ tự đọc nội dung từng file.</p>
        <input class="upload-file-input" type="file" multiple accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.json,application/pdf,text/csv,application/csv,text/plain,text/markdown,application/json,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onchange="window.OPCMISRoomContext().actions.handleRawDocumentFiles(event)" />
        <div class="raw-document-toolbar">
          <button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.uploadRawDocuments()" ${!liveState.rawDocumentFiles.length || liveState.rawBusy ? "disabled" : ""}>Tải ${liveState.rawDocumentFiles.length || ""} file</button>
        </div>
      </div>
      <div class="upload-preview">
        <strong>${escapeAttribute(liveState.rawCase.case_title)}</strong>
        <p>Mã hồ sơ: ${liveState.rawCase.case_submission_id}</p>
        <div class="raw-document-list">
          ${documents.length
            ? documents.map((item) => `<div class="raw-document-item"><span>${escapeAttribute(item.filename)}<br><small>${item.extractor || "extractor"} · ${(item.blocks || []).length} evidence block</small></span><button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.openRawExtraction('${item.document_id}')">${item.extraction_status}</button></div>`).join("")
            : `<p>Chưa có tài liệu. Tải ít nhất một file trước khi chuẩn hóa.</p>`}
        </div>
      </div>
    </div>
    ${liveState.rawExtractionPreview ? renderRawExtractionPreview() : ""}
    <div class="raw-actions">
      <p class="input-validation-message${documents.length ? " valid" : ""}">${liveState.rawError || (documents.length ? `${documents.length} tài liệu đã sẵn sàng cho OpenAI.` : "Chưa có tài liệu để bóc tách.")}</p>
      <button class="primary-action" type="button" onclick="window.OPCMISRoomContext().actions.normalizeRawCase()" ${!documents.length || liveState.rawBusy ? "disabled" : ""}>${liveState.rawBusy ? "OpenAI đang tổng hợp thông tin từ nội dung đã trích xuất..." : "CHUẨN HÓA THÔNG TIN"}</button>
    </div>
  `;
}

export function renderRawExtractionPreview() {
  const preview = liveState.rawExtractionPreview;
  return `
    <div class="raw-evidence-summary">
      <strong>Nội dung đã trích xuất · ${preview.extractor}</strong>
      <p>${preview.blocks.length} evidence block · ${preview.warnings.length} cảnh báo</p>
      ${preview.blocks.map((block) => `<div class="runtime-event"><strong>${block.evidence_id}</strong><span>${Object.entries(block.source_location || {}).filter(([, value]) => value !== null).map(([key, value]) => `${key}: ${value}`).join(" · ")}</span><p>${escapeAttribute(block.masked_preview || block.content || "")}</p></div>`).join("")}
    </div>
  `;
}

export function renderRawDraftReview() {
  const draft = liveState.rawDraft;
  const intake = draft.normalized_intake;
  const missing = draft.missing_fields || [];
  const evidenceRows = Object.entries(draft.evidence_map || {});
  const documents = liveState.rawDocuments || [];
  const readiness = draft.readiness || { can_start_analysis: false, missing_fields: [] };
  const conflicts = draft.conflicting_fields || [];
  const unresolvedConflicts = unresolvedRawConflicts(conflicts, liveState.rawCorrectionReasons);
  const conflictLabels = {
    payment_terms: "Điều khoản thanh toán",
    location_scope: "Phạm vi địa lý",
  };
  return `
    <div class="manual-intake-grid">
      ${[
        ["case_id", "Mã hồ sơ *"],
        ["request_type", "Loại yêu cầu *"],
        ["requested_action", "Hành động cần xem xét *"],
        ["case_title", "Tên hồ sơ"],
        ["customer_name", "Tên khách hàng *"],
        ["tax_code", "Mã số thuế"],
        ["customer_id", "Customer ID nội bộ (nếu có evidence)"],
        ["contract_id", "Contract ID"],
        ["opportunity_id", "Opportunity ID"],
        ["opportunity_description", "Phạm vi cơ hội *"],
        ["estimated_contract_value", "Giá trị ước tính"],
        ["location_scope", "Phạm vi địa lý"],
        ["payment_terms", "Điều khoản thanh toán"],
        ["submission_channel", "Kênh tiếp nhận *"],
      ].map(([field, label]) => `<div class="intake-field"><label>${label}</label><input value="${escapeAttribute(intake[field] || "")}" oninput="window.OPCMISRoomContext().actions.updateRawDraftField('${field}', this.value)" /></div>`).join("")}
      <div class="intake-field wide">
        <label>Tài liệu đính kèm</label>
        <input value="${escapeAttribute((intake.attached_documents || []).join(", "))}" oninput="window.OPCMISRoomContext().actions.updateRawDraftField('attached_documents', this.value)" />
      </div>
      <div class="intake-field wide">
        <label>Ghi chú Operator</label>
        <textarea oninput="window.OPCMISRoomContext().actions.updateRawDraftField('operator_note', this.value)">${intake.operator_note || ""}</textarea>
      </div>
    </div>
    ${conflicts.length ? `
      <div class="raw-conflict-review">
        <strong>Xung đột dữ liệu cần người phụ trách xác nhận</strong>
        <p>Đối chiếu các giá trị từ tài liệu nguồn. Bạn có thể sửa field phía trên, hoặc chấp nhận giá trị OpenAI đang hiển thị.</p>
        <div class="raw-conflict-list">
          ${conflicts.map((conflict) => {
            const requiresResolution = conflict.requires_resolution !== false;
            const resolved = !requiresResolution || Boolean(liveState.rawCorrectionReasons[conflict.field]);
            const sources = conflictEvidenceSources(conflict, documents);
            const values = (conflict.values || []).map((candidate) => {
              const evidenceId = candidate && typeof candidate === "object" ? candidate.evidence_id : "";
              return `<li><strong>${escapeAttribute(formatConflictValue(conflict.field, candidate))}</strong>${evidenceId ? `<small>${escapeAttribute(evidenceId)}</small>` : ""}</li>`;
            }).join("");
            const recommendedValue = conflict.recommended_value ?? intake[conflict.field];
            const recommendation = conflict.recommendation || `Giữ ${formatConflictValue(conflict.field, recommendedValue)} làm giá trị chuẩn hóa nếu đây là khác biệt về phạm vi; chỉnh lại field nếu hai nguồn thực sự mâu thuẫn.`;
            return `<div class="raw-conflict-item${resolved ? " resolved" : ""}">
              <div class="raw-conflict-item__evidence">
                <div class="raw-conflict-item__title"><strong>${escapeAttribute(conflictLabels[conflict.field] || conflict.field)}</strong><span>${requiresResolution ? (resolved ? "Đã xử lý" : "Cần xác nhận") : "Không chặn xác nhận"}</span></div>
                ${values ? `<ul>${values}</ul>` : ""}
                ${sources.length ? `<div class="raw-conflict-item__sources"><b>Nguồn đối chiếu</b>${sources.map((source) => `<span title="${escapeAttribute(source.evidenceId)}">${escapeAttribute(source.filename)}</span>`).join("")}</div>` : ""}
              </div>
              <div class="raw-conflict-item__analysis">
                <div><b>Vì sao có chênh lệch</b><p>${escapeAttribute(conflict.note || "Các tài liệu nguồn đang mô tả field này theo giá trị hoặc phạm vi khác nhau.")}</p></div>
                <div class="raw-conflict-item__recommendation"><b>Giá trị OpenAI đề xuất</b><strong>${escapeAttribute(formatConflictValue(conflict.field, recommendedValue))}</strong><p>${escapeAttribute(recommendation)}</p></div>
                ${requiresResolution ? `<button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.acceptRawConflict('${conflict.field}')" ${resolved || liveState.rawBusy ? "disabled" : ""}>${resolved ? "Đã chấp nhận" : "Chấp nhận đề xuất"}</button>` : `<span class="raw-conflict-item__nonblocking">Thông tin tham khảo · không cần thao tác</span>`}
              </div>
            </div>`;
          }).join("")}
        </div>
      </div>
    ` : ""}
    <div class="raw-evidence-summary">
      <strong>Evidence map</strong><br>
      ${evidenceRows.length ? evidenceRows.map(([field, sources]) => `${field} ← ${(sources || []).join(", ")}`).join("<br>") : "OpenAI chưa gắn được nguồn bằng chứng."}
      ${missing.length ? `<br><strong>Trường cần kiểm tra:</strong> ${missing.join(", ")}` : `<br><strong>Không còn trường bắt buộc bị thiếu.</strong>`}
    </div>
    <div class="raw-actions">
      <button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.normalizeRawCase()" ${liveState.rawBusy ? "disabled" : ""}>Bóc tách lại</button>
      <p class="input-validation-message${readiness.can_start_analysis && !unresolvedConflicts.length ? " valid" : ""}">${liveState.rawError || (unresolvedConflicts.length ? `Còn ${unresolvedConflicts.length} xung đột cần xử lý trước khi xác nhận.` : readiness.can_start_analysis ? "Hồ sơ sẵn sàng. Người phụ trách cần xác nhận trước khi chạy agent." : "Backend đang đánh giá mức độ sẵn sàng của hồ sơ.")}</p>
      <button class="primary-action" type="button" onclick="window.OPCMISRoomContext().actions.confirmRawIntake()" ${liveState.rawBusy || !readiness.can_start_analysis || unresolvedConflicts.length ? "disabled" : ""}>Xác nhận intake</button>
    </div>
  `;
}

export function renderRawConfirmedStage() {
  const intake = liveState.rawConfirmedIntake.intake;
  return `
    <div class="upload-preview">
      <strong>Intake đã được xác nhận bởi con người</strong>
      <div class="upload-preview-list">
        <div><span>case_id</span><strong>${intake.case_id}</strong></div>
        <div><span>Khách hàng</span><strong>${intake.customer_name || intake.customer_id || intake.tax_code}</strong></div>
        <div><span>Phạm vi cơ hội</span><strong>${intake.contract_id || intake.opportunity_id || intake.opportunity_description}</strong></div>
        <div><span>Trạng thái</span><strong>READY FOR WORKFLOW</strong></div>
      </div>
    </div>
    <div class="raw-actions">
      <button class="secondary-action" type="button" onclick="window.OPCMISRoomContext().actions.resetRawFlow()">Tạo hồ sơ khác</button>
      <p class="input-validation-message valid">CaseIntake chỉ được tạo sau bước xác nhận này.</p>
      <button class="primary-action" id="run-case-button" type="button" onclick="window.OPCMISRoomContext().actions.runCase()" ${liveState.running ? "disabled" : ""}>${liveState.running ? "Đang chạy..." : "Chạy agent workflow"}</button>
    </div>
  `;
}

export function renderRawCaseControls() {
  let content = renderRawCaseCreate();
  if (liveState.rawCase && !liveState.rawDraft) content = renderRawDocumentStage();
  if (liveState.rawDraft && !liveState.rawConfirmedIntake) content = renderRawDraftReview();
  if (liveState.rawConfirmedIntake) content = renderRawConfirmedStage();
  return `<div data-input-panel="raw">${rawFlowSteps()}${content}</div>`;
}
