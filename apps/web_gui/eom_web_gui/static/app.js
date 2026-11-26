import {createGeneralChat} from "./general-chat.js";
import {createKakaoArchive} from "./kakao-archive.js";
import {installGuideMode} from "./guide-mode.js";
import {
  curriculumAncestors,
  curriculumOptionsForSelection,
  deepestCurriculumUnitKey,
  reconcileCurriculumSelection,
} from "./curriculum-selector.js";
import {createExecutionPresetEditor} from "./execution-preset-controller.js";
import {createChatModelSettingsEditor} from "./chat-model-settings.js";
import {createModelCatalogObservation} from "./model-catalog-observation.js";
import {
  hwpxTargetFromAdminRevision,
  hwpxTargetFromBuild,
  hwpxTargetFromItemPreview,
  hwpxTargetFromWorkflow,
} from "./hwpx-delivery-target.js";
import {formatEquationSource, orderedItemPreviewBlocks} from "./item-preview.js";
import {createItemDb} from "./item-db.js";
import {createItemVariationLists} from "./item-variation-lists.js";
import {createKnowledgeMap} from "./knowledge-map.js";
import {createMaterialLearning} from "./material-learning.js";
import {createContentPlanning} from "./content-planning.js";
import {renderPreviewText} from "./preview-math.js";
import {
  applyPermissionVisibility,
  hasPermission,
  installPermissionRequirements,
} from "./studio-permissions.js";
import {
  studioRouteFromLocation,
  supportContextFromHistory,
  supportContextRoute,
  updateStudioHistory,
} from "./studio-route.js";
import {renderStudioWorkbench} from "./studio-workbench.js";
import {createDocumentReviewPendingStore, documentReviewRequestFingerprint} from "./document-review-pending.js";

const API = "/studio/api/v1";
const HWPX_BUILD_PATTERN = /^hwpxbuild_[a-f0-9]{32}$/;
const ITEM_REVISION_PATTERN = /^itemrev_[a-f0-9]{32}$/;
const ANALYSIS_BATCH_PATTERN = /^analysisbatch_[a-f0-9]{32}$/;
const WEB_REQUEST_ID_PATTERN = /^webreq_[a-f0-9]{24}$/;
const ADMIN_VIEW_NAMES = new Set(["control", "admin-settings", "learning", "knowledge", "knowledge-quality", "explorer"]);
const state = {
  navigationVersion: 0,
  csrf: "",
  operator: null,
  draft: null,
  draftAction: null,
  draftEditorRevision: 0,
  variationSourceEntry: null,
  workflow: null,
  workflowRequestSequence: 0,
  health: null,
  stream: null,
  pollTimer: null,
  explorerCursor: null,
  explorerRow: null,
  hwpxCapability: null,
  workflowHwpxTarget: null,
  hwpxDeliveryTarget: null,
  hwpxBuildSubmissionPending: false,
  hwpxBuildSubmissionIntent: null,
  hwpxBuildId: null,
  hwpxBuild: null,
  hwpxPollTimer: null,
  hwpxBuildRequestSequence: 0,
  hwpxRecentBuilds: [],
  recentItems: [],
  itemPreviewRequestSequence: 0,
  acceptedIntakes: [],
  structuredSource: null,
  codexAccounts: [],
  codexReauthAccount: null,
  codexAuthEnrollmentId: null,
  codexAuthPollTimer: null,
  codexAccountPollTimer: null,
  codexAccountRequestSequence: 0,
  adminSettingsRequestSequence: 0,
  knowledgeAnalysisBatches: [],
  knowledgeQualityReport: null,
  analysisBatchPollTimer: null,
  assessmentLearningCorpus: null,
  assessmentLearningExams: [],
  assessmentLearningPagesByExam: new Map(),
  assessmentLearningItemsByExam: new Map(),
  presentationVocabulary: null,
  curriculumOutline: null,
  curriculumUnitsByKey: new Map(),
  curriculumSelection: {large: "", middle: "", small: ""},
  customerSupportCases: [],
  customerSupportNextCursor: null,
  customerSupportHasMore: false,
  customerSupportSelectedId: null,
  customerSupportPollTimer: null,
  customerSupportRequestSequence: 0,
  customerSupportPendingSubmission: null,
  pdfDocumentReviews: [],
  pdfDocumentReviewNextCursor: null,
  pdfDocumentReviewHasMore: false,
  pdfDocumentReviewSelectedId: null,
  pdfDocumentReviewSelected: null,
  pdfDocumentReviewPage: 1,
  pdfDocumentReviewRole: "QUESTION",
  pdfDocumentReviewFindingId: null,
  pdfDocumentReviewPollTimer: null,
  pdfDocumentReviewRequestSequence: 0,
  pdfDocumentReviewPendingSubmission: null,
  pdfDocumentReviewUploadBusy: false,
  pdfDocumentReviewUploadPollTimer: null,
  pdfDocumentReviewUploadPollCount: 0,
  pdfDocumentReviewUploadSequence: 0,
  pdfDocumentReviewUploadOwnerSequence: 0,
  pdfDocumentReviewUploadRecoveryBlocked: false,
  pdfDocumentReviewCorrectionEligibility: null,
  pdfDocumentReviewCorrectionFindingIds: new Set(),
  pdfDocumentReviewCorrection: null,
  pdfDocumentReviewPendingCorrection: null,
  pdfDocumentReviewAnnotation: null,
  pdfDocumentReviewPendingAnnotation: null,
  pdfDocumentReviewMutationRequests: new Map(),
  educationalQualityWorkbench: null,
  educationalQualitySelectedPlanId: null,
  educationalQualitySessionId: null,
  educationalQualityPosition: null,
  operatorAccounts: [],
  currentView: "dashboard",
  lastNonSupportRoute: "/studio/",
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const documentReviewPendingStore = createDocumentReviewPendingStore();
const generalChat = createGeneralChat({
  document, api,
  openItem: async (card) => {
    $("#item-id").value = card.item_id;
    $("#revision-id").value = card.item_revision_id;
    showView("item", {route: {view: "item", item_id: card.item_id, item_revision_id: card.item_revision_id}});
    await loadItemPreview();
  },
  errorMessage: (error) => error instanceof StudioApiError
    ? error.message : errorMessage(error?.code || "APPLICATION_API_REQUEST_FAILED"),
});
async function previewRegisteredItem(pointer, root, isCurrent) {
  const preview = await api(`/items/${encodeURIComponent(pointer.item_id)}/revisions/${encodeURIComponent(pointer.item_revision_id)}/preview`);
  if (!isCurrent()) return;
  if (preview.item_id !== pointer.item_id || preview.item_revision_id !== pointer.item_revision_id || preview.preview_state !== "AVAILABLE") throw new Error("기준 문항 미리보기를 확인하지 못했습니다.");
  const heading = document.createElement("h3");
  renderPreviewText(heading, preview.title || "기준 문항");
  root.replaceChildren(heading);
  for (const block of orderedItemPreviewBlocks(preview)) root.append(renderPreviewBlock(block));
  const choices = document.createElement("ol");
  for (const choice of preview.choices || []) {
    const row = document.createElement("li"); renderPreviewText(row, `${choice.label} ${choice.text}`); choices.append(row);
  }
  root.append(choices);
}
async function placeDbSelections(selections, isCurrent = () => true) {
  const owner = state.operator?.operator_id, navigation = state.navigationVersion;
  const current = () => state.operator?.operator_id === owner
    && navigation === state.navigationVersion && isCurrent();
  if (!owner || !current() || !await contentPlanning.placeSelections(selections, current)) return false;
  if (!current()) return false;
  showView("excel"); return true;
}
const canUseVariationLists = () => ["item:read", "workflow:start"].every(
  permission => hasPermission(state.operator, permission));
const variationLists = createItemVariationLists({
  document, api, canUse: canUseVariationLists, confirm: text => window.confirm(text),
  canStart: () => ["item:read", "workflow:start", "workflow:read", "knowledge_graph:retrieve", "hwpx:build_create"]
    .every(permission => hasPermission(state.operator, permission)),
  openDb: () => showView("item-db"),
  openResult: item => openStudioWorkbenchItem({...item, next_action: "OPEN_ITEM"}),
  async openLegacy(target) {
    const source = await api(`/item-db/registrations/${encodeURIComponent(target.item_revision_id)}/graph?`
      + new URLSearchParams({manifest_sha256: target.item_manifest_sha256, source_class: "PAST_EXAM"}));
    if (source?.item_id !== target.item_id || source.item_revision_id !== target.item_revision_id
      || source.item_manifest_sha256 !== target.item_manifest_sha256 || !source.past_exam_context) {
      throw new Error("기존 1:1 방식은 원본 근거가 확인된 기출만 열 수 있습니다.");
    }
    await beginPastExamVariation({...source,
      occurrence_display_label: source.past_exam_context.occurrence_display_label,
      item_number: source.past_exam_context.item_number});
  },
});
const itemDb = createItemDb({
  document,
  api,
  canPlan: () => hasPermission(state.operator, "deliverable:read") && hasPermission(state.operator, "deliverable:update"),
  canPrint: () => ["item:read", "deliverable:create", "hwpx:build_create"].every(permission => hasPermission(state.operator, permission)),
  planningSelectionHint: () => contentPlanning.selectionHint(),
  onPlanningSelection: (pointer, label, isCurrent) => placeDbSelections([{pointer, label}], isCurrent),
  onPlanningSelections: placeDbSelections,
  similaritySearches: {
    submit: (selections, topK, key) => api("/item-db/similarity/searches", {
      method: "POST", mutation: true, headers: {"Idempotency-Key": key},
      body: {schema_version: "item-db-similarity-list-input/1.0", selections, top_k: topK},
    }),
    check: (id) => api(`/item-db/similarity/searches/${encodeURIComponent(id)}/check`, {method: "POST", mutation: true, headers: {"Idempotency-Key": id}}),
    read: (id) => api(`/item-db/similarity/searches/${encodeURIComponent(id)}`),
    recent: () => api("/item-db/similarity/searches"),
    result: (id, ordinal) => api(`/item-db/similarity/searches/${encodeURIComponent(id)}/results/${ordinal}`),
  },
  previewRegisteredItem,
  canReadSource: () => hasPermission(state.operator, "content_intake:read"),
  canVary: canUseVariationLists,
  addVariationSelection(entry, label) {
    if (variationLists.select(entry, label)) showView("multi-generate");
  },
  openRegisteredItem: async (entry) => {
    $("#item-id").value = entry.item_id;
    $("#revision-id").value = entry.item_revision_id;
    showView("item");
    await loadItemPreview();
  },
});
const contentPlanning = createContentPlanning({document, api,
  can: permission => hasPermission(state.operator, permission),
  openItemDb: () => showView("item-db"),
  openTarget: pointer => {showView("item-db"); itemDb.openPlacement(pointer);},
  onSelectionChange: route => {
    if (state.currentView === "excel") updateStudioHistory(window, route, {replace: true});
  },
});
const knowledgeMap = createKnowledgeMap({document, api, previewItem: previewRegisteredItem,
  openItem(entry) {showView("item-db"); itemDb.openGraph(entry);},
});
const materialLearning = createMaterialLearning({document, api, setStateStatus,
  explainError: (error) => error instanceof StudioApiError
    ? error.message : errorMessage(error?.code || "APPLICATION_API_REQUEST_FAILED"),
});
const kakaoArchive = createKakaoArchive({document, api, setStateStatus,
  explainError: (error) => error instanceof StudioApiError
    ? error.message : errorMessage(error?.code || "APPLICATION_API_REQUEST_FAILED"),
});
const modelCatalogObservation = createModelCatalogObservation({api, isAdmin: hasAdminRole});
const presetEditor = createExecutionPresetEditor({
  document, api, isAdmin: hasAdminRole, refresh: loadAdminSettings,
  showMessage, addDetail: addControlDetail, modelCatalog: modelCatalogObservation.load,
});
const chatModelEditor = createChatModelSettingsEditor({document, api, isAdmin: hasAdminRole, showMessage,
  modelCatalog: modelCatalogObservation.load});
const UI_MODE_BY_VIEW = Object.freeze({
  chat: "human",
  "kakao-archive": "human",
  workflow: "engine",
  request: "human",
  "multi-generate": "human",
  item: "human",
  "item-db": "human",
  excel: "human",
  hwpx: "human",
  control: "engine",
  "admin-settings": "engine",
  learning: "engine",
  knowledge: "engine",
  "knowledge-quality": "engine",
  explorer: "engine",
  support: "human",
  "pdf-review": "human",
  "quality-review": "human",
  account: "human",
  dashboard: "human",
});

function syncUiMode(name) {
  const mode = UI_MODE_BY_VIEW[name] || "human";
  document.documentElement.dataset.uiMode = mode;
}

async function api(path, options = {}) {
  const headers = {Accept: "application/json", ...(options.headers || {})};
  const binary = typeof Blob !== "undefined" && options.body instanceof Blob;
  if (options.body !== undefined && !binary) headers["Content-Type"] = "application/json";
  if (options.mutation) headers["X-CSRF-Token"] = state.csrf;
  const response = await fetch(`${API}${path}`, {
    method: options.method || "GET",
    credentials: "same-origin",
    headers,
    body: options.body === undefined ? undefined : binary ? options.body : JSON.stringify(options.body),
  });
  if (response.status === 401) {
    state.adminSettingsRequestSequence += 1;
    presetEditor.reset();
    chatModelEditor.reset();
    modelCatalogObservation.reset();
    kakaoArchive.setOwner(null);
    window.location.replace("/studio/login");
    throw new StudioApiError("AUTH_REAUTHENTICATION_REQUIRED");
  }
  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    let bodyRequestId = null;
    try {
      const problem = await response.json();
      if (typeof problem.error_code === "string") code = problem.error_code;
      if (WEB_REQUEST_ID_PATTERN.test(problem.request_id)) bodyRequestId = problem.request_id;
    } catch (_) {
      // The stable HTTP code remains the sanitized fallback.
    }
    const headerRequestId = response.headers.get("X-Request-ID");
    const requestId = WEB_REQUEST_ID_PATTERN.test(headerRequestId || "")
      && (bodyRequestId === null || bodyRequestId === headerRequestId)
      ? headerRequestId
      : bodyRequestId !== null && headerRequestId === null
        ? bodyRequestId
        : null;
    throw new StudioApiError(code, requestId);
  }
  if (response.status === 204) return null;
  if (options.binary) return response.blob();
  return response.json();
}

class StudioApiError extends Error {
  constructor(code, requestId = null) {
    const presentation = errorPresentation(code);
    const action = presentation.action ? ` ${presentation.action}` : "";
    const inquiry = requestId ? ` 문의 번호: ${requestId}.` : "";
    super(`${presentation.label}${action}${inquiry} (기술 코드: ${code})`);
    this.name = "StudioApiError";
    this.code = code;
    this.requestId = requestId;
  }
}

async function loadPresentationVocabulary() {
  try {
    const response = await fetch("/studio/assets/presentation-vocabulary.ko-KR.json", {
      credentials: "same-origin",
      headers: {Accept: "application/json"},
    });
    if (!response.ok) throw new Error("PRESENTATION_VOCABULARY_UNAVAILABLE");
    const vocabulary = await response.json();
    if (
      vocabulary?.schema_version !== "studio-presentation-vocabulary/1.0"
      || vocabulary?.locale !== "ko-KR"
      || typeof vocabulary?.domains?.generic?.states !== "object"
      || typeof vocabulary?.errors !== "object"
    ) {
      throw new Error("PRESENTATION_VOCABULARY_INVALID");
    }
    state.presentationVocabulary = vocabulary;
    document.documentElement.dataset.presentationVocabulary = "ready";
  } catch (_) {
    state.presentationVocabulary = null;
    document.documentElement.dataset.presentationVocabulary = "unavailable";
  }
}

function setStatus(element, tone, icon, label) {
  element.className = `status-badge tone-${tone}`;
  element.replaceChildren();
  const mark = document.createElement("span");
  mark.className = "status-icon";
  mark.setAttribute("aria-hidden", "true");
  mark.textContent = icon;
  element.append(mark, document.createTextNode(` ${label}`));
}

function statusStyle(value) {
  const normalized = String(value || "UNKNOWN").toUpperCase();
  if (["COMPLETED", "SUCCEEDED", "APPROVED", "READY", "ACTIVE", "AVAILABLE"].includes(normalized)) return ["success", "✓"];
  if (["FAILED", "BLOCKED", "UNAVAILABLE", "DEGRADED"].includes(normalized)) return ["danger", "!"];
  if (["PENDING", "AWAITING_HUMAN_APPROVAL", "AWAITING_APPROVAL", "PREPARED_NOT_DEPLOYED"].includes(normalized)) return ["warning", "◆"];
  if (["RUNNING", "CLAIMED", "QUEUED", "ACCEPTED"].includes(normalized)) return ["primary", "●"];
  return ["neutral", "■"];
}

function statePresentation(domain, value) {
  const raw = String(value || "UNKNOWN").toUpperCase();
  const domains = state.presentationVocabulary?.domains;
  const presentation = domains?.[domain]?.states?.[raw] || domains?.generic?.states?.[raw];
  const [fallbackTone, fallbackIcon] = statusStyle(raw);
  if (!presentation || typeof presentation.label !== "string") {
    return {
      raw,
      label: "알 수 없는 상태",
      tone: fallbackTone,
      icon: fallbackIcon,
      known: false,
    };
  }
  return {
    raw,
    label: presentation.label,
    tone: presentation.tone || fallbackTone,
    icon: presentation.icon || fallbackIcon,
    known: true,
  };
}

function setStateStatus(element, domain, value) {
  const presentation = statePresentation(domain, value);
  setStatus(element, presentation.tone, presentation.icon, presentation.label);
  element.dataset.rawState = presentation.raw;
  element.dataset.presentationKnown = String(presentation.known);
  element.title = `기술 상태: ${presentation.raw}`;
}

function stageLabel(value) {
  const key = String(value || "").replace("item_management", "registration");
  return state.presentationVocabulary?.stages?.[key]?.label || key || "-";
}

function termLabel(key, fallback) {
  const label = state.presentationVocabulary?.terms?.[key]?.label;
  return typeof label === "string" ? label : fallback;
}

function roleLabel(value) {
  return {
    ADMIN: termLabel("admin_role", "관리자"),
    EDITOR: termLabel("editor_role", "문항 편집자"),
    REVIEWER: termLabel("reviewer_role", "검토자"),
    AUTHOR: termLabel("author_role", "출제자"),
    QNA: "Q&A",
    VIEWER: termLabel("viewer_role", "조회 사용자"),
  }[value] || "사용자";
}

function errorPresentation(value) {
  const code = String(value || "APPLICATION_API_REQUEST_FAILED").toUpperCase();
  const presentation = state.presentationVocabulary?.errors?.[code];
  if (presentation && typeof presentation.label === "string") return presentation;
  return {
    label: "요청을 처리하지 못했습니다.",
    action: "기술 오류 코드를 확인한 뒤 관리자에게 알려주세요.",
    audience: "USER",
  };
}

function errorMessage(value) {
  const code = String(value || "APPLICATION_API_REQUEST_FAILED").toUpperCase();
  const presentation = errorPresentation(code);
  return `${presentation.label}${presentation.action ? ` ${presentation.action}` : ""} (기술 코드: ${code})`;
}

function showMessage(element, value, tone = "") {
  element.className = `form-message${tone ? ` ${tone}` : ""}`;
  element.textContent = value;
}

function toast(value) {
  const element = $("#toast");
  element.textContent = value;
  element.hidden = false;
  window.setTimeout(() => { element.hidden = true; }, 3200);
}

function closeMobileNavigation({restoreFocus = false} = {}) {
  const sidebar = $(".sidebar");
  const menu = $("#mobile-menu");
  const wasOpen = sidebar.classList.contains("open");
  sidebar.classList.remove("open");
  menu.setAttribute("aria-expanded", "false");
  menu.setAttribute("aria-label", "메뉴 열기");
  $("#sidebar-scrim").hidden = true;
  if (restoreFocus && wasOpen) menu.focus();
}

function showView(name, {history = true, replace = false, route = null} = {}) {
  state.navigationVersion += 1;
  if (!UI_MODE_BY_VIEW[name]) name = "dashboard";
  if (state.operator?.password_change_required && name !== "account") name = "account";
  if (ADMIN_VIEW_NAMES.has(name) && state.operator && !hasAdminRole()) name = "dashboard";
  if (name === "kakao-archive" && !canUseKakao()) name = "dashboard";
  if (name === "multi-generate" && !canUseVariationLists()) name = "dashboard";
  let historyRoute = route || (name === "excel" ? contentPlanning.locationRoute() : {view: name});
  if (state.currentView !== "support" && name === "support") {
    state.lastNonSupportRoute = history
      ? supportContextRoute(studioRouteFromLocation(window.location))
      : supportContextFromHistory(window.history.state);
    historyRoute = {...historyRoute, support_origin_route: state.lastNonSupportRoute};
  }
  state.currentView = name;
  if (name === "chat") generalChat.open();
  else generalChat.close();
  if (name === "kakao-archive") kakaoArchive.open();
  else kakaoArchive.close();
  if (name === "item-db") itemDb.open();
  if (name === "multi-generate") variationLists.open();
  else variationLists.close();
  if (name === "knowledge") knowledgeMap.open();
  else knowledgeMap.close();
  if (name === "learning") materialLearning.open();
  else materialLearning.close();
  if (name === "excel") contentPlanning.open();
  else contentPlanning.close();
  $$(".view").forEach((element) => element.classList.toggle("active", element.dataset.view === name));
  $$(".nav-item").forEach((element) => element.classList.toggle("active", element.dataset.viewTarget === name));
  syncUiMode(name);
  closeMobileNavigation({restoreFocus: $(".sidebar").classList.contains("open")});
  if (history) updateStudioHistory(window, historyRoute, {replace});
  if (name === "hwpx") loadHwpx();
  else stopHwpxBuildObservation();
  if (name !== "workflow") {
    stopWorkflowUpdates();
    state.workflowRequestSequence += 1;
  }
  if (name !== "control") {
    window.clearTimeout(state.codexAccountPollTimer);
    window.clearTimeout(state.analysisBatchPollTimer);
  }
  if (name === "control" && hasAdminRole()) loadCodexControlPlane();
  if (name === "admin-settings" && hasAdminRole()) loadAdminSettings();
  else presetEditor.stopPolling();
  if (name === "account") renderOwnAccount();
  if (name === "learning" && hasAdminRole()) loadAssessmentLearning();
  if (name === "support") loadCustomerSupportCases();
  if (name !== "support") {
    stopCustomerSupportPolling();
    state.customerSupportRequestSequence += 1;
  }
  if (name === "pdf-review") {
    loadPdfDocumentReviews();
    resumePdfDocumentReviewUpload({resetBudget: true});
  }
  if (name !== "pdf-review") {
    stopPdfDocumentReviewPolling();
    state.pdfDocumentReviewRequestSequence += 1;
    window.clearTimeout(state.pdfDocumentReviewUploadPollTimer);
    state.pdfDocumentReviewUploadPollTimer = null;
    state.pdfDocumentReviewUploadSequence += 1;
  }
  if (name === "quality-review") loadEducationalQualityWorkbench();
  if (name === "dashboard") {
    if (state.health) renderDashboard(state.health);
    loadStudioWorkbench();
  }
  const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  window.scrollTo({top: 0, behavior});
}

function installNavigation() {
  $$('[data-view-target]').forEach((button) => button.addEventListener("click", () => showView(button.dataset.viewTarget)));
  $("#mobile-menu").addEventListener("click", () => {
    const open = !$(".sidebar").classList.contains("open");
    $(".sidebar").classList.toggle("open", open);
    $("#mobile-menu").setAttribute("aria-expanded", String(open));
    $("#mobile-menu").setAttribute("aria-label", open ? "메뉴 닫기" : "메뉴 열기");
    $("#sidebar-scrim").hidden = !open;
    if (open) $(".sidebar [data-view-target]:not([hidden])")?.focus();
  });
  $("#sidebar-scrim").addEventListener("click", () => closeMobileNavigation({restoreFocus: true}));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $(".sidebar").classList.contains("open")) {
      closeMobileNavigation({restoreFocus: true});
    }
  });
  $("#global-load").addEventListener("click", loadGlobalId);
  $("#global-id").addEventListener("keydown", (event) => { if (event.key === "Enter") loadGlobalId(); });
  window.addEventListener("popstate", () => restoreStudioRoute(studioRouteFromLocation(window.location)));
}

function loadGlobalId() {
  const value = $("#global-id").value.trim();
  if (value.startsWith("workflow_")) {
    $("#workflow-id").value = value;
    showView("workflow");
    loadWorkflow();
  } else if (value.startsWith("itemrev_")) {
    $("#revision-id").value = value;
    showView("item");
    toast("문항 버전과 연결된 문항 ID도 입력하세요.");
  } else if (value.startsWith("item_")) {
    $("#item-id").value = value;
    showView("item");
    toast("문항의 고정된 버전 ID도 입력하세요.");
  } else if (HWPX_BUILD_PATTERN.test(value)) {
    selectHwpxBuild(value);
    showView("hwpx");
    loadHwpxBuild();
  } else if (ANALYSIS_BATCH_PATTERN.test(value)) {
    $("#knowledge-batch-id").value = value;
    showView("knowledge-quality");
    loadKnowledgeQuality();
  } else {
    toast("지원되는 문항 제작 진행, 문항, HWPX 제작 또는 분석 작업 ID를 입력하세요.");
  }
}

async function initializeSession() {
  const session = await api("/session");
  state.csrf = session.csrf_token;
  state.operator = session.operator;
  generalChat.setOwner(session.operator.operator_id);
  kakaoArchive.setOwner(session.operator.operator_id);
  kakaoArchive.setRoles(Array.isArray(session.operator.roles) ? session.operator.roles : []);
  kakaoArchive.setPermissions(Array.isArray(session.operator.effective_permissions) ? session.operator.effective_permissions : []);
  itemDb.setOwner(session.operator.operator_id);
  knowledgeMap.setOwner(session.operator.operator_id);
  materialLearning.setOwner(session.operator.operator_id);
  contentPlanning.setOwner(session.operator.operator_id);
  restorePdfDocumentReviewUpload(session.operator.operator_id);
  $("#current-user").textContent = session.operator.display_name || session.operator.username || "운영 사용자";
  const roles = Array.isArray(session.operator.roles) ? session.operator.roles : [];
  $("#current-role").textContent = roles.map(roleLabel).join(" · ") || "운영 사용자";
  $$(".admin-only").forEach((element) => { element.hidden = !roles.includes("ADMIN"); });
  applyPermissionVisibility(document, state.operator);
  $('[data-view-target="kakao-archive"]').hidden = !canUseKakao();
  $('[data-view-target="multi-generate"]').hidden = !canUseVariationLists();
  syncDraftControls();
  renderOwnAccount();
}

function canUseKakao() {
  return hasPermission(state.operator, "kakao_archive:read") || hasPermission(state.operator, "kakao_archive:qa");
}

async function openStudioWorkbenchItem(item) {
  if (item.next_action === "OPEN_WORKFLOW") {
    $("#workflow-id").value = item.workflow_id;
    showView("workflow", {route: {view: "workflow", workflow_id: item.workflow_id}});
    await loadWorkflow();
    return;
  }
  if (item.next_action === "OPEN_ITEM") {
    $("#item-id").value = item.item_id;
    $("#revision-id").value = item.item_revision_id;
    showView("item", {
      route: {view: "item", item_id: item.item_id, item_revision_id: item.item_revision_id},
    });
    await loadItemPreview();
    return;
  }
  if (item.next_action === "BUILD_REVIEW_HWPX") {
    return openLatestOrTargetHwpx(item.item_id, item.item_revision_id);
  }
  if (["OPEN_HWPX", "REVIEW_AND_APPROVE_ITEM"].includes(item.next_action)) {
    selectHwpxBuild(item.hwpx_build_id);
    showView("hwpx", {route: {view: "hwpx", hwpx_build_id: item.hwpx_build_id}});
    await loadHwpxBuild();
  }
}

async function loadStudioWorkbench() {
  const message = $("#workbench-message");
  try {
    const overview = await api("/workbench/overview");
    renderStudioWorkbench({
      overview,
      root: $("#work-inbox"),
      counts: {
        inProgress: $("#metric-in-progress"),
        approvalWaiting: $("#metric-approval-waiting"),
        hwpxAttention: $("#metric-hwpx-attention"),
        recentCompleted: $("#metric-recent-completed"),
      },
      onOpen: openStudioWorkbenchItem,
    });
    showMessage(message, overview.source_truncated ? "최근 작업 100건 범위입니다." : "");
  } catch (failure) {
    showMessage(message, `작업함 조회 실패: ${failure.message}`, "error");
    $("#work-inbox").replaceChildren();
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "작업함을 불러오지 못했습니다. 새로고침해 주세요.";
    $("#work-inbox").append(empty);
  }
}

async function restoreStudioRoute(route) {
  const view = UI_MODE_BY_VIEW[route.view] ? route.view : "dashboard";
  if (route.workflow_id) {
    $("#workflow-id").value = route.workflow_id;
  }
  if (route.item_id) $("#item-id").value = route.item_id;
  if (route.item_revision_id) $("#revision-id").value = route.item_revision_id;
  if (route.quality_plan_id) state.educationalQualitySelectedPlanId = route.quality_plan_id;
  if (route.hwpx_build_id) selectHwpxBuild(route.hwpx_build_id);
  else if (view === "hwpx" && route.item_revision_id) {
    selectHwpxDeliveryTarget(hwpxTargetFromAdminRevision(route.item_revision_id));
  }
  showView(view, {history: false});
  if (view === "excel") await contentPlanning.restoreLocation(route);
  if (view === "kakao-archive") await kakaoArchive.restoreLocation(route);
  if (view === "workflow" && route.workflow_id) await loadWorkflow();
  if (view === "item" && route.item_id && route.item_revision_id) await loadItemPreview();
  if (view === "hwpx" && route.hwpx_build_id) await loadHwpxBuild();
}

async function loadHealth() {
  try {
    const value = await api("/health/ready");
    state.health = value;
    const apiState = value.application_api === "ACTIVE" ? ["success", "✓", "핵심 서비스 정상"] : ["danger", "!", "핵심 서비스 점검 필요"];
    const observeState = value.observability === "ACTIVE" ? ["success", "✓", "운영 상태 정상"] : ["warning", "◆", "운영 상태 일부 제한"];
    setStatus($("#api-health"), ...apiState);
    setStatus($("#observe-health"), ...observeState);
    renderDashboard(value);
  } catch (_) {
    setStatus($("#api-health"), "danger", "!", "핵심 서비스 점검 필요");
    setStatus($("#observe-health"), "warning", "◆", "운영 상태 미확인");
  }
}

function renderDashboard(value) {
  $("#metric-api").textContent = statePresentation("generic", value.application_api).label;
  $("#metric-observe").textContent = statePresentation("generic", value.observability).label;
}

function replaceCurriculumOptions(select, placeholder, units, labelFor) {
  select.replaceChildren();
  const empty = document.createElement("option");
  empty.value = "";
  empty.textContent = placeholder;
  select.append(empty);
  for (const unit of units) {
    const option = document.createElement("option");
    option.value = unit.key;
    option.textContent = labelFor(unit);
    select.append(option);
  }
}

