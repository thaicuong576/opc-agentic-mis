import { liveState } from "./state.js";
import { isJudgeViewer } from "./auth-session.js";
import { getCurrentRoom, setCurrentRoom } from "./router.js";
import { apiBase } from "./config.js";
import { authenticatedFetch, apiHeaders, apiErrorMessage } from "./api-client.js";
import { attachedDocuments, activeRunId } from "./formatters.js";
import {
  renderInputModeSwitcher,
  renderRawCaseControls,
  renderManualIntakeControls,
  renderFileUploadControls,
  renderPresetCaseControls,
  renderReadOnlyCaseBrowser,
  setInputMode,
  updateManualIntakeField,
  handleIntakeFile,
  updateRawCaseField,
  updateRawDraftField,
  attachRawOpportunityScopeEvidence,
  attachRawDraftEvidence,
  acceptRawConflict,
  openConflictDetail,
  closeConflictDetail,
  resolveConflict,
  loadPersistedCase,
  createRawCase,
  handleRawDocumentFiles,
  uploadRawDocuments,
  openRawExtraction,
  openOriginalDocument,
  retryRawDocumentExtraction,
  loadSecurityReview,
  confirmSecurityReview,
  addManualSecurityRedaction,
  previewPhraseRedaction,
  applyPhraseRedaction,
  deferSecurityReview,
  normalizeRawCase,
  confirmRawIntake,
  resetRawFlow,
  syncInputRunButton
} from "./controllers/input-controller.js?v=72";
import {
  runSelectedCase,
  loadPersistedRun,
  isPersistedRunHydrated
} from "./controllers/runtime-controller.js?v=71";
import {
  beginFounderApprovalAction,
  cancelFounderApprovalAction,
  confirmFounderApprovalAction,
  ensureDecisionReportHistory,
  selectDecisionReportVersion,
  submitFounderApproval,
  updateFounderApprovalActionNote,
  updateApprovalNote
} from "./controllers/approval-controller.js?v=74";
import {
  addRevisionChange,
  bindRevisionConversation,
  bindRevisionComposer,
  closeRevisionComposer,
  confirmRevision,
  previewRevision,
  removeRevisionChange,
  updateRevisionAfter,
  updateRevisionChangeType,
  updateRevisionField,
} from "./controllers/revision-controller.js?v=77";
import {
  beginGovernanceEdit,
  cancelGovernanceEdit,
  closeAuditEvent,
  exportAuditEvents,
  loadAuditEvents,
  loadFinancialPartners,
  loadGovernanceRules,
  publishGovernanceDraft,
  selectAuditEvent,
  updateGovernanceRule,
  validateGovernanceDraft,
} from "./controllers/configuration-controller.js";

// Helper logic for overview records
export function recordPayload(record) {
  return record?.latest_run?.result_payload || record?.latest_run?.payload || record?.payload || null;
}

export function overviewRecords() {
  const records = [];
  const seen = new Set();
  const add = (record) => {
    const key = record?.latest_run?.run_id || record?.case_submission_id || record?.case_id;
    if (!key || seen.has(key)) return;
    seen.add(key);
    records.push({ ...record, overview_key: key });
  };

  (liveState.persistedCases || []).forEach(add);
  if (liveState.payload) {
    add({
      case_id: liveState.payload.meta.case_id,
      case_title: liveState.payload.meta.case_id,
      current_status: liveState.payload.status.dashboard_status,
      latest_run: { run_id: activeRunId(liveState.events), result_payload: liveState.payload },
    });
  }
  if (liveState.demoMode) {
    (liveState.cases || []).forEach((item) => add(item));
  }
  // Navigation and case hydration need the complete persisted collection.
  // Visual rooms may paginate their own projection, but truncating shared
  // state made older Evidence-Gate cases impossible to reopen or resume.
  liveState.overviewRecords = records;
  if (!liveState.selectedOverviewKey && liveState.overviewRecords.length) {
    liveState.selectedOverviewKey = liveState.overviewRecords[0].overview_key;
  }
  return liveState.overviewRecords;
}

