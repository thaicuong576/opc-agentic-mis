(function registerInputDataRoom() {
  const rooms = (window.OPCMISRooms = window.OPCMISRooms || {});
  let actionContext = Object.freeze({});
  let activeScreen = null;
  let lastCaseId = null;
  let activeDocumentId = null;
  let screenTwoView = null;
  let activeEditField = null;

  const supportedFormats = ["PDF", "DOCX", "XLSX", "CSV", "TXT", "MD", "JSON"];
  const fieldLabels = {
    case_id: "Mã hồ sơ",
    request_type: "Loại yêu cầu",
    requested_action: "Hành động cần xem xét",
    customer_id: "Mã khách hàng",
    customer_name: "Khách hàng / đối tác",
    tax_code: "Mã số thuế",
    contract_id: "Mã hợp đồng",
    opportunity_id: "Mã cơ hội",
    case_title: "Tên hồ sơ",
    opportunity_description: "Phạm vi cơ hội",
    estimated_contract_value: "Giá trị ước tính",
    location_scope: "Phạm vi địa bàn",
    expected_start_date: "Ngày bắt đầu dự kiến",
    payment_terms: "Điều khoản thanh toán",
    financing_requirements: "Nhu cầu tài chính",
    performance_bond_required: "Yêu cầu bảo lãnh",
    lc_required: "Yêu cầu LC",
    submission_channel: "Kênh tiếp nhận",
    attached_documents: "Tài liệu đính kèm",
    operator_note: "Ghi chú hồ sơ",
  };
  const businessValueLabels = {
    contract_continuation_review: "Đánh giá tiếp tục hợp đồng",
    opportunity_acceptance_review: "Đánh giá cơ hội kinh doanh",
    partner_precheck_review: "Đánh giá sơ bộ đối tác tài chính",
    finance_assessment_request: "Đánh giá nhu cầu tài chính",
    decide_continue_or_renegotiate: "Quyết định tiếp tục hoặc đàm phán lại",
    decide_go_to_contracting: "Quyết định chuyển sang ký kết",
    decide_external_precheck_or_hold: "Quyết định thẩm định đối tác hoặc tạm dừng",
    assess_cash_exposure: "Đánh giá mức thiếu hụt dòng tiền",
    raw_document_flow: "Hồ sơ doanh nghiệp tải lên",
    operator_form: "Founder nhập trực tiếp",
    upload: "Hồ sơ doanh nghiệp tải lên",
  };

  function text(value, fallback = "Chưa có dữ liệu") {
    if (value === null || value === undefined || value === "") return fallback;
    return String(value);
  }

  function items(value) {
    if (Array.isArray(value)) return value.filter((item) => item !== null && item !== undefined && item !== "");
    return value === null || value === undefined || value === "" ? [] : [value];
  }

  function escapeHtml(value, fallback = "") {
    return text(value, fallback)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function actionAvailable(name) {
    return typeof actionContext[name] === "function";
  }

  function dispatch(name, ...args) {
    if (name === "switchScreen") {
      const targetScreen = args[0];
      if (targetScreen >= 1 && targetScreen <= 3) {
        activeScreen = targetScreen;
        if (targetScreen === 2) screenTwoView = null;
        if (typeof window.renderRoom === "function") window.renderRoom();
      }
      return true;
    }

    if (name === "openRawExtraction") {
      activeDocumentId = args[0] || null;
      screenTwoView = "extraction";
      activeScreen = 2;
    }

    if (name === "openSecurityReview") {
      screenTwoView = "security";
      activeScreen = 2;
      if (typeof window.renderRoom === "function") window.renderRoom();
      return true;
    }

    if (name === "editNormalizedField") {
      activeEditField = args[0] || null;
      if (typeof window.renderRoom === "function") window.renderRoom();
      queueMicrotask(() => document.querySelector(`[data-normalized-field-input="${activeEditField}"]`)?.focus());
      return true;
    }

    if (name === "cancelNormalizedFieldEdit") {
      activeEditField = null;
      if (typeof window.renderRoom === "function") window.renderRoom();
      return true;
    }

    if (name === "saveNormalizedField") {
      const [field, value] = args;
      const action = actionContext.updateDraftField;
      if (typeof action !== "function") return false;
      if (!String(value || "").trim()) {
        activeEditField = field;
        return false;
      }
      action(field, value);
      activeEditField = null;
      if (typeof window.renderRoom === "function") window.renderRoom();
      return true;
    }

    if (name === "confirmAndRunIntake") {
      const readOnly = isReadOnly({ currentUser: { role: actionContext?.currentUser?.role } });
      if (readOnly) return false;
      const confirmAction = actionContext["confirmIntake"] || actionContext["confirmRawIntake"];
      const runAction = actionContext["runCase"];
      if (typeof confirmAction === "function") {
        const confirmResult = confirmAction();
        if (confirmResult instanceof Promise) {
          confirmResult.then((confirmed) => {
            if (!confirmed || confirmed.revision_candidate) return;
            if (typeof runAction === "function") {
              runAction();
            }
          }).catch(err => {
            console.error("Failed to confirm intake", err);
          });
        }
      }
      return true;
    }

    // Security actions own the second step. A Founder may start the review
    // while an extracted document is open; switch the visible surface before
    // the async controller renders its loading/result state. Without this,
    // rawSecurityReview exists but the extraction view remains pinned and the
    // footer hides the only continuation action.
    if ([
      "loadSecurityReview",
      "previewPhraseRedaction",
      "applyPhraseRedaction",
      "confirmSecurityReview",
      "deferSecurityReview",
    ].includes(name)) {
      screenTwoView = "security";
      activeScreen = 2;
    }

    const action = actionContext[name];
    if (typeof action !== "function") return false;
    try {
      return action(...args);
    } catch (error) {
      if (typeof console !== "undefined" && typeof console.error === "function") {
        console.error("[Input Data] context action failed", name, error);
      }
      return false;
    }
  }

  function actionCall(name, args = []) {
    return `window.OPCMISRooms.input.dispatch(${JSON.stringify(name)},${args.map((arg) => JSON.stringify(arg)).join(",")})`;
  }

  function actionButton(label, name, args = [], options = {}) {
    const available = actionAvailable(name) || [
      "switchScreen",
      "confirmAndRunIntake",
      "openSecurityReview",
      "editNormalizedField",
      "cancelNormalizedFieldEdit",
      "saveNormalizedField",
    ].includes(name);
    const disabled = options.disabled || !available;
    const title = disabled && !options.disabled
      ? "Thao tác này chưa được expose trong context hiện tại."
      : options.title || "";
    const attributes = [
      `class="${escapeHtml(options.className || "input-data-room__button input-data-room__button--secondary")}"`,
      `type="button"`,
      `data-action="${escapeHtml(name)}"`,
      disabled ? "disabled" : `onclick="${escapeHtml(actionCall(name, args))}"`,
      title ? `title="${escapeHtml(title)}"` : "",
    ].filter(Boolean).join(" ");
    return `<button ${attributes}>${escapeHtml(label)}</button>`;
  }

  function statusLabel(value) {
    const status = text(value, "unknown").toLowerCase();
    switch (status) {
      case "decision_ready":
      case "ready": return "Sẵn sàng phân tích";
      case "approval_pending":
      case "pending_founder_approval": return "Chờ Founder phê duyệt";
      case "need_more_data": return "Cần bổ sung dữ liệu";
      case "not_matched": return "Chưa tìm thấy dữ liệu phù hợp";
      case "running":
      case "processing": return "Đang xử lý";
      case "uploading": return "Đang tải lên";
      case "queued":
      case "pending": return "Chờ trích xuất";
      case "extracting": return "Đang trích xuất";
      case "extracted":
      case "completed": return "Đã trích xuất";
      case "warning": return "Có cảnh báo";
      case "failed":
      case "error": return "Trích xuất lỗi";
      case "needs_review": return "Cần xác nhận";
      default: return "Cần bổ sung dữ liệu";
    }
  }

  function statusTone(value) {
    const status = text(value, "unknown").toLowerCase();
    if (["extracted", "completed"].includes(status)) return "success";
    if (["warning", "uploading", "extracting"].includes(status)) return "warning";
    if (["failed", "error"].includes(status)) return "danger";
    return "neutral";
  }

  function readinessLabel(value) {
    switch (text(value, "unknown").toLowerCase()) {
      case "decision_ready":
      case "ready":
      case "confirmed": return "Sẵn sàng phân tích";
      case "needs_review": return "Cần xác nhận";
      case "reviewable":
      case "intake_valid": return "Cần xác nhận";
      case "need_more_data": return "Cần bổ sung dữ liệu";
      case "failed":
      case "blocked": return "Bị chặn do lỗi";
      default: return "Cần bổ sung dữ liệu";
    }
  }

  function confidenceLabel(value) {
    switch (text(value, "unknown").toLowerCase()) {
      case "high": return "Cao";
      case "medium": return "Trung bình";
      case "low": return "Thấp";
      case "not_applicable": return "Không áp dụng";
      default: return "Chưa có";
    }
  }

  function sourceLabel(source, hasEvidence) {
    if (source === "system") return "Nguồn hệ thống";
    if (source === "inferred") return "Nguồn: Suy ra từ hồ sơ";
    return hasEvidence ? "Có nguồn" : "Chưa có nguồn";
  }

  function fieldLabel(field) {
    return fieldLabels[field] || text(field).replaceAll("_", " ");
  }

  function formatValue(field, value) {
    if (typeof value === "boolean") return value ? "Có" : "Không";
    if (field === "attached_documents" && Array.isArray(value)) {
      return value.map((item) => text(item, "")).filter(Boolean).join(" · ");
    }
    if (field === "estimated_contract_value" && typeof value === "number") {
      return `${new Intl.NumberFormat("vi-VN").format(value)} VND`;
    }
    if (typeof value === "string" && businessValueLabels[value]) {
      return businessValueLabels[value];
    }
    return text(value);
  }

  function formatFileType(filename, mimeType) {
    const suffix = text(filename, "").split(".").pop().toUpperCase();
    if (suffix && suffix.length <= 5) return suffix;
    if (text(mimeType).includes("pdf")) return "PDF";
    if (text(mimeType).includes("json")) return "JSON";
    return "FILE";
  }

  function sourceLocation(location) {
    const source = location || {};
    const parts = [];
    if (source.page !== null && source.page !== undefined) parts.push(`Trang ${source.page}`);
    if (source.sheet) parts.push(`Sheet ${source.sheet}`);
    if (source.cell_range) parts.push(`Ô ${source.cell_range}`);
    if (source.table_index !== null && source.table_index !== undefined) parts.push(`Bảng ${source.table_index}`);
    if (source.paragraph_index !== null && source.paragraph_index !== undefined) parts.push(`Đoạn ${source.paragraph_index}`);
    if (source.line_start !== null && source.line_start !== undefined) {
      parts.push(`Dòng ${source.line_start}${source.line_end ? `-${source.line_end}` : ""}`);
    }
    if (source.json_path) parts.push(`Vị trí ${source.json_path}`);
    if (source.heading) parts.push(source.heading);
    return parts.length ? parts.join(" · ") : "Vị trí nguồn chưa được cung cấp";
  }

  function caseId(context) {
    return text(
      context?.selectedCaseId ||
      context?.rawCase?.case_submission_id ||
      context?.rawDraft?.case_submission_id ||
      context?.dashboardPayload?.meta?.case_id,
      "Chưa chọn hồ sơ"
    );
  }

  function caseTitle(context) {
    return text(
      context?.rawCase?.case_title ||
      context?.rawDraft?.normalized_intake?.case_title ||
      context?.dashboardPayload?.zone_input_data?.intake_summary?.case_title,
      caseId(context)
    );
  }

  function caseStatus(context) {
    return text(
      context?.rawCase?.current_status ||
      context?.rawDraft?.status ||
      context?.dashboardPayload?.status?.dashboard_status,
      "Chưa bắt đầu"
    );
  }

  function uniqueCases(cases) {
    const seen = new Set();
    return (Array.isArray(cases) ? cases : []).filter((item) => {
      const id = item?.case_submission_id || item?.case_id || item?.latest_run?.run_id;
      if (!id || seen.has(id)) return false;
      seen.add(id);
      return true;
    });
  }

  function renderCaseSelector(context) {
    const cases = uniqueCases(context?.cases);
    const canCreate = context?.currentUser?.role !== "judge_viewer";
    if (!cases.length && !canCreate) return "";
    const selected = context?.rawCase?.case_submission_id || context?.rawDraft?.case_submission_id || context?.rawConfirmedIntake?.case_submission_id || caseId(context);
    const creating = !context?.rawCase && !context?.rawDraft && !context?.rawConfirmedIntake && !context?.dashboardPayload;
    if (creating) {
      return `
        <div class="input-data-room__case-picker" data-new-case-picker>
          <label for="input-data-case-select">Hồ sơ mới</label>
          <select id="input-data-case-select" disabled aria-label="Hồ sơ mới chưa được tạo">
            <option selected>Hồ sơ mới chưa được tạo</option>
          </select>
          ${canCreate ? actionButton("+ Tạo hồ sơ mới", "startNewCase", [], { className: "input-data-room__button input-data-room__button--secondary input-data-room__new-case" }) : ""}
        </div>
      `;
    }
    const options = cases.map((item) => {
      const id = item.case_submission_id || item.case_id || item.latest_run?.run_id;
      const label = item.case_title || item.label || item.customer_name || id;
      return `<option value="${escapeHtml(id)}" ${id === selected ? "selected" : ""}>${escapeHtml(label)} · ${escapeHtml(id)}</option>`;
    }).join("");
    const canSelect = actionAvailable("setRoom");
    const handler = canSelect
      ? `onchange="window.OPCMISRooms.input.dispatch('setRoom','input',this.value)"`
      : "disabled title=\"Context chưa expose thao tác đổi hồ sơ.\"";
    return `
      <div class="input-data-room__case-picker">
        <label for="input-data-case-select">Hồ sơ đang xem</label>
        <select id="input-data-case-select" ${handler}>${options}</select>
        ${canCreate ? actionButton("+ Tạo hồ sơ mới", "startNewCase", [], { className: "input-data-room__button input-data-room__button--secondary input-data-room__new-case" }) : ""}
      </div>
    `;
  }

  function documents(context) {
    return Array.isArray(context?.documents) ? context.documents : [];
  }

  function sourceControlsActive(context) {
    const hasPersistedCaseData = Boolean(
      context?.rawCase ||
      context?.rawDraft ||
      context?.rawConfirmedIntake ||
      context?.dashboardPayload ||
      documents(context).length
    );
    return !hasPersistedCaseData && Boolean(context?.inputSourceMarkup || context?.inputModeControls);
  }

  function isReadOnly(context) {
    return text(context?.currentUser?.role).toLowerCase() === "judge_viewer";
  }

  function evidenceBlocks(context) {
    return documents(context).flatMap((document) =>
      (Array.isArray(document?.blocks) ? document.blocks : []).map((block) => ({
        ...block,
        filename: document.filename,
        document_id: document.document_id,
      }))
    );
  }

  function renderStep(step, state, label, detail, isActive, index) {
    const clickHandler = `onclick="${escapeHtml(actionCall("switchScreen", [index]))}"`;
    return `
      <li class="input-data-room__step input-data-room__step--${escapeHtml(state)} ${isActive ? "input-data-room__step--active" : ""}" data-step-state="${escapeHtml(state)}" ${clickHandler} style="cursor: pointer;">
        <span class="input-data-room__step-number">${escapeHtml(step)}</span>
        <span><strong>${escapeHtml(label)}</strong><small>${escapeHtml(detail)}</small></span>
      </li>
    `;
  }

  function pipelineState(context) {
    const docs = documents(context);
    const hasDraft = Boolean(context?.rawDraft);
    const resumePending = Boolean(context?.intakeWorkflow?.resume_available)
      && !context?.rawConfirmedIntake;
    const hasPayload = Boolean(context?.dashboardPayload) && !resumePending;
    const statuses = docs.map((item) => text(item?.extraction_status || item?.status, "pending").toLowerCase());
    const hasFailure = statuses.some((item) => ["failed", "error"].includes(item));
    const hasWarning = statuses.includes("warning") || docs.some((item) => (item?.warnings || []).length);
    const allExtracted = docs.length > 0 && statuses.every((item) => ["extracted", "completed"].includes(item));
    return {
      source: !docs.length ? "idle" : hasFailure ? "error" : hasWarning ? "warning" : allExtracted ? "complete" : "processing",
      extracted: hasFailure ? "error" : hasDraft || hasPayload ? "complete" : allExtracted ? "processing" : "idle",
      review: context?.rawDraft?.status === "confirmed" || hasPayload ? "complete" : hasDraft ? "warning" : "idle",
    };
  }

  function renderStepper(context) {
    const states = pipelineState(context);
    const extractedCount = documents(context).filter((item) => ["extracted", "completed"].includes(text(item?.extraction_status || item?.status).toLowerCase())).length;
    return `
      <ol class="input-data-room__steps" aria-label="Quy trình xử lý hồ sơ">
        ${renderStep("1", states.source, "Tài liệu hồ sơ", `${documents(context).length} tài liệu`, activeScreen === 1, 1)}
        <span class="input-data-room__step-arrow" aria-hidden="true">→</span>
        ${renderStep("2", states.extracted, "Nội dung đã trích xuất", `${extractedCount}/${documents(context).length} file đã trích xuất`, activeScreen === 2, 2)}
        <span class="input-data-room__step-arrow" aria-hidden="true">→</span>
        ${renderStep("3", states.review, "Kiểm tra và xác nhận", readinessLabel(context?.rawDraft?.readiness?.status || context?.dashboardPayload?.status?.readiness_status || context?.rawDraft?.status), activeScreen === 3, 3)}
      </ol>
    `;
  }

  function renderDocument(document, context) {
    const extractionStatus = document?.extraction_status || document?.status || "pending";
    const warnings = Array.isArray(document?.warnings) ? document.warnings : [];
    const retry = !isReadOnly(context) && ["failed", "error", "warning"].includes(text(extractionStatus).toLowerCase())
      ? actionButton("Thử lại file này", "retryExtraction", [document.document_id], { className: "input-data-room__button input-data-room__button--quiet" })
      : "";
    const regroup = !isReadOnly(context)
      && actionAvailable("retryExtraction")
      && formatFileType(document.filename, document.mime_type) === "XLSX"
      && ["extracted", "completed"].includes(text(extractionStatus).toLowerCase())
      ? actionButton("GOM LẠI BẢNG", "retryExtraction", [document.document_id], {
        className: "input-data-room__button input-data-room__button--quiet",
        title: "Trích xuất lại XLSX theo block bảng đã gom; cần rà soát an toàn lại sau đó.",
      })
      : "";
    const details = [formatFileType(document.filename, document.mime_type)];
    if (document.size_bytes) details.push(`${document.size_bytes} bytes`);
    if (document.page_count) details.push(`${document.page_count} trang`);
    if (document.sheet_count) details.push(`${document.sheet_count} sheet`);
    const canOpen = Boolean(document?.document_id)
      && ["extracted", "completed", "warning", "failed", "error"].includes(text(extractionStatus).toLowerCase())
      && actionAvailable("openRawExtraction");
    const select = canOpen
      ? `<button type="button" class="input-data-room__document-select ${activeDocumentId === document.document_id ? "is-selected" : ""}" data-action="openRawExtraction" onclick="${escapeHtml(actionCall("openRawExtraction", [document.document_id]))}">Xem nội dung</button>`
      : "";
    return `
      <li class="input-data-room__document" data-document-id="${escapeHtml(document.document_id)}" data-extraction-status="${escapeHtml(extractionStatus)}">
        <span class="input-data-room__file-icon">${escapeHtml(formatFileType(document.filename, document.mime_type))}</span>
        <span class="input-data-room__document-main">
          <strong>${escapeHtml(document.filename)}</strong>
          <small>${escapeHtml(details.join(" · "))}</small>
          <span class="input-data-room__document-status input-data-room__document-status--${escapeHtml(statusTone(extractionStatus))}">${escapeHtml(statusLabel(extractionStatus))}</span>
          ${warnings.length ? `<small class="input-data-room__warning-text">${escapeHtml(warnings.join(" "))}</small>` : ""}
        </span>
        <span class="input-data-room__document-actions">${select}${retry}${regroup}</span>
      </li>
    `;
  }

  function renderDocumentsColumn(context) {
    const docs = documents(context);
    const creationControlsActive = sourceControlsActive(context);
    const uploadAction = !creationControlsActive && !isReadOnly(context) && actionAvailable("uploadDocuments")
      ? "uploadDocuments"
      : !creationControlsActive && !isReadOnly(context) && actionAvailable("selectDocuments")
        ? "selectDocuments"
        : "";
    const fileInput = creationControlsActive ? "" : `
      <input class="input-data-room__file-input" type="file" multiple accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.json,application/pdf,text/csv,application/csv,text/plain,text/markdown,application/json" ${uploadAction ? `onchange="${escapeHtml(actionCall(uploadAction, ["__FILES__"]).replace('"__FILES__"', "Array.from(this.files || [])"))}"` : "disabled"} />
      <span class="input-data-room__dropzone-action">${uploadAction ? "Chọn tài liệu" : "Chọn tài liệu"}</span>
    `;
    const actionGap = creationControlsActive
      ? ""
      : isReadOnly(context)
      ? `<small class="input-data-room__context-gap">Judge Viewer chỉ được xem tài liệu và trạng thái; không thể thay đổi hồ sơ.</small>`
      : uploadAction
        ? ""
        : `<small class="input-data-room__context-gap">Context hiện tại chưa cung cấp thao tác tải tài liệu; dữ liệu đang hiển thị ở chế độ đọc.</small>`;
    return `
      <section class="input-data-room__column" aria-labelledby="input-documents-heading">
        <div class="input-data-room__column-heading"><div><h3 id="input-documents-heading">Tài liệu hồ sơ</h3><p>Tài liệu gốc và trạng thái trích xuất theo từng file.</p></div><strong class="input-data-room__count">${docs.length}</strong></div>
        ${creationControlsActive ? "" : `<label class="input-data-room__dropzone">
          <span class="input-data-room__dropzone-icon" aria-hidden="true">↑</span>
          <strong>Kéo thả hoặc chọn nhiều tài liệu</strong>
          <small>${supportedFormats.join(" · ")}</small>
          ${fileInput}
        </label>`}
        ${actionGap}
        ${docs.length ? `<ul class="input-data-room__documents">${docs.map((document) => renderDocument(document, context)).join("")}</ul>` : `<div class="input-data-room__empty"><strong>Chưa có tài liệu hồ sơ</strong><p>Tải thư đề nghị, hồ sơ doanh nghiệp, dự thảo hợp đồng, kế hoạch tài chính hoặc tài liệu liên quan.</p></div>`}
        ${context?.rawCase ? `<div class="input-data-room__case-meta"><span>Hồ sơ</span><strong>${escapeHtml(context.rawCase.case_title || caseId(context))}</strong><small>${escapeHtml(context.rawCase.case_submission_id || caseId(context))}</small></div>` : ""}
      </section>
    `;
  }

  function renderExtractionBlock(block) {
    const content = block?.content || block?.masked_preview || "Chưa có nội dung trích xuất.";
    return `<article class="input-data-room__extraction-block" data-evidence-id="${escapeHtml(block?.evidence_id)}">
      <header><strong>${escapeHtml(block?.content_type || "Nội dung")}</strong><span>${escapeHtml(block?.evidence_id || "")}</span></header>
      <pre>${escapeHtml(content)}</pre>
      <small>Vị trí nguồn: ${escapeHtml(sourceLocation(block?.source_location))}</small>
    </article>`;
  }

  function renderExtractedColumn(context) {
    const docs = documents(context);
    const selectedId = context?.rawExtractionPreview?.document_id || activeDocumentId || docs.find((item) => ["extracted", "completed"].includes(text(item?.extraction_status || item?.status).toLowerCase()))?.document_id;
    const selected = docs.find((item) => item?.document_id === selectedId) || null;
    const preview = context?.rawExtractionPreview && context.rawExtractionPreview.document_id === selectedId
      ? context.rawExtractionPreview
      : null;
    const blocks = Array.isArray(preview?.blocks) ? preview.blocks : [];
    const warningText = items(preview?.warnings).join(" ");
    const securityReviewShortcut = context?.rawSecurityReview
      ? actionButton("QUAY LẠI RÀ SOÁT BẢN AN TOÀN", "openSecurityReview", [], {
          className: "input-data-room__button input-data-room__button--secondary",
        })
      : "";
    return `<section class="input-data-room__extraction" aria-labelledby="input-extracted-heading">
      <aside class="input-data-room__extraction-list">
        <div class="input-data-room__column-heading"><div><h3 id="input-extracted-heading">Nội dung đã trích xuất</h3><p>Chọn từng file để xem toàn bộ nội dung trước khi chuẩn hóa.</p></div><strong class="input-data-room__count">${docs.length}</strong></div>
        ${securityReviewShortcut}
        <ul class="input-data-room__documents">${docs.map((document) => renderDocument(document, context)).join("")}</ul>
      </aside>
      <div class="input-data-room__extraction-viewer" aria-live="polite">
        ${selected ? `<header><div><strong>${escapeHtml(selected.filename)}</strong><small>${escapeHtml(formatFileType(selected.filename, selected.mime_type))} · ${escapeHtml(preview?.extractor || selected.extractor || "extractor")}</small></div><span>${blocks.length} block</span></header>` : ""}
        ${warningText ? `<p class="input-data-room__warning-text">${escapeHtml(warningText)}</p>` : ""}
        ${blocks.length ? `<div class="input-data-room__extraction-scroll">${blocks.map(renderExtractionBlock).join("")}</div>` : `<div class="input-data-room__empty"><strong>${selected ? "Đang tải nội dung trích xuất" : "Chưa có file để xem"}</strong><p>${selected ? "Chọn lại file nếu nội dung chưa xuất hiện." : "Tải tài liệu và chờ trạng thái trích xuất hoàn tất."}</p></div>`}
      </div>
    </section>`;
  }

  function securityDetectorTone(span) {
    const detector = text(span?.detector, "manual").toLowerCase();
    return ["qwen", "rule_based", "manual"].includes(detector) ? detector : "manual";
  }

  function securityDetectorLabel(span) {
    return ({ qwen: "Qwen", rule_based: "Quy tắc", manual: "Founder" })[securityDetectorTone(span)] || "Founder";
  }

  function securitySafeFallbackRanges(content, spans) {
    const markers = [...String(content || "").matchAll(/\[SECRET\]|\[CONFIDENTIAL:[^\]]+\]|TOK-[A-Z]+-[A-F0-9]{8}/g)];
    return spans.map((span, index) => {
      const marker = markers[index];
      return marker ? { ...span, start: marker.index, end: marker.index + marker[0].length } : null;
    }).filter(Boolean);
  }

  function renderSecurityHighlight(content, spans, mode) {
    const value = String(content || "");
    const sourceSpans = items(spans);
    const hasSafeOffsets = mode === "safe" && sourceSpans.length > 0 && sourceSpans.every((span) => (
      Number.isInteger(span?.safe_start) && Number.isInteger(span?.safe_end)
    ));
    const ranges = mode === "safe"
      ? (hasSafeOffsets
        ? sourceSpans.map((span) => ({ ...span, start: span.safe_start, end: span.safe_end }))
        : securitySafeFallbackRanges(value, sourceSpans))
      : sourceSpans;
    const validRanges = ranges
      .filter((span) => Number.isInteger(span?.start) && Number.isInteger(span?.end) && span.start >= 0 && span.end > span.start && span.end <= value.length)
      .sort((left, right) => left.start - right.start || left.end - right.end);
    let cursor = 0;
    const rendered = [];
    for (const span of validRanges) {
      if (span.start < cursor) continue;
      rendered.push(escapeHtml(value.slice(cursor, span.start)));
      const detector = securityDetectorTone(span);
      const label = `${securityDetectorLabel(span)} · ${text(span.classification, "restricted")}`;
      rendered.push(`<mark class="input-data-room__security-highlight input-data-room__security-highlight--${escapeHtml(detector)}" title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}">${escapeHtml(value.slice(span.start, span.end))}</mark>`);
      cursor = span.end;
    }
    rendered.push(escapeHtml(value.slice(cursor)));
    return rendered.join("");
  }

  function renderSecurityReview(context) {
    const review = context?.rawSecurityReview;
    const readOnly = isReadOnly(context);
    if (!review) {
      return `<section class="input-data-room__security-review"><div><span class="input-data-room__eyebrow">SECURITY REVIEW</span><h3>Rà soát bản an toàn</h3><p>Hệ thống sẽ phát hiện, token hóa và che dữ liệu nhạy cảm trước khi gọi OpenAI.</p></div></section>`;
    }
    const qwenStatus = text(review?.detection_summary?.qwen_status, "not_configured");
    const status = text(review.status, "security_review_required");
    const statusLabel = status === "confirmed" ? "Đã xác nhận" : "Cần Founder xác nhận";
    const phrasePreview = context?.rawPhraseRedactionPreview;
    const phraseControl = !readOnly && status !== "confirmed"
      ? `<form class="input-data-room__phrase-redaction" onsubmit="event.preventDefault();window.OPCMISRooms.input.dispatch('previewPhraseRedaction',document.getElementById('security-redaction-phrase').value)">
          <div><strong>Che bổ sung theo cụm từ</strong><p>Nhập đúng cụm cần che; hệ thống sẽ tìm trên toàn bộ hồ sơ trước khi áp dụng.</p></div>
          <label><span>Cụm cần che</span><input id="security-redaction-phrase" type="text" minlength="2" required placeholder="Ví dụ: tên doanh nghiệp hoặc người liên hệ" /></label>
          <button type="submit" class="input-data-room__button input-data-room__button--secondary" data-action="previewPhraseRedaction">Xem trước</button>
          ${phrasePreview ? `<div class="input-data-room__phrase-preview" role="status">
            <strong>${escapeHtml(phrasePreview.occurrence_count)} lần xuất hiện trong ${escapeHtml(phrasePreview.document_count)} tài liệu</strong>
            <ul>${items(phrasePreview.matches).map((match) => `<li><span>${escapeHtml(match.filename)}</span><strong>${escapeHtml(match.occurrence_count)} lần</strong></li>`).join("")}</ul>
            ${actionButton("Che bổ sung", "applyPhraseRedaction", [phrasePreview.preview_id, phrasePreview.redaction_version_id], { className: "input-data-room__button input-data-room__button--primary" })}
          </div>` : ""}
        </form>`
      : "";
    const documentsMarkup = items(review.documents).map((document) => {
      const blocks = items(document.blocks);
      return `<article class="input-data-room__security-document"><header><strong>${escapeHtml(document.filename || document.document_id)}</strong><small>${blocks.length} block</small></header>${blocks.map((block) => {
        const spans = items(block.spans);
        const detectorLegend = Object.entries(spans.reduce((counts, span) => {
          const detector = securityDetectorTone(span);
          counts[detector] = (counts[detector] || 0) + 1;
          return counts;
        }, {})).map(([detector, count]) => `<span class="input-data-room__security-tag input-data-room__security-tag--${escapeHtml(detector)}">${escapeHtml(({ qwen: "Qwen đề xuất", rule_based: "Quy tắc", manual: "Founder bổ sung" })[detector] || detector)} · ${escapeHtml(count)} vùng</span>`).join("");
        const rawContent = block.raw_content || "Chỉ admin/Founder được xem nội dung gốc.";
        return `<div class="input-data-room__security-pair"><section class="input-data-room__security-pane input-data-room__security-pane--raw"><small>Bản gốc nội bộ · vùng được phát hiện</small><pre>${renderSecurityHighlight(rawContent, spans, "raw")}</pre></section><section class="input-data-room__security-pane input-data-room__security-pane--safe"><small>Bản an toàn gửi OpenAI · vùng đã che</small><pre>${renderSecurityHighlight(block.safe_content || "", spans, "safe")}</pre></section></div>${detectorLegend ? `<div class="input-data-room__security-tags" aria-label="Nguồn phát hiện vùng che">${detectorLegend}</div>` : ""}`;
      }).join("")}</article>`;
    }).join("");
    const qwenNotice = qwenStatus === "unavailable"
      ? `<p class="input-data-room__security-warning">Qwen detection unavailable. Founder cần hoàn tất rà soát thủ công trước khi xác nhận.</p>`
      : "";
    return `<section class="input-data-room__security-review" aria-label="Founder Security Review"><header><div><span class="input-data-room__eyebrow">FOUNDER SECURITY REVIEW</span><h3>Rà soát bản an toàn</h3><p>${escapeHtml(statusLabel)} · ${escapeHtml(review.redaction_version_id || "")}</p></div><span class="input-data-room__role-note">${escapeHtml(review.redaction_count || 0)} vùng đã che</span></header>${qwenNotice}<p class="input-data-room__security-meta">Policy: ${escapeHtml(review?.policy_source?.data_class_sheet || "20_DATA_CLASS")} · ${escapeHtml(review?.policy_source?.masking_examples_sheet || "21_MASKING_EXAMPLES")}</p>${phraseControl}<div class="input-data-room__security-scroll">${documentsMarkup || "<p>Chưa có block trích xuất để rà soát.</p>"}</div></section>`;
  }

  function normalizedFields(context) {
    const draft = context?.rawDraft;
    if (draft?.normalized_intake) return { values: draft.normalized_intake, confidence: draft.field_confidence || {}, evidenceMap: draft.evidence_map || {} };
    const input = context?.dashboardPayload?.zone_input_data || {};
    const customer = input.matched_entities?.customer || {};
    const contract = input.matched_entities?.contract || {};
    const values = {
      customer_name: customer.customer_name || customer.customer_id,
      contract_id: contract.contract_id,
      opportunity_description: contract.description,
      estimated_contract_value: contract.contract_value,
      payment_terms: contract.payment_terms,
    };
    return { values, confidence: {}, evidenceMap: {} };
  }

  function renderNormalizedField(field, value, confidence, evidenceMap, readOnly, fieldSource, hasConflict) {
    const hasEvidence = Array.isArray(evidenceMap[field]) && evidenceMap[field].length > 0;
    const canEdit = !readOnly && actionAvailable("updateDraftField");
    const hasValue = value !== null && value !== undefined && String(value).trim() !== "";
    const isEditing = canEdit && (activeEditField === field || !hasValue);
    const editor = isEditing
      ? `<span class="input-data-room__field-edit">
          <input class="input-data-room__field-editor" data-normalized-field-input="${escapeHtml(field)}" value="${escapeHtml(value)}" aria-label="Chỉnh sửa ${escapeHtml(fieldLabel(field))}" placeholder="Nhập giá trị Founder xác nhận" />
          <button type="button" class="input-data-room__button input-data-room__button--quiet" onclick="${escapeHtml(actionCall("saveNormalizedField", [field, "__VALUE__"]).replace('"__VALUE__"', "this.parentElement.querySelector('input').value"))}">Lưu</button>
          <button type="button" class="input-data-room__button input-data-room__button--quiet" onclick="${escapeHtml(actionCall("cancelNormalizedFieldEdit"))}">Hủy</button>
        </span>`
      : "";
    const editAction = canEdit && !isEditing
      ? actionButton("Sửa", "editNormalizedField", [field], { className: "input-data-room__button input-data-room__button--quiet" })
      : "";
    const source = fieldSource || (hasEvidence ? "evidence" : "none");
    const effectiveConfidence = hasValue && (source === "evidence" || source === "inferred") ? (confidence || "medium") : confidence;
    const confidenceDisplay = source === "system"
      ? `<span class="input-data-room__confidence input-data-room__confidence--not-applicable">${escapeHtml(confidenceLabel("not_applicable"))}</span>`
      : `<span class="input-data-room__confidence input-data-room__confidence--${escapeHtml(text(effectiveConfidence, "unknown"))}">${escapeHtml(confidenceLabel(effectiveConfidence))}</span>`;
    return `
      <li class="input-data-room__normalized-field" data-field="${escapeHtml(field)}">
        <span><small>${escapeHtml(fieldLabel(field))}</small><strong>${escapeHtml(hasValue ? formatValue(field, value) : "Cần Founder xác nhận")}</strong><em>${escapeHtml(sourceLabel(source, hasEvidence))}</em></span>
        ${confidenceDisplay}
        ${editAction}
        ${editor}
        ${hasConflict ? actionButton("So sánh", "openConflictDetail", [field], { className: "input-data-room__button input-data-room__button--quiet" }) : ""}
      </li>
    `;
  }

  function reviewIssues(context) {
    const draft = context?.rawDraft;
    const health = context?.dashboardPayload?.zone_input_data?.data_health || {};
    const confirmed = Boolean(context?.rawConfirmedIntake || draft?.status === "confirmed");
    if (confirmed) return { missing: [], conflicts: [] };
    const missing = draft?.missing_fields || health.missing_evidence || [];
    const correctionReasons = context?.rawCorrectionReasons || {};
    const conflicts = (draft?.conflicting_fields || []).filter(
      (conflict) => conflict?.requires_resolution !== false && !correctionReasons[conflict?.field],
    );
    return { missing, conflicts };
  }

  function renderIssueCallout(context) {
    const { missing, conflicts } = reviewIssues(context);
    if (!missing.length && !conflicts.length) return "";
    const conflictFields = conflicts.map((item) => item?.field).filter(Boolean).map(fieldLabel);
    const parts = [];
    if (missing.length) parts.push(`Thiếu: ${missing.map(fieldLabel).join(", ")}`);
    if (conflictFields.length) parts.push(`Mâu thuẫn: ${conflictFields.join(", ")}`);
    const conflictActions = conflicts.map((conflict) => `
      <div class="input-data-room__issue-row">
        <span><strong>${escapeHtml(fieldLabel(conflict?.field))}</strong><small>${escapeHtml(conflict?.note || conflict?.recommendation || "Các nguồn đang có giá trị cần người phụ trách xác nhận.")}</small></span>
        ${actionButton("Xử lý mâu thuẫn", "openConflictDetail", [conflict?.field || ""], { className: "input-data-room__button input-data-room__button--quiet" })}
      </div>
    `).join("");
    return `<div class="input-data-room__issue" role="status"><strong>Cần kiểm tra trước khi xác nhận</strong><p>${escapeHtml(parts.join(". "))}.</p>${conflictActions}</div>`;
  }

  function renderConflictModal(context) {
    const field = context?.activeConflictField;
    if (!field) return "";
    const conflict = (context?.rawDraft?.conflicting_fields || []).find((item) => item?.field === field);
    if (!conflict) return "";
    const documents = context?.rawDocuments || [];
    const evidenceRows = (conflict.values || []).map((candidate) => {
      const value = formatValue(field, candidate?.value ?? candidate);
      const evidenceId = candidate?.evidence_id || (candidate?.evidence_ids || [])[0] || "";
      const document = documents.find((item) => (item.blocks || []).some((block) => block.evidence_id === evidenceId));
      const block = document?.blocks?.find((item) => item.evidence_id === evidenceId);
      const location = block?.source_location
        ? Object.entries(block.source_location).filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `${k}: ${v}`).join(" · ")
        : "";
      return `
        <li class="input-data-room__conflict-evidence">
          <strong>${escapeHtml(document?.filename || "Tài liệu nguồn")}</strong>
          <small>${escapeHtml(evidenceId)}${location ? ` · ${escapeHtml(location)}` : ""}</small>
          <span>${escapeHtml(value)}</span>
        </li>
      `;
    }).join("");
    const readOnly = text(context?.currentUser?.role).toLowerCase() === "judge_viewer";
    const actions = readOnly ? "" : `
      <div class="input-data-room__conflict-actions">
        ${actionButton("Chấp nhận đề xuất", "resolveConflict", [field, "accept_suggestion", conflict.recommended_value, "Founder chấp nhận giá trị đề xuất hệ thống", conflict.evidence_ids || []], { className: "input-data-room__button input-data-room__button--primary" })}
        <label class="input-data-room__conflict-alternative">
          <span>Nhập giá trị khác</span>
          <input type="text" id="conflict-alternative-value" placeholder="Giá trị thay thế" />
          <textarea id="conflict-alternative-reason" placeholder="Lý do chọn giá trị này"></textarea>
          <button type="button" class="input-data-room__button" onclick="window.OPCMISRooms.input.dispatch('resolveConflict', ${JSON.stringify(field)}, 'alternative_value', document.getElementById('conflict-alternative-value').value, document.getElementById('conflict-alternative-reason').value, ${JSON.stringify(conflict.evidence_ids || [])})">Gửi giá trị thay thế</button>
        </label>
        <label class="input-data-room__conflict-request">
          <span>Yêu cầu bổ sung hồ sơ</span>
          <textarea id="conflict-request-reason" placeholder="Ghi chú cho người phụ trách"></textarea>
          <button type="button" class="input-data-room__button input-data-room__button--quiet" onclick="window.OPCMISRooms.input.dispatch('resolveConflict', ${JSON.stringify(field)}, 'request_documents', null, document.getElementById('conflict-request-reason').value, ${JSON.stringify(conflict.evidence_ids || [])})">Yêu cầu bổ sung</button>
        </label>
      </div>
    `;
    return `
      <div class="input-data-room__modal-overlay" role="dialog" aria-modal="true" aria-label="Xử lý mâu thuẫn ${escapeHtml(fieldLabel(field))}">
        <div class="input-data-room__modal">
          <header>
            <h3>Xử lý mâu thuẫn: ${escapeHtml(fieldLabel(field))}</h3>
            ${actionButton("Đóng", "closeConflictDetail", [], { className: "input-data-room__button input-data-room__button--quiet" })}
          </header>
          <p class="input-data-room__conflict-note">${escapeHtml(conflict.note || "Các nguồn có giá trị khác nhau cho trường này.")}</p>
          <ul class="input-data-room__conflict-evidence-list">${evidenceRows}</ul>
          <p class="input-data-room__conflict-recommendation"><strong>Đề xuất hệ thống:</strong> ${escapeHtml(formatValue(field, conflict.recommended_value))} — ${escapeHtml(conflict.recommendation || "")}</p>
          ${actions}
        </div>
      </div>
    `;
  }

  function renderNormalizedColumn(context) {
    const normalized = normalizedFields(context);
    const values = { ...(normalized.values || {}) };
    // Missing required fields must be editable in the same review surface.
    // Otherwise readiness can correctly block a draft while leaving Admin no
    // way to supply the missing human-confirmed value.
    const missingFields = context?.rawDraft?.readiness?.missing_fields || context?.rawDraft?.missing_fields || [];
    // Readiness has a business-level customer_identity check, while the typed
    // intake accepts a concrete customer_name/customer_id/tax_code field.
    // Route the editor to customer_name so an Admin correction survives schema
    // validation and actually resolves the check.
    const editorFields = missingFields
      .filter((field) => !field.endsWith("_evidence"))
      .map((field) => ({
        customer_identity: "customer_name",
        opportunity_scope: "opportunity_description",
      }[field] || field));
    for (const field of editorFields) {
      if (field && !Object.prototype.hasOwnProperty.call(values, field)) values[field] = "";
    }
    const fields = Object.entries(values).filter(([field, value]) => (
      editorFields.includes(field) || (value !== null && value !== undefined && value !== "")
    ));
    const readOnly = text(context?.currentUser?.role).toLowerCase() === "judge_viewer";
    const canRenormalize = !readOnly
      && context?.rawSecurityReview?.status === "confirmed"
      && Boolean(context?.rawConfirmedIntake || context?.rawDraft?.status === "confirmed");
    const fieldSourceMap = context?.rawDraft?.field_source || {};
    const conflictFields = new Set((context?.rawDraft?.conflicting_fields || []).map((item) => item?.field));
    return `
      <section class="input-data-room__column" aria-labelledby="input-review-heading">
        <div class="input-data-room__column-heading"><div><h3 id="input-review-heading">Kiểm tra và xác nhận</h3><p>Thông tin đã chuẩn hóa, confidence và bằng chứng đi kèm.</p></div><span class="input-data-room__role-note">${readOnly ? "Chỉ xem" : "Có thể rà soát"}</span></div>
        <p class="input-data-room__legend"><small>Nguồn: căn cứ tạo ra giá trị. Độ tin cậy: mức chắc chắn sau đối chiếu với evidence.</small></p>
        <div class="input-data-room__review-scroll">${fields.length ? `<ul class="input-data-room__normalized-fields">${fields.map(([field, value]) => renderNormalizedField(field, value, normalized.confidence[field], normalized.evidenceMap, readOnly, fieldSourceMap[field], conflictFields.has(field))).join("")}</ul>` : `<div class="input-data-room__empty"><strong>Chưa có bản chuẩn hóa</strong><p>Thông tin hồ sơ sẽ xuất hiện sau khi tài liệu được xử lý.</p></div>`}</div>
        ${canRenormalize ? `<div class="input-data-room__re-normalize"><span>Bản chuẩn hóa này đã được xác nhận. Tạo bản mới từ Security Review hiện tại nếu cần áp dụng thay đổi chính sách.</span>${actionButton("CHUẨN HÓA LẠI", "normalizeCase", [caseId(context)], { className: "input-data-room__button input-data-room__button--quiet" })}</div>` : ""}
        ${renderIssueCallout(context)}
        ${renderEvidenceControls(context, readOnly)}
        ${renderConflictModal(context)}
      </section>
    `;
  }

  function renderEvidenceControls(context, readOnly) {
    const missing = context?.rawDraft?.readiness?.missing_fields || [];
    const targets = {
      opportunity_scope_evidence: ["opportunity_description", "Bằng chứng cho phạm vi cơ hội"],
      customer_identity_evidence: ["customer_name", "Bằng chứng nhận diện khách hàng"],
      estimated_contract_value_evidence: ["estimated_contract_value", "Bằng chứng giá trị thương mại"],
    };
    const pending = Object.entries(targets).filter(([code]) => missing.includes(code));
    if (!pending.length) return "";
    const documentReferences = (context?.rawDocuments || []).flatMap((document) =>
      (document.blocks || []).map((block) => ({ id: block.evidence_id, filename: document.filename })).filter((item) => item.id),
    );
    // Persisted case summaries intentionally omit extracted text/blocks. The
    // active extraction viewer is the safe source for a human-selected ref.
    const previewReferences = (context?.rawExtractionPreview?.blocks || []).map((block) => ({
      id: block.evidence_id,
      filename: context?.rawExtractionPreview?.filename || "Tài liệu đang xem",
    })).filter((item) => item.id);
    const references = [...new Map([...documentReferences, ...previewReferences].map((item) => [item.id, item])).values()];
    if (readOnly) return `<p class="input-data-room__read-only-note">Cần gắn bằng chứng cho các trường đang thiếu nguồn.</p>`;
    return pending.map(([, [field, label]]) => `<label class="input-data-room__evidence-picker"><strong>${escapeHtml(label)}</strong><select onchange="${escapeHtml(actionCall("attachDraftEvidence", [field, "__VALUE__"]).replace('"__VALUE__"', "this.value"))}"><option value="">Chọn Evidence ID đã trích xuất</option>${references.map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.id)} · ${escapeHtml(item.filename || "Tài liệu nguồn")}</option>`).join("")}</select><small>Chỉ có thể chọn bằng chứng đã trích xuất từ hồ sơ này.</small></label>`).join("");
  }

  function getReadiness(context) {
    return context?.rawDraft?.readiness || null;
  }

  function renderReadinessBar(context) {
    const readiness = getReadiness(context);
    if (!readiness) return "";
    const checks = Array.isArray(readiness.checks) ? readiness.checks : [];
    const passed = checks.filter((check) => check.passed).length;
    const unresolved = Array.isArray(readiness.unresolved_conflicts) ? readiness.unresolved_conflicts : [];
    const missing = Array.isArray(readiness.missing_fields) ? readiness.missing_fields : [];
    const canStart = Boolean(readiness.can_start_analysis);
    const outstanding = unresolved.length + missing.length;
    const displayScore = !canStart && Number(readiness.score) >= 100
      ? `${passed}/${checks.length}`
      : `${escapeHtml(readiness.score)}%`;
    const action = !readiness.can_start_analysis && unresolved.length
      ? actionButton("XỬ LÝ MÂU THUẪN", "openConflictDetail", [unresolved[0]], { className: "input-data-room__button input-data-room__button--secondary" })
      : !readiness.can_start_analysis && missing.length
        ? actionButton("BỔ SUNG HỒ SƠ", "switchScreen", [1], { className: "input-data-room__button input-data-room__button--secondary" })
        : "";
    return `<section class="input-data-room__readiness-section" aria-label="Mức độ sẵn sàng">
      <header><div><span>Mức độ sẵn sàng</span><strong>${displayScore}</strong><small>${canStart ? `${passed}/${checks.length} điều kiện bắt buộc đã đạt · Sẵn sàng phân tích` : `Chưa sẵn sàng phân tích · Còn ${outstanding || "một"} mục cần xử lý trước khi chạy Agent Workflow`}</small></div>${action}</header>
      <div class="input-data-room__readiness-progress" aria-hidden="true"><span style="width:${canStart ? Math.max(0, Math.min(100, Number(readiness.score) || 0)) : Math.max(0, Math.min(100, checks.length ? (passed / checks.length) * 100 : 0))}%"></span></div>
      <ul>${checks.filter((check) => !check.passed).map((check) => `<li><strong>${escapeHtml(check.label)}</strong><span>${escapeHtml(check.detail)}</span></li>`).join("") || "<li class=\"is-ready\"><strong>Tất cả điều kiện bắt buộc đã đạt.</strong></li>"}</ul>
    </section>`;
  }

  function primaryAction(context) {
    const docs = documents(context);
    const draft = context?.rawDraft;
    const payload = context?.dashboardPayload;
    const readOnly = text(context?.currentUser?.role).toLowerCase() === "judge_viewer";
    const resume = context?.intakeWorkflow || {};

    if (!readOnly && resume.resume_available && !resume.supplement_received) {
      return actionButton("BỔ SUNG HỒ SƠ", "switchScreen", [1], {
        className: "input-data-room__button input-data-room__button--primary",
      });
    }

    if ((payload || draft?.status === "confirmed") && !resume.requires_renormalization && !resume.resume_available) {
      return actionButton("Xem Agent Workflow", "setRoom", ["agents", caseId(context)], { className: "input-data-room__button input-data-room__button--primary" });
    }
    if (readOnly) {
      return `<span class="input-data-room__read-only-note">Chế độ chỉ xem · Chờ người phụ trách xác nhận. Theo dõi dữ liệu và kết quả đã được Admin ghi nhận.</span>`;
    }

    if (activeScreen === 1) {
      if (!docs.length) {
        return actionButton("Chọn tài liệu", "selectDocuments", [], { className: "input-data-room__button input-data-room__button--primary" });
      }
      return actionButton("XEM NỘI DUNG ĐÃ TRÍCH XUẤT", "switchScreen", [2], { className: "input-data-room__button input-data-room__button--primary" });
    }
    
    if (activeScreen === 2) {
      const extracting = docs.some((item) => ["pending", "queued", "processing", "extracting", "uploading"].includes(text(item?.extraction_status || item?.status).toLowerCase()));
      const extracted = docs.some((item) => ["extracted", "completed"].includes(text(item?.extraction_status || item?.status).toLowerCase()));
      const review = context?.rawSecurityReview;
      if (!review) return actionButton(context?.loading ? "ĐANG KIỂM TRA BẢN AN TOÀN…" : "KIỂM TRA BẢN AN TOÀN", "loadSecurityReview", [], { className: "input-data-room__button input-data-room__button--primary", disabled: !extracted || extracting || context?.loading });
      if (review.status !== "confirmed") {
        return screenTwoView === "extraction"
          ? actionButton("TIẾP TỤC RÀ SOÁT BẢN AN TOÀN", "openSecurityReview", [], { className: "input-data-room__button input-data-room__button--primary" })
          : `${actionButton("LƯU ĐỂ BỔ SUNG", "deferSecurityReview", [], { className: "input-data-room__button input-data-room__button--quiet" })}${actionButton("XÁC NHẬN BẢN AN TOÀN", "confirmSecurityReview", [], { className: "input-data-room__button input-data-room__button--primary" })}`;
      }
      return actionButton(resume.resume_available ? "CHUẨN HÓA HỒ SƠ BỔ SUNG" : "CHUẨN HÓA THÔNG TIN", "normalizeCase", [caseId(context)], { className: "input-data-room__button input-data-room__button--primary", disabled: !extracted || extracting || context?.loading, title: !extracted ? "Cần ít nhất một file trích xuất thành công." : extracting ? "Đang chờ các file bắt buộc hoàn tất trích xuất." : "" });
    }

    // Screen 3
    if (!draft) {
      return actionButton("QUAY LẠI NỘI DUNG ĐÃ TRÍCH XUẤT", "switchScreen", [2], { className: "input-data-room__button input-data-room__button--primary" });
    }

    const readiness = getReadiness(context);
    
    if (!readiness?.can_start_analysis) {
      return actionButton(resume.resume_available ? "TIẾP TỤC PHÂN TÍCH" : "Bắt đầu phân tích", "confirmAndRunIntake", [], { className: "input-data-room__button input-data-room__button--primary", disabled: true, title: "Hồ sơ chưa đạt 100% mức độ sẵn sàng." });
    }

    return actionButton(resume.resume_available ? "TIẾP TỤC PHÂN TÍCH" : "Bắt đầu phân tích", "confirmAndRunIntake", [], { className: "input-data-room__button input-data-room__button--primary" });
  }

  function renderStageAction(context) {
    const readiness = context?.dashboardPayload?.status?.readiness_status || context?.rawDraft?.status;
    const { missing, conflicts } = reviewIssues(context);
    const hasMissing = Boolean(missing.length || conflicts.length);
    const guidance = context?.error
      ? "Có lỗi ở bước hiện tại. Dữ liệu đã nhận vẫn được giữ lại để xử lý tiếp."
      : hasMissing
        ? "Bổ sung hoặc giải quyết các trường đang được đánh dấu trước khi xác nhận."
        : readiness
          ? readinessLabel(readiness)
          : "Hồ sơ chỉ được chuyển sang Agent sau khi người phụ trách xác nhận.";
    return `<section class="input-data-room__stage-action" aria-label="Hành động bước hiện tại"><span>${escapeHtml(guidance)}</span><div>${primaryAction(context)}</div></section>`;
  }

  function renderSourceControls(context) {
    if (!sourceControlsActive(context)) return "";
    const modeTabs = context?.inputModeControls || "";
    const sourceMarkup = context?.inputSourceMarkup || "";
    if (!modeTabs && !sourceMarkup) return "";
    return `
      <section class="input-data-room__source-controls" aria-label="Nguồn đầu vào">
        ${modeTabs}
        ${sourceMarkup ? `<div class="input-data-room__source-panel">${sourceMarkup}</div>` : ""}
      </section>
    `;
  }

  function render(context) {
    const safeContext = context && typeof context === "object" ? context : {};
    actionContext = safeContext.actions && typeof safeContext.actions === "object" ? safeContext.actions : Object.freeze({});
    const docs = documents(safeContext);

    // Reset active screen if case ID has changed
    const currentCaseId = caseId(safeContext);
    if (currentCaseId !== lastCaseId) {
      activeScreen = null;
      lastCaseId = currentCaseId;
      activeDocumentId = safeContext?.rawExtractionPreview?.document_id || null;
      screenTwoView = null;
      activeEditField = null;
    }

    // Auto switch based on backend states
    if (activeScreen === null) {
      const hasDraft = Boolean(safeContext.rawDraft || safeContext.rawConfirmedIntake || safeContext.dashboardPayload);
      const isExtracting = safeContext.loading || docs.some(d => ["pending", "queued", "processing", "extracting", "uploading"].includes(String(d.extraction_status || d.status).toLowerCase()));
      if (hasDraft) {
        activeScreen = 3;
      } else if (docs.length > 0) {
        activeScreen = 2;
      } else {
        activeScreen = 1;
      }
    }

    const hasData = Boolean(docs.length || safeContext.rawCase || safeContext.rawDraft || safeContext.dashboardPayload);
    const errorBanner = safeContext.error
      ? `<div class="input-data-room__banner input-data-room__banner--error" role="alert"><strong>Không thể hoàn tất bước hiện tại</strong><span>${escapeHtml(safeContext.error)}</span></div>`
      : "";
    const loadingBanner = safeContext.loading
      ? `<div class="input-data-room__banner input-data-room__banner--loading" role="status">Đang cập nhật dữ liệu hồ sơ từ hệ thống.</div>`
      : "";
    const failureBanner = !safeContext.error && docs.some((item) => ["failed", "error"].includes(text(item?.extraction_status || item?.status).toLowerCase()))
      ? `<div class="input-data-room__banner input-data-room__banner--warning" role="status"><strong>Một tài liệu chưa xử lý được</strong><span>File lỗi được giữ riêng; các tài liệu khác vẫn có thể tiếp tục.</span></div>`
      : "";
    const fullEmpty = !hasData && !safeContext.loading && safeContext.error;
    const creationControlsActive = sourceControlsActive(safeContext);
    const showSecurityReview = Boolean(safeContext.rawSecurityReview) && screenTwoView !== "extraction";
    const stagedContent = creationControlsActive ? "" : `
      ${renderStepper(safeContext)}
      ${renderStageAction(safeContext)}
      ${fullEmpty ? `<div class="input-data-room__full-empty"><strong>Chưa thể tải dữ liệu hồ sơ</strong><p>Kiểm tra lại phiên truy cập hoặc mở một hồ sơ khác.</p></div>` : `
        <div class="input-data-room__screens input-data-room__columns">
          <div class="input-data-room__screen input-data-room__screen--1 ${activeScreen === 1 ? "input-data-room__screen--active" : ""}">
            ${renderDocumentsColumn(safeContext)}
          </div>
          <div class="input-data-room__screen input-data-room__screen--2 ${activeScreen === 2 ? "input-data-room__screen--active" : ""}">
            ${showSecurityReview ? renderSecurityReview(safeContext) : renderExtractedColumn(safeContext)}
          </div>
          <div class="input-data-room__screen input-data-room__screen--3 ${activeScreen === 3 ? "input-data-room__screen--active" : ""}">
            ${renderNormalizedColumn(safeContext)}
            ${renderReadinessBar(safeContext)}
          </div>
        </div>
      `}
    `;

    return `
      <section class="input-room input-data-room" aria-label="Input Data">
        ${renderCaseSelector(safeContext)}
        ${renderSourceControls(safeContext)}
        ${loadingBanner}${errorBanner}${failureBanner}
        ${stagedContent}
      </section>
    `;
  }

  rooms.input = { render, dispatch };
})();