function renderCurriculumOutline() {
  const form = $("#draft-form");
  const units = state.curriculumOutline?.units;
  if (!Array.isArray(units)) return;
  const byKey = new Map(units.map((unit) => [unit.key, unit]));
  state.curriculumUnitsByKey = byKey;
  const options = curriculumOptionsForSelection(units, state.curriculumSelection);
  replaceCurriculumOptions(
    form.elements.curriculum_large_unit_key,
    "대단원 선택",
    options.large,
    (unit) => `${unit.code} ${unit.label}`,
  );
  replaceCurriculumOptions(
    form.elements.curriculum_middle_unit_key,
    "중단원 선택",
    options.middle,
    (unit) => {
      const parent = byKey.get(unit.parent_key);
      return `${unit.code} ${unit.label}${parent ? ` · ${parent.label}` : ""}`;
    },
  );
  replaceCurriculumOptions(
    form.elements.curriculum_small_unit_key,
    options.small.length ? "소단원 선택" : "소단원 목록 준비 중",
    options.small,
    (unit) => {
      const parent = byKey.get(unit.parent_key);
      return `${unit.code} ${unit.label}${parent ? ` · ${parent.label}` : ""}`;
    },
  );
  form.elements.curriculum_large_unit_key.value = state.curriculumSelection.large;
  form.elements.curriculum_middle_unit_key.value = state.curriculumSelection.middle;
  form.elements.curriculum_small_unit_key.value = state.curriculumSelection.small;
  itemDb.setCurriculumUnits(units);
}

function setCurriculumSelection(selection) {
  state.curriculumSelection = {
    large: selection.large || "",
    middle: selection.middle || "",
    small: selection.small || "",
  };
  renderCurriculumOutline();
}

function changeCurriculumSelection(level, value) {
  if (!state.curriculumOutline) return;
  const selection = {...state.curriculumSelection, [level.toLowerCase()]: value};
  setCurriculumSelection(
    reconcileCurriculumSelection(state.curriculumOutline.units, selection, level),
  );
}

function syncGraphGroundingCapability() {
  const available = state.curriculumOutline?.graph_grounding_available === true;
  const status = $("#graph-grounding-status");
  status.hidden = available;
  status.textContent = available ? ""
    : "교과서·참고 자료 연결을 확인하고 있습니다. 준비되면 문항 제작을 시작할 수 있습니다.";
}

function syncCurriculumSelectorAvailability() {
  const form = $("#draft-form");
  const outlineLoaded = Array.isArray(state.curriculumOutline?.units);
  const smallAvailable = state.curriculumOutline?.units.some((unit) => unit.level === "SMALL") === true;
  form.elements.curriculum_large_unit_key.disabled = !outlineLoaded;
  form.elements.curriculum_middle_unit_key.disabled = !outlineLoaded;
  form.elements.curriculum_small_unit_key.disabled = !smallAvailable;
}

async function loadCurriculumOutline() {
  try {
    state.curriculumOutline = await api("/curriculum/editorial-outline");
    renderCurriculumOutline();
    syncGraphGroundingCapability();
    syncCurriculumSelectorAvailability();
  } catch (failure) {
    state.curriculumOutline = null;
    state.curriculumUnitsByKey = new Map();
    syncCurriculumSelectorAvailability();
    syncGraphGroundingCapability();
    showMessage($("#draft-message"), `교육과정 목록 조회 실패: ${failure.message}`, "error");
  }
}

function curriculumDisplayLabel(key) {
  const unit = state.curriculumUnitsByKey.get(key);
  return unit ? `${unit.code} ${unit.label}` : "교육과정 범위";
}

function installRequestDraft() {
  $("#draft-new").addEventListener("click", resetDraftEditor);
  $("#draft-save").addEventListener("click", saveDraft);
  $("#draft-submit").addEventListener("click", submitDraft);
  $("#draft-form").addEventListener("submit", (event) => {
    event.preventDefault();
    submitDraft();
  });
  $("#past-exam-variation-clear").addEventListener("click", () => {
    state.draftEditorRevision += 1;
    state.variationSourceEntry = null;
    syncPastExamVariation(null);
    setStatus($("#draft-state"), "neutral", "■", "작성 중");
    showMessage($("#draft-message"), "새 문항 출제로 전환했습니다.", "success");
  });
  const form = $("#draft-form");
  const markDraftEdited = () => {
    state.draftEditorRevision += 1;
    setStatus($("#draft-state"), "neutral", "■", "작성 중");
  };
  form.addEventListener("input", markDraftEdited);
  form.addEventListener("change", markDraftEdited);
  form.elements.material_form.addEventListener("change", syncMaterialPanelCount);
  form.elements.curriculum_large_unit_key.addEventListener("change", (event) => {
    changeCurriculumSelection("LARGE", event.target.value);
  });
  form.elements.curriculum_middle_unit_key.addEventListener("change", (event) => {
    changeCurriculumSelection("MIDDLE", event.target.value);
  });
  form.elements.curriculum_small_unit_key.addEventListener("change", (event) => {
    changeCurriculumSelection("SMALL", event.target.value);
  });
}

function resetDraftEditor() {
  if (state.draftAction || !hasPermission(state.operator, "workflow:start")) return;
  state.draftEditorRevision += 1;
  state.draft = null;
  state.variationSourceEntry = null;
  $("#draft-form").reset();
  setCurriculumSelection({large: "", middle: "", small: ""});
  syncMaterialPanelCount();
  syncGraphGroundingCapability();
  syncPastExamVariation(null);
  $("#draft-id").textContent = "-";
  $("#draft-sha").textContent = "-";
  setStatus($("#draft-state"), "neutral", "■", "작성 중");
  showMessage($("#draft-message"), "");
  syncDraftControls();
  $("#request-text").focus();
}

function syncDraftControls() {
  const allowed = hasPermission(state.operator, "workflow:start");
  const busy = state.draftAction !== null;
  $("#draft-new").disabled = !allowed || busy;
  $("#draft-save").disabled = !allowed || busy;
  $("#draft-submit").disabled = !allowed || busy;
  $("#draft-save").textContent = state.draftAction === "SAVE" ? "저장 중…" : "초안 저장";
  $("#draft-submit").textContent = state.draftAction === "SUBMIT" ? "제작 요청 중…" : "문항 제작 시작";
}

function syncMaterialPanelCount() {
  const form = $("#draft-form");
  const materialForm = form.elements.material_form.value;
  const field = $("#material-panel-count-field");
  const usesPanelCount = ["TABLE", "IMAGE", "MIXED"].includes(materialForm);
  field.hidden = !usesPanelCount;
  form.elements.material_panel_count.disabled = !usesPanelCount;
  if (materialForm === "MIXED") {
    form.elements.material_panel_count.value = "2";
    form.elements.material_panel_count.disabled = true;
  }
  const supportingDataField = $("#image-supporting-data-field");
  supportingDataField.hidden = materialForm !== "IMAGE";
  form.elements.image_supporting_data.disabled = materialForm !== "IMAGE";
  if (materialForm !== "IMAGE") form.elements.image_supporting_data.value = "NONE";
}

function fillDraft(draft, fallbackCurriculumSelection = {large: "", middle: "", small: ""}) {
  state.draftEditorRevision += 1;
  const form = $("#draft-form");
  for (const key of ["topic", "item_format", "task_type", "difficulty"]) {
    form.elements[key].value = draft[key];
  }
  form.elements.material_form.value = draft.material_requirement.form;
  form.elements.material_panel_count.value = String(draft.material_requirement.panel_count || 1);
  form.elements.image_supporting_data.value = draft.material_requirement.image_supporting_data
    || (draft.material_requirement.schema_version === "content-team-material-requirement/1.0"
      && draft.material_requirement.form === "IMAGE" ? "LABELED_DATA" : "NONE");
  syncMaterialPanelCount();
  form.elements.source_intake_batch_id.value = draft.source_intake_batch_id || "";
  form.elements.authoring_guidance.value = draft.authoring_guidance;
  syncPastExamVariation(draft.past_exam_variation || null);
  syncCurriculumSelectorAvailability();
  const selectedKey = draft.curriculum_selected_unit_key || "";
  setCurriculumSelection(
    state.curriculumOutline && selectedKey
      ? curriculumAncestors(state.curriculumOutline.units, selectedKey)
      : fallbackCurriculumSelection,
  );
  renderDraftIdentity(draft);
}

function renderDraftIdentity(draft) {
  $("#draft-id").textContent = draft.request_draft_id;
  $("#draft-sha").textContent = draft.draft_spec_sha256;
}

function normalizeAuthoringGuidance(value) {
  return value.normalize("NFC").replace(/\s+/gu, " ").trim();
}

function draftUpdateBody() {
  const form = $("#draft-form");
  const guidance = normalizeAuthoringGuidance(form.elements.authoring_guidance.value);
  if (guidance.length < 10 || guidance.length > 2000) {
    throw new Error("만들고 싶은 문항의 내용을 10~2,000자로 적어주세요.");
  }
  const selectedUnitKey = deepestCurriculumUnitKey(state.curriculumSelection) || null;
  if (selectedUnitKey === null) {
    throw new Error("출제할 대단원 또는 중단원을 선택하세요.");
  }
  const materialForm = form.elements.material_form.value;
  const materialPanelCount = ["TABLE", "IMAGE", "MIXED"].includes(materialForm)
    ? Number(form.elements.material_panel_count.value)
    : null;
  const variationAxes = Array.from(form.querySelectorAll('input[name="variation_axis"]:checked'))
    .map((input) => input.value)
    .sort();
  // The current editor selection owns variation intent, not an older saved response.
  const variation = state.variationSourceEntry;
  if (variation && variationAxes.length === 0) {
    throw new Error("1:1 기출변형은 하나 이상의 변형 축을 선택해야 합니다.");
  }
  return {
    subject: state.curriculumOutline?.subject_label || "통합과학",
    topic: form.elements.topic.value.trim()
      || state.curriculumUnitsByKey.get(selectedUnitKey)?.label || guidance.slice(0, 160),
    item_format: form.elements.item_format.value,
    task_type: form.elements.task_type.value,
    difficulty: form.elements.difficulty.value,
    choice_count: 5,
    equation_required: true,
    material_requirement: {
      schema_version: "content-team-material-requirement/2.0",
      form: materialForm,
      panel_count: materialForm === "MIXED" ? 2 : materialPanelCount,
      image_supporting_data: materialForm === "IMAGE"
        ? form.elements.image_supporting_data.value
        : null,
    },
    // Retain legacy draft metadata without exposing execution-policy selection.
    // The API resolves and pins the released default only when a request is submitted.
    quality_profile: state.draft?.quality_profile ?? "balanced",
    source_intake_batch_id: form.elements.source_intake_batch_id.value || null,
    authoring_guidance: guidance,
    knowledge_grounding: true,
    curriculum_selected_unit_key: selectedUnitKey,
    past_exam_variation: variation ? {
      source_item_revision_id: variation.item_revision_id || variation.source_item_revision_id,
      variation_axes: variationAxes,
    } : null,
  };
}

function syncPastExamVariation(variation) {
  const field = $("#past-exam-variation-field");
  const source = state.variationSourceEntry;
  field.hidden = !variation;
  const selected = new Set(variation?.variation_axes || []);
  for (const input of field.querySelectorAll('input[name="variation_axis"]')) {
    input.checked = selected.has(input.value);
  }
  if (!variation) return;
  $("#past-exam-variation-source").textContent = source
    ? `${source.occurrence_display_label} · ${source.item_number}번을 원본으로 고정`
    : `고정 원본 문항 버전 ${variation.source_item_revision_id}`;
}

async function beginPastExamVariation(entry) {
  if (state.draftAction) throw new Error("요청 처리 중입니다. 완료된 뒤 기출을 선택해주세요.");
  if (state.curriculumOutline?.graph_grounding_available !== true) {
    throw new Error("검증된 기출 근거 연결이 활성화된 경우에만 변형할 수 있습니다.");
  }
  const unit = entry.curriculum_units.find((candidate) =>
    /^eom\.is\.(?:large\.[1-6]|middle\.[1-6]-[1-7])$/u.test(candidate.unit_key));
  if (!unit) throw new Error("지원되는 대단원·중단원이 연결된 기출만 변형할 수 있습니다.");
  const editorRevision = state.draftEditorRevision;
  state.draftAction = "VARIATION";
  syncDraftControls();
  try {
    const sourceMaterial = await api(
      `/items/${encodeURIComponent(entry.item_id)}/revisions/${encodeURIComponent(entry.item_revision_id)}/material-requirement`,
    );
    if (editorRevision !== state.draftEditorRevision) {
      throw new Error("기출을 준비하는 동안 초안이 변경되었습니다. 내용을 확인한 뒤 다시 선택해주세요.");
    }
    const requestText = `${entry.occurrence_display_label} ${entry.item_number}번의 핵심 개념과 평가 목표를 유지한 1:1 기출변형 문항을 출제해줘.`;
    const draft = await api("/request-drafts", {
      method: "POST",
      mutation: true,
      body: {original_request_text: requestText},
    });
    if (editorRevision !== state.draftEditorRevision) {
      throw new Error("기출을 준비하는 동안 초안이 변경되었습니다. 내용을 확인한 뒤 다시 선택해주세요.");
    }
    state.variationSourceEntry = entry;
    state.draft = draft;
    fillDraft(draft, curriculumAncestors(state.curriculumOutline?.units || [], unit.unit_key));
    const form = $("#draft-form");
    form.elements.material_form.value = sourceMaterial.form;
    form.elements.material_panel_count.value = String(sourceMaterial.panel_count || 1);
    form.elements.image_supporting_data.value = sourceMaterial.image_supporting_data || "NONE";
    syncMaterialPanelCount();
    const variation = {
      source_item_revision_id: entry.item_revision_id,
      variation_axes: ["CONTEXT", "DISTRACTORS", "REASONING_PATH", "VALUES"],
    };
    syncPastExamVariation(variation);
    state.draft = {...draft, material_requirement: sourceMaterial, past_exam_variation: variation};
    setStatus($("#draft-state"), "neutral", "■", "작성 중");
    showView("request");
    showMessage($("#draft-message"), "원본 기출과 변형 축을 확인한 뒤 문항 제작을 시작하세요.", "success");
  } finally {
    state.draftAction = null;
    syncDraftControls();
  }
}

async function saveDraft() {
  if (state.draftAction || !hasPermission(state.operator, "workflow:start")) return false;
  if (!$("#draft-form").reportValidity()) return false;
  state.draftAction = "SAVE";
  syncDraftControls();
  try {
    const snapshot = draftUpdateBody();
    const editorRevision = state.draftEditorRevision;
    await persistDraft(snapshot);
    const edited = editorRevision !== state.draftEditorRevision;
    setStatus($("#draft-state"), edited ? "neutral" : "success", edited ? "■" : "✓", edited ? "작성 중" : "저장됨");
    showMessage($("#draft-message"), edited
      ? "저장을 누른 시점의 초안이 저장되었습니다. 이후 수정한 내용은 다시 저장해주세요."
      : "문항 요청 초안이 저장되었습니다.", "success");
    return true;
  } catch (failure) {
    showMessage($("#draft-message"), `초안 저장 실패: ${failure.message}`, "error");
    return false;
  } finally {
    state.draftAction = null;
    syncDraftControls();
  }
}

async function persistDraft(snapshot) {
  if (!state.draft) {
    state.draft = await api("/request-drafts", {
      method: "POST", mutation: true,
      body: {original_request_text: snapshot.authoring_guidance},
    });
    renderDraftIdentity(state.draft);
  }
  state.draft = await api(`/request-drafts/${encodeURIComponent(state.draft.request_draft_id)}`, {
    method: "PUT", mutation: true, body: snapshot,
  });
  // Only saved identity changes here; an asynchronous response must not overwrite the editor.
  renderDraftIdentity(state.draft);
  return state.draft;
}

async function submitDraft() {
  if (state.draftAction || !hasPermission(state.operator, "workflow:start")) return;
  if (!$("#draft-form").reportValidity()) return;
  state.draftAction = "SUBMIT";
  syncDraftControls();
  try {
    const snapshot = draftUpdateBody();
    if (state.curriculumOutline?.graph_grounding_available !== true) {
      throw new Error("교과서·참고 자료 연결이 준비되지 않았습니다. 잠시 후 다시 시도하세요.");
    }
    const editorRevision = state.draftEditorRevision;
    const draft = await persistDraft(snapshot);
    if (editorRevision !== state.draftEditorRevision) {
      setStatus($("#draft-state"), "neutral", "■", "작성 중");
      showMessage($("#draft-message"), "요청을 준비하는 동안 내용이 변경되어 제작을 시작하지 않았습니다. 내용을 확인한 뒤 다시 시작해주세요.");
      return;
    }
    setStatus($("#draft-state"), "success", "✓", "저장됨");
    const key = `studio:${draft.request_draft_id}:${draft.draft_spec_sha256}`;
    showMessage($("#draft-message"), "원본 근거와 실행 설정을 확인하고 있습니다.");
    const submit = () => api(`/request-drafts/${encodeURIComponent(draft.request_draft_id)}/submissions`, {
      method: "POST", mutation: true, body: {idempotency_key: key},
    });
    let result = await submit();
    for (let observation = 0; result.preparation_status === "PENDING"; observation += 1) {
      showMessage($("#draft-message"), "관련 기출을 살펴보고 있습니다. 준비가 끝나면 문항 제작을 시작합니다.");
      if (observation >= 30) {
        showMessage($("#draft-message"), "기출 확인이 아직 진행 중입니다. 요청은 저장되어 있으니, 잠시 후 같은 내용으로 ‘문항 제작 시작’을 눌러 이어가세요.");
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 20000));
      if (state.draft?.request_draft_id !== draft.request_draft_id
          || editorRevision !== state.draftEditorRevision
          || !hasPermission(state.operator, "workflow:start")) {
        showMessage($("#draft-message"), "작성 내용이나 로그인 상태가 변경되어 자동 접수를 멈췄습니다. 내용을 확인한 뒤 다시 시작해주세요.");
        return;
      }
      result = await submit();
    }
    const workflowId = result.command && result.command.resource_id;
    showMessage($("#draft-message"), result.replayed ? "동일 요청 결과를 안전하게 재표시했습니다." : "문항 제작 요청이 접수되었습니다.", "success");
    if (typeof workflowId === "string") {
      $("#workflow-id").value = workflowId;
      showView("workflow");
      await loadWorkflow();
    }
  } catch (failure) {
    if (failure instanceof StudioApiError && failure.code === "API_IDEMPOTENCY_IN_PROGRESS") {
      showMessage($("#draft-message"), "동일한 문항 제작 요청을 이미 처리하고 있습니다. 잠시 후 진행 목록을 확인하세요.");
    } else {
      showMessage($("#draft-message"), `문항 제작 시작 실패: ${failure.message}`, "error");
    }
  } finally {
    state.draftAction = null;
    syncDraftControls();
  }
}

function installWorkflow() {
  $("#workflow-load").addEventListener("click", loadWorkflow);
  $("#timeline-refresh").addEventListener("click", loadWorkflow);
  $("#workflow-hwpx-continue").addEventListener("click", continueWorkflowToHwpx);
  $("#workflow-id").addEventListener("keydown", (event) => { if (event.key === "Enter") loadWorkflow(); });
}

async function loadWorkflow() {
  const workflowId = $("#workflow-id").value.trim();
  if (!workflowId.startsWith("workflow_")) return toast("올바른 문항 제작 진행 ID를 입력하세요.");
  const requestSequence = ++state.workflowRequestSequence;
  stopWorkflowUpdates();
  state.workflow = null;
  state.workflowHwpxTarget = null;
  renderWorkflowHwpxHandoff(null, "LOADING", null);
  if (state.hwpxDeliveryTarget?.source === "WORKFLOW") selectHwpxDeliveryTarget(null);
  try {
    const value = await api(`/workflows/${encodeURIComponent(workflowId)}`);
    if (requestSequence !== state.workflowRequestSequence) return;
    state.workflow = value;
    renderWorkflow(value);
    updateStudioHistory(window, {view: state.currentView, workflow_id: workflowId}, {replace: true});
    startWorkflowUpdates(workflowId, requestSequence);
  } catch (failure) {
    if (requestSequence !== state.workflowRequestSequence) return;
    setStatus($("#workflow-state"), "danger", "!", "조회 실패");
    toast(`문항 제작 진행 조회 실패: ${failure.message}`);
  }
}

function renderWorkflow(bundle) {
  const workflow = bundle.workflow || {};
  const provenance = workflow.knowledge_provenance || null;
  const registration = workflow.item_registration || null;
  setStateStatus($("#workflow-state"), "workflow", workflow.state);
  const summary = {
    "문항 제작 진행 ID": workflow.workflow_id,
    "진행 상태": statePresentation("workflow", workflow.state).label,
    "현재 단계": stageLabel(workflow.current_step_key),
    "동시 편집 확인값": bundle.etag,
    "제작 절차 버전": `${workflow.definition_key || "-"}@${workflow.definition_version || "-"}`,
    "최근 갱신 (UTC)": workflow.updated_at,
  };
  if (provenance) {
    Object.assign(summary, {
      "근거 자료 묶음": provenance.evidence_bundle_revision_id,
      "지식 그래프 버전": provenance.graph_snapshot_revision_id,
      "교육과정 키": provenance.curriculum_root_key,
      "근거 자료 유형": (provenance.source_classes || []).join(", "),
      "실행 계획 검증값": provenance.plan_sha256,
    });
  }
  renderDefinitionList($("#workflow-inspector"), summary);
  renderWorkflowEvidence(provenance);
  renderStages(workflow, bundle.steps || []);
  renderTimeline(bundle.timeline || []);
  renderOperationalLog(bundle);
  let workflowHwpxTarget = null;
  try {
    workflowHwpxTarget = hwpxTargetFromWorkflow(bundle);
  } catch (_) {
    workflowHwpxTarget = null;
  }
  state.workflowHwpxTarget = workflowHwpxTarget;
  renderWorkflowHwpxHandoff(workflowHwpxTarget, workflow.state, registration);
  if (workflow.state === "COMPLETED" && registration) {
    $("#item-id").value = registration.item_id;
    $("#revision-id").value = registration.item_revision_id;
  }
  if (
    state.hwpxDeliveryTarget?.source === "WORKFLOW"
    && state.hwpxDeliveryTarget.workflowId !== workflowHwpxTarget?.workflowId
  ) selectHwpxDeliveryTarget(null);
}

function renderWorkflowHwpxHandoff(target, workflowState, registration) {
  const button = $("#workflow-hwpx-continue");
  const message = $("#workflow-hwpx-message");
  button.disabled = target === null;
  if (target) {
    message.textContent = "완성 문항이 고정된 버전으로 등록되었습니다. ID를 다시 입력하지 않고 문서 제작을 이어갈 수 있습니다.";
    button.textContent = "HWPX 제작으로 계속";
    return;
  }
  button.textContent = "완성 문항 등록 후 계속";
  message.textContent = workflowState === "COMPLETED" && registration
    ? "등록 결과의 문항 버전을 확인할 수 없어 문서 제작을 시작하지 않습니다."
    : "문항 제작과 버전 등록이 끝나면 여기에서 HWPX 제작으로 이어집니다.";
}

function continueWorkflowToHwpx() {
  if (!state.workflowHwpxTarget) {
    toast("완성 문항 버전이 등록된 제작 진행을 먼저 선택하세요.");
    return;
  }
  selectHwpxDeliveryTarget(state.workflowHwpxTarget);
  showView("hwpx");
  $("#hwpx-target-title").focus();
}

function appendEvidenceChip(root, label, value, technicalValue = "") {
  const chip = document.createElement("span");
  chip.className = "evidence-chip";
  if (technicalValue) chip.title = technicalValue;
  const heading = document.createElement("strong");
  heading.textContent = label;
  chip.append(heading, document.createTextNode(value ? ` ${value}` : ""));
  root.append(chip);
}

function renderWorkflowEvidence(provenance) {
  const root = $("#workflow-evidence");
  root.replaceChildren();
  const label = document.createElement("span");
  label.className = "evidence-label";
  label.textContent = "제작 근거";
  root.append(label);
  if (!provenance) {
    appendEvidenceChip(root, "요구", "구조화됨");
    appendEvidenceChip(root, "과학 지식", "작업자 기본 지식");
    return;
  }
  if (provenance.curriculum_root_key) {
    appendEvidenceChip(
      root,
      "교육과정",
      curriculumDisplayLabel(provenance.curriculum_root_key),
      `기술 키: ${provenance.curriculum_root_key}`,
    );
  }
  const sourceClasses = Array.isArray(provenance.source_classes) ? provenance.source_classes.filter(Boolean) : [];
  if (sourceClasses.length) appendEvidenceChip(root, "근거 유형", sourceClasses.join(" · "));
  if (provenance.evidence_bundle_revision_id) {
    appendEvidenceChip(root, "근거 묶음", "고정됨", `기술 ID: ${provenance.evidence_bundle_revision_id}`);
  }
  if (provenance.graph_snapshot_revision_id) {
    appendEvidenceChip(root, "지식 그래프", "고정됨", `기술 ID: ${provenance.graph_snapshot_revision_id}`);
  }
  if (root.children.length === 1) appendEvidenceChip(root, "근거", "검증된 버전으로 고정됨");
}

function renderDefinitionList(element, values) {
  element.replaceChildren();
  for (const [key, value] of Object.entries(values)) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = key;
    dd.textContent = value === null || value === undefined || value === "" ? "-" : String(value);
    element.append(dt, dd);
  }
}

function technicalDisclosure(label, values, extraClass = "") {
  const disclosure = document.createElement("details");
  disclosure.className = `technical-details inline-technical-details${extraClass ? ` ${extraClass}` : ""}`;
  const summary = document.createElement("summary");
  summary.textContent = label;
  const list = document.createElement("dl");
  list.className = "inspector-list";
  renderDefinitionList(list, values);
  disclosure.append(summary, list);
  return disclosure;
}

function renderStages(workflow, steps) {
  const legacyApproval = workflow.state === "AWAITING_HUMAN_APPROVAL"
    || steps.some((step) => ["approval", "human_approval"].includes(step.step_key));
  const keys = legacyApproval
    ? ["request", "authoring", "review", "approval", "registration", "hwpx"]
    : ["request", "authoring", "review", "registration", "hwpx", "approval"];
  const labels = Object.freeze({
    request: "요청 접수",
    authoring: "문항 작성",
    review: "품질 검토",
    approval: legacyApproval ? "검토 승인" : "최종 승인",
    registration: "완성 문항 등록",
    hwpx: "HWPX 제작",
  });
  const current = String(workflow.current_step_key || "request")
    .replace("item_management", "registration")
    .replace("human_approval", "approval");
  const completed = new Set(steps.filter((step) => step.state === "SUCCEEDED").map((step) => String(step.step_key).replace("item_management", "registration").replace("human_approval", "approval")));
  if (workflow.state === "COMPLETED" && workflow.item_registration) completed.add("registration");
  $$("#stage-list li").forEach((element, index) => {
    const key = keys[index];
    element.querySelector("strong").textContent = labels[key];
    element.classList.toggle("complete", completed.has(key));
    element.classList.toggle("current", key === current && !completed.has(key));
    const detail = element.querySelector(".stage-state");
    const hwpxState = state.hwpxCapability
      ? statePresentation("hwpx_capability", state.hwpxCapability.state).label
      : "제작 가능 여부 확인 필요";
    detail.textContent = completed.has(key)
      ? "완료"
      : key === current
        ? "현재 단계"
        : key === "hwpx"
          ? hwpxState
          : key === "approval" && !legacyApproval
            ? "HWPX 확인 후"
            : "대기";
    element.querySelector("span").textContent = completed.has(key) ? "✓" : String(index + 1);
  });
  const flowRoot = $("#production-map");
  const flowByKey = new Map(
    $$("#production-map li").map((element) => [element.dataset.flowStage, element]),
  );
  keys.forEach((key, index) => {
    const element = flowByKey.get(key);
    element.querySelector("span").textContent = String(index + 1).padStart(2, "0");
    element.querySelector("strong").textContent = labels[key];
    flowRoot.append(element);
  });
  $$("#production-map li").forEach((element) => {
    const key = element.dataset.flowStage;
    element.classList.toggle("complete", completed.has(key));
    element.classList.toggle("current", key === current && !completed.has(key));
    element.setAttribute("aria-current", key === current && !completed.has(key) ? "step" : "false");
  });
}

function renderTimeline(events) {
  const root = $("#timeline");
  root.replaceChildren();
  if (!events.length) {
    const empty = document.createElement("li");
    empty.className = "empty-state";
    empty.textContent = "표시 가능한 안전한 제작 이력이 없습니다.";
    root.append(empty);
    return;
  }
  for (const event of events) {
    const row = document.createElement("li");
    row.className = "timeline-event";
    const time = document.createElement("time");
    time.className = "event-time";
    time.dateTime = event.timestamp;
    time.textContent = formatSeoul(event.timestamp);
    const mark = document.createElement("span");
    mark.className = "event-mark";
    const presentation = statePresentation("workflow", event.state);
    mark.textContent = presentation.icon;
    const content = document.createElement("div");
    content.className = "event-content";
    const title = document.createElement("strong");
    title.textContent = event.label;
    const stateLabel = document.createElement("small");
    stateLabel.textContent = presentation.label;
    stateLabel.dataset.rawState = presentation.raw;
    stateLabel.title = `기술 상태: ${presentation.raw}`;
    const meta = document.createElement("div");
    meta.className = "event-meta";
    for (const value of [
      event.step ? stageLabel(event.step) : null,
      event.validation_result ? statePresentation("generic", event.validation_result).label : null,
      event.elapsed_ms !== null && event.elapsed_ms !== undefined && Number.isFinite(Number(event.elapsed_ms))
        ? `${(Number(event.elapsed_ms) / 1000).toFixed(1)}초`
        : null,
    ]) {
      if (!value) continue;
      const detail = document.createElement("span");
      detail.textContent = String(value);
      meta.append(detail);
    }
    content.append(title, stateLabel);
    if (meta.children.length) content.append(meta);
    const technicalValues = {
      "원본 단계": event.step,
      "작업 슬롯": event.worker_slot,
      "작업 ID": event.job_id,
      "실행 시도": event.attempt,
      "결과 파일 ID": event.artifact_id,
      "오류 코드": event.error_code,
    };
    if (Object.values(technicalValues).some((value) => value !== null && value !== undefined && value !== "")) {
      content.append(technicalDisclosure("기술 정보", technicalValues, "event-technical-details"));
    }
    row.append(time, mark, content);
    root.append(row);
  }
}

function renderOperationalLog(bundle) {
  const root = $("#operational-log");
  root.replaceChildren();
  const entries = [];
  for (const step of bundle.steps || []) entries.push(`${step.step_key || "step"} · ${step.state || "UNKNOWN"} · attempt ${step.attempt || "-"} · ${step.error_code || "validated"}`);
  for (const event of bundle.events || []) entries.push(`${event.created_at || "-"} · ${event.event_type || "EVENT"} · ${event.new_state || "RECORDED"}`);
  if (!entries.length) entries.push("표시할 안전한 운영 기록이 없습니다.");
  for (const entry of entries.slice(-100)) {
    const line = document.createElement("p");
    line.textContent = entry;
    root.append(line);
  }
}

