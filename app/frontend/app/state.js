import { AUTH_TOKEN_KEY } from "./config.js";

export const liveState = {
  payload: null,
  events: [],
  cases: [],
  selectedCase: "",
  running: false,
  demoMode: false,
  devMode: false,
  technicalError: "",
  eventSource: null,
  streamController: null,
  provider: "openai",
  providerModel: "",
  providerReady: false,
  providerMessage: "Đang kiểm tra cấu hình OpenAI.",
  accessControlEnabled: false,
  authToken: window.localStorage.getItem(AUTH_TOKEN_KEY) || "",
  authRole: "",
  persistedCases: [],
  overviewRecords: [],
  overviewNotice: "",
  caseDeletionBusy: false,
  selectedOverviewKey: "",
  overviewMode: "portfolio",
  selectedWorkflowNode: "all",
  selectedWorkflowRunId: "",
  activeWorkflowCaseId: "",
  // Guards against an older async response repainting a newer selected case.
  caseLoadGeneration: 0,
  runLoadGeneration: 0,
  workflowRuns: [],
  runtimeEventFilter: "all",
  runtimeEventSearch: "",
  runtimeConnectionStatus: "idle",
  runtimeHasLiveEvent: false,
  runtimeAutoScroll: true,
  runtimeLastSequence: 0,
  inputMode: "raw",
  rawCaseDraft: {
    case_title: "",
  },
  rawCase: null,
  rawDocuments: [],
  rawDocumentFiles: [],
  rawExtractionPreview: null,
  rawSecurityReview: null,
  rawPhraseRedactionPreview: null,
  rawDraft: null,
  rawCorrectionReasons: {},
  rawConfirmedIntake: null,
  rawIntakeWorkflow: null,
  rawBusy: false,
  rawError: "",
  activeConflictField: null,
  manualIntakeDraft: {
    case_id: "",
    request_type: "contract_acceptance_review",
    requested_action: "decide_accept_or_conditional_accept",
    customer_id: "",
    submission_channel: "operator_form",
    contract_id: "",
    opportunity_id: "",
    attached_documents: "",
    operator_note: "",
  },
  uploadedIntake: null,
  uploadFileName: "",
  uploadError: "",
  inputError: "",
  approvalNote: "",
  approvalBusy: false,
  approvalError: "",
  approvalHistory: [],
  approvalActionDraft: null,
  decisionReportHistory: [],
  decisionReportHistoryCaseId: "",
  selectedDecisionReportVersion: null,
  decisionReportHistoryBusy: false,
  // Keep an open detail drawer stable while an async history refresh finishes.
  // The drawer itself is DOM-local; this small key prevents that refresh from
  // replacing the DOM and immediately closing a Founder's inspection.
  decisionDrawerOpen: "",
  revisionComposer: null,
  revisionConversation: null,
  revisionConversationBusy: false,
  revisionConversationError: "",
  revisionBusy: false,
  revisionError: "",
  governanceRules: null,
  governanceVersions: [],
  governanceDraft: null,
  governanceValidation: null,
  governanceBusy: false,
  governanceError: "",
  financialPartners: null,
  partnersBusy: false,
  partnersError: "",
  auditEvents: [],
  auditTotal: 0,
  auditPage: 1,
  auditPageSize: 25,
  auditFilters: {},
  selectedAuditEvent: null,
  auditBusy: false,
  auditError: "",
};

// For legacy and test/external compatibility, expose to window
window.liveState = liveState;

export function getLiveState() {
  return liveState;
}

export function updateState(newState) {
  Object.assign(liveState, newState);
}

export function resetRawFlowState() {
  liveState.rawCase = null;
  liveState.rawDocuments = [];
  liveState.rawDocumentFiles = [];
  liveState.rawExtractionPreview = null;
  liveState.rawSecurityReview = null;
  liveState.rawPhraseRedactionPreview = null;
  liveState.rawDraft = null;
  liveState.rawCorrectionReasons = {};
  liveState.rawConfirmedIntake = null;
  liveState.rawIntakeWorkflow = null;
  liveState.rawError = "";
  liveState.activeConflictField = null;
  liveState.workflowRuns = [];
  liveState.selectedWorkflowRunId = "";
  liveState.revisionComposer = null;
  liveState.revisionConversation = null;
  liveState.revisionConversationBusy = false;
  liveState.revisionConversationError = "";
  liveState.approvalActionDraft = null;
  liveState.decisionReportHistory = [];
  liveState.decisionReportHistoryCaseId = "";
  liveState.selectedDecisionReportVersion = null;
  liveState.decisionReportHistoryBusy = false;
  liveState.decisionDrawerOpen = "";
  liveState.revisionBusy = false;
  liveState.revisionError = "";
}
