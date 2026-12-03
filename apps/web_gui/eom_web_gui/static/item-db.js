import {selectedFinalSourcePlacement} from "./item-db-draft.js";
import {createItemDbAssembly} from "./item-db-assembly.js";
import {itemDbSimilaritySelection} from "./item-db-similarity.js";
import {createItemDbSimilarityList} from "./item-db-similarity-list.js";

const DB_TABS = Object.freeze({
  search: ["#item-db-search-tab", "#item-db-search-panel"],
  assembly: ["#item-db-assembly-tab", "#item-db-assembly-panel"],
  similarity: ["#item-db-similarity-tab", "#item-db-similarity-panel"],
});

const MATCH_LABELS = Object.freeze({
  MATCHED: "파일 연결됨",
  MATCHED_DETECTED_HWPX: "파일 연결됨 · HWPX",
  MATCHED_IDENTICAL_COPIES: "파일 연결됨 · 동일 복사본",
  REJECTED: "반려",
  REJECTION_AMBIGUOUS: "반려 여부 확인 필요",
  DRAFT_ONLY: "최종본 없음",
  LINK_UNSUPPORTED: "파일 형식 확인 필요",
  DOCUMENT_MISSING: "파일 없음",
  NAME_MISMATCH: "파일 대응 확인 필요",
  CONTENT_CONFLICT: "파일 내용 확인 필요",
  FORMAT_MISMATCH: "파일 형식 불일치",
});

const CELL_LABELS = Object.freeze({
  A: "번호", B: "검토 난이도 1", C: "검토 난이도 2", D: "검토 난이도 3",
  E: "검토 난이도 4", F: "반려 사유", G: "교사 확인", H: "배점",
  I: "출제 의도", J: "평균 난이도", K: "원본 그림 파일", L: "1교",
  M: "2교", N: "3교", O: "학년", P: "시행 월", Q: "대단원",
  R: "소단원", S: "시행 연도", T: "고난도 여부", V: "교재 분류",
  U: "고유번호", W: "기출 변형 여부", X: "반려 여부", Y: "문항 분류", Z: "분야",
  AA: "자동 번호", AB: "작업자", AC: "출제일", AD: "출제자",
  AE: "지정 탐구", AF: "특이사항",
});
const FIELD_ORDER = ["U", "Q", "R", "Z", "Y", "V", "O", "AD", "AC", "J", "H", "X", "L", "M", "N"];
const FILTER_FIELDS = [...FIELD_ORDER, ...Object.keys(CELL_LABELS).filter((value) => !FIELD_ORDER.includes(value))];
const FILTER_OPERATORS = Object.freeze({
  EQ: "같음", NE: "다름", CONTAINS: "포함", IS_EMPTY: "값 없음", IS_NOT_EMPTY: "값 있음",
});
const SEARCH_FIELDS = ["MATCH_STATUS", ...FILTER_FIELDS];
const APPROVAL_LABELS = Object.freeze({UNREGISTERED: "등록 전", DRAFT: "초안",
  IN_REVIEW: "승인 대기", APPROVED: "승인 완료", REJECTED: "반려",
  SUPERSEDED: "이전 승인 버전", RETIRED: "보관 종료"});
const approvalLabel = (registration) => APPROVAL_LABELS[registration?.approval_state || "UNREGISTERED"];