function startWorkflowUpdates(workflowId, requestSequence) {
  if (typeof window.EventSource !== "function") return startPolling(workflowId, requestSequence);
  const stream = new EventSource(`${API}/workflows/${encodeURIComponent(workflowId)}/stream`, {withCredentials: true});
  state.stream = stream;
  stream.addEventListener("open", () => setStatus($("#stream-status"), "success", "●", "실시간 갱신"));
  stream.addEventListener("workflow", (event) => {
    if (requestSequence !== state.workflowRequestSequence) return;
    try {
      const value = JSON.parse(event.data);
      if (value?.workflow?.workflow_id !== workflowId) return;
      state.workflow = value;
      renderWorkflow(value);
    } catch (_) { /* invalid events are ignored and polling remains available */ }
  });
  stream.addEventListener("error", () => {
    if (requestSequence !== state.workflowRequestSequence) return;
    stream.close();
    if (state.stream === stream) state.stream = null;
    setStatus($("#stream-status"), "warning", "◆", "주기적 갱신");
    startPolling(workflowId, requestSequence);
  });
}

function startPolling(workflowId, requestSequence) {
  if (state.pollTimer) return;
  state.pollTimer = window.setInterval(async () => {
    if (requestSequence !== state.workflowRequestSequence) return;
    try {
      const value = await api(`/workflows/${encodeURIComponent(workflowId)}`);
      if (
        requestSequence !== state.workflowRequestSequence
        || value?.workflow?.workflow_id !== workflowId
      ) return;
      state.workflow = value;
      renderWorkflow(value);
    } catch (_) {
      if (requestSequence === state.workflowRequestSequence) {
        setStatus($("#stream-status"), "danger", "!", "업데이트 중단");
      }
    }
  }, 5000);
}

function stopWorkflowUpdates() {
  if (state.stream) state.stream.close();
  if (state.pollTimer) window.clearInterval(state.pollTimer);
  state.stream = null;
  state.pollTimer = null;
}

function formatSeoul(value) {
  try { return new Intl.DateTimeFormat("ko-KR", {timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false}).format(new Date(value)); }
  catch (_) { return "-"; }
}