async function deletePersistedCase(caseId) {
  if (!caseId || isJudgeViewer() || liveState.caseDeletionBusy) return;
  liveState.caseDeletionBusy = true;
  liveState.overviewNotice = "";
  try {
    const response = await authenticatedFetch(`${apiBase}/cases/${encodeURIComponent(caseId)}`, {
      method: "DELETE",
      headers: apiHeaders(false),
    });
    if (!response.ok) throw new Error(await apiErrorMessage(response));

    const deletedWasSelected = [
      liveState.selectedCase,
      liveState.selectedOverviewKey,
      liveState.rawCase?.case_submission_id,
      liveState.payload?.meta?.case_id,
    ].includes(caseId);
    const casesResponse = await authenticatedFetch(`${apiBase}/cases`, { headers: apiHeaders(false) });
    if (!casesResponse.ok) throw new Error(await apiErrorMessage(casesResponse));
    liveState.persistedCases = (await casesResponse.json()).items || [];
    liveState.overviewNotice = `Đã xóa hồ sơ ${caseId}.`;

    if (deletedWasSelected) {
      resetRawFlow();
      liveState.payload = null;
      liveState.events = [];
      liveState.selectedCase = "";
      liveState.selectedOverviewKey = "";
      const nearest = liveState.persistedCases[0];
      if (nearest?.case_submission_id) {
        await loadPersistedCase(nearest.case_submission_id);
        return;
      }
    }
  } catch (error) {
    liveState.overviewNotice = error.message || "Không thể xóa hồ sơ an toàn.";
  } finally {
    liveState.caseDeletionBusy = false;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
}

export async function selectOverviewRecord(index) {
  const record = overviewRecords()[index];
  if (!record) return;
  liveState.selectedOverviewKey = record.overview_key;
  liveState.overviewMode = "detail";
  const runId = record.latest_run?.run_id;
  const payload = recordPayload(record);
  if (runId) {
    await loadPersistedRun(runId);
  } else {
    liveState.payload = payload;
    if (runId) liveState.events = record.latest_run?.events || liveState.events;
    if (typeof window.renderRoom === "function") window.renderRoom();
  }
  requestAnimationFrame(() => document.querySelector("#decision-board")?.scrollIntoView({ behavior: "smooth", block: "start" }));
}

export function setSelectedWorkflowNode(node) {
  liveState.selectedWorkflowNode = node;
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function setRuntimeEventFilter(filter) {
  liveState.runtimeEventFilter = filter;
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export function setRuntimeEventSearch(value) {
  liveState.runtimeEventSearch = String(value || "");
}

export function setRuntimeAutoScroll(enabled) {
  liveState.runtimeAutoScroll = Boolean(enabled);
}

export async function selectWorkflowRun(runId) {
  if (!runId || isPersistedRunHydrated(runId)) return;
  liveState.selectedWorkflowNode = "all";
  await loadPersistedRun(runId);
}

export async function selectWorkflowCase(caseId, requestedRunId = "") {
  if (!caseId) return;
  const record = overviewRecords().find((item) => [
    item?.overview_key,
    item?.case_id,
    item?.case_submission_id,
    item?.latest_run?.case_id,
  ].includes(caseId));
  const runId = requestedRunId || record?.latest_run?.run_id || "";
  liveState.selectedCase = caseId;
  liveState.activeWorkflowCaseId = caseId;
  liveState.selectedOverviewKey = runId || caseId;
  liveState.selectedWorkflowNode = "all";
  setCurrentRoom("agents");
  if (runId) {
    await loadPersistedRun(runId);
    return;
  }
  if (record?.case_submission_id) {
    await loadPersistedCase(record.case_submission_id);
    return;
  }
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export async function navigateWorkflowCompletion(targetRoom, caseId, runId, focus = "") {
  if (targetRoom === "input" && caseId) await loadPersistedCase(caseId);
  if (targetRoom === "overview" && runId && runId !== liveState.selectedWorkflowRunId) await loadPersistedRun(runId);
  if (caseId) {
    liveState.selectedCase = caseId;
    liveState.activeWorkflowCaseId = caseId;
    liveState.selectedOverviewKey = runId || caseId;
  }
  if (targetRoom === "overview") liveState.overviewMode = "detail";
  setCurrentRoom(targetRoom);
  if (typeof window.renderRoom === "function") window.renderRoom();
  requestAnimationFrame(() => {
    const selector = focus === "founder-gate"
      ? "[data-overview-founder-gate]"
      : focus === "decision-board"
        ? "#decision-board"
        : targetRoom === "input"
          ? "[data-input-panel='raw'], .input-data-room"
          : "#focus-panel";
    document.querySelector(selector)?.scrollIntoView({ behavior: "smooth", block: "start" });
  });
}

export async function retryWorkflowCase(caseId) {
  if (!caseId) return;
  await loadPersistedCase(caseId);
  setCurrentRoom("agents");
  await runSelectedCase();
}

export async function exportRuntimeLog(format = "txt") {
  const runId = liveState.selectedWorkflowRunId || activeRunId(liveState.events);
  if (!runId) return;
  const suffix = format === "json" ? "runtime-log" : "runtime-log.txt";
  const response = await authenticatedFetch(`${apiBase}/runs/${encodeURIComponent(runId)}/${suffix}`, {
    headers: apiHeaders(false),
  });
  if (!response.ok) throw new Error(await apiErrorMessage(response));
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${runId}-runtime-log.${format === "json" ? "json" : "txt"}`;
  link.click();
  URL.revokeObjectURL(link.href);
}

export function startNewCaseFlow() {
  // A new-case screen is itself a mutation affordance. Keep it unavailable to
  // Judge Viewer even if a stale DOM handler or crafted client call reaches it.
  if (isJudgeViewer() || liveState.rawBusy || liveState.running) return;
  liveState.payload = null;
  liveState.events = [];
  liveState.selectedCase = "";
  liveState.selectedOverviewKey = "";
  // The case picker reads activeWorkflowCaseId first. Leaving an old run here
  // makes a blank new-case form look as if it belongs to the previous case.
  liveState.activeWorkflowCaseId = "";
  liveState.selectedWorkflowRunId = "";
  liveState.workflowRuns = [];
  liveState.inputMode = "raw";
  liveState.rawCaseDraft = { case_title: "" };
  liveState.technicalError = "";
  liveState.inputError = "";
  liveState.approvalError = "";
  resetRawFlow();
  setCurrentRoom("input");
  // setCurrentRoom updates router state/hash only; it does not paint the next
  // room. Render unconditionally so a Dashboard click opens the new-case form
  // immediately instead of requiring a second click on the stale overview DOM.
  if (typeof window.renderRoom === "function") window.renderRoom();
  requestAnimationFrame(() => document.querySelector("#raw-case-title")?.focus());
}

export function OPCMISRoomContext() {
  const intakeCaseId = liveState.inputMode === "manual"
    ? liveState.manualIntakeDraft.case_id
    : liveState.inputMode === "upload"
      ? liveState.uploadedIntake?.case_id
      : liveState.rawCase?.case_submission_id || liveState.rawDraft?.case_submission_id;

  const hasPersistedRawCase = Boolean(liveState.rawCase || liveState.rawDraft || liveState.rawConfirmedIntake);
  const sourceMarkup = isJudgeViewer()
    ? (hasPersistedRawCase || liveState.payload ? "" : renderReadOnlyCaseBrowser())
    : liveState.payload || hasPersistedRawCase
      ? ""
      : liveState.inputMode === "raw"
        ? renderRawCaseControls()
        : liveState.inputMode === "manual"
          ? renderManualIntakeControls()
          : liveState.inputMode === "upload"
            ? renderFileUploadControls()
            : renderPresetCaseControls();

  return {
    currentUser: Object.freeze({ role: liveState.authRole }),
    selectedCaseId: liveState.activeWorkflowCaseId || liveState.payload?.meta?.case_id || intakeCaseId || liveState.selectedOverviewKey || liveState.selectedCase || "",
    selectedRunId: liveState.selectedWorkflowRunId || activeRunId(liveState.events),
    workflowRuns: [...(liveState.workflowRuns || [])],
    cases: [...(liveState.persistedCases || []), ...(liveState.demoMode ? (liveState.cases || []) : [])],
    selectedCaseHistory: [...(liveState.approvalHistory || [])],
    approvalNote: liveState.approvalNote || "",
    approvalError: liveState.approvalError || "",
    approvalActionDraft: liveState.approvalActionDraft
      ? { ...liveState.approvalActionDraft }
      : null,
    decisionReportHistory: [...(liveState.decisionReportHistory || [])],
    decisionReportHistoryCaseId: liveState.decisionReportHistoryCaseId || "",
    selectedDecisionReportVersion: liveState.selectedDecisionReportVersion,
    revisionComposer: liveState.revisionComposer
      ? {
          ...liveState.revisionComposer,
          busy: Boolean(liveState.revisionBusy || liveState.revisionComposer.busy),
          error: liveState.revisionComposer.error || liveState.revisionError || "",
        }
      : null,
    revisionConversation: liveState.revisionConversation
      ? {
          ...liveState.revisionConversation,
          busy: Boolean(
            liveState.revisionConversationBusy
            || liveState.revisionConversation.busy
          ),
          error:
            liveState.revisionConversation.error
            || liveState.revisionConversationError
            || "",
        }
      : null,
    dashboardPayload: liveState.payload,
    runtimeEvents: [...(liveState.events || [])],
    rawCase: liveState.rawCase,
    rawDraft: liveState.rawDraft,
    rawExtractionPreview: liveState.rawExtractionPreview,
    rawSecurityReview: liveState.rawSecurityReview,
    rawPhraseRedactionPreview: liveState.rawPhraseRedactionPreview,
    rawConfirmedIntake: liveState.rawConfirmedIntake,
    intakeWorkflow: liveState.rawIntakeWorkflow,
    rawCorrectionReasons: { ...(liveState.rawCorrectionReasons || {}) },
    activeConflictField: liveState.activeConflictField || null,
    documents: liveState.rawDocuments?.length
      ? [...liveState.rawDocuments]
      : (attachedDocuments(liveState.payload) || []).map((filename) => ({
          document_id: filename,
          filename,
          extraction_status: "extracted",
        })),
    inputMode: liveState.inputMode,
    inputModeControls: !liveState.payload && !hasPersistedRawCase && !isJudgeViewer() ? renderInputModeSwitcher() : "",
    inputSourceMarkup: sourceMarkup,
    selectedWorkflowNode: liveState.selectedWorkflowNode,
    runtimeEventFilter: liveState.runtimeEventFilter,
    runtimeEventSearch: liveState.runtimeEventSearch,
    runtimeConnectionStatus: liveState.runtimeConnectionStatus,
    runtimeHasLiveEvent: liveState.runtimeHasLiveEvent,
    runtimeAutoScroll: liveState.runtimeAutoScroll,
    runtimeRunning: Boolean(liveState.running),
    loading: Boolean(liveState.running || liveState.rawBusy || liveState.approvalBusy),
    demoMode: Boolean(liveState.demoMode),
    error: liveState.technicalError || liveState.inputError || liveState.rawError || "",
    governanceRules: liveState.governanceRules,
    governanceVersions: [...liveState.governanceVersions],
    governanceDraft: liveState.governanceDraft ? structuredClone(liveState.governanceDraft) : null,
    governanceValidation: liveState.governanceValidation,
    governanceBusy: liveState.governanceBusy,
    governanceError: liveState.governanceError,
    financialPartners: liveState.financialPartners,
    partnersBusy: liveState.partnersBusy,
    partnersError: liveState.partnersError,
    auditEvents: [...liveState.auditEvents],
    auditTotal: liveState.auditTotal,
    auditPage: liveState.auditPage,
    auditPageSize: liveState.auditPageSize,
    auditFilters: { ...liveState.auditFilters },
    selectedAuditEvent: liveState.selectedAuditEvent,
    auditBusy: liveState.auditBusy,
    auditError: liveState.auditError,
    overviewNotice: liveState.overviewNotice,
    overviewMode: liveState.overviewMode || "portfolio",
    caseDeletionBusy: liveState.caseDeletionBusy,
    actions: Object.freeze({
      startNewCase() {
        startNewCaseFlow();
      },
      setRoom(room, caseId = "") {
        const records = overviewRecords();
        const recordIndex = caseId
          ? records.findIndex((record) => [record?.overview_key, record?.case_id, record?.case_submission_id, record?.latest_run?.case_id].includes(caseId))
          : -1;
        if (caseId) {
          liveState.selectedCase = caseId;
          liveState.activeWorkflowCaseId = caseId;
          liveState.selectedOverviewKey = caseId;
        }
        if (room === "overview") liveState.overviewMode = caseId ? "detail" : "portfolio";
        setCurrentRoom(room);
        if (recordIndex >= 0) {
          const record = records[recordIndex];
          const recPayload = recordPayload(record);
          const runId = record?.latest_run?.run_id;
          if (room === "input" && record?.case_submission_id) {
            void loadPersistedCase(record.case_submission_id);
            return;
          }
          if (runId && liveState.payload?.meta?.case_id !== caseId) {
            void loadPersistedRun(runId);
            return;
          }
          if (record.case_submission_id) {
            void loadPersistedCase(record.case_submission_id);
            return;
          }
          if (recPayload && liveState.payload?.meta?.case_id !== caseId) {
            liveState.payload = recPayload;
            liveState.events = record?.latest_run?.events || [];
          }
        }
        if (typeof window.renderRoom === "function") window.renderRoom();
      },
      selectCase(index) {
        void selectOverviewRecord(index);
      },
      showOverviewPortfolio() {
        liveState.overviewMode = "portfolio";
        if (typeof window.renderRoom === "function") window.renderRoom();
      },
      deleteCase(caseId) {
        void deletePersistedCase(caseId);
      },
      setInputMode(mode) {
        setInputMode(mode);
      },
      updateManualIntakeField(field, value) {
        updateManualIntakeField(field, value);
      },
      handleIntakeFile(event) {
        return handleIntakeFile(event);
      },
      runCase() {
        void runSelectedCase();
      },
      selectWorkflowNode(node) {
        setSelectedWorkflowNode(node);
      },
      filterRuntimeEvents(filter) {
        setRuntimeEventFilter(filter);
      },
      searchRuntimeEvents(value) {
        setRuntimeEventSearch(value);
      },
      setRuntimeAutoScroll(enabled) {
        liveState.runtimeAutoScroll = Boolean(enabled);
      },
      selectWorkflowRun(runId) {
        void selectWorkflowRun(runId);
      },
      selectWorkflowCase(caseId, runId = "") {
        void selectWorkflowCase(caseId, runId);
      },
      navigateWorkflowCompletion(targetRoom, caseId, runId, focus) {
        void navigateWorkflowCompletion(targetRoom, caseId, runId, focus);
      },
      retryWorkflowCase(caseId) {
        void retryWorkflowCase(caseId);
      },
      exportRuntimeLog(format = "txt") {
        return exportRuntimeLog(format);
      },
      // Approval and other actions exposed to context dynamically
      submitFounderApproval(action, runId = "") {
        void submitFounderApproval(action, runId);
      },
      updateApprovalNote(value) {
        updateApprovalNote(value);
      },
      ensureDecisionReportHistory(caseId) {
        void ensureDecisionReportHistory(caseId);
      },
      selectDecisionReportVersion(version) {
        selectDecisionReportVersion(version);
      },
      bindRevisionConversation(root = document) {
        bindRevisionConversation(root);
      },
      beginFounderApprovalAction(action) {
        beginFounderApprovalAction(action);
      },
      cancelFounderApprovalAction() {
        cancelFounderApprovalAction();
      },
      updateFounderApprovalActionNote(value) {
        updateFounderApprovalActionNote(value);
      },
      confirmFounderApprovalAction(runId = "") {
        void confirmFounderApprovalAction(runId);
      },
      closeRevisionComposer() { closeRevisionComposer(); },
      addRevisionChange() { addRevisionChange(); },
      removeRevisionChange(index) { removeRevisionChange(index); },
      updateRevisionChangeType(index, value) { updateRevisionChangeType(index, value); },
      updateRevisionField(index, value) { updateRevisionField(index, value); },
      updateRevisionAfter(index, value) { updateRevisionAfter(index, value); },
      previewRevision() { return previewRevision(); },
      confirmRevision() { return confirmRevision(); },
      bindRevisionComposer(root) { bindRevisionComposer(root); },
      updateRawCaseField(field, value) {
        updateRawCaseField(field, value);
      },
      updateRawDraftField(field, value) {
        updateRawDraftField(field, value);
      },
      acceptRawConflict(field) {
        acceptRawConflict(field);
      },
      acceptConflict(field) {
        acceptRawConflict(field);
      },
      openConflictDetail(field) {
        openConflictDetail(field);
      },
      closeConflictDetail() {
        closeConflictDetail();
      },
      resolveConflict(field, resolutionType, selectedValue, reason, evidenceIds) {
        return resolveConflict(field, resolutionType, selectedValue, reason, evidenceIds);
      },
      updateDraftField(field, value) {
        updateRawDraftField(field, value);
      },
      attachOpportunityScopeEvidence(evidenceId) {
        attachRawOpportunityScopeEvidence(evidenceId);
      },
      attachDraftEvidence(field, evidenceId) {
        attachRawDraftEvidence(field, evidenceId);
      },
      uploadDocuments(files) {
        handleRawDocumentFiles({ target: { files: Array.isArray(files) ? files : [] } });
        void uploadRawDocuments();
      },
      normalizeCase() {
        void normalizeRawCase();
      },
      confirmIntake() {
        return confirmRawIntake();
      },
      createRawCase() {
        void createRawCase();
      },
      handleRawDocumentFiles(event) {
        handleRawDocumentFiles(event);
      },
      uploadRawDocuments() {
        void uploadRawDocuments();
      },
      openRawExtraction(documentId) {
        void openRawExtraction(documentId);
      },
      openOriginalDocument(documentId) {
        void openOriginalDocument(documentId);
      },
      retryExtraction(documentId) {
        void retryRawDocumentExtraction(documentId);
      },
      loadSecurityReview() {
        void loadSecurityReview().then(() => window.renderRoom?.()).catch(() => {});
      },
      confirmSecurityReview() {
        void confirmSecurityReview();
      },
      addManualSecurityRedaction(documentId, evidenceId) {
        void addManualSecurityRedaction(documentId, evidenceId);
      },
      previewPhraseRedaction(value) {
        void previewPhraseRedaction(value);
      },
      applyPhraseRedaction(previewId, redactionVersionId) {
        void applyPhraseRedaction(previewId, redactionVersionId);
      },
      deferSecurityReview() {
        void deferSecurityReview();
      },
      normalizeRawCase() {
        void normalizeRawCase();
      },
      confirmRawIntake() {
        return confirmRawIntake();
      },
      resetRawFlow() {
        resetRawFlow();
      },
      syncInputRunButton() {
        syncInputRunButton();
      },
      loadGovernanceRules() { return loadGovernanceRules(); },
      beginGovernanceEdit() { beginGovernanceEdit(); },
      cancelGovernanceEdit() { cancelGovernanceEdit(); },
      updateGovernanceRule(index, field, value) { updateGovernanceRule(index, field, value); },
      validateGovernanceDraft() { return validateGovernanceDraft(); },
      publishGovernanceDraft(changeNote) { return publishGovernanceDraft(changeNote); },
      loadFinancialPartners() { return loadFinancialPartners(); },
      loadAuditEvents(filters, page = 1) { return loadAuditEvents(filters, page); },
      selectAuditEvent(eventId) { return selectAuditEvent(eventId); },
      closeAuditEvent() { closeAuditEvent(); },
      exportAuditEvents(format) { return exportAuditEvents(format); },
      openAuditContext(event) {
        if (event?.run_id) return selectWorkflowCase(event.case_id || event.resource_id, event.run_id);
        if (event?.case_id) {
          liveState.selectedCase = event.case_id;
          setCurrentRoom("overview");
          if (typeof window.renderRoom === "function") window.renderRoom();
        }
      }
    }),
  };
}

// Attach to window so existing IIFE rooms can still access it.
window.OPCMISRoomContext = OPCMISRoomContext;
