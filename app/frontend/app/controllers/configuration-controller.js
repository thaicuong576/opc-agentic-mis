import { apiBase } from "../config.js";
import { auditApi, auditQuery, authenticatedFetch, apiErrorMessage, apiHeaders, configurationApi } from "../api-client.js";
import { liveState } from "../state.js";

function render() {
  if (typeof window.renderRoom === "function") window.renderRoom();
}

export async function loadGovernanceRules() {
  liveState.governanceBusy = true;
  liveState.governanceError = "";
  render();
  try {
    const active = await configurationApi.governanceRules();
    const versions = await configurationApi.governanceVersions();
    liveState.governanceRules = active;
    liveState.governanceVersions = versions.items || [];
  } catch (error) {
    liveState.governanceError = error.message;
  } finally {
    liveState.governanceBusy = false;
    render();
  }
}

export function beginGovernanceEdit() {
  if (liveState.authRole !== "admin" || !liveState.governanceRules) return;
  liveState.governanceDraft = structuredClone(liveState.governanceRules.rules_payload || []);
  liveState.governanceValidation = null;
  render();
}

export function cancelGovernanceEdit() {
  liveState.governanceDraft = null;
  liveState.governanceValidation = null;
  render();
}

export function updateGovernanceRule(index, field, value) {
  const rule = liveState.governanceDraft?.[index];
  if (!rule) return;
  if (field === "enabled") rule[field] = Boolean(value);
  else if (field === "right_operand" && rule.right_operand_type === "literal" && value !== "") {
    if (String(value).toLowerCase() === "true" || String(value).toLowerCase() === "false") {
      rule[field] = String(value).toLowerCase() === "true";
      liveState.governanceValidation = null;
      return;
    }
    const number = Number(value);
    rule[field] = Number.isFinite(number) ? number : value;
  } else rule[field] = value;
  liveState.governanceValidation = null;
}

export async function validateGovernanceDraft() {
  if (!liveState.governanceDraft) return;
  liveState.governanceBusy = true;
  liveState.governanceError = "";
  render();
  try {
    liveState.governanceValidation = await configurationApi.validateGovernanceRules(liveState.governanceDraft);
  } catch (error) {
    liveState.governanceError = error.message;
  } finally {
    liveState.governanceBusy = false;
    render();
  }
}

export async function publishGovernanceDraft(changeNote) {
  if (!liveState.governanceDraft || !liveState.governanceValidation?.valid) return;
  liveState.governanceBusy = true;
  liveState.governanceError = "";
  render();
  try {
    await configurationApi.publishGovernanceRules({
      base_version: liveState.governanceRules.version,
      change_note: changeNote,
      rules: liveState.governanceDraft,
    });
    liveState.governanceDraft = null;
    liveState.governanceValidation = null;
    await loadGovernanceRules();
  } catch (error) {
    liveState.governanceError = error.message;
  } finally {
    liveState.governanceBusy = false;
    render();
  }
}

export async function loadFinancialPartners() {
  liveState.partnersBusy = true;
  liveState.partnersError = "";
  render();
  try {
    liveState.financialPartners = await configurationApi.financialPartners();
  } catch (error) {
    liveState.partnersError = error.message;
  } finally {
    liveState.partnersBusy = false;
    render();
  }
}

export async function loadAuditEvents(filters = liveState.auditFilters, page = 1) {
  liveState.auditBusy = true;
  liveState.auditError = "";
  liveState.auditFilters = { ...filters };
  liveState.auditPage = page;
  render();
  try {
    const result = await auditApi.list({
      ...liveState.auditFilters,
      page,
      page_size: liveState.auditPageSize,
    });
    liveState.auditEvents = result.items || [];
    liveState.auditTotal = result.total || 0;
  } catch (error) {
    liveState.auditError = error.message;
  } finally {
    liveState.auditBusy = false;
    render();
  }
}

export async function selectAuditEvent(eventId) {
  liveState.auditBusy = true;
  render();
  try {
    liveState.selectedAuditEvent = await auditApi.detail(eventId);
  } catch (error) {
    liveState.auditError = error.message;
  } finally {
    liveState.auditBusy = false;
    render();
  }
}

export function closeAuditEvent() {
  liveState.selectedAuditEvent = null;
  render();
}

export async function exportAuditEvents(format = "json") {
  const query = auditQuery({ ...liveState.auditFilters, format });
  const response = await authenticatedFetch(`${apiBase}/audit-events/export?${query}`, {
    headers: apiHeaders(false),
  });
  if (!response.ok) throw new Error(await apiErrorMessage(response));
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `opc-mis-audit-log.${format}`;
  link.click();
  URL.revokeObjectURL(link.href);
}