function formatSeoulDateTime(value) {
  if (!value) return "초기화 시각 미제공";
  try {
    return new Intl.DateTimeFormat("ko-KR", {
      timeZone: "Asia/Seoul",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(new Date(value));
  } catch (_) {
    return "초기화 시각 확인 불가";
  }
}

function installItemPreview() {
  $("#item-load").addEventListener("click", loadItemPreview);
  $("#recent-items-refresh").addEventListener("click", loadRecentItems);
  $("#recent-items").addEventListener("change", loadSelectedRecentItem);
}

async function loadRecentItems() {
  const select = $("#recent-items");
  try {
    state.recentItems = await api("/items/recent");
    select.replaceChildren(new Option(
      state.recentItems.length ? "최근 완성 문항 선택" : "현재 선택 가능한 완성 문항 없음",
      "",
    ));
    for (const [index, item] of state.recentItems.entries()) {
      const reference = item.human_reference_code || `최근 문항 ${index + 1}`;
      const when = item.created_at || "시각 미상";
      const approval = item.approval?.status === "PENDING" ? "승인 대기" : "승인 완료";
      select.append(new Option(`${reference} · ${approval} · ${when}`, item.item_id));
    }
    if (!$("#item-id").value.trim() && state.recentItems.length) {
      select.value = state.recentItems[0].item_id;
      await loadSelectedRecentItem();
    }
  } catch (failure) {
    select.replaceChildren(new Option(`목록 조회 실패: ${failure.message}`, ""));
  }
}

async function loadSelectedRecentItem() {
  const selected = state.recentItems.find((item) => item.item_id === $("#recent-items").value);
  if (!selected) return;
  $("#item-id").value = selected.item_id;
  $("#revision-id").value = selected.item_revision_id;
  await loadItemPreview();
}

async function loadItemPreview() {
  const itemId = $("#item-id").value.trim();
  const revisionId = $("#revision-id").value.trim();
  const requestSequence = ++state.itemPreviewRequestSequence;
  resetItemPreviewSelection(
    "문항 확인 중",
    "선택한 문항의 승인 버전과 미리보기 구성을 확인하고 있습니다.",
  );
  try {
    const preview = await api(`/items/${encodeURIComponent(itemId)}/revisions/${encodeURIComponent(revisionId)}/preview`);
    if (requestSequence !== state.itemPreviewRequestSequence) return;
    renderItemPreview(preview);
  } catch (failure) {
    if (requestSequence !== state.itemPreviewRequestSequence) return;
    resetItemPreviewSelection(
      "문항 조회 실패",
      "현재 선택한 문항을 불러오지 못했습니다. 문항을 다시 선택해 주세요.",
    );
    toast(`완성 문항 조회 실패: ${failure.message}`);
  }
}

function resetItemPreviewSelection(title, detail) {
  $("#structured-base-revision").value = "";
  $("#structured-revision-etag").value = "";
  selectHwpxDeliveryTarget(null);
  $("#item-hwpx-continue").disabled = true;
  setStatus($("#revision-state"), "neutral", "■", "선택 안 됨");
  delete $("#revision-state").dataset.rawState;
  delete $("#revision-state").dataset.presentationKnown;
  $("#revision-state").title = "";
  renderDefinitionList($("#item-inspector"), {
    "문항 ID": "-",
    "문항 버전 ID": "-",
    "문항 제작 진행 ID": "-",
    "제작 기준 버전": "-",
    "승인 상태": "-",
    "EOM 문항 템플릿": "-",
  });
  $("#preview-page-state").textContent = title;
  $("#preview-content").hidden = true;
  $("#preview-empty").hidden = false;
  $("#preview-empty strong").textContent = title;
  const message = $("#preview-empty p");
  if (message) message.textContent = detail;
}

function renderItemPreview(preview) {
  if (state.currentView === "item") {
    updateStudioHistory(window, {
      view: "item",
      item_id: preview.item_id,
      item_revision_id: preview.item_revision_id,
    }, {replace: true});
  }
  setStateStatus($("#revision-state"), "item_revision", preview.revision_state);
  renderDefinitionList($("#item-inspector"), {"문항 ID": preview.item_id, "문항 버전 ID": preview.item_revision_id, "문항 제작 진행 ID": preview.workflow_id, "제작 기준 버전": preview.content_pack_release_id, "승인 상태": preview.approval?.status === "PENDING" ? "승인 대기" : "승인 완료", "EOM 문항 템플릿": preview.template_delivery_available ? "사용 가능" : "구조화 문항 필요"});
  $("#structured-base-revision").value = preview.item_revision_id;
  $("#structured-revision-etag").value = preview.revision_etag;
  const hwpxTarget = hwpxTargetFromItemPreview(preview);
  selectHwpxDeliveryTarget(hwpxTarget);
  $("#item-hwpx-continue").disabled = hwpxTarget === null;
  $("#preview-page-state").textContent = statePresentation("generic", preview.preview_state).label;
  if (preview.preview_state !== "AVAILABLE") {
    $("#preview-content").hidden = true;
    $("#preview-empty").hidden = false;
    $("#preview-empty strong").textContent = "지원하지 않는 문항 형식";
    const detail = $("#preview-empty p");
    if (detail) detail.textContent = "등록된 본문 형식은 현재 미리보기에서 표시할 수 없습니다.";
    return;
  }
  $("#preview-empty").hidden = true;
  $("#preview-content").hidden = false;
  $("#preview-item-number").textContent = Number.isInteger(preview.item_number) ? `${preview.item_number}.` : "";
  renderPreviewText($("#preview-title"), preview.title);
  $("#preview-score").textContent = preview.score_display ? `${preview.score_display}점` : "";
  renderPreviewText($("#preview-answer"), preview.answer);
  renderPreviewText($("#preview-explanation"), preview.explanation);
  renderPreviewText($("#preview-authoring-intent"), preview.authoring_intent);
  renderPreviewText($("#preview-concept-source"), preview.concept_source);
  const blocks = $("#preview-blocks");
  blocks.replaceChildren();
  const orderedBlocks = orderedItemPreviewBlocks(preview);
  const statementLabels = new Map();
  for (const block of orderedBlocks) {
    if (block.type === "statement_set") {
      for (const statement of block.statements || []) {
        statementLabels.set(statement.statement_id, statement.label);
      }
    }
    blocks.append(renderPreviewBlock(block));
  }
  const choices = $("#preview-choices");
  choices.replaceChildren();
  for (const choice of preview.choices || []) {
    const item = document.createElement("li");
    renderPreviewText(item, `${choice.label} ${choice.text}`);
    choices.append(item);
  }
  const statementExplanations = $("#preview-statement-explanations");
  statementExplanations.replaceChildren();
  // Content-team sections already contain every statement explanation. Their
  // structured copies remain in the DTO, but are not a second visible section.
  const separateStatementExplanations = ["CONTENT_TEAM_V2", "CONTENT_TEAM_V3"].includes(preview.content_profile)
    ? [] : preview.statement_explanations || [];
  for (const value of separateStatementExplanations) {
    const row = document.createElement("p");
    row.className = "statement-explanation";
    const label = document.createElement("strong");
    label.textContent = statementLabels.get(value.statement_id) || "판단";
    label.title = `기술 ID: ${value.statement_id}`;
    const text = document.createElement("span");
    renderPreviewText(text, value.text);
    row.append(label, text);
    statementExplanations.append(row);
  }
}

function renderPreviewBlock(block) {
  if (block.type === "paragraph") {
    const paragraph = document.createElement("p");
    paragraph.className = `preview-paragraph preview-${block.purpose}`;
    renderPreviewText(paragraph, block.text);
    return paragraph;
  }
  if (block.type === "labeled_text") {
    const section = document.createElement("section");
    section.className = `preview-labeled preview-labeled-${block.kind.toLowerCase()}`;
    const heading = document.createElement("h3");
    heading.textContent = block.label;
    const text = document.createElement("p");
    renderPreviewText(text, block.text);
    section.append(heading, text);
    return section;
  }
  if (block.type === "inquiry") {
    const section = document.createElement("section");
    section.className = "preview-inquiry";
    const addPart = (label, value) => {
      if (!value) return;
      const heading = document.createElement("h3");
      heading.textContent = `[${block.kind} ${label}]`;
      const text = document.createElement("p");
      renderPreviewText(text, value);
      section.append(heading, text);
    };
    addPart("목표", block.goal);
    addPart("과정", block.procedure);
    addPart("결과", block.result);
    return section;
  }
  if (block.type === "table") {
    const section = document.createElement("section");
    section.className = "document-tables";
    section.append(buildDocumentTable(block));
    return section;
  }
  if (block.type === "image") {
    const figure = document.createElement("figure");
    figure.className = "preview-image";
    const image = document.createElement("img");
    image.src = block.media_url;
    image.alt = block.alt_text;
    image.width = block.width_px;
    image.height = block.height_px;
    image.loading = "eager";
    image.decoding = "async";
    figure.append(image);
    if (block.label) {
      const caption = document.createElement("figcaption");
      const label = document.createElement("strong");
      label.textContent = block.label;
      caption.append(label);
      figure.append(caption);
    }
    return figure;
  }
  if (block.type === "equation") {
    const section = document.createElement("section");
    section.className = "equation-block";
    const equation = document.createElement("div");
    equation.className = "equation-display";
    equation.setAttribute("role", "math");
    equation.setAttribute("aria-label", block.source);
    if (/^\s*(?:\$|\\[([])/.test(block.source)) {
      renderPreviewText(equation, block.source);
    } else {
      equation.textContent = formatEquationSource(block.source);
    }
    section.append(equation);
    return section;
  }
  if (block.type === "statement_set") {
    const section = document.createElement("section");
    section.className = "preview-statements";
    for (const statement of block.statements || []) {
      const row = document.createElement("p");
      row.className = "preview-statement";
      const label = document.createElement("strong");
      label.textContent = statement.label;
      const text = document.createElement("span");
      renderPreviewText(text, statement.text);
      row.append(label, text);
      section.append(row);
    }
    return section;
  }
  throw new Error("ITEM_PREVIEW_BLOCK_UNSUPPORTED");
}

function installStructuredImport() {
  $("#structured-load-sources").addEventListener("click", loadStructuredSources);
  $("#structured-import-submit").addEventListener("click", importStructuredItem);
  loadStructuredImportIntakes().catch((failure) => showMessage($("#structured-import-message"), failure.message, "error"));
}

async function loadStructuredImportIntakes() {
  const values = state.acceptedIntakes.length ? state.acceptedIntakes : await api("/content-intakes/accepted");
  state.acceptedIntakes = values;
  const select = $("#structured-intake");
  select.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = values.length ? "사용 가능한 참고 자료 선택" : "사용 가능한 참고 자료 없음";
  select.append(placeholder);
  for (const value of values) {
    const option = document.createElement("option");
    option.value = value.intake_batch_id;
    option.textContent = value.batch_name;
    select.append(option);
  }
}

async function loadStructuredSources() {
  const intakeId = $("#structured-intake").value;
  if (!intakeId) return showMessage($("#structured-import-message"), "사용 가능한 참고 자료를 선택하세요.", "error");
  try {
    const sources = await api(`/content-intakes/${encodeURIComponent(intakeId)}/sources`);
    const pointer = sources.find((value) => ["image/png", "image/jpeg"].includes(value.media_type));
    if (!pointer) throw new Error("INTAKE_IMAGE_SOURCE_REQUIRED");
    state.structuredSource = pointer;
    $("#structured-source-pointer").textContent = JSON.stringify(pointer, null, 2);
    if (!$("#structured-content-json").value.trim()) {
      $("#structured-content-json").value = JSON.stringify(structuredItemSkeleton(pointer), null, 2);
    }
    showMessage($("#structured-import-message"), "고정된 그림 원본과 내용 검증값을 불러왔습니다. 문항 내용을 편집하고 검토하세요.", "success");
  } catch (failure) {
    showMessage($("#structured-import-message"), `참고 자료 조회 실패: ${failure.message}`, "error");
  }
}

function structuredItemSkeleton(pointer) {
  return {
    schema_version: "1.0", locale: "ko-KR", title: "검토된 구조화 문항",
    body: [
      {block_id: "block_stem", type: "paragraph", purpose: "stem", text: "문항 본문을 입력하세요."},
      {block_id: "block_data", type: "table", purpose: "data", caption: null, headers: ["구분", "값"], rows: [["자료", "내용"]]},
      {block_id: "block_image", type: "image", purpose: "stimulus", artifact: {artifact_id: pointer.artifact_id, artifact_revision_id: pointer.artifact_revision_id, artifact_member: pointer.artifact_member, sha256: pointer.sha256, media_type: pointer.media_type}, alt_text: pointer.filename, width_px: 800, height_px: 500},
      {block_id: "block_equation", type: "equation", purpose: "stimulus", notation: "hancom-equation-script", source: "a^2+b^2=c^2"},
      {block_id: "block_prompt", type: "paragraph", purpose: "prompt", text: "옳은 것을 고르시오."},
      {block_id: "block_claims", type: "statement_set", purpose: "claims", statements: [{statement_id: "statement_g", label: "ㄱ", text: "명제 ㄱ"}, {statement_id: "statement_n", label: "ㄴ", text: "명제 ㄴ"}, {statement_id: "statement_d", label: "ㄷ", text: "명제 ㄷ"}]},
    ],
    interaction: {type: "single_choice", choices: [1, 2, 3, 4, 5].map((value) => ({choice_id: `choice_${value}`, label: String(value), text: `선택지 ${value}`}))},
    solution: {correct_choice_ids: ["choice_1"], accepted_answers: [], explanation: "정답 해설을 입력하세요.", authoring_intent: "평가 의도를 입력하세요.", statement_explanations: [{statement_id: "statement_g", text: "ㄱ 해설"}, {statement_id: "statement_n", text: "ㄴ 해설"}, {statement_id: "statement_d", text: "ㄷ 해설"}]},
    score: {points: 3},
  };
}

async function importStructuredItem() {
  const message = $("#structured-import-message");
  if (!$("#structured-reviewed").checked) return showMessage(message, "명시적 검토 확인이 필요합니다.", "error");
  let content;
  try { content = JSON.parse($("#structured-content-json").value); } catch (_) { return showMessage(message, "구조화 콘텐츠 JSON이 올바르지 않습니다.", "error"); }
  const baseRevision = $("#structured-base-revision").value.trim();
  try {
    const result = await api("/items/structured-content-imports", {
      method: "POST", mutation: true,
      body: {base_revision_id: baseRevision, revision_etag: $("#structured-revision-etag").value.trim(), idempotency_key: `studio:structured-import:${baseRevision}:${crypto.randomUUID()}`, reviewed: true, review_reason: $("#structured-review-reason").value.trim(), content},
    });
    $("#revision-id").value = result.resource_id;
    showMessage(message, "변경되지 않는 새 문항 버전이 등록되었습니다.", "success");
    await loadItemPreview();
  } catch (failure) {
    showMessage(message, `등록 실패: ${failure.message}`, "error");
  }
}

function buildDocumentTable(value) {
  const table = document.createElement("table");
  table.className = "document-table";
  if (value.caption) { const caption = document.createElement("caption"); renderPreviewText(caption, value.caption); table.append(caption); }
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const text of value.headers || []) { const th = document.createElement("th"); renderPreviewText(th, text); headRow.append(th); }
  head.append(headRow);
  const body = document.createElement("tbody");
  for (const row of value.rows || []) { const tr = document.createElement("tr"); for (const text of row) { const td = document.createElement("td"); renderPreviewText(td, text); tr.append(td); } body.append(tr); }
  table.append(head, body);
  return table;
}

async function loadHwpx() {
  try {
    const value = await api("/hwpx/capability");
    state.hwpxCapability = value;
    $("#hwpx-state-title").textContent = statePresentation("hwpx_capability", value.state).label;
    $("#hwpx-message").textContent = value.message;
    $("#renderer-key").textContent = value.renderer_key === "item-revision-auto" ? "문항 형식 자동 선택" : "검증된 문서 제작 방식";
    $("#renderer-version").textContent = value.renderer_version ? `버전 ${value.renderer_version}` : "-";
    $("#hwpx-build-state").textContent = value.build_available ? "제작 가능" : "현재 제작 불가";
    $("#hwpx-validation").textContent = value.detail_code;
    $("#hwpx-equations").textContent = value.native_equations ? "지원" : "준비 필요";
    $("#hwpx-tables").textContent = value.native_tables ? "지원" : "준비 필요";
    $("#hwpx-download").textContent = value.build_available ? "검증 후 가능" : "현재 이용 불가";
    setStateStatus($("#hwpx-state-badge"), "hwpx_capability", value.state);
    setStateStatus($("#hwpx-inspector-badge"), "hwpx_capability", value.state);
    $("#hwpx-step-state").textContent = statePresentation("hwpx_capability", value.state).label;
    $("#metric-hwpx").textContent = statePresentation("hwpx_capability", value.state).label;
    syncHwpxBuildAvailability();
  } catch (failure) {
    state.hwpxCapability = null;
    setStatus($("#hwpx-state-badge"), "danger", "!", "HWPX 상태 확인 실패");
    $("#hwpx-message").textContent = failure.message;
    syncHwpxBuildAvailability();
  }
}

function syncHwpxBuildAvailability() {
  const capabilityReady = state.hwpxCapability?.build_available === true;
  const selectedRevision = $("#hwpx-revision-id").value.trim();
  const revisionReady = ITEM_REVISION_PATTERN.test(selectedRevision)
    && state.hwpxDeliveryTarget?.itemRevisionId === selectedRevision;
  $("#hwpx-build-submit").disabled = !(
    capabilityReady
    && revisionReady
    && !state.hwpxBuildSubmissionPending
  );
}

function renderHwpxDeliveryTarget() {
  const target = state.hwpxDeliveryTarget;
  const title = $("#hwpx-target-title");
  const message = $("#hwpx-target-message");
  if (!target) {
    title.textContent = "제작할 완성 문항을 선택하세요";
    message.textContent = "문항 제작 진행 또는 완성 문항에서 HWPX로 이어가면 버전 ID가 자동으로 고정됩니다.";
    return;
  }
  title.textContent = target.source === "WORKFLOW"
    ? "문항 제작 진행의 완성 문항"
    : target.source === "ITEM_PREVIEW"
      ? "미리보기에서 선택한 완성 문항"
      : target.source === "HWPX_BUILD"
        ? "기존 제작 결과의 완성 문항"
        : "관리자가 지정한 완성 문항";
  message.textContent = "고정된 문항 버전을 대상으로 HWPX를 제작합니다. 다른 문항을 선택하면 기존 제작 결과 선택은 해제됩니다.";
}

function clearHwpxBuildSelection() {
  resetHwpxBuildResult(true);
}

function selectHwpxDeliveryTarget(target, {preserveBuild = false} = {}) {
  const nextRevision = target?.itemRevisionId || "";
  const currentBuildRevision = state.hwpxBuild?.item_revision_id || null;
  if (
    !preserveBuild
    && state.hwpxBuildId
    && currentBuildRevision !== nextRevision
  ) clearHwpxBuildSelection();
  if (state.hwpxBuildSubmissionIntent?.itemRevisionId !== nextRevision) {
    state.hwpxBuildSubmissionIntent = null;
  }
  state.hwpxDeliveryTarget = target;
  $("#hwpx-revision-id").value = nextRevision;
  renderHwpxDeliveryTarget();
  renderRecentHwpxBuilds();
  syncHwpxBuildAvailability();
  updateHwpxDeliveryGuide();
}

function installHwpx() {
  $("#hwpx-build-submit").addEventListener("click", createHwpxBuild);
  $("#hwpx-build-refresh").addEventListener("click", loadHwpxBuild);
  $("#hwpx-build-load").addEventListener("click", loadSelectedHwpxBuild);
  $("#hwpx-existing-build-id").addEventListener("keydown", (event) => {
    if (event.key === "Enter") loadSelectedHwpxBuild();
  });
  $("#hwpx-recent-builds").addEventListener("change", loadRecentHwpxBuild);
  $("#hwpx-recent-refresh").addEventListener("click", loadRecentHwpxBuilds);
  $("#hwpx-approval-submit").addEventListener("click", approveHwpxItemRevision);
  $("#hwpx-revision-id").addEventListener("input", () => {
    const revision = $("#hwpx-revision-id").value.trim();
    try {
      selectHwpxDeliveryTarget(
        revision ? hwpxTargetFromAdminRevision(revision) : null,
      );
    } catch (_) {
      state.hwpxDeliveryTarget = null;
      renderHwpxDeliveryTarget();
      renderRecentHwpxBuilds();
      syncHwpxBuildAvailability();
      updateHwpxDeliveryGuide();
    }
  });
  renderHwpxDeliveryTarget();
  syncHwpxBuildAvailability();
  updateHwpxDeliveryGuide();
}

function selectHwpxBuild(buildId) {
  window.clearTimeout(state.hwpxPollTimer);
  state.hwpxPollTimer = null;
  state.hwpxBuildRequestSequence += 1;
  state.hwpxBuildId = buildId;
  $("#hwpx-existing-build-id").value = buildId;
  $("#hwpx-build-id").textContent = buildId;
  $("#hwpx-build-refresh").disabled = false;
}

function stopHwpxBuildObservation() {
  window.clearTimeout(state.hwpxPollTimer);
  state.hwpxPollTimer = null;
  state.hwpxBuildRequestSequence += 1;
}

function resetHwpxBuildResult(clearSelection = false) {
  window.clearTimeout(state.hwpxPollTimer);
  state.hwpxBuild = null;
  if (clearSelection) {
    state.hwpxBuildRequestSequence += 1;
    state.hwpxBuildId = null;
    $("#hwpx-existing-build-id").value = "";
    $("#hwpx-build-id").textContent = "-";
  }
  setStatus($("#hwpx-job-badge"), "neutral", "■", "조회 중");
  $("#hwpx-resource-state").textContent = "-";
  $("#hwpx-artifact-revision").textContent = "-";
  $("#hwpx-completed-at").textContent = "-";
  const download = $("#hwpx-download-link");
  download.hidden = true;
  download.href = "#";
  $("#hwpx-approval-panel").hidden = true;
  showMessage($("#hwpx-approval-message"), "");
  $("#hwpx-download").textContent = "아직 이용 불가";
  updateHwpxDeliveryGuide();
}

function loadSelectedHwpxBuild() {
  const buildId = $("#hwpx-existing-build-id").value.trim();
  if (!HWPX_BUILD_PATTERN.test(buildId)) {
    return showMessage($("#hwpx-build-message"), "정확한 hwpxbuild_ ID를 입력하세요.", "error");
  }
  selectHwpxBuild(buildId);
  resetHwpxBuildResult();
  return loadHwpxBuild();
}

async function createHwpxBuild() {
  if (state.hwpxBuildSubmissionPending) return;
  const revision = $("#hwpx-revision-id").value.trim();
  if (
    !ITEM_REVISION_PATTERN.test(revision)
    || state.hwpxDeliveryTarget?.itemRevisionId !== revision
  ) return toast("문항 제작 진행 또는 완성 문항에서 제작 대상을 선택하세요.");
  const itemNumber = Number.parseInt($("#hwpx-item-number").value, 10);
  if (!Number.isInteger(itemNumber) || itemNumber < 1 || itemNumber > 999) return toast("문항 번호는 1~999 범위여야 합니다.");
  const fingerprint = `${revision}:${itemNumber}`;
  if (state.hwpxBuildSubmissionIntent?.fingerprint !== fingerprint) {
    state.hwpxBuildSubmissionIntent = {
      fingerprint,
      itemRevisionId: revision,
      idempotencyKey: `studio:hwpx:${crypto.randomUUID()}`,
    };
  }
  const intent = state.hwpxBuildSubmissionIntent;
  state.hwpxBuildSubmissionPending = true;
  const submit = $("#hwpx-build-submit");
  submit.textContent = "HWPX 제작 요청 중";
  syncHwpxBuildAvailability();
  try {
    const command = await api("/hwpx/builds", {
      method: "POST",
      mutation: true,
      body: {
        item_revision_id: revision,
        idempotency_key: intent.idempotencyKey,
        require_native_equations: false,
        require_native_tables: false,
        item_number: itemNumber,
      },
    });
    if (
      state.hwpxBuildSubmissionIntent !== intent
      || state.hwpxDeliveryTarget?.itemRevisionId !== revision
    ) {
      toast("이전에 선택한 문항의 HWPX 제작 요청이 접수되었습니다. 현재 선택은 유지합니다.");
      return;
    }
    state.hwpxBuildSubmissionIntent = null;
    selectHwpxBuild(command.resource_id);
    showMessage($("#hwpx-build-message"), "HWPX 제작 요청을 접수했습니다.", "success");
    await loadHwpxBuild();
  } catch (failure) {
    if (
      state.hwpxBuildSubmissionIntent === intent
      && state.hwpxDeliveryTarget?.itemRevisionId === revision
    ) showMessage($("#hwpx-build-message"), `HWPX 제작 요청 실패: ${failure.message}`, "error");
  } finally {
    state.hwpxBuildSubmissionPending = false;
    submit.textContent = "문항 HWPX 만들기";
    syncHwpxBuildAvailability();
  }
}

async function loadHwpxBuild() {
  if (!state.hwpxBuildId) return;
  const buildId = state.hwpxBuildId;
  const requestSequence = state.hwpxBuildRequestSequence;
  try {
    const value = await api(`/hwpx/builds/${encodeURIComponent(buildId)}`);
    if (
      requestSequence !== state.hwpxBuildRequestSequence
      || buildId !== state.hwpxBuildId
      || state.currentView !== "hwpx"
    ) return;
    state.hwpxBuild = value;
    updateStudioHistory(window, {view: "hwpx", hwpx_build_id: value.build_id}, {replace: true});
    setStateStatus($("#hwpx-job-badge"), "hwpx_build", value.state);
    $("#hwpx-resource-state").textContent = `${statePresentation("hwpx_build", value.state).label} / ${statePresentation("generic", value.validation_state).label}`;
    $("#hwpx-resource-state").dataset.rawState = `${value.state}/${value.validation_state}`;
    $("#hwpx-resource-state").title = `기술 상태: ${value.state} / 검증: ${value.validation_state}`;
    $("#hwpx-validation").textContent = statePresentation("generic", value.validation_state).label;
    $("#hwpx-equations").textContent = value.native_equation_count === null ? "대기" : String(value.native_equation_count);
    $("#hwpx-tables").textContent = value.native_table_count === null ? "대기" : String(value.native_table_count);
    $("#hwpx-artifact-revision").textContent = value.output_artifact_revision_id || "-";
    $("#hwpx-completed-at").textContent = value.completed_at || "-";
    selectHwpxDeliveryTarget(hwpxTargetFromBuild(value), {preserveBuild: true});
    const download = $("#hwpx-download-link");
    download.hidden = !value.download_available;
    download.href = value.download_available ? `${API}/hwpx/builds/${encodeURIComponent(value.build_id)}/download` : "#";
    $("#hwpx-download").textContent = value.download_available ? "다운로드 가능" : "아직 이용 불가";
    await syncHwpxApprovalPanel(value, requestSequence);
    if (
      requestSequence !== state.hwpxBuildRequestSequence
      || buildId !== state.hwpxBuildId
      || state.currentView !== "hwpx"
    ) return;
    updateHwpxDeliveryGuide(value);
    window.clearTimeout(state.hwpxPollTimer);
    if (["REQUESTED", "RUNNING", "VALIDATING"].includes(value.state)) {
      state.hwpxPollTimer = window.setTimeout(loadHwpxBuild, 2000);
    }
    if (value.download_available) {
      showMessage($("#hwpx-build-message"), "검증된 HWPX를 다운로드할 수 있습니다.", "success");
    } else if (value.failure_code) {
      showMessage($("#hwpx-build-message"), `HWPX 제작 실패: ${errorMessage(value.failure_code)}`, "error");
    } else {
      showMessage($("#hwpx-build-message"), `HWPX 제작 상태: ${statePresentation("hwpx_build", value.state).label}`);
    }
    rememberRecentHwpxBuild(value);
  } catch (failure) {
    if (
      requestSequence !== state.hwpxBuildRequestSequence
      || buildId !== state.hwpxBuildId
      || state.currentView !== "hwpx"
    ) return;
    resetHwpxBuildResult();
    setStatus($("#hwpx-job-badge"), "danger", "!", "조회 실패");
    showMessage($("#hwpx-build-message"), `상태 조회 실패: ${failure.message}`, "error");
  }
}

async function syncHwpxApprovalPanel(build, requestSequence) {
  const panel = $("#hwpx-approval-panel");
  panel.hidden = true;
  panel.dataset.approvalState = "UNKNOWN";
  if (!build || build.state !== "SUCCEEDED" || build.validation_state !== "PASS") return;
  try {
    const preview = await api(`/items/${encodeURIComponent(build.item_id)}/revisions/${encodeURIComponent(build.item_revision_id)}/preview`);
    if (
      requestSequence !== state.hwpxBuildRequestSequence
      || build.build_id !== state.hwpxBuildId
      || state.currentView !== "hwpx"
    ) return;
    panel.dataset.approvalState = preview.approval?.status || "UNKNOWN";
    panel.hidden = !(
      preview.approval?.status === "PENDING"
      && preview.approval?.human_review_required === true
      && hasPermission(state.operator, "workflow:approve")
    );
  } catch (_failure) {
    panel.hidden = true;
  }
}

async function approveHwpxItemRevision() {
  const build = state.hwpxBuild;
  const reason = $("#hwpx-approval-reason").value.trim();
  if (!build || build.state !== "SUCCEEDED" || build.validation_state !== "PASS") {
    return showMessage($("#hwpx-approval-message"), "검증을 통과한 HWPX를 먼저 선택하세요.", "error");
  }
  if (!reason) return showMessage($("#hwpx-approval-message"), "승인 메모를 입력하세요.", "error");
  $("#hwpx-approval-submit").disabled = true;
  try {
    await api("/items/revision-approvals", {
      method: "POST",
      mutation: true,
      body: {
        item_revision_id: build.item_revision_id,
        hwpx_build_id: build.build_id,
        reason,
        idempotency_key: `studio:item-approval:${build.item_revision_id}:${crypto.randomUUID()}`,
      },
    });
    if (state.hwpxBuild?.build_id !== build.build_id || state.currentView !== "hwpx") {
      toast("이전에 선택한 문항의 승인이 완료되었습니다. 현재 선택은 유지합니다.");
      return;
    }
    $("#hwpx-approval-panel").hidden = true;
    $("#hwpx-approval-panel").dataset.approvalState = "APPROVED";
    updateHwpxDeliveryGuide(build);
    showMessage($("#hwpx-build-message"), "문항 승인이 완료되었습니다.", "success");
  } catch (failure) {
    showMessage($("#hwpx-approval-message"), `문항 승인 실패: ${failure.message}`, "error");
  } finally {
    $("#hwpx-approval-submit").disabled = false;
  }
}

function renderOwnAccount() {
  if (!state.operator || !$("#account-display-name")) return;
  $("#account-display-name").textContent = state.operator.display_name || "-";
  $("#account-current-username").textContent = state.operator.username || "-";
  const roles = Array.isArray(state.operator.roles) ? state.operator.roles : [];
  setStatus(
    $("#account-role-badge"),
    roles.includes("ADMIN") ? "primary" : "neutral",
    roles.includes("ADMIN") ? "◆" : "●",
    roles.map(roleLabel).join(" · ") || "사용자",
  );
}

async function updateOwnCredentials(event) {
  event.preventDefault();
  const currentPassword = $("#account-current-password").value;
  const requestedUsername = $("#account-new-username").value.trim();
  const newUsername = requestedUsername && requestedUsername !== state.operator.username
    ? requestedUsername
    : null;
  const newPassword = $("#account-new-password").value;
  const confirmation = $("#account-new-password-confirm").value;
  const message = $("#account-message");
  if (!newUsername && !newPassword) {
    return showMessage(message, "변경할 로그인 ID 또는 새 비밀번호를 입력하세요.", "error");
  }
  if (newPassword !== confirmation) {
    return showMessage(message, "새 비밀번호 확인이 일치하지 않습니다.", "error");
  }
  const button = $("#account-credentials-submit");
  button.disabled = true;
  try {
    const body = {
      current_password: currentPassword,
      expected_resource_version: state.operator.resource_version,
    };
    if (newUsername) body.new_username = newUsername;
    if (newPassword) body.new_password = newPassword;
    const updated = await api("/account/credentials", {
      method: "POST",
      mutation: true,
      body,
    });
    state.csrf = updated.csrf_token;
    state.operator = updated.operator;
    $("#current-user").textContent = updated.operator.display_name || updated.operator.username;
    $("#current-role").textContent = updated.operator.roles.map(roleLabel).join(" · ");
    $("#account-credentials-form").reset();
    renderOwnAccount();
    showMessage(message, "로그인 정보를 변경했습니다. 다른 로그인 세션은 안전하게 종료되었습니다.", "success");
  } catch (failure) {
    showMessage(message, `로그인 정보 변경 실패: ${failure.message}`, "error");
  } finally {
    $("#account-current-password").value = "";
    $("#account-new-password").value = "";
    $("#account-new-password-confirm").value = "";
    button.disabled = false;
  }
}

function operatorRoleChoices(excluded = []) {
  const select = document.createElement("select");
  const excludedRoles = new Set(excluded);
  for (const role of ["VIEWER", "AUTHOR", "REVIEWER", "EDITOR", "QNA", "ADMIN"]) {
    if (!excludedRoles.has(role)) select.append(new Option(roleLabel(role), role));
  }
  return select;
}

function operatorActionButton(label, permission, handler, danger = false) {
  const button = actionButton(label, handler, !danger);
  button.dataset.guideKey = permission;
  if (danger) button.classList.add("danger");
  button.disabled = !hasPermission(state.operator, permission);
  return button;
}

function renderOperatorAccounts(accounts) {
  const root = $("#operator-list");
  root.replaceChildren();
  setStatus($("#operator-count"), "primary", "●", `${accounts.length}명`);
  if (!accounts.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "등록된 사용자 계정이 없습니다.";
    root.append(empty);
    return;
  }
  for (const account of accounts) {
    const isCurrentOperator = account.operator_id === state.operator.operator_id;
    const {card, details} = controlCard(account.display_name, account.status, "generic");
    addControlDetail(details, "로그인 ID", account.username);
    addControlDetail(details, "역할", account.roles.map(roleLabel).join(" · ") || "없음");
    addControlDetail(details, "비밀번호 변경", account.must_change_password ? "첫 로그인 후 필요" : "완료");
    addControlDetail(details, "마지막 로그인", account.last_login_at || "기록 없음");
    if (isCurrentOperator) addControlDetail(details, "현재 로그인", "본인 계정");

    const reason = document.createElement("input");
    reason.placeholder = "역할 해제·정지·삭제 시 입력";
    reason.maxLength = 1000;
    reason.className = "operator-reason";

    if (!isCurrentOperator) {
      const roleActions = document.createElement("div");
      roleActions.className = "operator-role-actions";
      const roleSelect = operatorRoleChoices(account.roles);
      const hasAvailableRole = roleSelect.options.length > 0;
      if (!hasAvailableRole) roleSelect.append(new Option("추가할 역할 없음", ""));
      const roleField = document.createElement("label");
      roleField.textContent = "추가할 역할";
      roleField.append(roleSelect);
      const assign = operatorActionButton("역할 추가", "operator:assign_role", async () => {
        if (!roleSelect.value) return;
        await assignOperatorRole(
          account,
          roleSelect.value,
        );
      });
      assign.disabled = assign.disabled || !hasAvailableRole;
      roleSelect.disabled = !hasAvailableRole;
      roleActions.append(roleField, assign);
      card.append(roleActions);

      const caution = document.createElement("details");
      caution.className = "operator-caution";
      const summary = document.createElement("summary");
      summary.textContent = "주의가 필요한 작업";
      const cautionBody = document.createElement("div");
      cautionBody.className = "operator-caution-body";
      const reasonLabel = document.createElement("label");
      reasonLabel.textContent = "변경 사유";
      reasonLabel.append(reason);
      cautionBody.append(reasonLabel);

      const roleRevocations = document.createElement("fieldset");
      roleRevocations.className = "operator-role-revocations";
      const roleLegend = document.createElement("legend");
      roleLegend.textContent = "역할 해제";
      roleRevocations.append(roleLegend);
      for (const role of account.roles) {
        roleRevocations.append(operatorActionButton(`${roleLabel(role)} 해제`, "operator:revoke_role", async () => {
          if (!reason.value.trim()) {
            return showMessage($("#operator-message"), "역할 해제 사유를 입력하세요.", "error");
          }
          await revokeOperatorRole(
            account,
            role,
            reason.value.trim(),
          );
        }, true));
      }
      if (account.roles.length) cautionBody.append(roleRevocations);

      const accountActions = document.createElement("fieldset");
      accountActions.className = "operator-security-actions";
      const securityLegend = document.createElement("legend");
      securityLegend.textContent = "로그인 관리";
      accountActions.append(securityLegend);
      if (account.status === "ACTIVE") {
        accountActions.append(operatorActionButton("계정 정지", "operator:disable", async () => {
          if (!reason.value.trim()) {
            return showMessage($("#operator-message"), "계정 정지 사유를 입력하세요.", "error");
          }
          await disableOperatorAccount(
            account,
            reason.value.trim(),
          );
        }, true));
      } else {
        const enableActions = document.createElement("div");
        enableActions.className = "operator-account-actions";
        enableActions.append(operatorActionButton(
          "계정 다시 사용",
          "operator:enable",
          () => enableOperatorAccount(account),
        ));
        card.append(enableActions);
      }
      accountActions.append(operatorActionButton(
        "모든 로그인 세션 종료",
        "operator:revoke_sessions",
        () => revokeOperatorSessions(account),
        true,
      ));
      const deletion = document.createElement("div");
      deletion.className = "operator-delete-action";
      const deleteWarning = document.createElement("p");
      deleteWarning.textContent = "삭제한 계정의 로그인 정보는 복구할 수 없습니다.";
      deletion.append(deleteWarning, operatorActionButton(
        "계정 영구 삭제",
        "operator:delete",
        async () => {
          if (!reason.value.trim()) {
            return showMessage($("#operator-message"), "계정 삭제 사유를 입력하세요.", "error");
          }
          if (!window.confirm(
            `${account.display_name} 계정을 영구 삭제합니다. 로그인 정보는 복구할 수 없습니다.`,
          )) return;
          await deleteOperatorAccount(account, reason.value.trim());
        },
        true,
      ));
      cautionBody.append(accountActions, deletion);
      caution.append(summary, cautionBody);
      card.append(caution);
    }
    card.append(technicalDisclosure("계정 기술 정보", {
      "사용자 ID": account.operator_id,
      "동시 편집 확인값": account.resource_version,
    }));
    root.append(card);
  }
}

function operatorMutationBody(account, extra = {}) {
  return {
    ...extra,
    expected_resource_version: account.resource_version,
    idempotency_key: `studio:operator:${account.operator_id}:${crypto.randomUUID()}`,
  };
}

async function completeOperatorMutation(request, successMessage) {
  try {
    await request;
    showMessage($("#operator-message"), successMessage, "success");
    await loadOperatorAccounts();
  } catch (failure) {
    showMessage($("#operator-message"), `계정 변경 실패: ${failure.message}`, "error");
    if (
      failure.code === "COMMAND_RESOURCE_VERSION_MISMATCH"
      || failure.code === "API_PRECONDITION_FAILED"
    ) await loadOperatorAccounts();
  }
}

async function assignOperatorRole(account, roleKey) {
  return completeOperatorMutation(
    api(`/admin/operators/${encodeURIComponent(account.operator_id)}/roles`, {
      method: "POST",
      mutation: true,
      body: operatorMutationBody(account, {role_key: roleKey}),
    }),
    "역할을 추가했습니다.",
  );
}

async function revokeOperatorRole(account, roleKey, reason) {
  return completeOperatorMutation(
    api(`/admin/operators/${encodeURIComponent(account.operator_id)}/role-revocations`, {
      method: "POST",
      mutation: true,
      body: operatorMutationBody(account, {role_key: roleKey, reason}),
    }),
    "역할을 해제했습니다.",
  );
}

async function disableOperatorAccount(account, reason) {
  return completeOperatorMutation(
    api(`/admin/operators/${encodeURIComponent(account.operator_id)}/disable`, {
      method: "POST",
      mutation: true,
      body: operatorMutationBody(account, {reason}),
    }),
    "계정을 정지했습니다.",
  );
}

async function deleteOperatorAccount(account, reason) {
  return completeOperatorMutation(
    api(`/admin/operators/${encodeURIComponent(account.operator_id)}`, {
      method: "DELETE",
      mutation: true,
      body: operatorMutationBody(account, {reason}),
    }),
    "계정을 영구 삭제했습니다. 과거 작업 이력의 사용자 ID만 보존됩니다.",
  );
}

async function enableOperatorAccount(account) {
  return completeOperatorMutation(
    api(`/admin/operators/${encodeURIComponent(account.operator_id)}/enable`, {
      method: "POST",
      mutation: true,
      body: operatorMutationBody(account),
    }),
    "계정을 다시 사용할 수 있습니다.",
  );
}

async function revokeOperatorSessions(account) {
  return completeOperatorMutation(
    api(`/admin/operators/${encodeURIComponent(account.operator_id)}/revoke-sessions`, {
      method: "POST",
      mutation: true,
      body: operatorMutationBody(account),
    }),
    "해당 사용자의 로그인 세션을 종료했습니다.",
  );
}

async function createOperatorAccount(event) {
  event.preventDefault();
  const roles = $$('[name="operator-create-role"]:checked').map((input) => input.value);
  const message = $("#operator-message");
  if (!roles.length) return showMessage(message, "초기 역할을 하나 이상 선택하세요.", "error");
  const submit = $("#operator-create-form button[type=submit]");
  submit.disabled = true;
  try {
    await api("/admin/operators", {
      method: "POST",
      mutation: true,
      body: {
        username: $("#operator-create-username").value.trim(),
        display_name: $("#operator-create-display-name").value.trim(),
        temporary_password: $("#operator-create-password").value,
        initial_roles: roles,
        idempotency_key: `studio:operator:create:${crypto.randomUUID()}`,
      },
    });
    $("#operator-create-form").reset();
    $('[name="operator-create-role"][value="VIEWER"]').checked = true;
    showMessage(message, "새 계정을 만들었습니다. 임시 비밀번호는 안전한 방법으로 전달하세요.", "success");
    await loadOperatorAccounts();
  } catch (failure) {
    showMessage(message, `계정 생성 실패: ${failure.message}`, "error");
  } finally {
    $("#operator-create-password").value = "";
    submit.disabled = false;
  }
}

async function loadOperatorAccounts() {
  if (!hasAdminRole()) return;
  try {
    state.operatorAccounts = await api("/admin/operators");
    renderOperatorAccounts(state.operatorAccounts);
  } catch (failure) {
    showMessage($("#operator-message"), `계정 목록 조회 실패: ${failure.message}`, "error");
  }
}

function installAccountManagement() {
  $("#account-credentials-form").addEventListener("submit", updateOwnCredentials);
  $("#operator-create-form").addEventListener("submit", createOperatorAccount);
}

function hasAdminRole() {
  const roles = state.operator && Array.isArray(state.operator.roles) ? state.operator.roles : [];
  return roles.includes("ADMIN");
}

function installControlPlane() {
  $("#control-refresh").addEventListener("click", loadCodexControlPlane);
  $("#admin-settings-refresh").addEventListener("click", loadAdminSettings);
  presetEditor.install();
  chatModelEditor.install();
  $("#codex-reauth-form").addEventListener("submit", startCodexReauthentication);
  $("#codex-reauth-close").addEventListener("click", closeCodexReauthentication);
  $("#codex-reauth-progress-close").addEventListener("click", closeCodexReauthentication);
  $("#codex-challenge-reveal").addEventListener("click", revealCodexDeviceChallenge);
}

function installAssessmentLearning() {
  $("#learning-refresh").addEventListener("click", loadAssessmentLearning);
}

async function loadAssessmentLearning() {
  if (!hasAdminRole() || !$('[data-view="learning"].active')) return;
  const message = $("#learning-message");
  showMessage(message, "현재 Graph에서 시험 회차와 승인 문항을 확인하고 있습니다.");
  try {
    const [corpus, exams] = await Promise.all([
      api("/admin/assessment-learning-corpus"),
      api("/admin/assessment-learning-corpus/exams"),
    ]);
    state.assessmentLearningCorpus = corpus;
    state.assessmentLearningExams = exams;
    renderAssessmentLearningExams(exams);
    renderAssessmentLearningSummary(corpus);
    showMessage(
      message,
      `원본 PDF ${corpus.source_pdf_count}개 · 시험 회차 ${corpus.exam_count}개 · 승인 문항 ${corpus.approved_item_count}개 · 상세 풀이보고서 ${corpus.solution_report_completed_count}/${corpus.solution_report_total_count}개`,
      "success",
    );
  } catch (failure) {
    setStatus($("#learning-badge"), "danger", "!", "조회 실패");
    showMessage(message, `자료 학습 상태 조회 실패: ${failure.message}`, "error");
  }
}

function renderAssessmentLearningSummary(corpus) {
  if (!corpus) {
    for (const id of ["#learning-source-pdf-count", "#learning-exam-count", "#learning-accepted-count", "#learning-graph-count", "#learning-solution-report-count", "#learning-graph-revision", "#learning-updated-at"]) {
      $(id).textContent = "-";
    }
    setStatus($("#learning-badge"), "neutral", "■", "학습 자료 없음");
    return;
  }
  $("#learning-source-pdf-count").textContent = `${corpus.source_pdf_count}`;
  $("#learning-exam-count").textContent = `${corpus.exam_count}`;
  $("#learning-accepted-count").textContent = `${corpus.approved_item_count}`;
  $("#learning-graph-count").textContent = `${corpus.approved_item_count}`;
  $("#learning-solution-report-count").textContent = `${corpus.solution_report_completed_count} / ${corpus.solution_report_total_count}`;
  $("#learning-graph-revision").textContent = `${corpus.graph_revision_number}`;
  $("#learning-updated-at").textContent = formatSeoulDateTime(corpus.updated_at);
  if (corpus.solution_report_status === "BLOCKED") {
    setStatus($("#learning-badge"), "danger", "!", "풀이보고서 생성 차단");
  } else if (corpus.solution_report_status === "COMPLETED") {
    setStatus($("#learning-badge"), "success", "✓", "전체 학습 완료");
  } else if (corpus.solution_report_status === "RUNNING") {
    setStatus($("#learning-badge"), "warning", "↻", "풀이보고서 생성 중");
  } else {
    setStatus($("#learning-badge"), "neutral", "■", "풀이보고서 대기");
  }
}

function renderAssessmentLearningExams(exams) {
  const root = $("#learning-exam-list");
  root.replaceChildren();
  if (!exams.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "현재 Graph에 조회 가능한 시험 회차가 없습니다.";
    root.append(empty);
    return;
  }
  for (const exam of exams) {
    const card = document.createElement("article");
    card.className = "learning-exam-card";
    const heading = document.createElement("div");
    heading.className = "learning-exam-heading";
    const title = document.createElement("strong");
    title.textContent = exam.display_label;
    heading.append(title);
    const metrics = document.createElement("dl");
    metrics.className = "learning-exam-metrics";
    const values = [
      ["원본 PDF", exam.source_pdf_count],
      ["승인 문항", exam.approved_item_count],
    ];
    for (const [label, value] of values) {
      const term = document.createElement("dt");
      const result = document.createElement("dd");
      term.textContent = label;
      result.textContent = String(value);
      metrics.append(term, result);
    }
    const progress = document.createElement("progress");
    progress.max = exam.approved_item_count;
    progress.value = exam.approved_item_count;
    progress.setAttribute("aria-label", `${exam.display_label} 현재 Graph 발행 문항 수`);
    const pageActions = document.createElement("div");
    pageActions.className = "learning-page-actions";
    const pagePanel = document.createElement("section");
    pagePanel.className = "learning-page-panel";
    pagePanel.hidden = true;
    const pageButton = actionButton("원본 PNG 보기", async () => {
      if (!pagePanel.hidden) {
        pagePanel.hidden = true;
        pageButton.textContent = "원본 PNG 보기";
        return;
      }
      pagePanel.hidden = false;
      pageButton.textContent = "원본 PNG 닫기";
      await loadAssessmentLearningPages(exam, pagePanel, pageButton);
    }, true);
    const itemNumber = document.createElement("input");
    itemNumber.type = "number";
    itemNumber.min = "1";
    itemNumber.max = "200";
    itemNumber.inputMode = "numeric";
    itemNumber.placeholder = "문항 번호";
    itemNumber.setAttribute("aria-label", `${exam.display_label} 문항 번호`);
    const itemPanel = document.createElement("section");
    itemPanel.className = "learning-item-panel";
    itemPanel.hidden = true;
    const itemButton = actionButton("문항 조회", async () => {
      const parsed = Number.parseInt(itemNumber.value, 10);
      const selected = Number.isInteger(parsed) && parsed >= 1 && parsed <= 200 ? parsed : null;
      await loadAssessmentLearningItems(exam, itemPanel, selected, pagePanel, pageButton);
    }, true);
    const allItemsButton = actionButton("Graph 문항 전체", async () => {
      itemNumber.value = "";
      await loadAssessmentLearningItems(exam, itemPanel, null, pagePanel, pageButton);
    }, true);
    pageActions.append(itemNumber, itemButton, allItemsButton, pageButton);
    const technical = technicalDisclosure("고정 버전 정보", {
      "시험 회차 버전 ID": exam.assessment_occurrence_revision_id,
      "Graph 버전 ID": exam.graph_snapshot_revision_id,
    }, "learning-exam-technical");
    card.append(heading, metrics, progress, technical, pageActions, itemPanel, pagePanel);
    root.append(card);
  }
}

async function loadAssessmentLearningItems(exam, panel, itemNumber, pagePanel, pageButton) {
  const baseKey = exam.assessment_occurrence_revision_id;
  const key = `${baseKey}:${itemNumber ?? "all"}`;
  panel.hidden = false;
  panel.replaceChildren(Object.assign(document.createElement("p"), {
    textContent: "현재 Graph에서 시험지와 문항 연결을 확인하고 있습니다.",
  }));
  let items = state.assessmentLearningItemsByExam.get(key);
  if (!items) {
    const query = itemNumber === null ? "" : `?item_number=${encodeURIComponent(itemNumber)}`;
    try {
      items = await api(
        `/admin/assessment-learning-corpus/exams/${encodeURIComponent(exam.assessment_occurrence_revision_id)}`
        + `/items${query}`,
      );
      state.assessmentLearningItemsByExam.set(key, items);
    } catch (failure) {
      panel.replaceChildren(Object.assign(document.createElement("p"), {
        className: "form-message error",
        textContent: `시험지 문항 조회 실패: ${failure.message}`,
      }));
      return;
    }
  }
  if (!items.length) {
    panel.replaceChildren(Object.assign(document.createElement("p"), {
      className: "empty-state",
      textContent: itemNumber === null
        ? "현재 Graph snapshot에 발행된 문항이 없습니다."
        : `${itemNumber}번 문항은 현재 Graph snapshot에 아직 발행되지 않았습니다.`,
    }));
    return;
  }
  const heading = document.createElement("strong");
  heading.textContent = items[0].occurrence_display_label;
  const list = document.createElement("div");
  list.className = "learning-item-list";
  for (const item of items) {
    const button = actionButton(`${item.item_number}번 문항`, async () => {
      if (pagePanel.hidden) await pageButton.click();
      pagePanel.scrollIntoView({behavior: "smooth", block: "nearest"});
    }, true);
    button.title = `${item.occurrence_display_label} · 단원 ${item.curriculum_unit_ids.length}개 · 원본 시험지 열기`;
    const units = document.createElement("small");
    units.textContent = `연결 단원 ${item.curriculum_unit_ids.length}개`;
    const entry = document.createElement("span");
    entry.append(button, units);
    list.append(entry);
  }
  panel.replaceChildren(heading, list);
}

async function loadAssessmentLearningPages(exam, panel, button) {
  const key = exam.assessment_occurrence_revision_id;
  let pages = state.assessmentLearningPagesByExam.get(key);
  if (!pages) {
    button.disabled = true;
    panel.replaceChildren(Object.assign(document.createElement("p"), {textContent: "고정된 페이지 포인터와 PNG를 확인하고 있습니다."}));
    try {
      pages = await api(
        `/admin/assessment-learning-corpus/exams/${encodeURIComponent(exam.assessment_occurrence_revision_id)}`
        + "/pages",
      );
      state.assessmentLearningPagesByExam.set(key, pages);
    } catch (failure) {
      panel.replaceChildren(Object.assign(document.createElement("p"), {className: "form-message error", textContent: `원본 페이지 조회 실패: ${failure.message}`}));
      button.disabled = false;
      return;
    }
    button.disabled = false;
  }
  const grid = document.createElement("div");
  grid.className = "learning-page-grid";
  for (const page of pages) {
    const figure = document.createElement("figure");
    const image = document.createElement("img");
    image.loading = "lazy";
    image.alt = `${page.source_role === "PROBLEM_DOCUMENT" ? "문제" : "정답·해설"} ${page.physical_page}쪽`;
    image.src = `${API}/admin/assessment-learning-corpus/exams/${encodeURIComponent(page.assessment_occurrence_revision_id)}`
      + `/pages/${encodeURIComponent(page.page_input_id)}/image`;
    const caption = document.createElement("figcaption");
    caption.textContent = `${page.source_role === "PROBLEM_DOCUMENT" ? "문제" : "정답·해설"} ${page.physical_page}쪽 · ${page.width_px}×${page.height_px}`;
    const identity = technicalDisclosure("원본 기술 정보", {
      "결과 파일 버전 ID": page.artifact_revision_id,
      "내용 검증값": page.sha256,
    }, "learning-page-technical");
    figure.append(image, caption, identity);
    grid.append(figure);
  }
  panel.replaceChildren(grid);
}

function scheduleCodexAccountRefresh() {
  window.clearTimeout(state.codexAccountPollTimer);
  if ($('[data-view="control"].active')) {
    state.codexAccountPollTimer = window.setTimeout(loadCodexAccounts, 5000);
  }
}

async function loadCodexAccounts() {
  if (!hasAdminRole() || !$('[data-view="control"].active')) return;
  window.clearTimeout(state.codexAccountPollTimer);
  const requestSequence = ++state.codexAccountRequestSequence;
  let shouldRefresh = true;
  try {
    const accounts = await api("/admin/codex-accounts");
    if (requestSequence !== state.codexAccountRequestSequence) return;
    state.codexAccounts = accounts;
    renderCodexAccounts(accounts);
    showMessage($("#codex-account-message"), "");
  } catch (failure) {
    if (requestSequence !== state.codexAccountRequestSequence) return;
    shouldRefresh = !["AUTH_REAUTHENTICATION_REQUIRED", "PERMISSION_DENIED", "AUTH_PASSWORD_CHANGE_REQUIRED"].includes(failure.code);
    if (!shouldRefresh) {
      // A denied management view must not keep polling or leave stale actions available.
      state.codexAccounts = [];
      $("#codex-account-list").replaceChildren();
      setStatus($("#codex-slots-summary"), "warning", "◆", "보안 확인 필요");
      if (failure.code === "AUTH_REAUTHENTICATION_REQUIRED") {
        $("#codex-account-list").append(actionButton("로그아웃 후 다시 로그인", logout));
      }
    }
    showMessage($("#codex-account-message"), `작업 슬롯 조회 실패: ${failure.message}`, "error");
  } finally {
    if (shouldRefresh && requestSequence === state.codexAccountRequestSequence) scheduleCodexAccountRefresh();
  }
}

async function loadCodexControlPlane() {
  if (!hasAdminRole() || !$('[data-view="control"].active')) return;
  await Promise.all([loadCodexAccounts(), loadAnalysisBatches()]);
}

async function loadAdminSettings() {
  if (!hasAdminRole() || !$('[data-view="admin-settings"].active')) return;
  const requestSequence = ++state.adminSettingsRequestSequence;
  const navigationVersion = state.navigationVersion;
  try {
    const [features] = await Promise.all([
      api("/admin/feature-model-settings"),
      loadOperatorAccounts(),
      chatModelEditor.refresh(),
    ]);
    if (requestSequence !== state.adminSettingsRequestSequence
      || navigationVersion !== state.navigationVersion || !hasAdminRole()) return;
    presetEditor.setFeatures(features);
    showMessage($("#execution-preset-message"), "");
  } catch (failure) {
    if (requestSequence !== state.adminSettingsRequestSequence
      || navigationVersion !== state.navigationVersion || !hasAdminRole()) return;
    showMessage($("#execution-preset-message"), `실행 설정 조회 실패: ${failure.message}`, "error");
  }
}

function scheduleAnalysisBatchRefresh(batches) {
  window.clearTimeout(state.analysisBatchPollTimer);
  if (batches.some((value) => ["QUEUED", "RUNNING"].includes(value.state))) {
    state.analysisBatchPollTimer = window.setTimeout(loadAnalysisBatches, 10000);
  }
}

async function loadAnalysisBatches() {
  if (!hasAdminRole() || !$('[data-view="control"].active')) return;
  try {
    const batches = await api("/admin/knowledge-analysis-batches");
    state.knowledgeAnalysisBatches = batches;
    renderAnalysisBatches(batches);
    scheduleAnalysisBatchRefresh(batches);
  } catch (failure) {
    showMessage($("#analysis-batch-message"), `분석 작업 상태 조회 실패: ${failure.message}`, "error");
  }
}

function renderAnalysisBatches(batches) {
  const root = $("#analysis-batch-list");
  root.replaceChildren();
  if (!batches.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "등록된 분석 작업이 없습니다.";
    root.append(empty);
    showMessage($("#analysis-batch-message"), "분석 작업 0개 · 제품 기능과 독립된 조회 전용 상태");
    return;
  }
  for (const [index, batch] of batches.entries()) {
    const {card, details} = controlCard(`교과서 분석 ${index + 1}`, batch.state, "knowledge_analysis");
    const completed = batch.accepted_range_count + batch.failed_range_count;
    const percent = Math.floor((completed * 100) / batch.total_range_count);
    addControlDetail(details, "분석 완료", `${batch.accepted_range_count} / ${batch.total_range_count}`);
    addControlDetail(details, "실패", batch.failed_range_count);
    addControlDetail(details, "진행률", `${percent}%`);
    addControlDetail(details, "예상 남은 시간", analysisBatchEta(batch, completed));
    addControlDetail(details, "최근 갱신", batch.updated_at);
    card.append(technicalDisclosure("작업 기술 정보", {
      "분석 작업 ID": batch.batch_id,
      "실패 코드": batch.failure_code,
    }));
    const progress = document.createElement("progress");
    progress.className = "analysis-progress";
    progress.max = batch.total_range_count;
    progress.value = completed;
    progress.setAttribute("aria-label", `${batch.batch_id} 진행률`);
    card.append(progress);
    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.append(actionButton("범위·품질 보기", () => {
      $("#knowledge-batch-id").value = batch.batch_id;
      showView("knowledge-quality");
      loadKnowledgeQuality();
    }, true));
    card.append(actions);
    root.append(card);
  }
  const active = batches.filter((value) => ["QUEUED", "RUNNING"].includes(value.state)).length;
  showMessage($("#analysis-batch-message"), `${batches.length}개 최근 분석 작업 · 실행 중 ${active}개 · 10초 자동 갱신`, "success");
}

function analysisBatchEta(batch, completed) {
  if (batch.state === "SUCCEEDED") return "완료";
  if (batch.state !== "RUNNING" || completed === 0 || !batch.started_at || !batch.updated_at) return "산출 대기";
  const started = Date.parse(batch.started_at);
  const observed = Date.parse(batch.updated_at);
  if (!Number.isFinite(started) || !Number.isFinite(observed) || observed <= started) return "계산 불가";
  const remaining = batch.total_range_count - completed;
  if (remaining <= 0) return "마무리 중";
  const seconds = Math.ceil(((observed - started) / 1000 / completed) * remaining);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.max(1, Math.ceil((seconds % 3600) / 60));
  return `단순 추정 약 ${hours ? `${hours}시간 ` : ""}${minutes}분`;
}

function installKnowledgeQuality() {
  $("#knowledge-quality-load").addEventListener("click", loadKnowledgeQuality);
  $("#knowledge-batch-id").addEventListener("keydown", (event) => {
    if (event.key === "Enter") loadKnowledgeQuality();
  });
}

async function loadKnowledgeQuality() {
  const batchId = $("#knowledge-batch-id").value.trim();
  const message = $("#knowledge-quality-message");
  if (!ANALYSIS_BATCH_PATTERN.test(batchId)) {
    return showMessage(message, "정확한 분석 작업 ID를 입력하세요.", "error");
  }
  showMessage(message, "기존 조회 전용 범위를 확인하고 있습니다.");
  try {
    const report = await api(`/admin/knowledge-analysis-batches/${encodeURIComponent(batchId)}/quality`);
    state.knowledgeQualityReport = report;
    renderKnowledgeQuality(report);
    showMessage(message, `보고서 버전 ${report.resource_version} · ${report.observed_range_count}개 범위 관찰`, "success");
  } catch (failure) {
    state.knowledgeQualityReport = null;
    setStatus($("#knowledge-quality-badge"), "danger", "!", "조회 실패");
    showMessage(message, `분석 품질 조회 실패: ${failure.message}`, "error");
  }
}

function renderKnowledgeQuality(report) {
  const tones = {PASS: ["success", "✓", "구조 점검 통과"], WARN: ["warning", "◆", "검토 항목 있음"], FAIL: ["danger", "!", "구조 불일치"]};
  setStatus($("#knowledge-quality-badge"), ...(tones[report.quality_state] || ["neutral", "■", "알 수 없음"]));
  $("#quality-ranges").textContent = `${report.observed_range_count} / ${report.total_range_count}`;
  $("#quality-pages").textContent = `${report.unique_page_count} (${report.selected_page_count})`;
  $("#quality-visual-pages").textContent = `${report.visual_input_page_count}`;
  $("#quality-accepted-pages").textContent = `${report.accepted_page_count}`;
  $("#quality-gaps").textContent = `${report.gap_page_count}`;
  $("#quality-overlaps").textContent = `${report.overlap_page_count}`;
  $("#knowledge-observed-at").textContent = `확인 시각 ${report.observed_at}`;
  renderKnowledgeMap(report.documents || []);
  renderKnowledgeFindings(report.findings || [], report.documents || []);
  renderKnowledgeDocuments(report.documents || []);
}

function renderKnowledgeMap(documents) {
  const root = $("#knowledge-map");
  root.replaceChildren();
  let edgeCount = 0;
  for (const [index, documentCoverage] of documents.entries()) {
    const unitKeys = documentCoverage.curriculum_unit_keys || [];
    edgeCount += unitKeys.length;
    const row = document.createElement("div");
    row.className = "knowledge-map-row";
    const unit = document.createElement("code");
    unit.textContent = unitKeys.map(curriculumDisplayLabel).join(" · ") || "미분류";
    const arrow = document.createElement("span");
    arrow.setAttribute("aria-hidden", "true");
    arrow.textContent = "→";
    const target = document.createElement("div");
    const revision = document.createElement("strong");
    revision.textContent = `분석 문서 ${index + 1}`;
    revision.title = `기술 ID: ${documentCoverage.document_revision_id}`;
    const pages = document.createElement("small");
    pages.textContent = `실제 페이지 ${documentCoverage.first_physical_page}–${documentCoverage.last_physical_page}`;
    target.append(revision, pages);
    row.append(unit, arrow, target);
    root.append(row);
  }
  if (!documents.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "관찰된 교육과정 연결이 없습니다.";
    root.append(empty);
  }
  $("#knowledge-edge-count").textContent = `관계 ${edgeCount}개`;
}

function renderKnowledgeFindings(findings, documents) {
  const root = $("#knowledge-findings");
  root.replaceChildren();
  if (!findings.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "범위와 고정 원본 연결에서 이상을 찾지 못했습니다.";
    root.append(empty);
    return;
  }
  const labels = {
    ANALYSIS_REVISION_REUSED: "서로 다른 문서가 동일한 입력 분석 자료를 참조함",
    ANALYSIS_RUN_REUSED: "동일한 분석 결과가 여러 페이지 범위에 연결됨",
    BATCH_RANGE_COUNT_MISMATCH: "배치의 예상 범위 수와 관찰된 범위 수가 다름",
    PAGE_COVERAGE_GAP: "분석 대상 페이지 범위에 누락이 있음",
    PAGE_COVERAGE_OVERLAP: "분석 대상 페이지 범위가 겹침",
    RANGE_BATCH_POINTER_MISMATCH: "페이지 범위가 다른 배치를 가리킴",
    RANGE_ORDINAL_SEQUENCE_INVALID: "페이지 범위 처리 순서가 연속적이지 않음",
    SOURCE_POINTER_DRIFT: "한 문서 안에서 원본 자료 포인터가 일치하지 않음",
  };
  const documentLabels = new Map(
    documents.map((documentCoverage, index) => [
      documentCoverage.document_revision_id,
      `분석 문서 ${index + 1}`,
    ]),
  );
  for (const finding of findings) {
    const item = document.createElement("article");
    item.className = `quality-finding${finding.severity === "ERROR" ? " error" : ""}`;
    const code = document.createElement("strong");
    code.textContent = labels[finding.code] || finding.code;
    const context = document.createElement("small");
    const pageScope = finding.first_physical_page === null ? "" : ` · 페이지 ${finding.first_physical_page}–${finding.last_physical_page}`;
    const severity = finding.severity === "ERROR" ? "오류" : finding.severity === "WARN" ? "검토 필요" : "정보";
    const documentLabel = documentLabels.get(finding.document_revision_id);
    context.textContent = `${severity}${documentLabel ? ` · ${documentLabel}` : ""}${pageScope}`;
    item.append(code, context);
    root.append(item);
  }
}

function renderKnowledgeDocuments(documents) {
  const root = $("#knowledge-document-list");
  root.replaceChildren();
  for (const [index, documentCoverage] of documents.entries()) {
    const card = document.createElement("article");
    card.className = "document-coverage-card";
    const identity = document.createElement("div");
    const revision = document.createElement("strong");
    revision.textContent = `분석 문서 ${index + 1}`;
    revision.title = `기술 ID: ${documentCoverage.document_revision_id}`;
    const scope = document.createElement("small");
    const units = documentCoverage.curriculum_unit_keys.map(curriculumDisplayLabel).join(", ");
    scope.textContent = `페이지 ${documentCoverage.first_physical_page}–${documentCoverage.last_physical_page} · ${units || "미분류"}`;
    identity.append(revision, scope);
    card.append(identity);
    for (const [label, value] of [["범위", documentCoverage.range_count], ["고유 페이지", documentCoverage.unique_page_count], ["분석 완료", documentCoverage.accepted_page_count], ["취소", documentCoverage.cancelled_page_count], ["누락", documentCoverage.gap_page_count], ["중복", documentCoverage.overlap_page_count]]) {
      const stat = document.createElement("div");
      stat.className = "coverage-stat";
      const title = document.createElement("span");
      title.textContent = label;
      const count = document.createElement("strong");
      count.textContent = String(value);
      stat.append(title, count);
      card.append(stat);
    }
    root.append(card);
  }
  if (!documents.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "관찰된 문서 버전이 없습니다.";
    root.append(empty);
  }
}

function updateHwpxDeliveryGuide(build = null) {
  const stages = Object.fromEntries($$("#hwpx-delivery-guide li").map((element) => [element.dataset.deliveryStage, element]));
  Object.values(stages).forEach((element) => element.classList.remove("complete", "current"));
  const hasRevision = $("#hwpx-revision-id").value.trim().startsWith("itemrev_");
  if (!hasRevision) {
    stages.revision.classList.add("current");
    return;
  }
  stages.revision.classList.add("complete");
  if (!build || !["SUCCEEDED"].includes(build.state)) {
    stages.build.classList.add("current");
    return;
  }
  stages.build.classList.add("complete");
  if (!build.download_available) {
    stages.download.classList.add("current");
    return;
  }
  stages.download.classList.add("complete");
  const approvalState = $("#hwpx-approval-panel").dataset.approvalState;
  stages.approval.classList.add(approvalState === "APPROVED" ? "complete" : "current");
}

function controlCard(title, stateValue, domain = "generic") {
  const card = document.createElement("article");
  card.className = "control-card";
  const header = document.createElement("header");
  const heading = document.createElement("h3");
  heading.textContent = title;
  const badge = document.createElement("span");
  setStateStatus(badge, domain, stateValue);
  header.append(heading, badge);
  const details = document.createElement("dl");
  card.append(header, details);
  return {card, details};
}

function codexSlotCard(account) {
  const activeLeaseCount = Number(account.active_lease_count) || 0;
  const activeChatCount = Number(account.active_chat_count) || 0;
  const chatReserved = account.assignment_purpose === "GENERAL_CHAT";
  const chatRunning = activeChatCount > 0 && account.chat_runtime_state === "BUSY";
  const displayState = codexAccountDisplayState(account);
  const card = document.createElement("details");
  card.className = "control-card codex-slot-card";
  card.dataset.bindingId = account.binding_id;
  if (activeLeaseCount > 0 || chatRunning) {
    card.classList.add("is-active");
  } else if (chatReserved && account.chat_runtime_state === "UNAVAILABLE"
    || displayState !== "READY" && displayState !== "USAGE_EXHAUSTED") {
    card.classList.add("is-unavailable");
  }

  const summary = document.createElement("summary");
  summary.className = "codex-slot-summary";
  const activity = document.createElement("span");
  activity.className = "codex-slot-activity";
  activity.setAttribute("aria-hidden", "true");
  const heading = document.createElement("h3");
  heading.textContent = `${workerSlotLabel(account.slot_key)}${chatReserved ? " · ChatGPT 전용" : ""}`;
  const badge = document.createElement("span");
  if (activeLeaseCount > 0) {
    setStatus(badge, "success", "●", `${activeLeaseCount}개 작업 중`);
  } else if (activeChatCount > 0) {
    setStatus(badge, chatRunning ? "success" : "warning", chatRunning ? "●" : "○",
      chatRunning ? "답변 중" : "대화 상태 확인 필요");
  } else if (chatReserved && displayState === "READY") {
    setStatus(badge, "neutral", "○", account.chat_runtime_state === "READY" ? "대화 대기" : "대화 준비 중");
  } else {
    setStateStatus(badge, "codex_account", displayState);
  }
  const disclosure = document.createElement("span");
  disclosure.className = "codex-slot-disclosure";
  disclosure.setAttribute("aria-hidden", "true");
  disclosure.textContent = "⌄";
  summary.append(activity, heading, badge, disclosure);

  const body = document.createElement("div");
  body.className = "codex-slot-body";
  const facts = document.createElement("dl");
  body.append(facts);
  card.append(summary, body);
  return {card, body, facts};
}

function addControlDetail(list, label, value) {
  const term = document.createElement("dt");
  const description = document.createElement("dd");
  term.textContent = label;
  description.textContent = value === null || value === undefined ? "-" : String(value);
  list.append(term, description);
}

function actionButton(label, action, quiet = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `button ${quiet ? "quiet" : "secondary"}`;
  button.textContent = label;
  button.addEventListener("click", action);
  return button;
}

function workerSlotLabel(value) {
  const match = /^slot0*([0-9]+)$/u.exec(String(value || ""));
  return match ? `작업 슬롯 ${match[1]}` : "작업 슬롯";
}

function codexCommandLabel(value) {
  return {
    OBSERVE: "상태·사용량 확인",
    ENABLE: "사용 시작",
    DRAIN: "새 작업 중지",
    DISABLE: "사용 중지",
  }[value] || "계정 작업";
}

function usageWindowLabel(window, multipleLimits) {
  const minutes = window.window_duration_minutes;
  const duration = minutes === 10080
    ? "주간 사용량"
    : minutes === 300
      ? "5시간 사용량"
      : Number.isInteger(minutes) && minutes % 1440 === 0
        ? `${minutes / 1440}일 사용량`
        : Number.isInteger(minutes) && minutes % 60 === 0
          ? `${minutes / 60}시간 사용량`
          : Number.isInteger(minutes)
            ? `${minutes}분 사용량`
            : window.window_kind === "PRIMARY" ? "기본 사용량" : "추가 사용량";
  const limit = window.limit_name || window.limit_id;
  return multipleLimits ? `${limit} · ${duration}` : duration;
}

function codexAccountDisplayState(account, now = Date.now()) {
  // Usage is an availability detail, not authentication or capability health.
  // Never disguise a real policy/authentication failure as quota exhaustion.
  if (account.state !== "READY") return account.state;
  const usage = account.usage_observation;
  const observedAt = Date.parse(usage?.observed_at || "");
  if (!Number.isFinite(observedAt) || now < observedAt || now - observedAt > 15 * 60 * 1000) {
    return account.state;
  }
  return (usage.windows || []).some((window) =>
    window.used_percent === 100 && Date.parse(window.resets_at || "") > now
  ) ? "USAGE_EXHAUSTED" : account.state;
}

function renderCodexUsage(usage) {
  const section = document.createElement("section");
  section.className = "codex-usage";
  const header = document.createElement("header");
  const title = document.createElement("strong");
  title.textContent = usage ? `Codex 사용량 · ${usage.plan_type}` : "Codex 사용량";
  const observed = document.createElement("span");
  observed.textContent = usage ? `조회 ${formatSeoulDateTime(usage.observed_at)}` : "아직 조회하지 않음";
  header.append(title, observed);
  section.append(header);
  if (!usage) {
    const empty = document.createElement("p");
    empty.textContent = "아래 버튼으로 이 슬롯의 단기·주간 사용량을 확인할 수 있습니다.";
    section.append(empty);
    return section;
  }
  const limitIds = new Set((usage.windows || []).map((window) => window.limit_id));
  for (const window of usage.windows || []) {
    const row = document.createElement("div");
    row.className = "codex-usage-window";
    const label = document.createElement("div");
    const name = document.createElement("span");
    name.textContent = usageWindowLabel(window, limitIds.size > 1);
    const percent = document.createElement("strong");
    const resetAt = Date.parse(window.resets_at || "");
    const resetPassed = Number.isFinite(resetAt) && resetAt <= Date.now();
    percent.textContent = resetPassed
      ? `이전 조회 ${window.used_percent}% 사용 · 새로고침 필요`
      : `${window.used_percent}% 사용 · ${100 - window.used_percent}% 남음`;
    label.append(name, percent);
    const meter = document.createElement("progress");
    meter.max = 100;
    meter.value = window.used_percent;
    meter.setAttribute("aria-label", `${name.textContent} ${resetPassed ? "이전 조회 " : ""}${window.used_percent}% 사용`);
    const reset = document.createElement("small");
    reset.textContent = `초기화 ${formatSeoulDateTime(window.resets_at)} (한국 시각)`;
    row.append(label, meter, reset);
    section.append(row);
  }
  return section;
}

async function refreshCodexAccount(account) {
  // Enrollment changes account identity. Busy workers only use the supported
  // read-only usage branch; they do not turn a refresh into cached-state polling.
  if (account.active_auth_enrollment_id) {
    await loadCodexAccounts();
    return;
  }
  try {
    showMessage($("#codex-account-message"), "상태·사용량 확인 중…");
    await modelCatalogObservation.observe(account);
    await loadCodexAccounts();
    showMessage($("#codex-account-message"), "상태·사용량 확인 완료", "success");
  } catch (failure) {
    showMessage($("#codex-account-message"), `계정 작업 실패: ${failure.message}`, "error");
  }
}

function renderCodexAccounts(accounts) {
  const root = $("#codex-account-list");
  const openBindings = new Set(
    $$("#codex-account-list .codex-slot-card[open]").map((element) => element.dataset.bindingId),
  );
  root.replaceChildren();
  const activeSlotCount = accounts.filter((account) => Number(account.active_lease_count) > 0
    || Number(account.active_chat_count) > 0 && account.chat_runtime_state === "BUSY").length;
  const activeJobCount = accounts.reduce(
    (total, account) => total + (Number(account.active_lease_count) || 0)
      + (account.chat_runtime_state === "BUSY" ? Number(account.active_chat_count) || 0 : 0),
    0,
  );
  if (activeSlotCount > 0) {
    setStatus(
      $("#codex-slots-summary"),
      "success",
      "●",
      `${activeSlotCount}개 슬롯 · ${activeJobCount}개 작업 중`,
    );
  } else if (accounts.length > 0) {
    setStatus($("#codex-slots-summary"), "neutral", "○", `${accounts.length}개 슬롯 대기`);
  } else {
    setStatus($("#codex-slots-summary"), "neutral", "■", "등록된 슬롯 없음");
  }
  if (!accounts.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "등록된 작업 계정 연결이 없습니다.";
    root.append(empty);
    return;
  }
  for (const account of accounts) {
    const {card, body, facts} = codexSlotCard(account);
    card.open = openBindings.has(account.binding_id);
    const capabilities = (account.capabilities || []).map((value) => `${value.model}/${value.reasoning_effort}`).join(", ") || "관측 없음";
    addControlDetail(facts, "계정", account.account_label);
    addControlDetail(facts, "용도", account.assignment_purpose === "GENERAL_CHAT" ? "ChatGPT 전용" : "일반 작업");
    addControlDetail(facts, "계정 상태", statePresentation("codex_account", codexAccountDisplayState(account)).label);
    addControlDetail(facts, "계정 연결 ID", account.binding_id);
    addControlDetail(facts, "Codex 버전", account.codex_cli_version);
    addControlDetail(facts, "확인된 실행 조합", capabilities);
    if (account.model_catalog) {
      const catalog = account.model_catalog;
      const visibleModels = catalog.models.filter((model) => !model.hidden);
      addControlDetail(facts, "발견된 모델 · 참고용", catalog.state === "OBSERVED"
        ? visibleModels.map((model) => model.display_name).join(", ") || "없음"
        : "목록 확인 불가");
      addControlDetail(facts, "모델 목록 확인 시각", formatSeoulDateTime(catalog.observed_at));
    }
    addControlDetail(facts, "진행 중인 작업", account.active_lease_count);
    if (account.assignment_purpose === "GENERAL_CHAT") {
      addControlDetail(facts, "대화 작업", account.chat_runtime_state === "BUSY" ? "답변 중"
        : Number(account.active_chat_count) > 0 ? "상태 확인 필요"
        : account.chat_runtime_state === "READY" ? "대기" : "준비 중");
    }
    addControlDetail(facts, "최근 성공 작업", account.last_successful_job_id);
    addControlDetail(facts, "확인 시각", account.observed_at);
    addControlDetail(facts, "로그인 변경", account.active_auth_enrollment_state ? statePresentation("generic", account.active_auth_enrollment_state).label : "없음");
    body.append(renderCodexUsage(account.usage_observation));
    const actions = document.createElement("div");
    actions.className = "form-actions";
    actions.append(
      actionButton(account.active_auth_enrollment_id ? "상태 새로고침" : "상태·사용량 새로고침", () => refreshCodexAccount(account)),
      actionButton("사용 시작", () => sendAccountCommand(account, "ENABLE")),
      actionButton("새 작업 중지", () => sendAccountCommand(account, "DRAIN"), true),
      actionButton("사용 중지", () => sendAccountCommand(account, "DISABLE"), true),
    );
    if (account.active_auth_enrollment_id) {
      actions.children[1].disabled = true;
      actions.children[1].title = "로그인 변경과 자동 모델 확인이 끝나면 사용할 수 있습니다.";
    }
    const reauth = account.active_auth_enrollment_id
      ? actionButton("로그인 변경 계속", () => resumeCodexReauthentication(account))
      : actionButton("계정 로그인 변경", () => openCodexReauthentication(account));
    reauth.className = "button danger";
    if (!account.active_auth_enrollment_id && (account.active_lease_count > 0 || account.active_chat_count > 0)) {
      reauth.disabled = true;
      reauth.title = "현재 작업이 끝난 뒤 로그인 계정을 변경할 수 있습니다.";
    }
    actions.append(reauth);
    body.append(actions);
    root.append(card);
  }
}

function clearCodexDeviceChallenge() {
  $("#codex-device-code").textContent = "";
  $("#codex-device-link").href = "/studio/";
  $("#codex-device-challenge").hidden = true;
}

function openCodexReauthentication(account) {
  window.clearTimeout(state.codexAuthPollTimer);
  state.codexReauthAccount = account;
  state.codexAuthEnrollmentId = null;
  clearCodexDeviceChallenge();
  $("#codex-reauth-slot").value = account.slot_key;
  $("#codex-reauth-label").value = "";
  $("#codex-reauth-ack").checked = false;
  $("#codex-reauth-start").disabled = false;
  $("#codex-challenge-reveal").disabled = false;
  $("#codex-reauth-form").hidden = false;
  $("#codex-reauth-progress").hidden = true;
  $("#codex-challenge-reveal").hidden = true;
  $("#codex-reauth-id").textContent = "-";
  $("#codex-reauth-state").textContent = "-";
  $("#codex-reauth-expires").textContent = "-";
  $("#codex-reauth-result").textContent = "-";
  setStatus($("#codex-reauth-badge"), "warning", "◆", "검토 필요");
  showMessage($("#codex-reauth-message"), "비밀번호나 토큰은 입력하지 마세요.");
  $("#codex-reauth-panel").hidden = false;
  $("#codex-reauth-label").focus();
}

function resumeCodexReauthentication(account) {
  window.clearTimeout(state.codexAuthPollTimer);
  state.codexReauthAccount = account;
  state.codexAuthEnrollmentId = account.active_auth_enrollment_id;
  clearCodexDeviceChallenge();
  $("#codex-reauth-slot").value = account.slot_key;
  $("#codex-reauth-label").value = "";
  $("#codex-reauth-ack").checked = false;
  $("#codex-reauth-start").disabled = false;
  $("#codex-challenge-reveal").disabled = false;
  $("#codex-reauth-form").hidden = true;
  $("#codex-reauth-progress").hidden = false;
  $("#codex-challenge-reveal").hidden = true;
  $("#codex-reauth-id").textContent = account.active_auth_enrollment_id;
  $("#codex-reauth-state").textContent = statePresentation("generic", account.active_auth_enrollment_state).label;
  $("#codex-reauth-expires").textContent = "-";
  $("#codex-reauth-result").textContent = "진행 중";
  setStatus($("#codex-reauth-badge"), "primary", "●", "진행 중");
  showMessage($("#codex-reauth-message"), "진행 중인 로그인 변경 상태를 다시 불러왔습니다.");
  $("#codex-reauth-panel").hidden = false;
  pollCodexAuthEnrollment(account.active_auth_enrollment_id);
}

function closeCodexReauthentication() {
  window.clearTimeout(state.codexAuthPollTimer);
  state.codexAuthPollTimer = null;
  state.codexReauthAccount = null;
  state.codexAuthEnrollmentId = null;
  clearCodexDeviceChallenge();
  $("#codex-reauth-label").value = "";
  $("#codex-reauth-ack").checked = false;
  $("#codex-reauth-panel").hidden = true;
}

async function startCodexReauthentication(event) {
  event.preventDefault();
  const openedAccount = state.codexReauthAccount;
  const label = $("#codex-reauth-label").value.trim();
  if (!openedAccount || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(label)) {
    showMessage($("#codex-reauth-message"), "영문·숫자·._-만 사용해 운영용 계정 표시 이름을 입력하세요.", "error");
    return;
  }
  if (!$("#codex-reauth-ack").checked) {
    showMessage($("#codex-reauth-message"), "작업 슬롯의 새 작업 중지와 로그인 절차를 확인해야 합니다.", "error");
    return;
  }
  $("#codex-reauth-start").disabled = true;
  try {
    // Account observation is asynchronous and advances the optimistic-lock
    // version. Resolve the current projection at the mutation boundary rather
    // than submitting the version captured when the panel was opened.
    const accounts = await api("/admin/codex-accounts");
    const account = accounts.find((value) => value.binding_id === openedAccount.binding_id);
    if (!account) throw new StudioApiError("CODEX_ACCOUNT_NOT_FOUND");
    state.codexAccounts = accounts;
    state.codexReauthAccount = account;
    if (account.active_auth_enrollment_id) {
      resumeCodexReauthentication(account);
      return;
    }
    const result = await api(`/admin/codex-accounts/${encodeURIComponent(account.binding_id)}/reauthentications`, {
      method: "POST",
      mutation: true,
      body: {
        requested_account_label: label,
        acknowledge_drain: true,
        resource_version: account.resource_version,
        idempotency_key: `studio:codex-reauth:${account.binding_id}:${crypto.randomUUID()}`,
      },
    });
    const enrollmentId = result.resource_id || result.command_id;
    if (!/^authflow_[a-f0-9]{32}$/.test(enrollmentId || "")) throw new Error("APPLICATION_API_RESPONSE_INVALID");
    state.codexAuthEnrollmentId = enrollmentId;
    $("#codex-reauth-form").hidden = true;
    $("#codex-reauth-progress").hidden = false;
    $("#codex-reauth-id").textContent = enrollmentId;
    setStatus($("#codex-reauth-badge"), "primary", "●", "진행 중");
    showMessage($("#codex-reauth-message"), "작업 슬롯의 새 작업을 중지하고 기기 로그인을 준비하고 있습니다.");
    await pollCodexAuthEnrollment(enrollmentId);
  } catch (failure) {
    showMessage($("#codex-reauth-message"), `로그인 변경 시작 실패: ${failure.message}`, "error");
    $("#codex-reauth-start").disabled = false;
  }
}

async function pollCodexAuthEnrollment(enrollmentId) {
  if (state.codexAuthEnrollmentId !== enrollmentId) return;
  try {
    const value = await api(`/admin/codex-auth-enrollments/${encodeURIComponent(enrollmentId)}`);
    if (state.codexAuthEnrollmentId !== enrollmentId) return;
    const enrollmentPresentation = statePresentation("generic", value.state);
    $("#codex-reauth-state").textContent = value.state === "VERIFYING"
      ? "로그인 및 모델 사용 확인 중" : enrollmentPresentation.label;
    $("#codex-reauth-expires").textContent = value.expires_at || "-";
    $("#codex-reauth-result").textContent = value.state === "SUCCEEDED"
      ? "계정 연결 갱신 완료"
      : value.error_code || "진행 중";
    const terminal = ["SUCCEEDED", "FAILED", "CANCELLED", "EXPIRED"].includes(value.state);
    $("#codex-challenge-reveal").hidden = !value.challenge_available;
    if (value.state === "VERIFYING") {
      clearCodexDeviceChallenge();
      showMessage($("#codex-reauth-message"), "사용할 모델을 자동으로 확인하고 있습니다. 다시 로그인할 필요는 없습니다.");
    }
    if (terminal) {
      clearCodexDeviceChallenge();
      setStatus($("#codex-reauth-badge"), value.state === "SUCCEEDED" ? "success" : "danger", value.state === "SUCCEEDED" ? "✓" : "!", enrollmentPresentation.label);
      showMessage(
        $("#codex-reauth-message"),
        value.state === "SUCCEEDED"
          ? "로그인 변경과 자동 모델 확인이 끝났습니다. 사용 가능한 모델이 확인된 슬롯은 자동으로 사용을 시작합니다. 제한이 표시되면 슬롯 상태를 확인하세요."
          : `로그인 변경 종료: ${value.error_code || value.state}`,
        value.state === "SUCCEEDED" ? "success" : "error",
      );
      await loadCodexAccounts();
      const account = (state.codexAccounts || []).find((item) => item.binding_id === value.binding_id);
      if (value.state === "SUCCEEDED" && account && account.state !== "READY") {
        showMessage($("#codex-reauth-message"), "로그인은 완료됐지만 슬롯은 아직 사용 중지 또는 제한 상태입니다. 슬롯의 상세 상태를 확인해 주세요.", "warning");
      }
      return;
    }
    state.codexAuthPollTimer = window.setTimeout(() => pollCodexAuthEnrollment(enrollmentId), 2000);
  } catch (failure) {
    showMessage($("#codex-reauth-message"), `로그인 상태 조회 실패: ${failure.message}`, "error");
    state.codexAuthPollTimer = window.setTimeout(() => pollCodexAuthEnrollment(enrollmentId), 5000);
  }
}

async function revealCodexDeviceChallenge() {
  const enrollmentId = state.codexAuthEnrollmentId;
  if (!enrollmentId) return;
  const button = $("#codex-challenge-reveal");
  button.disabled = true;
  button.hidden = true;
  try {
    const value = await api(`/admin/codex-auth-enrollments/${encodeURIComponent(enrollmentId)}/challenge`, {
      method: "POST",
      mutation: true,
      body: {confirm: true},
    });
    if (state.codexAuthEnrollmentId !== enrollmentId) return;
    $("#codex-device-link").href = value.verification_uri;
    $("#codex-device-code").textContent = value.user_code;
    $("#codex-device-challenge").hidden = false;
    showMessage($("#codex-reauth-message"), `코드는 ${value.expires_at}까지 유효합니다. OpenAI 창에서 직접 입력하세요.`, "success");
  } catch (failure) {
    showMessage($("#codex-reauth-message"), `일회용 코드 표시 실패: ${failure.message}`, "error");
  }
}

async function sendAccountCommand(account, commandType) {
  const reason = commandType === "DRAIN" ? "OPERATOR_REQUESTED_DRAIN" : commandType === "DISABLE" ? "OPERATOR_REQUESTED_DISABLE" : null;
  try {
    const result = await api(`/admin/codex-accounts/${encodeURIComponent(account.binding_id)}/commands`, {
      method: "POST",
      mutation: true,
      body: {
        command_type: commandType,
        resource_version: account.resource_version,
        idempotency_key: `studio:codex-account:${account.binding_id}:${commandType}:${crypto.randomUUID()}`,
        reason_code: reason,
      },
    });
    showMessage($("#codex-account-message"), `${codexCommandLabel(commandType)} 요청 접수 · 자격증명 전송 없음`, "success");
    await pollControlCommand(result.command_id);
  } catch (failure) {
    showMessage($("#codex-account-message"), `계정 작업 실패: ${failure.message}`, "error");
  }
}

async function pollControlCommand(commandId) {
  for (let attempt = 0; attempt < 90; attempt += 1) {
    const value = await api(`/admin/codex-control-commands/${encodeURIComponent(commandId)}`);
    if (["SUCCEEDED", "FAILED"].includes(value.state)) {
      showMessage($("#codex-account-message"), `${codexCommandLabel(value.command_type)}: ${statePresentation("generic", value.state).label}${value.error_code ? ` · 기술 코드 ${value.error_code}` : ""}`, value.state === "SUCCEEDED" ? "success" : "error");
      await loadCodexAccounts();
      return;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1000));
  }
  showMessage($("#codex-account-message"), "계정 작업이 계속 처리 중입니다. 새로고침으로 확인하세요.");
}

async function loadRecentHwpxBuilds() {
  if (!hasAdminRole()) return;
  try {
    const result = await api("/explorer/query", {
      method: "POST",
      mutation: true,
      body: {schema_version: "1.0", entity: "hwpx_builds", sort: "created_desc", limit: 20},
    });
    state.hwpxRecentBuilds = result.rows;
    renderRecentHwpxBuilds();
  } catch (failure) {
    const select = $("#hwpx-recent-builds");
    select.replaceChildren(new Option(`목록 조회 실패: ${failure.message}`, ""));
  }
}

function renderRecentHwpxBuilds() {
  if (!hasAdminRole()) return;
  const selectedRevision = $("#hwpx-revision-id").value.trim();
  const rows = state.hwpxRecentBuilds.filter(
    (row) => !selectedRevision || row.item_revision_id === selectedRevision,
  );
  const select = $("#hwpx-recent-builds");
  select.replaceChildren(new Option(rows.length ? "최근 제작 결과 선택" : "조건에 맞는 최근 제작 결과 없음", ""));
  for (const [index, row] of rows.entries()) {
    const when = row.completed_at || row.created_at || "시각 미상";
    select.append(new Option(
      `최근 제작 ${index + 1} · ${statePresentation("hwpx_build", row.state).label} · ${when}`,
      row.build_id,
    ));
  }
}

function rememberRecentHwpxBuild(value) {
  if (!hasAdminRole()) return;
  state.hwpxRecentBuilds = [
    value,
    ...state.hwpxRecentBuilds.filter((row) => row.build_id !== value.build_id),
  ].slice(0, 20);
  renderRecentHwpxBuilds();
}

function loadRecentHwpxBuild() {
  const buildId = $("#hwpx-recent-builds").value;
  if (!HWPX_BUILD_PATTERN.test(buildId)) return;
  $("#hwpx-existing-build-id").value = buildId;
  loadSelectedHwpxBuild();
}

function installExplorer() {
  $("#explorer-form").addEventListener("submit", (event) => { event.preventDefault(); state.explorerCursor = null; runExplorer(); });
  $("#explorer-next").addEventListener("click", runExplorer);
  $("#density-toggle").addEventListener("click", () => {
    const wrap = $(".data-table-wrap");
    wrap.classList.toggle("dense");
    $("#density-toggle").textContent = wrap.classList.contains("dense") ? "편안하게" : "조밀하게";
  });
  $("#json-close").addEventListener("click", () => { $("#json-drawer").hidden = true; });
  $("#json-copy").addEventListener("click", copyExplorerId);
}

function explorerBody() {
  const form = $("#explorer-form");
  const toUtc = (value) => value ? new Date(value).toISOString() : null;
  return {
    schema_version: "1.0",
    entity: form.elements.entity.value,
    exact_id: form.elements.exact_id.value.trim() || null,
    status: form.elements.status.value.trim() || null,
    date_from: toUtc(form.elements.date_from.value),
    date_to: toUtc(form.elements.date_to.value),
    sort: form.elements.sort.value,
    cursor: state.explorerCursor,
    limit: Number(form.elements.limit.value),
  };
}

async function runExplorer() {
  const message = $("#explorer-message");
  try {
    const result = await api("/explorer/query", {method: "POST", mutation: true, body: explorerBody()});
    renderExplorer(result);
    state.explorerCursor = result.next_cursor;
    $("#explorer-next").disabled = !result.has_more || !result.next_cursor;
    $("#explorer-capability").textContent = `${explorerEntityLabel(result.entity)} · 조회 전용`;
    showMessage(message, `${result.rows.length}개 결과 · 허용된 운영 정보 조회`, "success");
  } catch (failure) {
    showMessage(message, `조회 실패: ${failure.message}`, "error");
  }
}

function explorerEntityLabel(value) {
  return {
    workflows: "문항 제작 진행",
    workflow_events: "문항 제작 이력",
    step_runs: "단계 실행",
    jobs: "작업",
    artifacts: "결과 파일",
    artifact_revisions: "결과 파일 버전",
    items: "문항",
    item_revisions: "문항 버전",
    content_pack_releases: "제작 기준 버전",
    usage_plans: "사용 계획",
    usage_records: "사용 기록",
    hwpx_builds: "HWPX 제작",
  }[value] || "운영 정보";
}

function explorerColumnLabel(value) {
  return {
    workflow_id: "문항 제작 진행 ID",
    event_id: "이력 ID",
    step_run_id: "단계 실행 ID",
    job_id: "작업 ID",
    artifact_id: "결과 파일 ID",
    artifact_revision_id: "결과 파일 버전 ID",
    item_id: "문항 ID",
    item_revision_id: "문항 버전 ID",
    build_id: "HWPX 제작 ID",
    state: "상태",
    status: "상태",
    validation_state: "검증 상태",
    renderer: "제작 방식",
    renderer_version: "제작 버전",
    output_artifact_revision_id: "결과 파일 버전 ID",
    native_equation_count: "수식 수",
    native_table_count: "표 수",
    created_at: "생성 시각",
    updated_at: "최근 변경 시각",
    completed_at: "완료 시각",
  }[value] || value.replaceAll("_", " ");
}

function explorerCellPresentation(column, value) {
  if (value === null || value === undefined) return "-";
  if (["state", "status", "validation_state", "revision_state"].includes(column)) {
    return statePresentation("generic", value).label;
  }
  if (column === "renderer" && value === "eom-template") return "EOM 문항 템플릿";
  if (typeof value === "boolean") return value ? "예" : "아니요";
  return String(value);
}

function renderExplorer(result) {
  const table = $("#explorer-table");
  table.querySelector("thead").replaceChildren();
  table.querySelector("tbody").replaceChildren();
  const headerRow = document.createElement("tr");
  for (const column of result.columns) { const th = document.createElement("th"); th.textContent = explorerColumnLabel(column); headerRow.append(th); }
  table.querySelector("thead").append(headerRow);
  if (!result.rows.length) {
    const tr = document.createElement("tr"); const td = document.createElement("td"); td.className = "empty-state"; td.colSpan = Math.max(1, result.columns.length); td.textContent = result.capability === "EXACT_ID_REQUIRED" ? "이 조회 대상은 정확한 ID가 필요합니다." : result.capability === "PREPARED_NOT_DEPLOYED" ? "HWPX 제작 기능의 운영 연결이 필요합니다." : "조건에 맞는 결과가 없습니다."; tr.append(td); table.querySelector("tbody").append(tr); return;
  }
  for (const row of result.rows) {
    const tr = document.createElement("tr"); tr.tabIndex = 0;
    tr.addEventListener("click", () => openExplorerRow(row));
    tr.addEventListener("keydown", (event) => { if (event.key === "Enter") openExplorerRow(row); });
    for (const column of result.columns) { const td = document.createElement("td"); td.textContent = explorerCellPresentation(column, row[column]); td.title = td.textContent; tr.append(td); }
    table.querySelector("tbody").append(tr);
  }
}

function openExplorerRow(row) {
  state.explorerRow = row;
  $("#json-detail").textContent = JSON.stringify(row, null, 2);
  $("#json-drawer").hidden = false;
}

async function copyExplorerId() {
  if (!state.explorerRow || !navigator.clipboard) return toast("복사 가능한 ID가 없습니다.");
  const value = Object.values(state.explorerRow).find((item) => typeof item === "string" && /^(workflow|item|itemrev|job|artifact|revision|usage|contentpack)_/.test(item));
  if (!value) return toast("이 결과에는 복사 가능한 ID가 없습니다.");
  await navigator.clipboard.writeText(value);
  toast("ID를 복사했습니다.");
}

function customerSupportState(value) {
  return {
    SUBMITTED: {label: "접수됨", tone: "warning", icon: "◆"},
    DIAGNOSING: {label: "Codex 확인 중", tone: "primary", icon: "●"},
    ANSWERED: {label: "답변 완료", tone: "success", icon: "✓"},
    FAILED: {label: "답변 실패", tone: "danger", icon: "!"},
  }[value] || {label: "상태 확인 필요", tone: "neutral", icon: "■"};
}

function customerSupportCategory(value) {
  return {
    HOW_TO: "사용 방법",
    TECHNICAL_ERROR: "기능 오류",
    CONTENT_QUALITY: "문항·결과 품질",
    FEATURE_REQUEST: "개선 제안",
  }[value] || "문의";
}

function renderCustomerSupportList() {
  const root = $("#support-list");
  const more = $("#support-more");
  root.replaceChildren();
  more.hidden = !state.customerSupportHasMore;
  if (!state.customerSupportCases.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "아직 등록한 문의가 없습니다.";
    root.append(empty);
    return;
  }
  for (const item of state.customerSupportCases) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `support-case${item.workflow_id === state.customerSupportSelectedId ? " selected" : ""}`;
    const title = document.createElement("strong");
    title.textContent = item.subject;
    const meta = document.createElement("span");
    meta.textContent = `${customerSupportCategory(item.category)} · ${customerSupportState(item.state).label} · ${formatSeoulDateTime(item.updated_at)}`;
    button.append(title, meta);
    button.addEventListener("click", () => selectCustomerSupportCase(item.workflow_id));
    root.append(button);
  }
}

function renderCustomerSupportCase(item) {
  state.customerSupportSelectedId = item.workflow_id;
  const status = customerSupportState(item.state);
  setStatus($("#support-state"), status.tone, status.icon, status.label);
  const root = $("#support-detail");
  root.replaceChildren();

  const question = document.createElement("p");
  question.className = "support-question";
  question.textContent = item.question;
  root.append(question);

  const response = document.createElement("p");
  response.className = "support-response";
  if (item.state === "ANSWERED") {
    response.textContent = item.answer_text || "답변 내용을 확인할 수 없습니다.";
  } else if (item.state === "FAILED") {
    response.textContent = "이번 진단을 완료하지 못했습니다. 새 문의를 중복 제출하지 말고 관리자에게 상태 확인을 요청해주세요.";
  } else {
    response.textContent = "사용 가능한 작업 슬롯에서 문의를 확인하고 있습니다. 이 화면에서 상태가 자동으로 갱신됩니다.";
  }
  root.append(response);

  if (Array.isArray(item.recommended_actions) && item.recommended_actions.length) {
    const actions = document.createElement("ol");
    actions.className = "support-actions";
    for (const action of item.recommended_actions) {
      const row = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = action.title;
      const instruction = document.createElement("span");
      instruction.textContent = action.instruction;
      row.append(title, instruction);
      actions.append(row);
    }
    root.append(actions);
  }
  if (item.needs_operator) {
    const escalation = document.createElement("p");
    escalation.className = "support-escalation";
    escalation.textContent = "관리자 확인이 필요한 문의입니다. 문의 기록은 안전하게 보존되어 있습니다.";
    root.append(escalation);
  }
  if (item.failure_code) {
    const detail = document.createElement("details");
    detail.className = "technical-details";
    const summary = document.createElement("summary");
    summary.textContent = "기술 정보";
    const code = document.createElement("p");
    code.textContent = `오류 코드: ${item.failure_code}`;
    detail.append(summary, code);
    root.append(detail);
  }
  renderCustomerSupportList();
  if (["SUBMITTED", "DIAGNOSING"].includes(item.state)) startCustomerSupportPolling();
  else stopCustomerSupportPolling();
}

async function loadCustomerSupportCases(append = false) {
  try {
    const cursor = append ? state.customerSupportNextCursor : null;
    const path = cursor
      ? `/customer-support/cases?cursor=${encodeURIComponent(cursor)}`
      : "/customer-support/cases";
    const result = await api(path);
    const values = Array.isArray(result.values) ? result.values : [];
    if (append) {
      const casesById = new Map(
        state.customerSupportCases.map((item) => [item.workflow_id, item]),
      );
      for (const item of values) casesById.set(item.workflow_id, item);
      state.customerSupportCases = [...casesById.values()];
    } else {
      state.customerSupportCases = values;
    }
    state.customerSupportNextCursor = typeof result.next_cursor === "string"
      ? result.next_cursor
      : null;
    state.customerSupportHasMore = result.has_more === true;
    renderCustomerSupportList();
    const selected = state.customerSupportCases.find(
      (item) => item.workflow_id === state.customerSupportSelectedId,
    );
    if (selected) renderCustomerSupportCase(selected);
  } catch (failure) {
    if (append) {
      showMessage($("#support-form-message"), `이전 문의 조회 실패: ${failure.message}`, "error");
      return;
    }
    $("#support-list").replaceChildren();
    const message = document.createElement("p");
    message.className = "empty-state";
    message.textContent = `문의 내역 조회 실패: ${failure.message}`;
    $("#support-list").append(message);
  }
}

async function selectCustomerSupportCase(workflowId) {
  const requestSequence = ++state.customerSupportRequestSequence;
  state.customerSupportSelectedId = workflowId;
  renderCustomerSupportList();
  try {
    const item = await api(`/customer-support/cases/${encodeURIComponent(workflowId)}`);
    if (
      requestSequence !== state.customerSupportRequestSequence
      || state.customerSupportSelectedId !== workflowId
    ) return;
    const index = state.customerSupportCases.findIndex(
      (candidate) => candidate.workflow_id === workflowId,
    );
    if (index >= 0) state.customerSupportCases[index] = item;
    else state.customerSupportCases.unshift(item);
    renderCustomerSupportCase(item);
  } catch (failure) {
    if (requestSequence !== state.customerSupportRequestSequence) return;
    showMessage($("#support-form-message"), `문의 조회 실패: ${failure.message}`, "error");
  }
}

function startCustomerSupportPolling() {
  stopCustomerSupportPolling();
  if (!state.customerSupportSelectedId || !$('[data-view="support"].active')) return;
  state.customerSupportPollTimer = window.setTimeout(async () => {
    const workflowId = state.customerSupportSelectedId;
    state.customerSupportPollTimer = null;
    if (workflowId) await selectCustomerSupportCase(workflowId);
  }, 8000);
}

function stopCustomerSupportPolling() {
  if (state.customerSupportPollTimer) window.clearTimeout(state.customerSupportPollTimer);
  state.customerSupportPollTimer = null;
}

async function submitCustomerSupportCase(event) {
  event.preventDefault();
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const submit = $("#support-submit");
  const errorCode = form.elements.stable_error_code.value.trim().toUpperCase();
  const businessInput = {
    category: form.elements.category.value,
    subject: form.elements.subject.value.trim(),
    question: form.elements.question.value.trim(),
    browser_route: state.lastNonSupportRoute,
    stable_error_code: errorCode || null,
  };
  const fingerprint = JSON.stringify(businessInput);
  if (state.customerSupportPendingSubmission?.fingerprint !== fingerprint) {
    state.customerSupportPendingSubmission = {
      fingerprint,
      idempotencyKey: `studio:support:${crypto.randomUUID()}`,
    };
  }
  const body = {
    ...businessInput,
    idempotency_key: state.customerSupportPendingSubmission.idempotencyKey,
  };
  submit.disabled = true;
  showMessage($("#support-form-message"), "문의를 안전하게 접수하고 있습니다.");
  try {
    const result = await api("/customer-support/cases", {
      method: "POST",
      mutation: true,
      body,
    });
    if (typeof result.resource_id !== "string") throw new StudioApiError("APPLICATION_API_RESPONSE_INVALID");
    state.customerSupportPendingSubmission = null;
    form.reset();
    showMessage($("#support-form-message"), "문의가 접수되었습니다.", "success");
    await loadCustomerSupportCases();
    await selectCustomerSupportCase(result.resource_id);
  } catch (failure) {
    showMessage($("#support-form-message"), `문의 접수 실패: ${failure.message}`, "error");
  } finally {
    submit.disabled = false;
  }
}

function installCustomerSupport() {
  $("#support-form").addEventListener("submit", submitCustomerSupportCase);
  $("#support-refresh").addEventListener("click", () => loadCustomerSupportCases());
  $("#support-more").addEventListener("click", () => loadCustomerSupportCases(true));
}

function educationalQualityCommandKey(operation) {
  return `studio:educational-quality:${operation.toLowerCase()}:${crypto.randomUUID()}`;
}

function canWriteEducationalQualityReview() {
  return hasPermission(state.operator, "workflow:approve");
}

function selectedEducationalQualityPlan() {
  return state.educationalQualityWorkbench?.selected_plan || null;
}

function selectedEducationalQualitySession() {
  const plan = selectedEducationalQualityPlan();
  if (!plan) return null;
  const exact = plan.sessions.find(
    (session) => session.session_id === state.educationalQualitySessionId,
  );
  if (exact) return exact;
  const role = $("#quality-reviewer-role").value;
  const reviewerId = state.operator?.operator_id;
  return plan.sessions.find(
    (session) => session.reviewer_id === reviewerId && session.reviewer_role === role,
  ) || null;
}

function educationalQualityDispositionLabel(value) {
  return {
    NO_EDIT: "무수정",
    MINOR_EDIT: "경미 수정",
    MAJOR_EDIT: "대폭 수정",
    DISCARD: "폐기",
  }[value] || value;
}

function renderEducationalQualityAssemblyOptions(workbench) {
  const select = $("#quality-assembly-select");
  const prior = select.value;
  select.replaceChildren(new Option(
    workbench.candidate_assemblies.length ? "완성 시험지 선택" : "평가 가능한 시험지 없음",
    "",
  ));
  workbench.candidate_assemblies.forEach((candidate, index) => {
    const suffix = candidate.existing_plan_id ? " · 계획 있음" : "";
    select.append(new Option(
      `시험지 ${index + 1} · ${candidate.item_count}문항${suffix} · ${formatSeoulDateTime(candidate.created_at)}`,
      candidate.assembly_revision_id,
    ));
  });
  if (workbench.candidate_assemblies.some((candidate) => candidate.assembly_revision_id === prior)) {
    select.value = prior;
  }
}

function renderEducationalQualityPlanList(workbench) {
  const root = $("#quality-plan-list");
  root.replaceChildren();
  if (!workbench.plans.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "아직 만든 평가 계획이 없습니다.";
    root.append(empty);
    return;
  }
  for (const [index, plan] of workbench.plans.entries()) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `quality-plan-card${plan.plan_id === state.educationalQualitySelectedPlanId ? " selected" : ""}`;
    const title = document.createElement("strong");
    title.textContent = `평가 계획 ${index + 1} · ${plan.item_count}문항`;
    const progress = document.createElement("span");
    const primary = plan.primary_finalized ? "전체 검토 완료" : "전체 검토 중";
    const secondary = plan.secondary_finalized ? "이중 검토 완료" : "이중 검토 중";
    progress.textContent = `${primary} · ${secondary} · 판정 ${plan.resolved_count}`;
    const created = document.createElement("small");
    created.textContent = formatSeoulDateTime(plan.created_at);
    button.append(title, progress, created);
    button.addEventListener("click", () => loadEducationalQualityWorkbench(plan.plan_id));
    root.append(button);
  }
}

