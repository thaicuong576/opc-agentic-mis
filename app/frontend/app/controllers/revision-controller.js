import { liveState } from "../state.js";
import { apiBase } from "../config.js";
import { authenticatedFetch, apiHeaders, apiErrorMessage } from "../api-client.js";
import { requireAdminAction } from "../auth-session.js";
import { runConfirmedRevisionStream } from "./runtime-controller.js?v=71";

const units = {
  deadline_change_days: "days",
  expected_start_date: "date",
  delivery_deadline: "date",
  deadline_days: "days",
  cost_change_vnd: "VND",
  estimated_cost: "VND",
  direct_cost: "VND",
  cost_change_percent: "percent",
  payment_delay_days: "days",
  payment_terms: "text",
  payment_due_date: "date",
  payment_percentage: "percent",
  collateral_ratio_delta: "percent",
  interest_rate: "percent",
  fee: "VND",
  collateral: "text",
  financing_requirements: "text",
  province_count: "count",
  location_scope: "text",
  quantity: "count",
  provinces: "count",
  orders: "count",
  opportunity_description: "text",
};

const defaultSupportedChanges = [
  {
    change_type: "deadline_change",
    fields: ["deadline_change_days", "expected_start_date", "delivery_deadline", "deadline_days"],
    affected_from: "risk",
  },
  {
    change_type: "cost_change",
    fields: ["cost_change_vnd", "cost_change_percent", "estimated_cost", "direct_cost"],
    affected_from: "finance",
  },
  {
    change_type: "payment_change",
    fields: ["payment_delay_days", "payment_terms", "payment_due_date", "payment_percentage"],
    affected_from: "finance",
  },
  {
    change_type: "finance_condition_change",
    fields: ["collateral_ratio_delta", "interest_rate", "fee", "collateral", "financing_requirements"],
    affected_from: "decision",
  },
  {
    change_type: "scope_change",
    fields: ["province_count", "location_scope", "quantity", "provinces", "orders", "opportunity_description"],
    affected_from: "finance",
  },
];

function render() {
  if (typeof window.renderRoom === "function") window.renderRoom();
}

function hydrateRevisionConversation(conversation) {
  liveState.revisionConversation = conversation
    ? {
        ...conversation,
        draft_message: "",
        busy: false,
        error: "",
      }
    : null;
}

async function refreshConversationRunEvents(runId) {
  if (!runId) return;
  const response = await authenticatedFetch(
    `${apiBase}/runs/${encodeURIComponent(runId)}/events`,
    { headers: apiHeaders(false) },
  );
  if (!response.ok) return;
  const body = await response.json();
  liveState.events = Array.isArray(body.items) ? body.items : liveState.events;
}

export async function startRevisionConversation({
  caseId,
  runId,
  message,
  preserveApproval = false,
}) {
  if (!requireAdminAction() || liveState.revisionConversationBusy) return;
  const content = String(message || "").trim();
  if (!caseId || !runId || !content) {
    liveState.approvalError = "Hãy mô tả điều Founder muốn thay đổi.";
    render();
    return;
  }
  liveState.revisionConversationBusy = true;
  liveState.approvalError = "";
  render();
  try {
    // First prove that the persisted case can open a Decision Agent
    // conversation. Mutating the run before this call left the dossier in a
    // half-transition whenever a logical intake id was mistaken for CASE-* or
    // the model provider failed.
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(caseId)}/revision-conversations`,
      {
        method: "POST",
        headers: apiHeaders(true),
        body: JSON.stringify({ message: content, run_id: runId }),
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    hydrateRevisionConversation(await response.json());

    // A pending Gate must record request_revision. An already-approved report
    // is immutable: its new conversation creates V2/V3 without rewriting the
    // parent approval status or approval history.
    if (!preserveApproval) {
      const approvalResponse = await authenticatedFetch(
        `${apiBase}/founder-approval`,
        {
          method: "POST",
          headers: apiHeaders(true),
          body: JSON.stringify({
            run_id: runId,
            action: "request_revision",
            note: content,
          }),
        },
      );
      if (!approvalResponse.ok) {
        throw new Error(await apiErrorMessage(approvalResponse));
      }
      const approval = await approvalResponse.json();
      liveState.payload = approval.payload || liveState.payload;
      liveState.approvalHistory = approval.approval_history || liveState.approvalHistory;
    }
    await refreshConversationRunEvents(runId);
    liveState.approvalActionDraft = null;
  } catch (error) {
    liveState.approvalError = `Không thể bắt đầu trao đổi: ${error.message}`;
  } finally {
    liveState.revisionConversationBusy = false;
    render();
  }
}

export function restoreRevisionConversation(conversation) {
  hydrateRevisionConversation(conversation);
  render();
}

export function updateRevisionConversationDraft(value) {
  if (!liveState.revisionConversation) return;
  liveState.revisionConversation.draft_message = value;
}

export async function sendRevisionConversationMessage() {
  const conversation = liveState.revisionConversation;
  const message = String(conversation?.draft_message || "").trim();
  if (!conversation || !message || liveState.revisionConversationBusy) return;
  liveState.revisionConversationBusy = true;
  conversation.busy = true;
  conversation.error = "";
  render();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(conversation.case_id)}/revision-conversations/${encodeURIComponent(conversation.conversation_id)}/messages`,
      {
        method: "POST",
        headers: apiHeaders(true),
        body: JSON.stringify({ message }),
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    hydrateRevisionConversation(await response.json());
    await refreshConversationRunEvents(conversation.run_id);
  } catch (error) {
    conversation.error = error.message;
  } finally {
    liveState.revisionConversationBusy = false;
    if (liveState.revisionConversation) {
      liveState.revisionConversation.busy = false;
    }
    render();
  }
}