function node(document, tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

export function createItemDb({document, api, openRegisteredItem, canVary = () => false, addVariationSelection = () => {}, canReadSource, similaritySearches, previewRegisteredItem, canPrint = () => false, canPlan = () => false, planningSelectionHint = () => null, onPlanningSelection = () => false, onPlanningSelections = () => false}) {
  const $ = (selector) => document.querySelector(selector);
  let cursor = null;
  let query = "";
  let loaded = false;
  let lastSourceAccess = null;
  let sequence = 0;
  let detailSequence = 0;
  let resultCount = 0;
  let selectedRow = null;
  let selectedItem = null;
  let assemblyLoaded = false;
  let filterChoices = new Map();
  let filterOptionsSequence = 0;
  let filterOptionsLoaded = false;
  let filterOptionsPending = false;
  let planningRequest = null;
  const filterControlUpdates = new Set();
  const assembly = createItemDbAssembly({document, api, activate: activateTab, message, canPrint, canPlan, planningSelectionHint, onPlanningSelections});
  const similarity = createItemDbSimilarityList({
    document, searches: similaritySearches, activate: activateTab,
    async previewSelection(pointer, root, isCurrent) {
      if (pointer.kind === "GRAPH_ITEM") return previewRegisteredItem(pointer, root, isCurrent);
      const detail = await api(`/item-db/external-sources/${encodeURIComponent(pointer.source_id)}`);
      if (!isCurrent()) return;
      if (detail.entry.source_revision_id !== pointer.source_revision_id || detail.entry.observation_sha256 !== pointer.observation_sha256) {
        throw new Error("기준 문항의 원본 버전이 바뀌었습니다.");
      }
      const placement = selectedFinalSourcePlacement(detail);
      if (!placement) throw new Error("미리보기로 열 수 있는 최종본이 없습니다.");
      await api(`/item-db/external-sources/${encodeURIComponent(pointer.source_id)}/editions/${placement.edition}/preview?source_revision_id=${encodeURIComponent(pointer.source_revision_id)}`, {method: "POST", mutation: true});
      if (!isCurrent()) return;
      const frame = node(document, "iframe", "item-db-similarity-pdf");
      frame.title = `기준 문항 ${detail.entry.external_number} PDF 미리보기`;
      frame.src = `/studio/api/v1/item-db/external-sources/${encodeURIComponent(pointer.source_id)}/editions/${placement.edition}/preview.pdf?source_revision_id=${encodeURIComponent(pointer.source_revision_id)}#toolbar=0&navpanes=0&view=FitH`;
      root.replaceChildren(frame);
    },
    openSelection(selection) {
      activateTab("search");
      resetDetail();
      if (selection.kind === "GRAPH_ITEM") openGraphDetail(selection.entry, null);
      else if (canReadSource()) openDetail(selection.entry.source_id, null, selection.entry.source_revision_id);
      else message("이 원본을 열 수 있는 권한이 없습니다.", true);
    },
  });

  function selectItem(kind, entry) {
    selectedItem = entry ? itemDbSimilaritySelection(kind, entry) : null;
    const button = $("#item-db-similarity-start");
    button.disabled = !selectedItem || !similarity.available();
    button.title = similarity.available() ? "선택한 문항과 유사한 문항을 찾습니다." : "유사도 검색 연결을 준비하고 있습니다.";
  }

  function syncPlanningActions() {
    document.querySelectorAll("[data-excel-selection]").forEach(button => {
      button.hidden = !canPlan(); button.disabled = planningRequest !== null;
    });
  }

  function variationAction(root, value, label) {
    if (!canVary()) return;
    const button = node(document, "button", "button secondary", "변형 목록에 담기");
    button.type = "button";
    button.addEventListener("click", () => {
      try { addVariationSelection(value, label); }
      catch (error) { message(error.message, true); }
    });
    root.append(button);
  }

  function planningAction(root, pointer, label) {
    const action = node(document, "button", "button secondary", "Excel에 배치");
    action.type = "button"; action.dataset.excelSelection = "true";
    action.hidden = !canPlan(); action.disabled = planningRequest !== null;
    const detail = detailSequence;
    const current = () => detail === detailSequence && action.isConnected && canPlan();
    action.addEventListener("click", async () => {
      if (planningRequest !== null || !current()) return;
      const request = {}; planningRequest = request; syncPlanningActions();
      try {await onPlanningSelection(pointer, label, current);}
      catch (error) {if (current()) message(`Excel 배치 준비 실패: ${error.message || "다시 시도해 주세요."}`, true);}
      finally {if (planningRequest === request) {planningRequest = null; syncPlanningActions();}}
    });
    root.append(action);
  }


  function message(value, error = false) {
    const element = $("#item-db-message");
    element.className = `form-message${error ? " error" : ""}`;
    element.textContent = value;
  }

  function option(value, label) {
    const item = node(document, "option", "", label);
    item.value = value;
    return item;
  }

  function syncFilterControls() {
    const count = $("#item-db-filter-rows").children.length;
    $("#item-db-filter-empty").hidden = count > 0;
    $("#item-db-filter-clear").hidden = count === 0;
    $("#item-db-filter-add").disabled = count >= 8;
  }

  function clearFilters() {
    filterControlUpdates.clear();
    $("#item-db-filter-rows").replaceChildren();
    $("#item-db-match-mode").value = "ALL";
    syncFilterControls();
  }

  async function loadFilterOptions() {
    if (!canReadSource() || filterOptionsLoaded || filterOptionsPending) return;
    const request = ++filterOptionsSequence;
    filterOptionsPending = true;
    try {
      const result = await api("/item-db/external-sources/filter-options");
      if (request !== filterOptionsSequence) return;
      if (result.schema_version !== "external-item-db-filter-options/1.0" || !Array.isArray(result.fields)
        || new Set(result.fields.map(entry => entry.field)).size !== result.fields.length) {
        throw new Error("선택지 형식이 올바르지 않습니다.");
      }
      filterChoices = new Map(result.fields.map(entry => [entry.field, entry]));
      filterOptionsLoaded = true;
      for (const update of filterControlUpdates) update();
    } catch (error) {
      if (request === filterOptionsSequence) message(`선택지를 불러오지 못했습니다. 값은 직접 입력할 수 있습니다. ${error.message || ""}`, true);
    } finally {
      if (request === filterOptionsSequence) filterOptionsPending = false;
    }
  }

  function addFilter(selectedField = "U") {
    const rows = $("#item-db-filter-rows");
    if (rows.children.length >= 8) {
      message("검색 조건은 최대 8개까지 추가할 수 있습니다.", true);
      return;
    }
    const row = node(document, "div", "item-db-filter-row");
    const field = node(document, "select", "item-db-filter-field");
    field.setAttribute("aria-label", "검색할 항목");
    for (const column of SEARCH_FIELDS) field.append(option(column, column === "MATCH_STATUS" ? "파일 상태" : CELL_LABELS[column]));
    field.value = SEARCH_FIELDS.includes(selectedField) ? selectedField : "U";
    const operator = node(document, "select", "item-db-filter-operator");
    operator.setAttribute("aria-label", "검색 방법");
    for (const [value, label] of Object.entries(FILTER_OPERATORS)) operator.append(option(value, label));
    operator.value = ["U", "MATCH_STATUS"].includes(field.value) ? "EQ" : "CONTAINS";
    const value = node(document, "input", "item-db-filter-value");
    value.setAttribute("aria-label", "검색할 값");
    value.maxLength = 255;
    const status = node(document, "select", "item-db-status-value");
    status.setAttribute("aria-label", "파일 상태");
    for (const [key, label] of Object.entries(MATCH_LABELS)) status.append(option(key, label));
    const choice = node(document, "select", "item-db-filter-choice");
    choice.setAttribute("aria-label", "검색할 값 선택");
    let lastField = null;
    let choiceSnapshot = null;
    let operatorTouched = false;
    const remove = node(document, "button", "item-db-filter-remove", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", "이 조건 지우기");
    remove.addEventListener("click", () => {
      filterControlUpdates.delete(updateControls);
      row.remove();
      syncFilterControls();
      $("#item-db-filter-add").focus();
    });
    function updateControls() {
      const statusField = field.value === "MATCH_STATUS";
      const options = filterChoices.get(field.value);
      const changedField = field.value !== lastField;
      if (changedField) {
        value.value = "";
        operatorTouched = false;
        operator.value = statusField || field.value === "U" || options ? "EQ" : "CONTAINS";
      } else if (options && options !== choiceSnapshot && !operatorTouched && !value.value) {
        operator.value = "EQ";
      }
      if (changedField || options !== choiceSnapshot) {
        const previous = changedField ? "" : choice.value;
        const manual = !changedField && choice.selectedOptions[0]?.dataset.manual === "true";
        choice.replaceChildren(option("", "값 선택"));
        for (const raw of options?.values || []) choice.append(option(raw, raw));
        if (value.value && !(options?.values || []).includes(value.value)) {
          choice.append(option(value.value, `직접 입력한 값: ${value.value}`));
        }
        const manualOption = option("", options?.truncated ? "다른 값 직접 입력" : "직접 입력");
        manualOption.dataset.manual = "true";
        choice.append(manualOption);
        if (previous) choice.value = previous;
        else if (value.value) choice.value = value.value;
        else if (manual) manualOption.selected = true;
        choiceSnapshot = options;
      }
      lastField = field.value;
      for (const item of operator.options) {
        item.disabled = statusField && !["EQ", "NE"].includes(item.value)
          || field.value === "U" && item.value.startsWith("IS_");
      }
      if (operator.selectedOptions[0].disabled) operator.value = "EQ";
      const empty = operator.value.startsWith("IS_");
      const categorical = options && ["EQ", "NE"].includes(operator.value);
      choice.hidden = statusField || empty || !categorical;
      choice.disabled = choice.hidden;
      const manual = !choice.hidden && choice.selectedOptions[0]?.dataset.manual === "true";
      status.hidden = !statusField || empty;
      status.disabled = status.hidden;
      value.hidden = statusField || empty || categorical && !manual;
      value.disabled = value.hidden;
      value.maxLength = field.value === "U" ? 5 : 255;
      value.inputMode = field.value === "U" ? "numeric" : "text";
      value.placeholder = field.value === "U" ? "예: 10310" : `${CELL_LABELS[field.value] || "내용"} 입력`;
    }
    field.addEventListener("change", updateControls);
    operator.addEventListener("change", () => {operatorTouched = true; updateControls();});
    choice.addEventListener("change", () => {
      if (choice.selectedOptions[0]?.dataset.manual !== "true") value.value = choice.value;
      updateControls();
    });
    filterControlUpdates.add(updateControls);
    const valueBox = node(document, "div", "item-db-filter-value-box");
    valueBox.append(value, status, choice);
    row.append(field, operator, valueBox, remove);
    updateControls();
    rows.append(row);
    syncFilterControls();
    (field.value === "MATCH_STATUS" ? status : !choice.hidden ? choice : value).focus();
  }

  function filters() {
    const conditions = [...$("#item-db-filter-rows").children].map((row) => {
      const field = row.querySelector(".item-db-filter-field").value;
      const operator = row.querySelector(".item-db-filter-operator").value;
      const choice = row.querySelector(".item-db-filter-choice");
      const value = field === "MATCH_STATUS" ? row.querySelector(".item-db-status-value").value
        : !choice.hidden && choice.selectedOptions[0]?.dataset.manual !== "true" ? choice.value
        : row.querySelector(".item-db-filter-value").value.trim();
      if (operator !== "IS_EMPTY" && operator !== "IS_NOT_EMPTY" && !value) {
        throw new Error("검색 조건의 값을 입력해 주세요.");
      }
      if (field === "U" && ["EQ", "NE"].includes(operator) && !/^[0-9]{5}$/.test(value)) {
        throw new Error("고유번호는 숫자 5자리로 입력해 주세요.");
      }
      return {field, operator, value: operator.startsWith("IS_") ? null : value};
    });
    return {schema_version: "external-item-db-filter/1.0", match_mode: $("#item-db-match-mode").value,
      conditions, limit: 50, cursor: null};
  }

  function metadataList(values, className) {
    const list = node(document, "dl", className);
    for (const [label, value] of values) {
      const cell = node(document, "div", "");
      cell.append(node(document, "dt", "", label), node(document, "dd", "", value || "미입력"));
      list.append(cell);
    }
    return list;
  }

  function tableHeading(source) {
    const row = node(document, "tr", "");
    const labels = source === "EXTERNAL_SOURCE"
      ? ["고유번호", "분야", "대단원", "소단원", "학년", "출제자", "파일 상태", "승인 상태"]
      : ["EXTERNAL", "EXTERNAL_AI"].includes(source) ? ["문항", "자료·위치", "승인 상태", "문항 확인"]
      : source === "AI" ? ["문항", "난이도", "승인 상태", "문항 확인"]
      : ["문항", source === "PAST_EXAM" ? "시험·번호" : "단원", "승인 상태", "HWPX 조립"];
    for (const label of labels) {
      const heading = node(document, "th", "", label);
      heading.scope = "col";
      row.append(heading);
    }
    $("#item-db-table-heading").replaceChildren(row);
  }

  function emptyResults(value, source) {
    const row = node(document, "tr", "");
    const cell = node(document, "td", "empty-state", value);
    cell.colSpan = source === "EXTERNAL_SOURCE" ? 8 : 4;
    row.append(cell);
    $("#item-db-results").replaceChildren(row);
  }

  function selectRow(row) {
    if (selectedRow) {
      selectedRow.classList.remove("is-selected");
      selectedRow.querySelector("button").setAttribute("aria-pressed", "false");
    }
    selectedRow = row;
    if (row) {
      row.classList.add("is-selected");
      row.querySelector("button").setAttribute("aria-pressed", "true");
    }
  }

  function resetDetail() {
    detailSequence++;
    selectItem(null, null);
    selectRow(null);
    $("#item-db-detail-close").hidden = true;
    $("#item-db-detail").replaceChildren(node(document, "p", "empty-state", "왼쪽 표에서 문항을 선택하세요."));
  }

  function focusDetail(row) {
    selectRow(row);
    const panel = $("#item-db-detail-panel");
    $("#item-db-detail-close").hidden = false;
    if (window.matchMedia("(max-width: 1100px)").matches) panel.scrollIntoView({block: "start"});
    panel.focus({preventScroll: true});
  }

  function resultRow(key, caption, values, select) {
    const row = node(document, "tr", "");
    row.dataset.selectionKey = key;
    const first = node(document, "td", "");
    const open = node(document, "button", "item-db-row-open", caption);
    open.type = "button";
    open.setAttribute("aria-label", `${caption} 문항 정보 보기`);
    open.setAttribute("aria-pressed", "false");
    first.append(open);
    row.append(first);
    for (const value of values) row.append(node(document, "td", "", value || "—"));
    row.addEventListener("click", () => select(row));
    return row;
  }

  function renderEntry(entry) {
    return resultRow(entry.source_id, entry.external_number,
      [entry.field_label, entry.major_unit, entry.minor_unit, entry.grade_label, entry.author_label,
        MATCH_LABELS[entry.match_status] || "확인 필요", approvalLabel(entry.registration)],
      (row) => openDetail(entry.source_id, row, entry.source_revision_id, entry.registration));
  }

  function graphLabel(entry) {
    const source = entry.source_class === "PAST_EXAM" ? "기출" : "등록 문항";
    const display = /^itemrev_[0-9a-f]{32}$/.test(entry.source_display_label)
      ? "승인 문항" : entry.source_display_label;
    return `${source} · ${display}`;
  }

  const graphApprovalLabel = (entry) => entry.operating_revision
    ? approvalLabel(entry.operating_revision)
    : (entry.item_revision_state === "APPROVED" ? "승인 완료" : "이전 승인 버전");

  function graphPlacement(graph, content) {
    return {
      placement_kind: graph.source_class === "PAST_EXAM"
        ? "PAST_EXAM_ITEM_REVISION" : "REGISTERED_ITEM_REVISION",
      item_id: content.item_id,
      item_revision_id: content.item_revision_id,
      item_manifest_sha256: content.item_manifest_sha256,
      graph_snapshot_revision_id: graph.graph_snapshot_revision_id,
      graph_snapshot_sha256: graph.snapshot_sha256,
    };
  }

  function renderGraphEntry(entry) {
    const context = entry.past_exam_context;
    return resultRow(entry.item_revision_id, graphLabel(entry),
      [context ? `${context.administration_year}년 ${context.administration_month}월 · ${context.item_number}번`
        : entry.curriculum_units.map((unit) => unit.label).join(" · "),
        graphApprovalLabel(entry),
        "제작 시 확인"],
      (row) => openGraphDetail(entry, row));
  }

  function appendRegistration(root, registration, {scoreEvidence = false} = {}) {
    const request = detailSequence;
    const section = node(document, "section", "item-db-detail-section");
    section.append(node(document, "h3", "", "등록 문항 정보"), metadataList([
      ["승인 상태", approvalLabel(registration)],
      ["등록된 난이도", registration.difficulty_band],
      ["문항 형식", registration.item_type_key],
    ], "item-db-detail-summary"));
    const preview = node(document, "button", "button secondary", "등록 문항 미리보기");
    preview.type = "button";
    preview.addEventListener("click", () => openRegisteredItem(registration));
    section.append(preview);
    variationAction(section, registration, root.querySelector("h3")?.textContent || "등록 문항");
    root.append(section);
    api(`/item-db/registrations/${encodeURIComponent(registration.item_revision_id)}/graph?`
      + new URLSearchParams({manifest_sha256: registration.item_manifest_sha256,
        ...(scoreEvidence ? {score_evidence: "true"} : {})})).then((entry) => {
      if (request !== detailSequence || !entry) return;
      const validPin = entry.item_revision_id === registration.item_revision_id
        ? entry.item_manifest_sha256 === registration.item_manifest_sha256
        : scoreEvidence && entry.item_revision_state === "SUPERSEDED";
      if (!validPin || entry.item_id !== registration.item_id) {
        throw new Error("등록 문항의 연결 정보가 바뀌었습니다. 다시 조회해 주세요.");
      }
      selectItem("GRAPH_ITEM", entry);
      const target = graphPlacement(entry, registration);
      const add = node(document, "button", "button secondary", "등록 문항을 목록에 담기");
      add.type = "button";
      add.addEventListener("click", () => assembly.add(target, `등록 문항 · ${approvalLabel(registration)}`));
      section.append(add);
      planningAction(section, target, root.querySelector("h3")?.textContent || "등록 문항");
    }).catch((error) => {
      if (request === detailSequence) message(`Graph 연결 조회 실패: ${error.message}`, true);
    });
  }

  function renderAiEntry(entry) {
    return resultRow(entry.registration.item_revision_id, entry.title,
      [entry.registration.difficulty_band || "미입력", approvalLabel(entry.registration), "문항 정보에서 확인"],
      (row) => {
        detailSequence++;
        selectItem(null, null);
        focusDetail(row);
        const root = $("#item-db-detail");
        root.replaceChildren(node(document, "h3", "", entry.title || "AI 생성 문항"));
        root.append(metadataList([["문항 종류", "AI"]], "item-db-detail-summary"));
        appendRegistration(root, entry.registration);
      });
  }

  function renderMaterialEntry(entry) {
    const metadata = entry.metadata;
    const externalAi = entry.schema_version === "material-item-db-entry/3.0";
    const native = externalAi || entry.schema_version === "material-item-db-entry/2.0";
    const location = native
      ? `${entry.material_title} · ${metadata.item_number}번 · ${metadata.original_unit || "소속 단원 정보 없음"}`
      : `${entry.material_title} · ${metadata.physical_pages.join(", ")}쪽`;
    return resultRow(entry.registration.item_revision_id,
      externalAi ? entry.assigned_number + " · " + metadata.title : metadata.title,
      [location, approvalLabel(entry.registration), native ? "편집 가능한 원본 한글" : "문항 정보에서 확인"],
      (row) => {
        detailSequence++;
        selectItem(null, null);
        focusDetail(row);
        const root = $("#item-db-detail");
        root.replaceChildren(node(document, "h3", "", metadata.title));
        root.append(metadataList([
          ["문항 종류", externalAi ? "외부 AI" : "외부"], ["자료", entry.material_title],
          ...(native ? [
            ["고유번호", entry.assigned_number || metadata.external_number || "미입력"],
            ["소속 단원", metadata.original_unit || "소속 단원 정보 없음"],
            ["원본 분류", metadata.original_classification],
            [externalAi ? "입력 출처" : "원본 문항명", metadata.source_name],
          ] : []),
          ["원본 파일", metadata.source_filename],
          ["자료 내 문항 번호", metadata.printed_label],
          ["목차 위치", metadata.section_path.join(" → ")],
          ["원본 페이지", metadata.physical_pages.join(", ")],
        ], "item-db-detail-summary"));
        if (native) appendNativeDocuments(root, entry.registration);
        appendRegistration(root, entry.registration, {scoreEvidence: true});
      });
  }

  function appendNativeDocuments(root, registration) {
    const section = node(document, "section", "item-db-detail-section");
    section.append(node(document, "h4", "", "원본 한글 파일"));
    if (!canReadSource()) {
      section.append(node(document, "p", "", "원본 파일 조회 권한이 없습니다."));
    } else {
      section.append(node(document, "p", "muted-label", "업로드한 문제·해설에서 나눈 편집 가능한 문항별 HWPX입니다. AI가 다시 만든 파일이 아닙니다."));
      const links = node(document, "div", "button-row");
      for (const [role, label] of [["MAIN", "원본 문항 HWPX"], ["SOLUTIONS", "원본 해설 HWPX"]]) {
        const link = node(document, "a", "button secondary", label);
        link.href = `/studio/api/v1/item-db/registrations/${encodeURIComponent(registration.item_revision_id)}/native-document?`
          + new URLSearchParams({manifest_sha256: registration.item_manifest_sha256, source_role: role});
        links.append(link);
      }
      section.append(links);
    }
    root.append(section);
  }

  function originalUnitPanel(source = null) {
    const section = node(document, "section", "item-db-original-unit");
    section.append(node(document, "h4", "", "소속 단원"));
    const units = [source?.original_unit, source?.major_unit, source?.minor_unit]
      .filter(value => value?.trim());
    section.append(node(document, "p", "", units.join(" → ") || "소속 단원 정보 없음"));
    return section;
  }

  async function loadOriginalUnit(entry, section) {
    if (entry.source_class !== "APPROVED_ITEM") return;
    const value = section.querySelector("p");
    if (!canReadSource()) {
      value.textContent = "원본 정보 조회 권한이 없습니다.";
      return;
    }
    const request = detailSequence;
    value.textContent = "소속 단원을 불러오는 중입니다.";
    try {
      const source = await api(`/item-db/registrations/${encodeURIComponent(entry.item_revision_id)}/source?`
        + new URLSearchParams({manifest_sha256: entry.item_manifest_sha256}));
      if (request !== detailSequence) return;
      const resolved = originalUnitPanel(source);
      section.replaceChildren(...Array.from(resolved.children));
      if (source?.schema_version === "material-imported-native-item-metadata/2.0") {
        section.append(metadataList([["고유번호", source.external_number || "미입력"], ["자료 내 문항 번호", source.printed_label]]));
        appendNativeDocuments(section, entry);
      }
    } catch (error) {
      if (request !== detailSequence) return;
      value.textContent = "소속 단원을 불러오지 못했습니다.";
      message(`원본 단원 조회 실패: ${error.message || "다시 시도해 주세요."}`, true);
    }
  }

  function renderPastExamUnit(entry, section) {
    const original = entry.past_exam_units.original;
    const values = original
      ? [original.major_unit, original.middle_unit]
      : entry.curriculum_units.map(unit => unit.label);
    section.querySelector("p").textContent = values.join(original ? " → " : " · ") || "소속 단원 정보 없음";
    const source = !original ? "풀이 분석에서 연결한 단원"
      : original.reviewed ? "원본 분류 · 검수 반영" : "원본 분류 · 노션";
    section.append(node(document, "small", "muted", source));
  }

  async function loadPastExamUnit(entry, section) {
    if (entry.past_exam_units) {
      renderPastExamUnit(entry, section);
      return;
    }
    // A saved similarity result has an exact Item pin, not a current original-unit read.
    const request = detailSequence;
    section.querySelector("p").textContent = "소속 단원을 불러오는 중입니다.";
    try {
      const page = await api(`/item-db/graph-items?${new URLSearchParams({
        source_class: "PAST_EXAM", item_revision_id: entry.item_revision_id,
        manifest_sha256: entry.item_manifest_sha256,
      })}`);
      if (request !== detailSequence) return;
      const [resolved] = page.values;
      if (!resolved?.past_exam_units || page.values.length !== 1
        || resolved.item_revision_id !== entry.item_revision_id
        || resolved.item_manifest_sha256 !== entry.item_manifest_sha256) {
        throw new Error("현재 기출 분류를 확인할 수 없습니다.");
      }
      renderPastExamUnit(resolved, section);
    } catch {
      if (request !== detailSequence) return;
      section.querySelector("p").textContent = "소속 단원을 확인하지 못했습니다.";
    }
  }

  function openGraphDetail(entry, row) {
    detailSequence++;
    selectItem("GRAPH_ITEM", entry);
    focusDetail(row);
    const root = $("#item-db-detail");
    const units = originalUnitPanel();
    const content = entry.operating_revision || entry;
    const target = graphPlacement(entry, content);
    root.replaceChildren(node(document, "h3", "", graphLabel(entry)), units, metadataList([
      ["문항 종류", entry.source_class === "PAST_EXAM" ? "기출" : "등록 문항"],
      ["승인 상태", graphApprovalLabel(entry)],
      ...(entry.past_exam_context ? [
        ["시험", entry.past_exam_context.occurrence_display_label],
        ["문항 번호", `${entry.past_exam_context.item_number}번`],
      ] : []),
      ["HWPX 조립", "제작 시 확인"],
    ], "item-db-detail-summary"));
    if (entry.source_class === "PAST_EXAM") loadPastExamUnit(entry, units);
    else loadOriginalUnit(entry, units);
    const button = node(document, "button", "button secondary", "문항 미리보기");
    button.type = "button";
    button.addEventListener("click", () => openRegisteredItem(content));
    const select = node(document, "button", "button quiet", "목록에 담기");
    select.type = "button";
    // The released exam flag does not admit the new editable curated profile.
    // Catalog pins selections; the delivery owner validates actual render inputs.
    select.addEventListener("click", () => assembly.add(target, graphLabel(entry)));
    const actions = node(document, "div", "item-db-result-actions");
    actions.append(button, select);
    variationAction(actions, entry, graphLabel(entry));
    planningAction(actions, target, graphLabel(entry));
    if (entry.past_exam_context) {
      const sameExam = node(document, "button", "button quiet", "같은 연도·월 찾기");
      sameExam.type = "button";
      sameExam.addEventListener("click", () => {
        $("#item-db-source").value = "PAST_EXAM";
        syncSourceControls();
        $("#item-db-graph-unit").value = "";
        $("#item-db-graph-year").value = String(entry.past_exam_context.administration_year);
        $("#item-db-graph-month").value = String(entry.past_exam_context.administration_month);
        $("#item-db-graph-number").value = "";
        load(true);
      });
      actions.append(sameExam);
    }
    root.append(actions);
  }

  function selectedSource() { return $("#item-db-source").value; }

  function syncSourceControls() {
    const graph = selectedSource() !== "EXTERNAL_SOURCE";
    $("#item-db-source-filters").hidden = graph;
    $("#item-db-graph-filters").hidden = selectedSource() !== "PAST_EXAM";
    $("#item-db-external-ai-number-field").hidden = selectedSource() !== "EXTERNAL_AI";
    $("#item-db-filter-add").hidden = graph;
    $("#item-db-export").hidden = graph;
    for (const field of document.querySelectorAll(".item-db-past-exam-filter")) {
      field.hidden = selectedSource() !== "PAST_EXAM";
    }
    // Keep independent approval selection; never silently discard it on a category switch.
  }

  function activateTab(name) {
    if (!Object.hasOwn(DB_TABS, name)) return;
    for (const [key, [tab, panel]] of Object.entries(DB_TABS)) {
      const selected = name === key;
      $(panel).hidden = !selected;
      $(tab).setAttribute("aria-selected", String(selected));
      $(tab).classList.toggle("is-active", selected);
      $(tab).tabIndex = selected ? 0 : -1;
    }
    if (name === "assembly") assembly.refreshMode();
    if (name === "assembly" && !assemblyLoaded) {
      assemblyLoaded = true;
      assembly.open();
    }
  }

  function syncSourceAccess() {
    const allowed = canReadSource();
    for (const value of ["EXTERNAL_SOURCE", "EXTERNAL", "EXTERNAL_AI"]) {
      const option = $("#item-db-source").querySelector(`option[value="${value}"]`);
      option.hidden = !allowed;
      option.disabled = !allowed;
    }
    if (!allowed && ["EXTERNAL_SOURCE", "EXTERNAL", "EXTERNAL_AI"].includes(selectedSource())) $("#item-db-source").value = "PAST_EXAM";
    syncSourceControls();
    const changed = lastSourceAccess !== allowed;
    if (lastSourceAccess !== null && changed) similarity.reset();
    lastSourceAccess = allowed;
    return changed;
  }

  function usageFilter() {
    const state = $("#item-db-usage-state")?.value;
    const year = $("#item-db-usage-year")?.value;
    return state ? {usage_state: state, ...(year ? {usage_year: year} : {})} : {};
  }

  async function load(reset = false) {
    const source = selectedSource();
    let parameters;
    try {
      parameters = source === "EXTERNAL_SOURCE" ? filters()
        : {source_class: source, curriculum_unit_key: $("#item-db-graph-unit").value,
          ...(source === "PAST_EXAM" ? {
            administration_year: $("#item-db-graph-year").value,
            administration_month: $("#item-db-graph-month").value,
            item_number: $("#item-db-graph-number").value,
          } : {})};
    } catch (error) {
      message(error.message, true);
      return;
    }
    const approval = $("#item-db-approval").value;
    const assignedNumber = source === "EXTERNAL_AI" ? $("#item-db-external-ai-number").value.trim() : "";
    if (assignedNumber && !/^[0-9]{5}$/.test(assignedNumber)) {
      message("외부 AI 고유번호는 숫자 5자리로 입력해 주세요.", true);
      return;
    }
    parameters.approval_state = approval;
    const usage = usageFilter();
    const request = ++sequence;
    const key = JSON.stringify([parameters, usage, assignedNumber]);
    if (reset || key !== query) {
      query = key;
      cursor = null;
      resetDetail();
      $("#item-db-results").replaceChildren();
      tableHeading(source);
      resultCount = 0;
      loaded = false;
    }
    parameters.cursor = cursor;
    const more = $("#item-db-more");
    more.disabled = true;
    $("#item-db-results").setAttribute("aria-busy", "true");
    $("#item-db-result-count").textContent = "조회 중";
    message("문항을 찾고 있습니다.");
    try {
      const {approval_state, ...filterBody} = parameters;
      const page = ["EXTERNAL_SOURCE", "AI", "EXTERNAL", "EXTERNAL_AI"].includes(source)
        ? await api(`/item-db/registered/search?${new URLSearchParams({
          kind: source === "EXTERNAL_SOURCE" ? "CREATIVE" : source, ...(approval ? {approval_state: approval} : {}),
          ...(assignedNumber ? {assigned_number: assignedNumber} : {}),
          ...usage,
        })}`, {
          method: "POST", mutation: true, body: source === "EXTERNAL_SOURCE" ? filterBody
            : {schema_version: "external-item-db-filter/1.0", match_mode: "ALL", conditions: [], limit: 50, cursor},
        })
        : await api(`/item-db/graph-items?${new URLSearchParams({
          source_class: source,
          ...usage,
          ...(approval ? {approval_state: approval} : {}),
          ...(parameters.curriculum_unit_key ? {curriculum_unit_key: parameters.curriculum_unit_key} : {}),
          ...(parameters.administration_year ? {administration_year: parameters.administration_year} : {}),
          ...(parameters.administration_month ? {administration_month: parameters.administration_month} : {}),
          ...(parameters.item_number ? {item_number: parameters.item_number} : {}),
          ...(cursor ? {cursor} : {}),
        }).toString()}`);
      if (request !== sequence) return;
      const root = $("#item-db-results");
      for (const entry of page.values) root.append(source === "EXTERNAL_SOURCE"
        ? renderEntry({...entry.source, registration: entry.registration})
        : ["EXTERNAL", "EXTERNAL_AI"].includes(source) ? renderMaterialEntry(entry)
        : source === "AI" ? renderAiEntry(entry) : renderGraphEntry(entry));
      resultCount += page.values.length;
      if (!resultCount) emptyResults("조건에 맞는 문항이 없습니다.", source);
      cursor = page.next_cursor;
      more.hidden = !page.has_more;
      $("#item-db-result-count").textContent = `${resultCount}개 표시${page.has_more ? " · 더 있음" : ""}`;
      message(source === "EXTERNAL_SOURCE" ? "창작 문항을 조회했습니다. 승인 상태는 각 문항에 표시됩니다." : "문항을 조회했습니다.");
      loaded = true;
    } catch (error) {
      if (request === sequence) {
        $("#item-db-result-count").textContent = resultCount ? `${resultCount}개 표시` : "조회 실패";
        if (!resultCount) emptyResults("문항을 불러오지 못했습니다. 다시 조회해 주세요.", source);
        message(`문항 조회 실패: ${error.message || "잠시 후 다시 시도해 주세요."}`, true);
      }
    } finally {
      if (request === sequence) {
        more.disabled = false;
        $("#item-db-results").setAttribute("aria-busy", "false");
      }
    }
  }

  async function openDetail(sourceId, row, expectedRevisionId, registration) {
    const request = ++detailSequence;
    selectItem(null, null);
    const root = $("#item-db-detail");
    focusDetail(row);
    root.replaceChildren(node(document, "p", "empty-state", "문항 정보를 불러오는 중입니다."));
    try {
      const detail = await api(`/item-db/external-sources/${encodeURIComponent(sourceId)}`);
      if (request !== detailSequence || detail.entry.source_id !== sourceId) return;
      if (detail.entry.source_revision_id !== expectedRevisionId) {
        throw new Error("선택한 문항의 버전이 바뀌었습니다. 다시 조회하거나 검색해 주세요.");
      }
      if (registration === undefined) {
        // Similarity navigation carries a source pin, not a cached approval claim.
        const page = await api("/item-db/registered/search?kind=CREATIVE", {
          method: "POST", mutation: true, body: {schema_version: "external-item-db-filter/1.0",
            match_mode: "ALL", conditions: [{field: "U", operator: "EQ", value: detail.entry.external_number}],
            limit: 1, cursor: null},
        });
        if (request !== detailSequence) return;
        const selected = page.values[0];
        if (!selected || selected.source.source_id !== sourceId
          || selected.source.source_revision_id !== expectedRevisionId) {
          throw new Error("선택한 창작 문항의 등록 연결이 바뀌었습니다. 다시 조회해 주세요.");
        }
        registration = selected.registration;
      }
      selectItem("EXTERNAL_SOURCE", detail.entry);
      root.replaceChildren();
      const byColumn = new Map(detail.cells.map((cell) => [cell.column, cell]));
      const cellValue = (column) => byColumn.get(column)?.raw_text || "";
      const placement = selectedFinalSourcePlacement(detail);
      const heading = node(document, "div", "item-db-detail-heading");
      const title = node(document, "div", "item-db-result-heading");
      title.append(node(document, "h3", "", `고유번호 ${detail.entry.external_number}`),
        node(document, "span", "status-badge tone-neutral", `창작 · ${approvalLabel(registration)}`));
      heading.append(title);
      if (placement) {
        const chosen = detail.editions.find((edition) => edition.edition === placement.edition);
        if (chosen) {
          const select = node(document, "button", "button primary", "목록에 담기");
          select.type = "button";
          select.addEventListener("click", () => assembly.add(placement,
            `창작 원본 ${detail.entry.external_number} · ${chosen.edition}교 · ${chosen.filename}`));
          heading.append(select);
          planningAction(heading, placement, `고유번호 ${detail.entry.external_number} · ${chosen.filename}`);
        }
      }
      root.append(heading, originalUnitPanel(detail.entry), metadataList([
        ["승인 상태", approvalLabel(registration)],
        ["분야", cellValue("Z")],
        ["문항 분류", cellValue("Y")], ["난이도", cellValue("J")], ["배점", cellValue("H")],
        ["학년", cellValue("O")], ["교재 분류", cellValue("V")],
        ["출제자", cellValue("AD")], ["출제일", cellValue("AC")],
      ], "item-db-detail-summary"));
      if (registration) appendRegistration(root, registration);
      const editionsSection = node(document, "section", "item-db-detail-section");
      editionsSection.append(node(document, "h3", "", "교정본 파일"));
      const editions = node(document, "div", "item-db-editions");
      const previousEditions = node(document, "details", "item-db-previous-editions");
      previousEditions.append(node(document, "summary", "", "이전 교정본 보기"));
      for (const edition of detail.editions) {
        const isFinal = placement?.edition === edition.edition;
        const line = node(document, "div", `item-db-edition${isFinal ? " is-final" : ""}`);
        const editionHeading = node(document, "div", "item-db-edition-heading");
        editionHeading.append(node(document, "strong", "", `${edition.edition}교`),
          node(document, "span", `status-badge ${isFinal ? "tone-success" : "tone-neutral"}`,
            isFinal ? "최종본" : edition.edition === 1 ? "초안" : "교정본"));
        line.append(editionHeading);
        if (edition.available && edition.filename) {
          const link = node(document, "a", "item-db-edition-file", edition.filename);
          link.href = `/studio/api/v1/item-db/external-sources/${encodeURIComponent(sourceId)}`
            + `/editions/${edition.edition}/download?source_revision_id=${encodeURIComponent(detail.entry.source_revision_id)}`;
          line.append(link);
          const preview = node(document, "a", "item-db-preview-link", "PDF 열기");
          preview.href = `/studio/api/v1/item-db/external-sources/${encodeURIComponent(sourceId)}`
            + `/editions/${edition.edition}/preview.pdf?source_revision_id=${encodeURIComponent(detail.entry.source_revision_id)}`;
          preview.target = "_blank";
          preview.rel = "noopener noreferrer";
          preview.hidden = true;
          const prepare = node(document, "button", "button quiet", "PDF 미리보기 준비");
          prepare.type = "button";
          prepare.addEventListener("click", async () => {
            prepare.disabled = true;
            prepare.textContent = "PDF 준비 중…";
            try {
              const result = await api(`/item-db/external-sources/${encodeURIComponent(sourceId)}`
                + `/editions/${edition.edition}/preview?source_revision_id=${encodeURIComponent(detail.entry.source_revision_id)}`,
              {method: "POST", mutation: true});
              if (request !== detailSequence) return;
              if (typeof result.sha256 !== "string" || !/^sha256:[0-9a-f]{64}$/.test(result.sha256)) {
                throw new Error("PDF 준비 결과가 올바르지 않습니다.");
              }
              preview.hidden = false;
              prepare.remove();
              message("PDF 미리보기가 준비됐습니다. 'PDF 열기'를 누르세요.");
            } catch (error) {
              if (request !== detailSequence) return;
              prepare.disabled = false;
              prepare.textContent = "PDF 미리보기 준비";
              message(`PDF를 준비하지 못했습니다: ${error.message || "다시 시도해 주세요."}`, true);
            }
          });
          const actions = node(document, "div", "item-db-edition-actions");
          actions.append(prepare, preview);
          line.append(actions);
        } else {
          line.append(node(document, "span", "item-db-edition-file", edition.filename || "파일 확인 필요"));
        }
        line.append(node(document, "span", "item-db-unit-path", MATCH_LABELS[edition.match_status] || "확인 필요"));
        if (placement && !isFinal) previousEditions.append(line);
        else editions.append(line);
      }
      if (previousEditions.children.length > 1) editions.append(previousEditions);
      editionsSection.append(editions);
      root.append(editionsSection);
      for (const [column, label] of [["I", "출제 의도"], ["AF", "특이사항"]]) {
        if (!cellValue(column)) continue;
        const section = node(document, "section", "item-db-detail-section");
        section.append(node(document, "h3", "", label), node(document, "p", "", cellValue(column)));
        root.append(section);
      }
      const remaining = node(document, "details", "item-db-detail-section");
      remaining.append(node(document, "summary", "", "검토·관리 정보 더 보기"));
      const metadata = node(document, "dl", "item-db-metadata");
      const primaryColumns = new Set(["Q", "R", "Z", "Y", "J", "H", "O", "V", "AD", "AC", "I", "AF"]);
      for (const cell of detail.cells) {
        // The original U value is shown once in the heading; L/M/N are filenames above.
        if (["U", "L", "M", "N"].includes(cell.column)) continue;
        if (primaryColumns.has(cell.column)) continue;
        if (!cell.present && !cell.raw_text) continue;
        metadata.append(
          node(document, "dt", "", CELL_LABELS[cell.column] || cell.column),
          node(document, "dd", "", cell.raw_text || "비어 있음"),
        );
      }
      remaining.append(metadata);
      if (metadata.children.length) root.append(remaining);
    } catch (error) {
      if (request === detailSequence) {
        selectItem(null, null);
        root.replaceChildren(node(document, "p", "empty-state", `정보를 불러오지 못했습니다: ${error.message || "다시 시도해 주세요."}`));
      }
    }
  }

  async function exportRows() {
    const button = $("#item-db-export");
    let parameters;
    try {
      parameters = filters();
    } catch (error) {
      message(error.message, true);
      return;
    }
    button.disabled = true;
    message("검색 결과를 엑셀로 준비하고 있습니다.");
    try {
      const approval = $("#item-db-approval").value;
      const query = new URLSearchParams({...usageFilter(), ...(approval ? {approval_state: approval} : {})});
      const blob = await api("/item-db/external-sources/export"
        + (query.size ? `?${query}` : ""), {
        method: "POST", mutation: true, body: parameters, binary: true,
      });
      if (blob.type !== "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet") {
        throw new Error("엑셀 파일 형식이 올바르지 않습니다.");
      }
      const url = URL.createObjectURL(blob);
      const link = node(document, "a", "");
      link.href = url;
      link.download = "EOM-item-database.xlsx";
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
      message("검색 결과 엑셀 파일을 다운로드했습니다.");
    } catch (error) {
      message(`엑셀 저장 실패: ${error.message || "잠시 후 다시 시도해 주세요."}`, true);
    } finally {
      button.disabled = false;
    }
  }

  return Object.freeze({
    setOwner(owner) {
      if (assembly.setOwner(owner)) {
        planningRequest = null;
        assemblyLoaded = false;
        loaded = false;
        sequence += 1;
        resetDetail();
        resultCount = 0;
        $("#item-db-results").replaceChildren();
        filterOptionsSequence += 1;
        filterOptionsLoaded = false;
        filterOptionsPending = false;
        filterChoices.clear();
        clearFilters();
      }
      similarity.setOwner(owner, canReadSource());
    },
    install() {
      assembly.install();
      similarity.install();
      selectItem(null, null);
      activateTab("search");
      syncFilterControls();
      tableHeading(selectedSource());
      $("#item-db-source").addEventListener("change", () => {
        syncSourceControls();
        load(true);
      });
      $("#item-db-approval").addEventListener("change", () => load(true));
      $("#item-db-filter-add").addEventListener("click", () => addFilter());
      const names = Object.keys(DB_TABS);
      for (const [name, [selector]] of Object.entries(DB_TABS)) {
        $(selector).addEventListener("click", () => activateTab(name));
        $(selector).addEventListener("keydown", (event) => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const index = event.key === "Home" ? 0 : event.key === "End" ? names.length - 1
            : (names.indexOf(name) + (event.key === "ArrowRight" ? 1 : -1) + names.length) % names.length;
          const target = $(DB_TABS[names[index]][0]);
          target.click();
          target.focus();
        });
      }
      $("#item-db-similarity-start").addEventListener("click", () => {
        if (!selectedItem) return;
        similarity.start(selectedItem, selectedItem.kind === "GRAPH_ITEM"
          ? graphLabel(selectedItem.entry) : `고유번호 ${selectedItem.entry.external_number}`);
      });
      $("#item-db-filter-quick").addEventListener("click", (event) => {
        const button = event.target.closest("[data-filter-field]");
        if (button) addFilter(button.dataset.filterField);
      });
      $("#item-db-filter-clear").addEventListener("click", clearFilters);
      $("#item-db-form").addEventListener("submit", (event) => {
        event.preventDefault();
        load(true);
      });
      $("#item-db-more").addEventListener("click", () => load(false));
      $("#item-db-export").addEventListener("click", exportRows);
      $("#item-db-detail-close").addEventListener("click", () => {
        const button = selectedRow?.querySelector("button");
        resetDetail();
        button?.focus();
      });
    },
    open() {
      assembly.refreshMode();
      syncPlanningActions();
      const changed = syncSourceAccess();
      loadFilterOptions();
      if (changed || !loaded) load(true);
      if (!$("#item-db-assembly-panel").hidden) assembly.refresh();
    },
    openGraph(entry) {
      activateTab("search");
      resetDetail();
      openGraphDetail(entry, null);
    },
    openPlacement(pointer) {
      activateTab("search"); resetDetail();
      if (pointer.placement_kind === "EXTERNAL_SOURCE_DOCUMENT") openDetail(pointer.source_id, null, pointer.source_revision_id);
      else openRegisteredItem(pointer);
    },
    setCurriculumUnits(units) {
      const select = $("#item-db-graph-unit");
      const selected = select.value;
      select.replaceChildren(option("", "전체 단원"));
      const byKey = new Map(units.map((unit) => [unit.key, unit]));
      for (const unit of units) {
        const parent = unit.parent_key ? byKey.get(unit.parent_key) : null;
        select.append(option(unit.key, `${unit.code} ${unit.label}${parent ? ` · ${parent.label}` : ""}`));
      }
      if ([...select.options].some((item) => item.value === selected)) select.value = selected;
    },
  });
}