function renderEducationalQualityTechnical(plan) {
  const root = $("#quality-technical");
  root.replaceChildren();
  const rows = [
    ["평가 계획", plan.summary.plan_id],
    ["계획 검증값", plan.summary.plan_sha256],
    ["시험지 버전", plan.summary.assembly_revision_id],
    ["시험지 검증값", plan.summary.assembly_manifest_sha256],
  ];
  for (const [label, value] of rows) {
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    root.append(term, detail);
  }
}

function educationalQualityObservationFingerprint(observation) {
  if (!observation) return null;
  const copy = {...observation};
  delete copy.updated_at;
  return JSON.stringify(copy);
}

function educationalQualityObservationSummary(observation) {
  if (!observation) return "평가 없음";
  const critical = observation.critical_error ? "치명 오류 있음" : "치명 오류 없음";
  return `과학 ${observation.science_score}/5 · 정답 ${observation.unique_answer} · ${critical} · ${educationalQualityDispositionLabel(observation.disposition)}`;
}

function educationalQualityMilliScore(value) {
  return typeof value === "number" ? (value / 1000).toFixed(2) : "해당 없음";
}

function renderEducationalQualityScorecard(plan) {
  const panel = $("#quality-scorecard");
  if (!plan) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const scorecard = plan.scorecard;
  const metrics = scorecard.metrics;
  const ready = scorecard.state === "READY" && metrics;
  setStatus(
    $("#quality-scorecard-state"),
    ready ? "success" : "warning",
    ready ? "✓" : "◆",
    ready
      ? "최종 점수표"
      : scorecard.unresolved_disagreement_count
        ? `판정 ${scorecard.unresolved_disagreement_count}건 남음`
        : "독립 평가 진행 중",
  );
  $("#quality-scorecard-adoptable").textContent = ready
    ? `${metrics.adoptable_count} / ${metrics.item_count}`
    : "-";
  $("#quality-scorecard-critical").textContent = ready
    ? String(metrics.critical_error_count)
    : "-";
  $("#quality-scorecard-answer").textContent = ready
    ? `${metrics.unique_answer_pass_count} / ${metrics.item_count}`
    : "-";
  $("#quality-scorecard-edit-time").textContent = ready
    ? `${metrics.total_edit_minutes}분`
    : "-";
  $("#quality-scorecard-mean-edit-time").textContent = ready
    ? `${(metrics.mean_edit_minutes_milli / 1000).toFixed(1)}분`
    : "-";
  $("#quality-scorecard-science").textContent = ready
    ? `${educationalQualityMilliScore(metrics.science_score_milli)} / 5`
    : "-";
  $("#quality-scorecard-evidence").textContent = ready
    ? `${educationalQualityMilliScore(metrics.evidence_score_milli)} / 5`
    : "-";
  $("#quality-scorecard-authoring").textContent = ready
    ? `${educationalQualityMilliScore(metrics.authoring_value_score_milli)} / 5`
    : "-";
  $("#quality-scorecard-explanation").textContent = ready
    ? `${educationalQualityMilliScore(metrics.explanation_quality_score_milli)} / 5`
    : "-";
  $("#quality-scorecard-visual").textContent = ready
    ? `${educationalQualityMilliScore(metrics.visual_score_milli)} / 5`
    : "-";
}