export async function confirmRevisionConversation() {
  const conversation = liveState.revisionConversation;
  if (
    !conversation
    || conversation.status !== "ready"
    || liveState.revisionConversationBusy
  ) return;
  // A non-empty follow-up is not an implicit confirmation.  Keep the
  // conversation open and let Decision Agent interpret it before any new
  // revision is created.  An empty field means Founder accepts the displayed
  // delta and can start the rerun immediately.
  if (String(conversation.draft_message || "").trim()) {
    await sendRevisionConversationMessage();
    return;
  }
  liveState.revisionConversationBusy = true;
  conversation.busy = true;
  conversation.error = "";
  render();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(conversation.case_id)}/revision-conversations/${encodeURIComponent(conversation.conversation_id)}/confirm`,
      { method: "POST", headers: apiHeaders(true) },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const result = await response.json();
    const caseId = conversation.case_id;
    liveState.revisionConversation = null;
    await runConfirmedRevisionStream(caseId, result.revision.revision_id);
  } catch (error) {
    conversation.error = error.message;
  } finally {
    liveState.revisionConversationBusy = false;
    if (liveState.revisionConversation) {
      liveState.revisionConversation.busy = false;
    }
    render();
  }
}

export async function openManualRevisionFallback() {
  const conversation = liveState.revisionConversation;
  if (!conversation) return;
  await openRevisionComposer(
    {
      case_id: conversation.case_id,
      parent_revision_id: conversation.parent_revision_id,
      decision_version: null,
      supported_changes: defaultSupportedChanges,
      status: "manual_fallback",
    },
    conversation.interpretation?.changes?.length
      ? {
          changes: conversation.interpretation.changes,
          impact_plan: conversation.interpretation.impact_plan,
          source: "founder_revision",
        }
      : null,
  );
}

export function closeRevisionConversation() {
  if (liveState.revisionConversationBusy) return;
  liveState.revisionConversation = null;
  liveState.revisionConversationError = "";
  render();
}

function definitionFor(changeType) {
  return (liveState.revisionComposer?.supported_changes || []).find(
    (item) => item.change_type === changeType,
  );
}

function firstAvailableField(definition, facts, excluded = new Set()) {
  return (definition?.fields || []).find(
    (field) => Object.hasOwn(facts, field) && !excluded.has(field)
  )
    || (definition?.fields || []).find((field) => !excluded.has(field))
    || "";
}

function sourceRef(caseId, field) {
  return [`FOUNDER-CONFIRMED:${caseId}:${field}`];
}

function newChange(changeType = "", excluded = new Set()) {
  const composer = liveState.revisionComposer;
  const definition = definitionFor(changeType)
    || composer.supported_changes.find((item) =>
      (item.fields || []).some((field) => Object.hasOwn(composer.facts, field))
    )
    || composer.supported_changes[0];
  const field = firstAvailableField(definition, composer.facts, excluded);
  return {
    change_type: definition?.change_type || "",
    field,
    before: composer.facts[field],
    after: "",
    unit: units[field] || "text",
    source_refs: sourceRef(composer.case_id, field),
  };
}

function normalizeAfter(value, unit) {
  if (["VND", "percent", "days", "count"].includes(unit)) {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? numeric : value;
  }
  return value;
}

export async function openRevisionComposer(contract, prefilledCandidate = null) {
  if (!contract?.case_id || !contract?.parent_revision_id) {
    liveState.revisionError = "Case chưa có revision gốc để đánh giá lại.";
    render();
    return;
  }
  liveState.revisionBusy = true;
  liveState.revisionError = "";
  render();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(contract.case_id)}/revisions/${encodeURIComponent(
        contract.parent_revision_id
      )}`,
      { headers: apiHeaders(false) },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const detail = await response.json();
    const facts = detail.fact_snapshot?.facts || {};
    const supported = contract.supported_changes?.length
      ? contract.supported_changes
      : defaultSupportedChanges;
    liveState.revisionComposer = {
      ...contract,
      supported_changes: supported,
      facts,
      changes: prefilledCandidate?.changes || [],
      impact_plan: prefilledCandidate?.impact_plan || null,
      candidate_intake_id: prefilledCandidate?.candidate_intake_id || null,
      document_diff: prefilledCandidate?.document_diff || null,
      impact_explanation: prefilledCandidate?.impact_explanation || "",
      valid: Boolean(prefilledCandidate?.impact_plan),
      source: prefilledCandidate?.source || "founder_revision",
      busy: false,
      error: "",
    };
  } catch (error) {
    liveState.revisionError = `Không thể mở yêu cầu điều chỉnh: ${error.message}`;
  } finally {
    liveState.revisionBusy = false;
    render();
  }
}

