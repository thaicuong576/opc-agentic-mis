(function registerAgentWorkbenchRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});
  const STAGES = [
    ["finance", "Data & Finance Agent", "Xac dinh exposure dong tien va kha nang tai tro."],
    ["risk", "Risk & Compliance Agent", "Kiem tra rule, rui ro van hanh va dieu kien bao ve."],
    ["decision", "Decision & Partner Agent", "Tong hop phuong an va diem can Founder xac nhan."],
  ];

  const value = (item, fallback = "Chua co du lieu") => item === undefined || item === null || item === "" ? fallback : String(item);
  const escape = (item, fallback) => value(item, fallback).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
  const humanize = (item) => value(item, "").replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  const list = (item) => Array.isArray(item) ? item.filter(Boolean) : [];
  const status = (item) => value(item, "waiting").toLowerCase();

  function workbench(context) {
    return context?.dashboardPayload?.zone_agent_workflow?.workbench || { steps: [], artifacts: {}, legacy: true };
  }

  function stepLabel(step) {
    const labels = {
      read_evidence: "B\u1eb1ng ch\u1ee9ng", retrieve_team_pack: "Team Pack", reconcile_schedule: "\u0110\u1ed1i chi\u1ebfu l\u1ecbch",
      run_calculation: "\u0110\u00e3 ki\u1ec3m tra", evaluate_rule: "\u0110\u00e3 ki\u1ec3m tra", produce_artifact: "K\u1ebft qu\u1ea3", handoff: "B\u00e0n giao", blocked: "B\u1ecb ch\u1eb7n",
    };
    return labels[step.step_type] || humanize(step.step_type);
  }

  function stageSteps(steps, stage) { return list(steps).filter((step) => step?.stage === stage); }

  function renderStep(step) {
    const refs = list(step.evidence_refs);
    return `<li class="agent-workbench-step is-${escape(status(step.status))}"><span class="agent-workbench-step-label">${escape(stepLabel(step))}</span><div><strong>${escape(step.title)}</strong>${step.result_summary ? `<p>${escape(step.result_summary)}</p>` : ""}${refs.length ? `<small>Bang chung: ${escape(refs.join(", "))}</small>` : ""}${step.artifact_ref ? `<small>Artifact: ${escape(step.artifact_ref)}</small>` : ""}</div></li>`;
  }

  function artifactForStage(artifacts, stage) {
    const key = `${stage === "decision" ? "decision_draft" : `${stage}_assessment`}`;
    return artifacts?.[key] || null;
  }

  function renderCard(stage, label, question, data) {
    const steps = stageSteps(data.steps, stage);
    const artifact = artifactForStage(data.artifacts, stage);
    const handoff = steps.find((step) => step.step_type === "handoff");
    return `<article class="agent-workbench-card" data-workbench-stage="${stage}"><header><span>${escape(label)}</span><em>${escape(steps.length ? status(steps.at(-1).status) : "waiting")}</em></header><section><small>C\u00e2u h\u1ecfi</small><p>${escape(question)}</p></section><section><small>C\u00e1c b\u01b0\u1edbc \u0111\u00e3 th\u1ef1c hi\u1ec7n</small><ol>${steps.length ? steps.map(renderStep).join("") : "<li class='agent-workbench-empty'>Ch\u01b0a c\u00f3 business step cho run n\u00e0y.</li>"}</ol></section><section><small>K\u1ebft qu\u1ea3</small><strong>${escape(artifact ? humanize(artifact.kind) : "Ch\u01b0a t\u1ea1o artifact")}</strong><p>${escape(artifact?.summary, "Ch\u01b0a c\u00f3 k\u1ebft qu\u1ea3 \u0111\u1ec3 b\u00e0n giao.")}</p></section><footer><small>B\u00e0n giao</small><strong>${escape(handoff?.title, stage === "decision" ? "Ch\u1edd Founder Approval Gate" : "Ch\u01b0a b\u00e0n giao")}</strong></footer></article>`;
  }

  function render(context) {
    const data = workbench(context);
    const caseId = context?.dashboardPayload?.meta?.case_id || context?.selectedCaseId || "Chua chon ho so";
    const cards = STAGES.map(([stage, label, question]) => renderCard(stage, label, question, data)).join("");
    return `<section class="agent-workbench" data-room="agent-workbench"><header class="agent-workbench-header"><div><span>DECISION WORKBENCH</span><h2>Agent dang lam gi - va vi sao?</h2><p>Cong viec nghiep vu co the kiem tra: cau hoi -> bang chung -> kiem tra -> ket qua -> ban giao.</p></div><div class="agent-workbench-actions"><strong>${escape(caseId)}</strong><button type="button" data-open-technical-trace>Technical Trace</button></div></header>${data.legacy ? "<p class='agent-workbench-legacy'>Run cu chua co Workbench steps. Xem Technical Trace trong Audit Log neu can.</p>" : ""}<div class="agent-workbench-grid">${cards}</div></section>`;
  }

  function bindInteractions() {
    document.querySelector("[data-open-technical-trace]")?.addEventListener("click", () => {
      document.querySelector("#room-navigation [data-room='audit']")?.click();
    });
  }

  rooms.decisionWorkbench = { render, bindInteractions };
})();