function renderEducationalQualityResolutions() {
  const plan = selectedEducationalQualityPlan();
  const panel = $("#quality-resolution-panel");
  const root = $("#quality-resolution-list");
  root.replaceChildren();
  if (!plan) {
    panel.hidden = true;
    return;
  }
  const primary = plan.sessions.find(
    (session) => session.reviewer_role === "PRIMARY" && session.state === "FINALIZED",
  );
  const secondary = plan.sessions.find(
    (session) => session.reviewer_role === "SECONDARY" && session.state === "FINALIZED",
  );
  if (!primary || !secondary) {
    panel.hidden = true;
    return;
  }
  const primaryByPosition = new Map(primary.observations.map((row) => [row.position, row]));
  const secondaryByPosition = new Map(secondary.observations.map((row) => [row.position, row]));
  const resolutions = new Map(plan.resolutions.map((row) => [row.position, row]));
  const disagreements = plan.secondary_positions.filter((position) => (
    educationalQualityObservationFingerprint(primaryByPosition.get(position))
    !== educationalQualityObservationFingerprint(secondaryByPosition.get(position))
  ));
  panel.hidden = disagreements.length === 0;
  for (const position of disagreements) {
    const resolved = resolutions.get(position);
    const card = document.createElement("article");
    card.className = "quality-resolution-card";
    const title = document.createElement("strong");
    title.textContent = `${position}번 · ${resolved ? "판정 완료" : "판정 필요"}`;
    const primarySummary = document.createElement("p");
    primarySummary.textContent = `전체 검토: ${educationalQualityObservationSummary(primaryByPosition.get(position))}`;
    const secondarySummary = document.createElement("p");
    secondarySummary.textContent = `이중 검토: ${educationalQualityObservationSummary(secondaryByPosition.get(position))}`;
    card.append(title, primarySummary, secondarySummary);
    if (resolved) {
      const note = document.createElement("p");
      note.className = "muted-label";
      note.textContent = `판정 근거: ${resolved.notes}`;
      card.append(note);
    } else {
      if (!canWriteEducationalQualityReview()) {
        const notice = document.createElement("p");
        notice.className = "muted-label";
        notice.textContent = "판정 기록 권한이 있는 검토자가 선택해야 합니다.";
        card.append(notice);
        root.append(card);
        continue;
      }
      const notes = document.createElement("textarea");
      notes.rows = 2;
      notes.maxLength = 1000;
      notes.placeholder = "두 평가 중 하나를 선택한 근거를 입력하세요.";
      const actions = document.createElement("div");
      actions.className = "form-actions";
      const primaryButton = document.createElement("button");
      primaryButton.type = "button";
      primaryButton.className = "button quiet";
      primaryButton.textContent = "전체 검토 판정 채택";
      primaryButton.addEventListener("click", () => resolveEducationalQualityDisagreement(
        position, primary.session_id, notes.value.trim(), primaryButton, secondaryButton,
      ));
      const secondaryButton = document.createElement("button");
      secondaryButton.type = "button";
      secondaryButton.className = "button quiet";
      secondaryButton.textContent = "이중 검토 판정 채택";
      secondaryButton.addEventListener("click", () => resolveEducationalQualityDisagreement(
        position, secondary.session_id, notes.value.trim(), primaryButton, secondaryButton,
      ));
      actions.append(primaryButton, secondaryButton);
      card.append(notes, actions);
    }
    root.append(card);
  }
}

function populateEducationalQualityObservation(position) {
  const plan = selectedEducationalQualityPlan();
  const session = selectedEducationalQualitySession();
  if (!plan || !session || !session.required_positions.includes(position)) return;
  const item = plan.items.find((candidate) => candidate.position === position);
  if (!item) return;
  state.educationalQualityPosition = position;
  const observation = session.observations.find((candidate) => candidate.position === position);
  const form = $("#quality-observation-form");
  form.reset();
  $("#quality-position").value = String(position);
  $("#quality-item-revision").value = item.item_revision_id;
  form.elements.preview_checked.checked = observation?.preview_checked === true;
  form.elements.hwpx_checked.checked = observation?.hwpx_checked === true;
  form.elements.evidence_checked.checked = observation?.evidence_checked === true;
  form.elements.science_score.value = String(observation?.science_score || 5);
  form.elements.critical_error.checked = observation?.critical_error === true;
  form.elements.unique_answer.value = observation?.unique_answer || "PASS";
  form.elements.evidence_score.value = String(observation?.evidence_score || 5);
  form.elements.authoring_value_score.value = String(observation?.authoring_value_score || 5);
  form.elements.visual_score.value = observation?.visual_score === null ? "" : String(observation?.visual_score || 5);
  form.elements.visual_not_applicable_reason.value = observation?.visual_not_applicable_reason || "";
  form.elements.explanation_quality_score.value = String(observation?.explanation_quality_score || 5);
  form.elements.disposition.value = observation?.disposition || "NO_EDIT";
  form.elements.edit_minutes.value = String(observation?.edit_minutes || 0);
  form.elements.short_reason.value = observation?.short_reason || "";
  syncEducationalQualityVisualReason();
  renderEducationalQualityItemList();
}

function renderEducationalQualityItemList() {
  const plan = selectedEducationalQualityPlan();
  const session = selectedEducationalQualitySession();
  const root = $("#quality-item-list");
  root.replaceChildren();
  if (!plan || !session) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "평가 역할을 선택하고 세션을 시작하세요.";
    root.append(empty);
    return;
  }
  const observations = new Map(session.observations.map((row) => [row.position, row]));
  const items = new Map(plan.items.map((row) => [row.position, row]));
  for (const position of session.required_positions) {
    const item = items.get(position);
    if (!item) continue;
    const observation = observations.get(position);
    const button = document.createElement("button");
    button.type = "button";
    button.className = `quality-item-card${position === state.educationalQualityPosition ? " selected" : ""}`;
    const title = document.createElement("strong");
    title.textContent = `${item.display_number}번 · ${item.material_type}`;
    const status = document.createElement("span");
    status.textContent = observation
      ? `기록 완료 · ${educationalQualityDispositionLabel(observation.disposition)}`
      : "평가 필요";
    button.append(title, status);
    button.addEventListener("click", () => populateEducationalQualityObservation(position));
    root.append(button);
  }
}

function renderEducationalQualityPlan() {
  const plan = selectedEducationalQualityPlan();
  const canWrite = canWriteEducationalQualityReview();
  $("#quality-plan-create").disabled = !canWrite;
  $("#quality-assembly-select").disabled = !canWrite;
  $("#quality-secondary-positions").disabled = !canWrite;
  $("#quality-review-empty").hidden = Boolean(plan);
  $("#quality-review-content").hidden = !plan;
  if (!plan) {
    setStatus($("#quality-review-state"), "neutral", "■", "계획 선택 필요");
    renderEducationalQualityScorecard(null);
    return;
  }
  const session = selectedEducationalQualitySession();
  if (session) state.educationalQualitySessionId = session.session_id;
  const finalized = session?.state === "FINALIZED";
  setStatus(
    $("#quality-review-state"),
    finalized ? "success" : session ? "primary" : "warning",
    finalized ? "✓" : session ? "●" : "◆",
    finalized ? "내 평가 완료" : session ? "내 평가 작성 중" : "평가 세션 필요",
  );
  $("#quality-item-count").textContent = String(plan.items.length);
  $("#quality-required-count").textContent = session ? String(session.required_positions.length) : "-";
  $("#quality-observation-count").textContent = session ? String(session.observations.length) : "0";
  $("#quality-resolution-count").textContent = String(plan.resolutions.length);
  $("#quality-session-start").disabled = !canWrite || Boolean(session);
  $("#quality-session-finalize").disabled = !canWrite || !session || finalized || session.observations.length !== session.required_positions.length;
  $("#quality-observation-form").hidden = !canWrite || !session || finalized || state.educationalQualityPosition === null;
  renderEducationalQualityScorecard(plan);
  renderEducationalQualityTechnical(plan);
  renderEducationalQualityItemList();
  renderEducationalQualityResolutions();
  if (session && state.educationalQualityPosition === null && session.required_positions.length) {
    populateEducationalQualityObservation(session.required_positions[0]);
  }
}