export async function openUploadRevisionCandidate(confirmedIntake) {
  const candidate = confirmedIntake?.revision_candidate;
  if (!candidate?.candidate) return;
  await openRevisionComposer(
    {
      case_id: candidate.candidate.case_id,
      parent_revision_id: candidate.candidate.parent_revision_id,
      decision_version: null,
      supported_changes: defaultSupportedChanges,
      status: "upload_candidate_ready",
    },
    {
      changes: candidate.candidate.changes,
      impact_plan: candidate.impact_plan,
      candidate_intake_id: candidate.candidate_intake_id,
      document_diff: candidate.document_diff,
      impact_explanation: candidate.impact_explanation,
      source: "new_document",
    },
  );
}

export function closeRevisionComposer() {
  if (liveState.revisionBusy) return;
  liveState.revisionComposer = null;
  liveState.revisionError = "";
  render();
}

export function addRevisionChange() {
  const composer = liveState.revisionComposer;
  if (!composer) return;
  const selected = new Set(composer.changes.map((change) => change.field));
  const nextDefinition = composer.supported_changes.find((definition) =>
    (definition.fields || []).some((field) => !selected.has(field))
  );
  if (!nextDefinition) return;
  const change = newChange(nextDefinition.change_type, selected);
  if (!change.field || selected.has(change.field)) return;
  composer.changes.push(change);
  composer.valid = false;
  composer.impact_plan = null;
  render();
}

export function removeRevisionChange(index) {
  const composer = liveState.revisionComposer;
  if (!composer) return;
  composer.changes.splice(index, 1);
  composer.valid = false;
  composer.impact_plan = null;
  render();
}

export function updateRevisionChangeType(index, changeType) {
  const composer = liveState.revisionComposer;
  if (!composer?.changes[index]) return;
  const definition = definitionFor(changeType);
  const field = firstAvailableField(definition, composer.facts);
  composer.changes[index] = {
    change_type: changeType,
    field,
    before: composer.facts[field],
    after: "",
    unit: units[field] || "text",
    source_refs: sourceRef(composer.case_id, field),
  };
  composer.valid = false;
  composer.impact_plan = null;
  render();
}

export function updateRevisionField(index, field) {
  const composer = liveState.revisionComposer;
  if (!composer?.changes[index]) return;
  const duplicate = composer.changes.some(
    (change, changeIndex) => changeIndex !== index && change.field === field,
  );
  if (duplicate) {
    composer.error = "Mỗi dữ kiện chỉ được thay đổi một lần.";
    render();
    return;
  }
  composer.changes[index] = {
    ...composer.changes[index],
    field,
    before: composer.facts[field],
    after: "",
    unit: units[field] || "text",
    source_refs: sourceRef(composer.case_id, field),
  };
  composer.valid = false;
  composer.impact_plan = null;
  render();
}

export function updateRevisionAfter(index, value) {
  const composer = liveState.revisionComposer;
  if (!composer?.changes[index]) return;
  composer.changes[index].after = normalizeAfter(value, composer.changes[index].unit);
  composer.valid = false;
  composer.impact_plan = null;
}

function requestPayload(composer) {
  return {
    parent_revision_id: composer.parent_revision_id,
    source: composer.source || "founder_revision",
    candidate_intake_id: composer.candidate_intake_id || null,
    changes: composer.changes.map((change) => ({
      ...change,
      after: normalizeAfter(change.after, change.unit),
    })),
  };
}