async function resolveEducationalQualityDisagreement(position, chosenSessionId, notes, ...buttons) {
  const plan = selectedEducationalQualityPlan();
  if (!plan) return;
  if (!canWriteEducationalQualityReview()) {
    showMessage($("#quality-plan-message"), "평가 판정 기록 권한이 없습니다.", "error");
    return;
  }
  if (!notes) {
    showMessage($("#quality-plan-message"), "이중 검토 판정 근거를 입력하세요.", "error");
    return;
  }
  buttons.forEach((button) => { button.disabled = true; });
  try {
    await api("/educational-quality-reviews/commands", {
      method: "POST",
      mutation: true,
      body: {
        operation: "RESOLVE_DISAGREEMENT",
        plan_id: plan.summary.plan_id,
        plan_sha256: plan.summary.plan_sha256,
        position,
        chosen_session_id: chosenSessionId,
        notes,
        idempotency_key: educationalQualityCommandKey("resolve-disagreement"),
      },
    });
    showMessage($("#quality-plan-message"), `${position}번 이중 검토 판정을 기록했습니다.`, "success");
    await loadEducationalQualityWorkbench(plan.summary.plan_id);
  } catch (failure) {
    showMessage($("#quality-plan-message"), `이중 검토 판정 실패: ${failure.message}`, "error");
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function renderEducationalQualityWorkbench() {
  const workbench = state.educationalQualityWorkbench;
  if (!workbench) return;
  renderEducationalQualityAssemblyOptions(workbench);
  renderEducationalQualityPlanList(workbench);
  renderEducationalQualityPlan();
}

async function loadEducationalQualityWorkbench(planId = state.educationalQualitySelectedPlanId) {
  try {
    const path = planId
      ? `/educational-quality-reviews/workbench?plan_id=${encodeURIComponent(planId)}`
      : "/educational-quality-reviews/workbench";
    const workbench = await api(path);
    state.educationalQualityWorkbench = workbench;
    state.educationalQualitySelectedPlanId = workbench.selected_plan?.summary?.plan_id || null;
    if (state.educationalQualitySelectedPlanId) {
      updateStudioHistory(window, {
        view: "quality-review",
        quality_plan_id: state.educationalQualitySelectedPlanId,
      }, {replace: true});
    }
    const plan = workbench.selected_plan;
    if (plan && !plan.sessions.some((session) => session.session_id === state.educationalQualitySessionId)) {
      state.educationalQualitySessionId = null;
      state.educationalQualityPosition = null;
    }
    renderEducationalQualityWorkbench();
  } catch (failure) {
    showMessage($("#quality-plan-message"), `품질 평가 조회 실패: ${failure.message}`, "error");
  }
}

function parseEducationalQualityPositions(value) {
  const normalized = value.trim();
  if (!/^\d+(?:\s*,\s*\d+)*$/.test(normalized)) return null;
  const positions = normalized.split(",").map((part) => Number(part.trim()));
  return [...new Set(positions)].sort((left, right) => left - right);
}

async function createEducationalQualityPlan(event) {
  event.preventDefault();
  if (!canWriteEducationalQualityReview()) {
    return showMessage($("#quality-plan-message"), "평가 계획 생성 권한이 없습니다.", "error");
  }
  const revisionId = $("#quality-assembly-select").value;
  const candidate = state.educationalQualityWorkbench?.candidate_assemblies.find(
    (value) => value.assembly_revision_id === revisionId,
  );
  const positions = parseEducationalQualityPositions($("#quality-secondary-positions").value);
  if (!candidate || !positions?.length || positions.some((position) => position < 1 || position > candidate.item_count)) {
    return showMessage($("#quality-plan-message"), "시험지와 유효한 이중 검토 문항 위치를 확인하세요.", "error");
  }
  $("#quality-plan-create").disabled = true;
  try {
    const result = await api("/educational-quality-reviews/commands", {
      method: "POST",
      mutation: true,
      body: {
        operation: "CREATE_PLAN",
        assembly_revision_id: candidate.assembly_revision_id,
        assembly_manifest_sha256: candidate.manifest_sha256,
        secondary_positions: positions,
        idempotency_key: educationalQualityCommandKey("create-plan"),
      },
    });
    showMessage($("#quality-plan-message"), "고정된 시험지 평가 계획을 만들었습니다.", "success");
    await loadEducationalQualityWorkbench(result.resource_id);
  } catch (failure) {
    showMessage($("#quality-plan-message"), `평가 계획 생성 실패: ${failure.message}`, "error");
  } finally {
    $("#quality-plan-create").disabled = false;
  }
}

async function startEducationalQualitySession() {
  const plan = selectedEducationalQualityPlan();
  if (!plan) return;
  if (!canWriteEducationalQualityReview()) {
    showMessage($("#quality-observation-message"), "평가 세션 시작 권한이 없습니다.", "error");
    return;
  }
  const role = $("#quality-reviewer-role").value;
  $("#quality-session-start").disabled = true;
  try {
    const result = await api("/educational-quality-reviews/commands", {
      method: "POST",
      mutation: true,
      body: {
        operation: "START_SESSION",
        plan_id: plan.summary.plan_id,
        plan_sha256: plan.summary.plan_sha256,
        reviewer_role: role,
        idempotency_key: educationalQualityCommandKey("start-session"),
      },
    });
    state.educationalQualitySessionId = result.resource_id;
    state.educationalQualityPosition = null;
    await loadEducationalQualityWorkbench(plan.summary.plan_id);
  } catch (failure) {
    showMessage($("#quality-observation-message"), `평가 세션 시작 실패: ${failure.message}`, "error");
  } finally {
    $("#quality-session-start").disabled = false;
  }
}

function syncEducationalQualityVisualReason() {
  const form = $("#quality-observation-form");
  const notApplicable = form.elements.visual_score.value === "";
  $("#quality-visual-na-field").hidden = !notApplicable;
  form.elements.visual_not_applicable_reason.required = notApplicable;
  if (!notApplicable) form.elements.visual_not_applicable_reason.value = "";
}

async function saveEducationalQualityObservation(event) {
  event.preventDefault();
  if (!canWriteEducationalQualityReview()) {
    showMessage($("#quality-observation-message"), "문항 평가 기록 권한이 없습니다.", "error");
    return;
  }
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const plan = selectedEducationalQualityPlan();
  const session = selectedEducationalQualitySession();
  if (!plan || !session || session.state !== "DRAFT") return;
  const visualScore = form.elements.visual_score.value;
  const body = {
    operation: "UPSERT_OBSERVATION",
    session_id: session.session_id,
    expected_lock_version: session.lock_version,
    observation: {
      position: Number($("#quality-position").value),
      item_revision_id: $("#quality-item-revision").value,
      preview_checked: form.elements.preview_checked.checked,
      hwpx_checked: form.elements.hwpx_checked.checked,
      evidence_checked: form.elements.evidence_checked.checked,
      science_score: Number(form.elements.science_score.value),
      critical_error: form.elements.critical_error.checked,
      unique_answer: form.elements.unique_answer.value,
      evidence_score: Number(form.elements.evidence_score.value),
      authoring_value_score: Number(form.elements.authoring_value_score.value),
      visual_score: visualScore ? Number(visualScore) : null,
      visual_not_applicable_reason: visualScore ? null : form.elements.visual_not_applicable_reason.value.trim(),
      explanation_quality_score: Number(form.elements.explanation_quality_score.value),
      disposition: form.elements.disposition.value,
      edit_minutes: Number(form.elements.edit_minutes.value),
      short_reason: form.elements.short_reason.value.trim(),
    },
    idempotency_key: educationalQualityCommandKey("save-observation"),
  };
  try {
    await api("/educational-quality-reviews/commands", {method: "POST", mutation: true, body});
    showMessage($("#quality-observation-message"), "문항 평가를 저장했습니다.", "success");
    await loadEducationalQualityWorkbench(plan.summary.plan_id);
  } catch (failure) {
    showMessage($("#quality-observation-message"), `문항 평가 저장 실패: ${failure.message}`, "error");
  }
}

async function finalizeEducationalQualitySession() {
  const plan = selectedEducationalQualityPlan();
  const session = selectedEducationalQualitySession();
  if (!plan || !session || session.state !== "DRAFT") return;
  if (!canWriteEducationalQualityReview()) {
    showMessage($("#quality-observation-message"), "평가 완료 권한이 없습니다.", "error");
    return;
  }
  $("#quality-session-finalize").disabled = true;
  try {
    await api("/educational-quality-reviews/commands", {
      method: "POST",
      mutation: true,
      body: {
        operation: "FINALIZE_SESSION",
        session_id: session.session_id,
        expected_lock_version: session.lock_version,
        idempotency_key: educationalQualityCommandKey("finalize-session"),
      },
    });
    state.educationalQualityPosition = null;
    await loadEducationalQualityWorkbench(plan.summary.plan_id);
  } catch (failure) {
    showMessage($("#quality-observation-message"), `평가 완료 실패: ${failure.message}`, "error");
  } finally {
    $("#quality-session-finalize").disabled = false;
  }
}

async function openEducationalQualityItem() {
  const plan = selectedEducationalQualityPlan();
  const item = plan?.items.find((candidate) => candidate.position === state.educationalQualityPosition);
  if (!item) return;
  $("#item-id").value = item.item_id;
  $("#revision-id").value = item.item_revision_id;
  showView("item");
  await loadItemPreview();
}

async function openLatestOrTargetHwpx(itemId, itemRevisionId) {
  let existing;
  try {
    existing = await api(
      `/items/revisions/${encodeURIComponent(itemRevisionId)}/latest-hwpx-build`,
    );
  } catch (failure) {
    toast(`HWPX 확인 실패: ${failure.message}`);
    return;
  }
  if (existing) {
    selectHwpxBuild(existing.build_id);
    showView("hwpx", {route: {view: "hwpx", hwpx_build_id: existing.build_id}});
    await loadHwpxBuild();
    return;
  }
  if (!hasPermission(state.operator, "hwpx:build_create")) {
    toast("이 문항에는 검증된 HWPX가 아직 없습니다. HWPX 제작 권한이 있는 사용자에게 요청하세요.");
    return;
  }
  selectHwpxDeliveryTarget(hwpxTargetFromAdminRevision(itemRevisionId));
  showView("hwpx", {
    route: {view: "hwpx", item_id: itemId, item_revision_id: itemRevisionId},
  });
}

async function openEducationalQualityHwpx() {
  const plan = selectedEducationalQualityPlan();
  const item = plan?.items.find((candidate) => candidate.position === state.educationalQualityPosition);
  if (!item) return;
  await openLatestOrTargetHwpx(item.item_id, item.item_revision_id);
}

async function openEducationalQualityEvidence() {
  const plan = selectedEducationalQualityPlan();
  const item = plan?.items.find((candidate) => candidate.position === state.educationalQualityPosition);
  if (!item) return;
  try {
    const preview = await api(`/items/${encodeURIComponent(item.item_id)}/revisions/${encodeURIComponent(item.item_revision_id)}/preview`);
    $("#workflow-id").value = preview.workflow_id;
    showView("workflow", {route: {view: "workflow", workflow_id: preview.workflow_id}});
    await loadWorkflow();
  } catch (failure) {
    showMessage($("#quality-observation-message"), `제작 근거 조회 실패: ${failure.message}`, "error");
  }
}

function installEducationalQualityReview() {
  $("#quality-review-refresh").addEventListener("click", () => loadEducationalQualityWorkbench());
  $("#quality-plan-form").addEventListener("submit", createEducationalQualityPlan);
  $("#quality-session-start").addEventListener("click", startEducationalQualitySession);
  $("#quality-session-finalize").addEventListener("click", finalizeEducationalQualitySession);
  $("#quality-reviewer-role").addEventListener("change", () => {
    state.educationalQualitySessionId = null;
    state.educationalQualityPosition = null;
    renderEducationalQualityPlan();
  });
  $("#quality-observation-form").addEventListener("submit", saveEducationalQualityObservation);
  $("#quality-observation-form").elements.visual_score.addEventListener("change", syncEducationalQualityVisualReason);
  $("#quality-open-item").addEventListener("click", openEducationalQualityItem);
  $("#quality-open-hwpx").addEventListener("click", openEducationalQualityHwpx);
  $("#quality-open-evidence").addEventListener("click", openEducationalQualityEvidence);
}

function pdfReviewState(value) {
  return {
    SUBMITTED: {label: "접수", tone: "neutral", icon: "■"},
    REVIEWING: {label: "검토 중", tone: "warning", icon: "◆"},
    COMPLETED: {label: "검토 완료", tone: "success", icon: "✓"},
    FAILED: {label: "검토 실패", tone: "danger", icon: "!"},
  }[value] || {label: "상태 확인 필요", tone: "neutral", icon: "■"};
}

function isPairedDocumentReview(review) {
  return Array.isArray(review?.documents) && review.documents.length === 2;
}

function pairedReviewDocument(review, role = state.pdfDocumentReviewRole) {
  return isPairedDocumentReview(review)
    ? review.documents.find((value) => value.role === role) || null
    : null;
}

function pdfReviewDisplayName(review) {
  if (!isPairedDocumentReview(review)) return review.original_filename;
  const question = pairedReviewDocument(review, "QUESTION");
  const solution = pairedReviewDocument(review, "SOLUTION");
  return `${question?.original_filename || "문제지"} + ${solution?.original_filename || "해설지"}`;
}

function renderPdfDocumentReviewList() {
  const root = $("#pdf-review-list");
  root.replaceChildren();
  if (!state.pdfDocumentReviews.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "아직 접수된 자료 검토가 없습니다.";
    root.append(empty);
  }
  state.pdfDocumentReviews.forEach((review) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `pdf-review-list-item${review.workflow_id === state.pdfDocumentReviewSelectedId ? " selected" : ""}`;
    const name = document.createElement("strong");
    name.textContent = pdfReviewDisplayName(review);
    const meta = document.createElement("span");
    meta.className = "pdf-review-list-meta";
    const preset = document.createElement("span");
    preset.textContent = review.preset_display_name;
    const status = document.createElement("span");
    status.textContent = pdfReviewState(review.state).label;
    meta.append(preset, status);
    button.append(name, meta);
    button.addEventListener("click", () => selectPdfDocumentReview(review.workflow_id));
    root.append(button);
  });
  $("#pdf-review-more").hidden = !state.pdfDocumentReviewHasMore;
}

async function loadPdfDocumentReviews(append = false) {
  const owner = state.operator?.operator_id;
  const ownerSequence = state.pdfDocumentReviewUploadOwnerSequence;
  const cursor = append ? state.pdfDocumentReviewNextCursor : null;
  const path = cursor
    ? `/pdf-document-reviews?cursor=${encodeURIComponent(cursor)}`
    : "/pdf-document-reviews";
  try {
    const page = await api(path);
    if (owner !== state.operator?.operator_id || ownerSequence !== state.pdfDocumentReviewUploadOwnerSequence) return;
    const incoming = Array.isArray(page.values) ? page.values : [];
    const byId = new Map((append ? state.pdfDocumentReviews : []).map((value) => [value.workflow_id, value]));
    incoming.forEach((value) => byId.set(value.workflow_id, value));
    state.pdfDocumentReviews = Array.from(byId.values());
    state.pdfDocumentReviewNextCursor = typeof page.next_cursor === "string" ? page.next_cursor : null;
    state.pdfDocumentReviewHasMore = page.has_more === true && state.pdfDocumentReviewNextCursor !== null;
    renderPdfDocumentReviewList();
  } catch (failure) {
    if (owner === state.operator?.operator_id && ownerSequence === state.pdfDocumentReviewUploadOwnerSequence) {
      showMessage($("#pdf-review-form-message"), `검토 목록 조회 실패: ${failure.message}`, "error");
    }
  }
}

function selectedPdfReviewFinding() {
  const findings = state.pdfDocumentReviewSelected?.result?.findings;
  if (!Array.isArray(findings)) return null;
  return findings.find((value) => value.finding_id === state.pdfDocumentReviewFindingId) || null;
}

function renderPdfDocumentReviewPage() {
  const review = state.pdfDocumentReviewSelected;
  const pageNumber = state.pdfDocumentReviewPage;
  const pairedDocument = pairedReviewDocument(review);
  const pages = pairedDocument?.pages || review?.pages;
  const pageCount = pairedDocument?.page_count || review?.page_count;
  const filename = pairedDocument?.original_filename || review?.original_filename;
  const stage = $("#pdf-review-page-stage");
  stage.replaceChildren();
  if (!review || !pages?.some((page) => page.page_number === pageNumber)) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "표시할 문서 페이지가 없습니다.";
    stage.append(empty);
    return;
  }
  const image = document.createElement("img");
  image.alt = `${filename} ${pageNumber}쪽`;
  image.src = isPairedDocumentReview(review)
    ? `${API}/pdf-document-reviews/${encodeURIComponent(review.workflow_id)}/documents/${state.pdfDocumentReviewRole}/pages/${pageNumber}/image`
    : `${API}/pdf-document-reviews/${encodeURIComponent(review.workflow_id)}/pages/${pageNumber}/image`;
  image.addEventListener("load", () => {
    if (!stage.contains(image) || state.pdfDocumentReviewSelected !== review
      || state.pdfDocumentReviewPage !== pageNumber) return;
    const allAnchors = new Map();
    const findingByAnchor = new Map();
    const findingsById = new Map((review.result?.findings || []).map((finding) => [finding.finding_id, finding]));
    (review.result?.findings || []).forEach((finding) => {
      finding.anchors
        .filter((anchor) => anchor.page_number === pageNumber && (!anchor.document_role || anchor.document_role === state.pdfDocumentReviewRole))
        .forEach((anchor) => {
          allAnchors.set(anchor.anchor_id, anchor);
          const previous = findingByAnchor.get(anchor.anchor_id);
          findingByAnchor.set(
            anchor.anchor_id,
            previous === undefined || previous === finding.finding_id ? finding.finding_id : null,
          );
        });
    });
    (review.result?.cross_document_checks || []).forEach((check) => {
      [...(check.question_anchors || []), ...(check.solution_anchors || [])]
        .filter((anchor) => anchor.page_number === pageNumber && anchor.document_role === state.pdfDocumentReviewRole)
        .forEach((anchor) => allAnchors.set(anchor.anchor_id, anchor));
    });
    const activeIds = new Set((selectedPdfReviewFinding()?.anchors || []).map((anchor) => anchor.anchor_id));
    allAnchors.forEach((anchor) => {
      const findingId = findingByAnchor.get(anchor.anchor_id);
      const marker = document.createElement(findingId ? "button" : "span");
      marker.className = `pdf-review-anchor${activeIds.has(anchor.anchor_id) ? " active" : ""}`;
      if (findingId) {
        const finding = findingsById.get(findingId);
        marker.type = "button";
        marker.setAttribute("aria-label", `검토 ${finding.ordinal}. ${finding.title} 보기`);
        marker.title = `검토 ${finding.ordinal}. ${finding.title}`;
        marker.addEventListener("click", () => {
          selectPdfReviewFinding(findingId, anchor);
          const selected = Array.from($$("#pdf-review-findings [data-finding-id]"))
            .find((value) => value.dataset.findingId === findingId);
          selected?.scrollIntoView({ block: "nearest" });
          selected?.focus({ preventScroll: true });
        });
      } else {
        marker.setAttribute("aria-hidden", "true");
      }
      marker.style.left = `${anchor.region.x_ppm / 10000}%`;
      marker.style.top = `${anchor.region.y_ppm / 10000}%`;
      marker.style.width = `${anchor.region.width_ppm / 10000}%`;
      marker.style.height = `${anchor.region.height_ppm / 10000}%`;
      stage.append(marker);
    });
  });
  stage.append(image);
  $("#pdf-review-page-number").textContent = `${pageNumber} / ${pageCount}`;
  $("#pdf-review-page-prev").disabled = pageNumber <= 1;
  $("#pdf-review-page-next").disabled = pageNumber >= pageCount;
}

function selectPdfReviewFinding(findingId, selectedAnchor = null) {
  state.pdfDocumentReviewFindingId = findingId;
  const finding = selectedPdfReviewFinding();
  if (finding?.anchors?.length) {
    const anchor = selectedAnchor || finding.anchors[0];
    state.pdfDocumentReviewRole = anchor.document_role || "QUESTION";
    state.pdfDocumentReviewPage = anchor.page_number;
  }
  renderPdfDocumentReviewDetail();
}

function renderDocumentReviewCorrection() {
  const root = $("#pdf-review-correction");
  const message = $("#pdf-review-correction-message");
  const submit = $("#pdf-review-correction-submit");
  const download = $("#pdf-review-correction-download");
  const eligibility = state.pdfDocumentReviewCorrectionEligibility;
  root.hidden = isPairedDocumentReview(state.pdfDocumentReviewSelected)
    || !eligibility
    || eligibility.source_format === "PDF";
  download.hidden = true;
  download.removeAttribute("href");
  if (root.hidden) return;
  if (eligibility.source_format === "HWP") {
    submit.hidden = true;
    submit.disabled = true;
    showMessage(
      message,
      "HWP 검토는 완료됐지만 원본 구조를 보존한 자동 교정본은 아직 만들 수 없습니다. HWPX로 저장한 파일을 업로드하면 선택 교정할 수 있습니다.",
    );
    return;
  }
  submit.hidden = false;
  if (!eligibility.correction_available) {
    submit.disabled = true;
    showMessage(message, "정확히 교체할 수 있는 검토사항이 없어 원본을 그대로 보존합니다.");
    return;
  }
  const selectedCount = state.pdfDocumentReviewCorrectionFindingIds.size;
  submit.disabled = selectedCount === 0;
  showMessage(message, `안전하게 교체 가능한 지적 ${eligibility.eligible_finding_ids.length}건 중 ${selectedCount}건을 선택했습니다.`);
  if (state.pdfDocumentReviewCorrection?.workflow_id === state.pdfDocumentReviewSelected?.workflow_id) {
    const correction = state.pdfDocumentReviewCorrection;
    download.href = `${API}/pdf-document-reviews/${encodeURIComponent(correction.workflow_id)}/corrections/${encodeURIComponent(correction.correction_id)}/download`;
    download.hidden = false;
    showMessage(message, "새 HWPX 교정본을 만들었습니다. 적용된 글자는 빨간색이며 원본은 보존되었습니다.", "success");
  }
}

function renderDocumentReviewAnnotation() {
  const root = $("#pdf-review-annotation");
  const message = $("#pdf-review-annotation-message");
  const actions = $("#pdf-review-annotation-actions");
  const review = state.pdfDocumentReviewSelected;
  const findings = review?.result?.findings;
  root.hidden = review?.state !== "COMPLETED" || !Array.isArray(findings) || findings.length === 0;
  if (root.hidden) return;
  actions.querySelectorAll("a").forEach((value) => value.remove());
  const submit = $("#pdf-review-annotation-submit");
  submit.disabled = false;
  showMessage(message, "검토 위치와 수정 권고를 읽기 쉽게 표시한 PDF를 만듭니다. 원본은 바뀌지 않습니다.");
  const annotation = state.pdfDocumentReviewAnnotation;
  if (!annotation || annotation.workflow_id !== review.workflow_id) return;
  annotation.outputs.forEach((output) => {
    const link = document.createElement("a");
    link.className = "button quiet";
    link.href = `${API}/pdf-document-reviews/${encodeURIComponent(annotation.workflow_id)}/annotations/${encodeURIComponent(annotation.annotation_id)}/documents/${encodeURIComponent(output.document_role)}/download`;
    link.textContent = output.document_role === "QUESTION"
      ? "문제지 주석 PDF"
      : output.document_role === "SOLUTION"
        ? "해설지 주석 PDF"
        : "주석 PDF 다운로드";
    actions.append(link);
  });
  showMessage(message, "주석 PDF를 만들었습니다. 표시된 위치와 PDF 주석 패널에서 수정 권고를 확인할 수 있습니다.", "success");
}

function navigatePairedReviewAnchor(anchor) {
  state.pdfDocumentReviewRole = anchor.document_role;
  state.pdfDocumentReviewPage = anchor.page_number;
  state.pdfDocumentReviewFindingId = null;
  renderPdfDocumentReviewDetail();
}

function renderPairedDocumentReviewCrossChecks(review) {
  const root = $("#pdf-review-cross-checks");
  const list = $("#pdf-review-cross-check-list");
  list.replaceChildren();
  const checks = review.result?.cross_document_checks;
  root.hidden = !isPairedDocumentReview(review) || !Array.isArray(checks) || checks.length === 0;
  if (root.hidden) return;
  checks.forEach((check, index) => {
    const card = document.createElement("article");
    card.className = "pdf-review-cross-check";
    const heading = document.createElement("strong");
    heading.textContent = `${index + 1}. ${check.status}`;
    const conclusion = document.createElement("p");
    conclusion.textContent = check.conclusion;
    card.append(heading, conclusion);
    const questionAnchor = check.question_anchors?.[0];
    const solutionAnchor = check.solution_anchors?.[0];
    if (questionAnchor) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button quiet";
      button.textContent = `문제지 ${questionAnchor.page_number}쪽 보기`;
      button.addEventListener("click", () => navigatePairedReviewAnchor(questionAnchor));
      card.append(button);
    }
    if (solutionAnchor) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button quiet";
      button.textContent = `해설지 ${solutionAnchor.page_number}쪽 보기`;
      button.addEventListener("click", () => navigatePairedReviewAnchor(solutionAnchor));
      card.append(button);
    }
    list.append(card);
  });
}

const PDF_REVIEW_AXIS_LABELS = {
  SCIENTIFIC_ACCURACY: "과학적 정확성",
  ANSWER_UNIQUENESS: "정답 유일성",
  SOLUTION_CONSISTENCY: "해설 일치",
  CURRICULUM_SCOPE: "교육과정 범위",
  ORIGINALITY: "독창성",
  VISUAL_CONTENT: "시각 자료",
  EDITORIAL_CLARITY: "편집 명료성",
  TYPOGRAPHY: "조판",
  DOCUMENT_STRUCTURE: "문서 구조",
  ASSESSMENT_BALANCE: "평가 균형",
};

function appendPdfReviewAnchorButton(root, anchor, label) {
  if (!anchor) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button quiet";
  button.textContent = `${label} ${anchor.page_number}쪽`;
  button.addEventListener("click", () => navigatePairedReviewAnchor(anchor));
  root.append(button);
}

function pdfReviewItemDetail(title, values, describe) {
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = `${title} ${values.length}건`;
  const list = document.createElement("div");
  list.className = "pdf-review-item-detail-list";
  values.forEach((value, index) => {
    const row = document.createElement("p");
    row.className = "pdf-review-item-detail";
    row.textContent = describe(value, index);
    list.append(row);
  });
  details.append(summary, list);
  return details;
}

function renderPairedDocumentReviewExhaustive(review) {
  const root = $("#pdf-review-exhaustive");
  const axisList = $("#pdf-review-axis-list");
  const itemList = $("#pdf-review-item-list");
  const evidenceSummary = $("#pdf-review-evidence-summary");
  axisList.replaceChildren();
  itemList.replaceChildren();
  const items = review.result?.item_reviews;
  const evidence = review.result?.evidence_usage;
  root.hidden = !isPairedDocumentReview(review) || !Array.isArray(items) || !evidence;
  if (root.hidden) {
    evidenceSummary.textContent = "";
    return;
  }
  review.result.verification_targets.forEach((target) => {
    const badge = document.createElement("span");
    badge.className = "pdf-review-axis";
    badge.dataset.status = target.status;
    badge.textContent = `${PDF_REVIEW_AXIS_LABELS[target.axis] || target.axis} · ${target.status}`;
    axisList.append(badge);
  });
  evidenceSummary.textContent = `Graph 근거 ${evidence.citations.length}건 · 문항 ${items.length}개`;
  items.forEach((item) => {
    const card = document.createElement("article");
    card.className = "pdf-review-item-audit";
    const header = document.createElement("header");
    const title = document.createElement("strong");
    title.textContent = `${item.ordinal}. ${item.question_label}`;
    const statuses = document.createElement("span");
    statuses.className = "pdf-review-item-statuses";
    [
      ["정답", item.answer_status, item.answer_status === "VERIFIED"],
      ["조건", item.condition_sufficiency, item.condition_sufficiency === "VERIFIED"],
      ["근거", item.evidence_status, item.evidence_status === "SUPPORTED"],
    ].forEach(([label, status, ok]) => {
      const badge = document.createElement("span");
      badge.className = "pdf-review-item-status";
      badge.dataset.ok = String(ok);
      badge.textContent = `${label} · ${status}`;
      statuses.append(badge);
    });
    header.append(title, statuses);
    const solve = document.createElement("p");
    solve.textContent = `독립 풀이: ${item.solve_summary}`;
    const answer = document.createElement("p");
    answer.textContent = `검산 답: ${item.final_answer}`;
    const conclusion = document.createElement("p");
    conclusion.textContent = item.conclusion;
    card.append(header, solve, answer, conclusion);
    card.append(pdfReviewItemDetail("독립 풀이 단계", item.solve_steps, (value) => (
      `${value.ordinal}. ${value.status} · ${value.claim_summary} — ${value.verification_summary}`
    )));
    card.append(pdfReviewItemDetail("단위 검증", item.unit_checks, (value) => (
      `${value.quantity} · ${value.status} · ${value.conclusion}`
    )));
    if (item.choice_checks.length > 0) {
      card.append(pdfReviewItemDetail("선지 검증", item.choice_checks, (value) => (
        `${value.ordinal}. ${value.choice_key} · ${value.verdict} · ${value.rationale}`
      )));
    }
    card.append(pdfReviewItemDetail("해설 단계 검증", item.explanation_steps, (value) => (
      `${value.ordinal}. ${value.status} · ${value.claim_summary} — ${value.verification_summary}`
    )));
    const actions = document.createElement("div");
    actions.className = "pdf-review-item-actions";
    appendPdfReviewAnchorButton(actions, item.question_anchors?.[0], "문제지");
    appendPdfReviewAnchorButton(actions, item.solution_anchors?.[0], "해설지");
    card.append(actions);
    itemList.append(card);
  });
}

function renderPdfDocumentReviewDetail() {
  const review = state.pdfDocumentReviewSelected;
  if (!review) return;
  const status = pdfReviewState(review.state);
  setStatus($("#pdf-review-state"), status.tone, status.icon, status.label);
  const activeDocument = pairedReviewDocument(review);
  $("#pdf-review-document-name").textContent = activeDocument?.original_filename || review.original_filename;
  const roleTabs = $("#pdf-review-role-tabs");
  roleTabs.hidden = !isPairedDocumentReview(review);
  $$('[data-document-role]').forEach((button) => {
    button.classList.toggle("selected", button.dataset.documentRole === state.pdfDocumentReviewRole);
  });
  const summary = $("#pdf-review-summary");
  const findingsRoot = $("#pdf-review-findings");
  summary.replaceChildren();
  findingsRoot.replaceChildren();
  renderPairedDocumentReviewExhaustive(review);
  renderPairedDocumentReviewCrossChecks(review);
  if (review.state === "COMPLETED" && review.result) {
    const heading = document.createElement("h3");
    heading.textContent = `검토 요약 · 지적 ${review.result.findings.length}건`;
    const text = document.createElement("p");
    text.textContent = review.result.summary;
    summary.append(heading, text);
    review.result.findings.forEach((finding) => {
      const row = document.createElement("div");
      row.className = "pdf-review-finding-row";
      const eligible = state.pdfDocumentReviewCorrectionEligibility?.eligible_finding_ids?.includes(finding.finding_id) === true;
      if (eligible) {
        const correctionLabel = document.createElement("label");
        correctionLabel.className = "pdf-review-correction-choice";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = state.pdfDocumentReviewCorrectionFindingIds.has(finding.finding_id);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) state.pdfDocumentReviewCorrectionFindingIds.add(finding.finding_id);
          else state.pdfDocumentReviewCorrectionFindingIds.delete(finding.finding_id);
          state.pdfDocumentReviewCorrection = null;
          state.pdfDocumentReviewPendingCorrection = null;
          renderDocumentReviewCorrection();
        });
        correctionLabel.append(checkbox, document.createTextNode("교정본에 적용"));
        row.append(correctionLabel);
      }
      const button = document.createElement("button");
      button.type = "button";
      button.className = `pdf-review-finding${finding.finding_id === state.pdfDocumentReviewFindingId ? " selected" : ""}`;
      button.dataset.findingId = finding.finding_id;
      const head = document.createElement("span");
      head.className = "pdf-review-finding-head";
      const title = document.createElement("strong");
      title.textContent = `${finding.ordinal}. ${finding.title}`;
      const severity = document.createElement("span");
      severity.className = `pdf-review-severity severity-${finding.severity.toLowerCase()}`;
      severity.textContent = finding.severity;
      head.append(title, severity);
      const description = document.createElement("p");
      description.textContent = finding.description;
      const quote = document.createElement("p");
      quote.className = "pdf-review-quote";
      quote.textContent = finding.anchors.find((anchor) => anchor.quote)?.quote || "표시된 영역을 확인하세요.";
      const recommendation = document.createElement("p");
      recommendation.className = "pdf-review-recommendation";
      recommendation.textContent = `권고: ${finding.recommendation.instruction}`;
      button.append(head, description, quote, recommendation);
      button.addEventListener("click", () => selectPdfReviewFinding(finding.finding_id));
      row.append(button);
      findingsRoot.append(row);
    });
  } else {
    const message = document.createElement("p");
    message.className = "empty-state";
    message.textContent = review.state === "FAILED"
      ? `검토를 완료하지 못했습니다. 기술 코드: ${review.failure_code}`
      : "문서를 검토하고 있습니다. 완료되면 위치가 표시된 검토사항을 확인할 수 있습니다.";
    summary.append(message);
  }
  const inspectorValues = [
    review.workflow_id,
    isPairedDocumentReview(review)
      ? review.documents.map((value) => `${value.role}: ${value.document_revision_id}`).join(" · ")
      : review.document_revision_id,
    review.result_artifact?.sha256 || "결과 생성 전",
  ];
  $$("#pdf-review-inspector dd").forEach((element, index) => { element.textContent = inspectorValues[index]; });
  renderPdfDocumentReviewList();
  renderPdfDocumentReviewPage();
  renderDocumentReviewCorrection();
  renderDocumentReviewAnnotation();
}

async function selectPdfDocumentReview(workflowId) {
  stopPdfDocumentReviewPolling();
  state.pdfDocumentReviewSelectedId = workflowId;
  state.pdfDocumentReviewFindingId = null;
  state.pdfDocumentReviewRole = "QUESTION";
  state.pdfDocumentReviewCorrectionEligibility = null;
  state.pdfDocumentReviewCorrectionFindingIds = new Set();
  state.pdfDocumentReviewCorrection = null;
  state.pdfDocumentReviewPendingCorrection = null;
  state.pdfDocumentReviewAnnotation = null;
  state.pdfDocumentReviewPendingAnnotation = null;
  const requestSequence = ++state.pdfDocumentReviewRequestSequence;
  try {
    const review = await api(`/pdf-document-reviews/${encodeURIComponent(workflowId)}`);
    if (requestSequence !== state.pdfDocumentReviewRequestSequence || state.pdfDocumentReviewSelectedId !== workflowId) return;
    state.pdfDocumentReviewSelected = review;
    state.pdfDocumentReviewPage = 1;
    renderPdfDocumentReviewDetail();
    if (review.state === "COMPLETED" && !isPairedDocumentReview(review)) {
      try {
        const eligibility = await api(`/pdf-document-reviews/${encodeURIComponent(workflowId)}/corrections/eligibility`);
        if (requestSequence !== state.pdfDocumentReviewRequestSequence || state.pdfDocumentReviewSelectedId !== workflowId) return;
        state.pdfDocumentReviewCorrectionEligibility = eligibility;
        state.pdfDocumentReviewCorrectionFindingIds = new Set(eligibility.eligible_finding_ids || []);
        renderPdfDocumentReviewDetail();
      } catch (failure) {
        if (requestSequence !== state.pdfDocumentReviewRequestSequence || state.pdfDocumentReviewSelectedId !== workflowId) return;
        showMessage(
          $("#pdf-review-form-message"),
          `검토 결과는 표시했지만 HWPX 교정 기능을 확인하지 못했습니다: ${failure.message}`,
          "error",
        );
      }
    }
    if (["SUBMITTED", "REVIEWING"].includes(review.state)) startPdfDocumentReviewPolling();
  } catch (failure) {
    if (requestSequence !== state.pdfDocumentReviewRequestSequence) return;
    showMessage($("#pdf-review-form-message"), `검토 조회 실패: ${failure.message}`, "error");
  }
}

function startPdfDocumentReviewPolling() {
  stopPdfDocumentReviewPolling();
  if (!state.pdfDocumentReviewSelectedId || !$('[data-view="pdf-review"].active')) return;
  state.pdfDocumentReviewPollTimer = window.setTimeout(async () => {
    state.pdfDocumentReviewPollTimer = null;
    if (state.pdfDocumentReviewSelectedId) await selectPdfDocumentReview(state.pdfDocumentReviewSelectedId);
  }, 8000);
}

function stopPdfDocumentReviewPolling() {
  if (state.pdfDocumentReviewPollTimer) window.clearTimeout(state.pdfDocumentReviewPollTimer);
  state.pdfDocumentReviewPollTimer = null;
}

async function uploadPdfDocumentReviewContent(intentId, file, mediaType, idempotencyKey) {
  const response = await fetch(`${API}/pdf-document-reviews/upload-intents/${encodeURIComponent(intentId)}/content`, {
    method: "PUT",
    credentials: "same-origin",
    headers: {
      "Content-Type": mediaType,
      "Idempotency-Key": idempotencyKey,
      "X-CSRF-Token": state.csrf,
    },
    body: file,
  });
  if (response.status === 401) {
    window.location.replace("/studio/login");
    throw new StudioApiError("AUTH_REAUTHENTICATION_REQUIRED");
  }
  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    try {
      const problem = await response.json();
      if (typeof problem.error_code === "string") code = problem.error_code;
    } catch (_) {
      // Keep the bounded status-based fallback.
    }
    throw new StudioApiError(code, response.headers.get("X-Request-ID"));
  }
  return response.json();
}

async function uploadPairedDocumentReviewContent(reviewSetId, role, file, mediaType, idempotencyKey) {
  const response = await fetch(`${API}/pdf-document-reviews/sets/${encodeURIComponent(reviewSetId)}/documents/${role}/content`, {
    method: "PUT",
    credentials: "same-origin",
    headers: {
      "Content-Type": mediaType,
      "Idempotency-Key": idempotencyKey,
      "X-CSRF-Token": state.csrf,
    },
    body: file,
  });
  if (response.status === 401) {
    window.location.replace("/studio/login");
    throw new StudioApiError("AUTH_REAUTHENTICATION_REQUIRED");
  }
  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    try {
      const problem = await response.json();
      if (typeof problem.error_code === "string") code = problem.error_code;
    } catch (_) {
      // Keep the bounded status-based fallback.
    }
    throw new StudioApiError(code, response.headers.get("X-Request-ID"));
  }
  return response.json();
}

function restorePdfDocumentReviewUpload(owner) {
  state.pdfDocumentReviewUploadOwnerSequence += 1;
  state.pdfDocumentReviewUploadSequence += 1;
  state.pdfDocumentReviewUploadBusy = false;
  state.pdfDocumentReviewUploadPollCount = 0;
  state.pdfDocumentReviewUploadRecoveryBlocked = false;
  state.pdfDocumentReviewPendingSubmission = null;
  state.pdfDocumentReviewMutationRequests.clear();
  state.pdfDocumentReviewPendingCorrection = null;
  state.pdfDocumentReviewPendingAnnotation = null;
  window.clearTimeout(state.pdfDocumentReviewUploadPollTimer);
  state.pdfDocumentReviewUploadPollTimer = null;
  if (!owner) return;
  try {
    state.pdfDocumentReviewPendingSubmission = documentReviewPendingStore.read(owner);
  } catch (failure) {
    state.pdfDocumentReviewUploadRecoveryBlocked = true;
    showMessage($("#pdf-review-form-message"), failure.message, "error");
  }
  $("#pdf-review-submit").disabled = state.pdfDocumentReviewUploadRecoveryBlocked;
}

function rememberPdfDocumentReviewUpload(pending) {
  state.pdfDocumentReviewPendingSubmission = documentReviewPendingStore.write(state.operator?.operator_id, pending);
  return state.pdfDocumentReviewPendingSubmission;
}

async function readPdfDocumentReviewUpload(pending) {
  const path = pending.kind === "PAIRED"
    ? pending.reviewSetId && `/pdf-document-reviews/sets/${encodeURIComponent(pending.reviewSetId)}`
    : pending.intentId && `/pdf-document-reviews/upload-intents/${encodeURIComponent(pending.intentId)}`;
  if (!path) return null;
  const value = await api(path);
  if (pending.kind === "PAIRED" ? value.review_set_id !== pending.reviewSetId : value.upload_intent_id !== pending.intentId) {
    throw new StudioApiError("APPLICATION_API_RESPONSE_INVALID");
  }
  return value;
}

function pdfDocumentReviewUploadIsProcessing(value) {
  return ["PROCESSING", "STARTING"].includes(value?.state)
    || value?.documents?.some(document => document.state === "PROCESSING") === true;
}

async function finishPdfDocumentReviewUpload(pending, value) {
  const owner = state.operator?.operator_id;
  const ownerSequence = state.pdfDocumentReviewUploadOwnerSequence;
  if (!/^workflow_[0-9a-f]{32}$/.test(value.workflow_id)) throw new StudioApiError("APPLICATION_API_RESPONSE_INVALID");
  documentReviewPendingStore.clear(state.operator?.operator_id, pending);
  state.pdfDocumentReviewPendingSubmission = null;
  window.clearTimeout(state.pdfDocumentReviewUploadPollTimer);
  state.pdfDocumentReviewUploadPollTimer = null;
  $("#pdf-review-form").reset();
  showMessage($("#pdf-review-form-message"), "자료 검토가 시작되었습니다.", "success");
  await loadPdfDocumentReviews();
  if (owner === state.operator?.operator_id && ownerSequence === state.pdfDocumentReviewUploadOwnerSequence
    && state.currentView === "pdf-review") await selectPdfDocumentReview(value.workflow_id);
}

async function resumePdfDocumentReviewUpload({resetBudget = false} = {}) {
  const pending = state.pdfDocumentReviewPendingSubmission;
  if (!pending || state.pdfDocumentReviewUploadBusy || state.pdfDocumentReviewUploadRecoveryBlocked) return;
  if (resetBudget) state.pdfDocumentReviewUploadPollCount = 0;
  const owner = state.operator?.operator_id;
  const sequence = ++state.pdfDocumentReviewUploadSequence;
  const current = () => sequence === state.pdfDocumentReviewUploadSequence
    && owner === state.operator?.operator_id && state.currentView === "pdf-review"
    && !state.pdfDocumentReviewUploadBusy
    && pending === state.pdfDocumentReviewPendingSubmission;
  window.clearTimeout(state.pdfDocumentReviewUploadPollTimer);
  state.pdfDocumentReviewUploadPollTimer = null;
  try {
    const value = await readPdfDocumentReviewUpload(pending);
    if (!current()) return;
    if (value?.state === "STARTED") return await finishPdfDocumentReviewUpload(pending, value);
    if (pdfDocumentReviewUploadIsProcessing(value)) {
      state.pdfDocumentReviewUploadPollCount += 1;
      if (state.pdfDocumentReviewUploadPollCount < 60) {
        showMessage($("#pdf-review-form-message"), "이전 자료를 서버에서 준비하고 있습니다. 새 검토를 만들지 않고 같은 요청을 확인합니다.");
        state.pdfDocumentReviewUploadPollTimer = window.setTimeout(resumePdfDocumentReviewUpload, 5000);
      } else {
        showMessage($("#pdf-review-form-message"), "서버에서 아직 자료를 준비 중입니다. 원래 요청은 보존했고 자동 확인만 잠시 멈췄습니다. 최근 검토의 새로고침으로 같은 요청을 다시 확인하세요.");
      }
    } else {
      const message = value?.failure_code
        ? `이전 등록 요청을 완료하지 못했습니다. 기록은 보존됩니다. 기술 코드: ${value.failure_code}`
        : "이전 자료 등록 요청이 남아 있습니다. 같은 파일·검토 지시를 선택하고 검토 시작을 누르면 이어서 확인합니다.";
      showMessage($("#pdf-review-form-message"), message, value?.failure_code ? "error" : undefined);
      if (value?.state === "FAILED_FINAL") {
        const close = document.createElement("button");
        close.type = "button";
        close.className = "button quiet";
        close.textContent = "실패 내역을 남기고 새 검토 준비";
        close.addEventListener("click", async () => {
          close.disabled = true;
          try {
            const latest = await readPdfDocumentReviewUpload(pending);
            if (!current()) return;
            if (latest?.state !== "FAILED_FINAL") throw new Error("이전 요청의 상태가 바뀌어 다시 확인해야 합니다.");
            documentReviewPendingStore.clear(owner, pending);
            state.pdfDocumentReviewPendingSubmission = null;
            showMessage($("#pdf-review-form-message"), "이전 실패 이력은 그대로 남겼습니다. 파일과 지시를 확인한 뒤 새 검토를 시작할 수 있습니다.");
          } catch (failure) {
            if (current()) showMessage($("#pdf-review-form-message"), `이전 요청 확인 실패: ${failure.message}`, "error");
          } finally { if (current()) close.disabled = false; }
        });
        $("#pdf-review-form-message").append(close);
      }
    }
  } catch (failure) {
    if (current()) showMessage($("#pdf-review-form-message"), `이전 자료 등록 상태 확인 실패: ${failure.message} 원래 요청은 보존했습니다. 최근 검토의 새로고침으로 다시 확인하세요.`, "error");
  }
}

async function documentReviewSource(file) {
  const lowerName = file.name.toLowerCase();
  if (lowerName.endsWith(".hwpx")) return {original_filename: file.name, source_format: "HWPX", media_type: "application/vnd.hancom.hwpx"};
  if (lowerName.endsWith(".hwp")) {
    const prefix = new Uint8Array(await file.slice(0, 8).arrayBuffer());
    if (prefix[0] === 0x50 && prefix[1] === 0x4b && [[3, 4], [5, 6], [7, 8]].some(([a, b]) => prefix[2] === a && prefix[3] === b)) {
      if (file.name.length + 5 > 240) throw new Error("실제 형식이 HWPX인 문서의 파일명이 너무 깁니다. 파일명을 짧게 바꾼 뒤 다시 선택하세요.");
      return {original_filename: `${file.name}.hwpx`, source_format: "HWPX", media_type: "application/vnd.hancom.hwpx"};
    }
    return {original_filename: file.name, source_format: "HWP", media_type: "application/vnd.hancom.hwp"};
  }
  if (lowerName.endsWith(".pdf")) return {original_filename: file.name, source_format: "PDF", media_type: "application/pdf"};
  return null;
}

async function submitPdfDocumentReview(event) {
  event.preventDefault();
  const form = event.currentTarget;
  if (state.pdfDocumentReviewUploadBusy || state.pdfDocumentReviewUploadRecoveryBlocked) return;
  if (!form.reportValidity()) return;
  const file = form.elements.file.files[0];
  const solutionFile = form.elements.solution_file.files[0] || null;
  const message = $("#pdf-review-form-message");
  if (!file) {
    return showMessage(message, "PDF, HWP 또는 HWPX 파일을 선택하세요.", "error");
  }
  if (
    file.size < 8
    || file.size > 256 * 1024 * 1024
    || (solutionFile && (solutionFile.size < 8 || solutionFile.size > 256 * 1024 * 1024))
  ) {
    return showMessage(message, "문서 파일 크기는 256 MiB 이하여야 합니다.", "error");
  }
  const owner = state.operator?.operator_id;
  const ownerSequence = state.pdfDocumentReviewUploadOwnerSequence;
  const current = () => owner === state.operator?.operator_id
    && ownerSequence === state.pdfDocumentReviewUploadOwnerSequence;
  state.pdfDocumentReviewUploadBusy = true;
  state.pdfDocumentReviewUploadSequence += 1;
  state.pdfDocumentReviewUploadPollCount = 0;
  window.clearTimeout(state.pdfDocumentReviewUploadPollTimer);
  state.pdfDocumentReviewUploadPollTimer = null;
  $("#pdf-review-submit").disabled = true;
  try {
    const source = await documentReviewSource(file);
    const solutionSource = solutionFile ? await documentReviewSource(solutionFile) : null;
    if (!current()) return;
    if (!source || (solutionFile && !solutionSource)) {
      throw new Error("문제지와 해설지는 PDF, HWP 또는 HWPX 파일이어야 합니다.");
    }
    const guidance = form.elements.additional_guidance.value.trim();
    const businessInput = {
      original_filename: source.original_filename,
      source_format: source.source_format,
      media_type: source.media_type,
      content_length: file.size,
      preset_key: form.elements.preset_key.value,
      additional_guidance: guidance || null,
    };
    const pairedBusinessInput = solutionFile ? {
      documents: [
        {
          role: "QUESTION",
          original_filename: source.original_filename,
          source_format: source.source_format,
          media_type: source.media_type,
          content_length: file.size,
        },
        {
          role: "SOLUTION",
          original_filename: solutionSource.original_filename,
          source_format: solutionSource.source_format,
          media_type: solutionSource.media_type,
          content_length: solutionFile.size,
        },
      ],
      preset_key: form.elements.preset_key.value,
      additional_guidance: guidance || null,
      locale: "ko-KR",
    } : null;
    const fingerprint = await documentReviewRequestFingerprint(solutionFile
      ? {
        ...pairedBusinessInput,
        question_last_modified: file.lastModified,
        solution_last_modified: solutionFile.lastModified,
      }
      : {...businessInput, last_modified: file.lastModified});
    if (!current()) return;
    if (state.pdfDocumentReviewPendingSubmission && state.pdfDocumentReviewPendingSubmission.fingerprint !== fingerprint) {
      throw new Error("이전 자료 등록 요청이 남아 있습니다. 같은 파일·검토 지시로 결과를 확인하세요. 새 요청으로 바꾸지 않았습니다.");
    }
    if (!state.pdfDocumentReviewPendingSubmission) {
      rememberPdfDocumentReviewUpload({
        schema_version: "document-review-pending/1.0",
        fingerprint,
        kind: solutionFile ? "PAIRED" : "SINGLE",
        intentKey: `studio:pdf-review:intent:${crypto.randomUUID()}`,
        contentKey: `studio:pdf-review:content:${crypto.randomUUID()}`,
        setKey: `studio:paired-review:set:${crypto.randomUUID()}`,
        questionKey: `studio:paired-review:question:${crypto.randomUUID()}`,
        solutionKey: `studio:paired-review:solution:${crypto.randomUUID()}`,
        intentId: null,
        reviewSetId: null,
      });
    }
    let pending = state.pdfDocumentReviewPendingSubmission;
    const normalized = [[file, source], [solutionFile, solutionSource]].filter(([file, source]) => file && source && file.name !== source.original_filename);
    const normalizationNotice = normalized.map(([file, source]) => `원본 파일명 ${file.name} · 실제 HWPX 등록명 ${source.original_filename}`).join(" / ");
    showMessage(message, `${normalizationNotice ? `${normalizationNotice}. ` : ""}문서를 안전하게 등록하고 같은 검토 요청을 이어서 확인합니다.`);
    let status = await readPdfDocumentReviewUpload(pending);
    if (!current()) return;
    if (status?.state === "STARTED") return await finishPdfDocumentReviewUpload(pending, status);
    if (pdfDocumentReviewUploadIsProcessing(status)) {
      showMessage(message, "이전 자료를 서버에서 준비하고 있습니다. 새 파일 전송 없이 같은 요청을 확인합니다.");
      return;
    }
    if (status?.state === "FAILED_FINAL") throw new Error(`이전 등록 요청이 종료됐습니다. 최근 검토의 새로고침으로 실패 내역을 확인하세요. 기술 코드: ${status.failure_code}`);
    let started;
    if (solutionFile) {
      const reviewSet = status || await api("/pdf-document-reviews/sets", {
        method: "POST",
        mutation: true,
        body: {...pairedBusinessInput, idempotency_key: pending.setKey},
      });
      if (!current()) return;
      pending = rememberPdfDocumentReviewUpload({...pending, reviewSetId: reviewSet.review_set_id});
      if (reviewSet.state === "STARTED") return await finishPdfDocumentReviewUpload(pending, reviewSet);
      if (pdfDocumentReviewUploadIsProcessing(reviewSet)) return;
      if (reviewSet.state === "FAILED_FINAL") throw new Error(`이전 등록 요청이 종료됐습니다. 기술 코드: ${reviewSet.failure_code}`);
      const question = reviewSet.documents.find(document => document.role === "QUESTION");
      if (question?.state !== "COMMITTED") {
        status = await uploadPairedDocumentReviewContent(
          reviewSet.review_set_id,
          "QUESTION",
          file,
          source.media_type,
          pending.questionKey,
        );
        if (!current()) return;
        if (status?.workflow_id) return await finishPdfDocumentReviewUpload(pending, status);
        if (pdfDocumentReviewUploadIsProcessing(status)) return;
      }
      started = await uploadPairedDocumentReviewContent(
        reviewSet.review_set_id,
        "SOLUTION",
        solutionFile,
        solutionSource.media_type,
        pending.solutionKey,
      );
    } else {
      const intent = status || await api("/pdf-document-reviews/upload-intents", {
        method: "POST",
        mutation: true,
        body: {...businessInput, idempotency_key: pending.intentKey},
      });
      if (!current()) return;
      pending = rememberPdfDocumentReviewUpload({...pending, intentId: intent.upload_intent_id});
      if (intent.state === "STARTED") return await finishPdfDocumentReviewUpload(pending, intent);
      if (pdfDocumentReviewUploadIsProcessing(intent)) return;
      if (intent.state === "FAILED_FINAL") throw new Error(`이전 등록 요청이 종료됐습니다. 기술 코드: ${intent.failure_code}`);
      started = await uploadPdfDocumentReviewContent(intent.upload_intent_id, file, source.media_type, pending.contentKey);
    }
    if (!current()) return;
    if (pdfDocumentReviewUploadIsProcessing(started) || !started.workflow_id) return;
    await finishPdfDocumentReviewUpload(pending, started);
  } catch (failure) {
    if (current()) showMessage(message, `자료 검토 시작 결과 확인 실패: ${failure.message} ${state.pdfDocumentReviewPendingSubmission ? "이전 요청은 보존했습니다." : "새 검토 요청은 시작하지 않았습니다."}`, "error");
  } finally {
    if (current()) {
      state.pdfDocumentReviewUploadBusy = false;
      $("#pdf-review-submit").disabled = state.pdfDocumentReviewUploadRecoveryBlocked;
      if (state.pdfDocumentReviewPendingSubmission && state.currentView === "pdf-review") {
        state.pdfDocumentReviewUploadPollTimer = window.setTimeout(resumePdfDocumentReviewUpload, 5000);
      }
    }
  }
}

function documentReviewMutationRequest(fingerprint, prefix) {
  const requests = state.pdfDocumentReviewMutationRequests;
  if (requests.has(fingerprint)) return requests.get(fingerprint);
  if (requests.size >= 32) {
    for (const [key, value] of requests) {
      if (value.result) { requests.delete(key); break; }
    }
  }
  if (requests.size >= 32) throw new Error("확인하지 못한 이전 파일 요청이 많습니다. 처리 결과를 먼저 확인해 주세요.");
  const request = {idempotencyKey: `${prefix}:${crypto.randomUUID()}`, running: false, result: null};
  requests.set(fingerprint, request);
  return request;
}

function documentReviewMutationIsCurrent(review, sequence, owner) {
  return state.operator?.operator_id === owner
    && state.pdfDocumentReviewRequestSequence === sequence
    && state.pdfDocumentReviewSelectedId === review.workflow_id
    && state.pdfDocumentReviewSelected?.workflow_id === review.workflow_id
    && state.currentView === "pdf-review";
}

async function applyDocumentReviewCorrection() {
  const review = state.pdfDocumentReviewSelected;
  const findingIds = Array.from(state.pdfDocumentReviewCorrectionFindingIds).sort();
  if (!review || findingIds.length === 0) return;
  const sequence = state.pdfDocumentReviewRequestSequence;
  const owner = state.operator?.operator_id;
  if (!documentReviewMutationIsCurrent(review, sequence, owner)) return;
  const fingerprint = JSON.stringify({workflow_id: review.workflow_id, finding_ids: findingIds});
  const submit = $("#pdf-review-correction-submit");
  let pending;
  let started = false;
  const current = () => documentReviewMutationIsCurrent(review, sequence, owner)
    && (pending === undefined || state.pdfDocumentReviewPendingCorrection === pending);
  try {
    pending = documentReviewMutationRequest(`correction:${fingerprint}`, "studio:document-review-correction");
    state.pdfDocumentReviewPendingCorrection = pending;
    if (pending.running) return;
    if (pending.result) {
      state.pdfDocumentReviewCorrection = pending.result;
      renderDocumentReviewCorrection();
      return;
    }
    pending.running = true;
    started = true;
    submit.disabled = true;
    showMessage($("#pdf-review-correction-message"), "원본을 보존한 채 새 HWPX 교정본을 만들고 있습니다.");
    const result = await api(`/pdf-document-reviews/${encodeURIComponent(review.workflow_id)}/corrections`, {
      method: "POST",
      mutation: true,
      body: {
        finding_ids: findingIds,
        idempotency_key: pending.idempotencyKey,
      },
    });
    if (result.workflow_id !== review.workflow_id) throw new StudioApiError("APPLICATION_API_RESPONSE_INVALID");
    pending.result = result;
    if (!current()) return;
    state.pdfDocumentReviewCorrection = result;
    renderDocumentReviewCorrection();
  } catch (failure) {
    if (current()) showMessage($("#pdf-review-correction-message"), `HWPX 교정본 생성 실패: ${failure.message}`, "error");
  } finally {
    if (started) pending.running = false;
    if (started && current()) submit.disabled = state.pdfDocumentReviewCorrectionFindingIds.size === 0;
  }
}

async function createDocumentReviewAnnotation() {
  const review = state.pdfDocumentReviewSelected;
  if (!review || review.state !== "COMPLETED") return;
  const sequence = state.pdfDocumentReviewRequestSequence;
  const owner = state.operator?.operator_id;
  if (!documentReviewMutationIsCurrent(review, sequence, owner)) return;
  const submit = $("#pdf-review-annotation-submit");
  let pending;
  let started = false;
  const current = () => documentReviewMutationIsCurrent(review, sequence, owner)
    && (pending === undefined || state.pdfDocumentReviewPendingAnnotation === pending);
  try {
    pending = documentReviewMutationRequest(`annotation:${review.workflow_id}`, "studio:document-review-annotation");
    state.pdfDocumentReviewPendingAnnotation = pending;
    if (pending.running) return;
    if (pending.result) {
      state.pdfDocumentReviewAnnotation = pending.result;
      renderDocumentReviewAnnotation();
      return;
    }
    pending.running = true;
    started = true;
    submit.disabled = true;
    showMessage($("#pdf-review-annotation-message"), "원본을 보존한 채 위치 표시 PDF를 만들고 있습니다.");
    const result = await api(`/pdf-document-reviews/${encodeURIComponent(review.workflow_id)}/annotations`, {
      method: "POST",
      mutation: true,
      body: {
        include_all_findings: true,
        annotation_profile: "NUMBERED_BOXES_WITH_NATIVE_COMMENTS",
        presentation_style: "READABLE_MARGIN_GUIDES_V1",
        idempotency_key: pending.idempotencyKey,
      },
    });
    if (result.workflow_id !== review.workflow_id) throw new StudioApiError("APPLICATION_API_RESPONSE_INVALID");
    pending.result = result;
    if (!current()) return;
    state.pdfDocumentReviewAnnotation = result;
    renderDocumentReviewAnnotation();
  } catch (failure) {
    if (current()) showMessage($("#pdf-review-annotation-message"), `주석 PDF 생성 실패: ${failure.message}`, "error");
  } finally {
    if (started) pending.running = false;
    if (started && current()) submit.disabled = false;
  }
}

function installPdfDocumentReview() {
  $("#pdf-review-form").addEventListener("submit", submitPdfDocumentReview);
  $("#pdf-review-refresh").addEventListener("click", () => {
    loadPdfDocumentReviews();
    resumePdfDocumentReviewUpload({resetBudget: true});
  });
  $("#pdf-review-more").addEventListener("click", () => loadPdfDocumentReviews(true));
  $("#pdf-review-page-prev").addEventListener("click", () => {
    if (state.pdfDocumentReviewPage > 1) state.pdfDocumentReviewPage -= 1;
    renderPdfDocumentReviewPage();
  });
  $("#pdf-review-page-next").addEventListener("click", () => {
    const review = state.pdfDocumentReviewSelected;
    const pageCount = pairedReviewDocument(review)?.page_count || review?.page_count || 0;
    if (review && state.pdfDocumentReviewPage < pageCount) state.pdfDocumentReviewPage += 1;
    renderPdfDocumentReviewPage();
  });
  $$('[data-document-role]').forEach((button) => {
    button.addEventListener("click", () => {
      state.pdfDocumentReviewRole = button.dataset.documentRole;
      state.pdfDocumentReviewPage = 1;
      state.pdfDocumentReviewFindingId = null;
      renderPdfDocumentReviewDetail();
    });
  });
  $("#pdf-review-correction-submit").addEventListener("click", applyDocumentReviewCorrection);
  $("#pdf-review-annotation-submit").addEventListener("click", createDocumentReviewAnnotation);
}

async function logout() {
  state.adminSettingsRequestSequence += 1;
  presetEditor.reset();
  chatModelEditor.reset();
  modelCatalogObservation.reset();
  generalChat.setOwner(null);
  kakaoArchive.setOwner(null);
  itemDb.setOwner(null);
  knowledgeMap.setOwner(null);
  materialLearning.setOwner(null);
  contentPlanning.setOwner(null);
  restorePdfDocumentReviewUpload(null);
  try { await api("/logout", {method: "POST", mutation: true, body: {}}); } finally { window.location.replace("/studio/login"); }
}

async function boot() {
  installGuideMode();
  const initialNavigationVersion = state.navigationVersion;
  const initialRoute = studioRouteFromLocation(window.location);
  await loadPresentationVocabulary();
  syncUiMode("dashboard");
  installNavigation();
  installPermissionRequirements(document);
  installRequestDraft();
  installWorkflow();
  installItemPreview();
  itemDb.install();
  knowledgeMap.install();
  materialLearning.install();
  contentPlanning.install();
  installStructuredImport();
  installHwpx();
  installControlPlane();
  installAccountManagement();
  installAssessmentLearning();
  installKnowledgeQuality();
  installExplorer();
  installCustomerSupport();
  generalChat.install();
  kakaoArchive.install();
  installEducationalQualityReview();
  installPdfDocumentReview();
  $("#logout").addEventListener("click", logout);
  $("#mobile-logout").addEventListener("click", logout);
  $("#workbench-refresh").addEventListener("click", loadStudioWorkbench);
  await initializeSession();
  if (state.operator.password_change_required) {
    showView("account", {replace: true});
    showMessage($("#account-message"), "계속하려면 임시 비밀번호를 새 비밀번호로 변경하세요.");
    return;
  }
  await loadCurriculumOutline();
  await Promise.all([loadHealth(), loadHwpx(), loadRecentHwpxBuilds(), loadRecentItems()]);
  // Initial background reads must not replace a route the user already chose.
  if (state.navigationVersion === initialNavigationVersion) {
    await restoreStudioRoute(initialRoute);
  } else if (ADMIN_VIEW_NAMES.has(state.currentView) && !hasAdminRole()) {
    showView("dashboard", {replace: true});
  }
}

boot().catch(() => window.location.replace("/studio/login"));