export async function previewRevision() {
  if (!requireAdminAction() || !liveState.revisionComposer || liveState.revisionBusy) return false;
  const composer = liveState.revisionComposer;
  liveState.revisionBusy = true;
  composer.busy = true;
  composer.error = "";
  render();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(composer.case_id)}/revision-candidates`,
      {
        method: "POST",
        headers: apiHeaders(true),
        body: JSON.stringify(requestPayload(composer)),
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const result = await response.json();
    composer.changes = result.candidate.changes;
    composer.impact_plan = result.impact_plan;
    composer.valid = true;
    return true;
  } catch (error) {
    composer.valid = false;
    composer.error = error.message;
    return false;
  } finally {
    liveState.revisionBusy = false;
    composer.busy = false;
    render();
  }
}

export async function confirmRevision() {
  if (!requireAdminAction() || !liveState.revisionComposer || liveState.revisionBusy) return;
  const composer = liveState.revisionComposer;
  if (!composer.valid && !(await previewRevision())) return;
  liveState.revisionBusy = true;
  composer.busy = true;
  composer.error = "";
  render();
  try {
    const response = await authenticatedFetch(
      `${apiBase}/cases/${encodeURIComponent(composer.case_id)}/revisions`,
      {
        method: "POST",
        headers: apiHeaders(true),
        body: JSON.stringify({ ...requestPayload(composer), confirmed_by: "founder" }),
      },
    );
    if (!response.ok) throw new Error(await apiErrorMessage(response));
    const result = await response.json();
    const caseId = composer.case_id;
    liveState.revisionComposer = null;
    await runConfirmedRevisionStream(caseId, result.revision.revision_id);
  } catch (error) {
    composer.error = error.message;
  } finally {
    liveState.revisionBusy = false;
    if (liveState.revisionComposer) composer.busy = false;
    render();
  }
}

export function bindRevisionComposer(root = document) {
  const composer = root.querySelector("[data-revision-composer]");
  if (!composer) return;
  composer.querySelector("[data-revision-close]")?.addEventListener("click", closeRevisionComposer);
  composer.querySelector("[data-revision-add]")?.addEventListener("click", addRevisionChange);
  composer.querySelector("[data-revision-preview]")?.addEventListener("click", previewRevision);
  composer.querySelector("[data-revision-confirm]")?.addEventListener("click", confirmRevision);
  composer.querySelectorAll("[data-revision-remove]").forEach((button) => {
    button.addEventListener("click", () => removeRevisionChange(Number(button.dataset.revisionRemove)));
  });
  composer.querySelectorAll("[data-revision-change-type]").forEach((select) => {
    select.addEventListener("change", () =>
      updateRevisionChangeType(Number(select.dataset.revisionChangeType), select.value)
    );
  });
  composer.querySelectorAll("[data-revision-field]").forEach((select) => {
    select.addEventListener("change", () =>
      updateRevisionField(Number(select.dataset.revisionField), select.value)
    );
  });
  composer.querySelectorAll("[data-revision-after]").forEach((input) => {
    input.addEventListener("input", () => {
      updateRevisionAfter(Number(input.dataset.revisionAfter), input.value);
      // Do not re-render this modal while Founder is typing: a re-render
      // replaces the input node and steals focus. Preview is the deliberate
      // moment that refreshes validity and the impact plan.
      composer.querySelector("[data-revision-confirm]")?.setAttribute("disabled", "");
    });
  });
}

export function bindRevisionConversation(root = document) {
  const conversation = root.querySelector("[data-revision-conversation]");
  if (!conversation) return;
  conversation
    .querySelector("[data-revision-conversation-close]")
    ?.addEventListener("click", closeRevisionConversation);
  const draft = conversation.querySelector("[data-revision-conversation-draft]");
  const confirmButton = conversation.querySelector("[data-revision-conversation-confirm]");
  const syncConfirmIntent = () => {
    if (!confirmButton) return;
    confirmButton.textContent = String(draft?.value || "").trim()
      ? "Trao đổi với Decision Agent"
      : "Xác nhận và đánh giá lại";
  };
  draft?.addEventListener("input", (event) => {
    updateRevisionConversationDraft(event.target.value);
    syncConfirmIntent();
  });
  syncConfirmIntent();
  conversation
    .querySelector("[data-revision-conversation-send]")
    ?.addEventListener("click", sendRevisionConversationMessage);
  conversation
    .querySelector("[data-revision-conversation-confirm]")
    ?.addEventListener("click", confirmRevisionConversation);
  conversation
    .querySelector("[data-revision-conversation-manual]")
    ?.addEventListener("click", openManualRevisionFallback);
}
