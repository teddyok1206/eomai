// Presentation only: original messages, revisions and source authority belong to Catalog.
import {createKakaoStudents} from "./kakao-students.js";
import {createKakaoRoster} from "./kakao-roster.js";
import {createKakaoRooms} from "./kakao-rooms.js";
import {createKakaoRoomCollection} from "./kakao-room-collection.js";
import {createKakaoPeriodicRecovery} from "./kakao-periodic-recovery.js";
import {createKakaoManual} from "./kakao-manual.js";
import {createKakaoSupervisedRoom} from "./kakao-supervised-room.js";
import {createKakaoCaptures} from "./kakao-captures.js";
import {createKakaoPublications} from "./kakao-publications.js";
import {createKakaoQuestionComposer} from "./kakao-question-composer.js";
import {createKakaoQuestionCandidates, photoReviewNotices} from "./kakao-question-candidates.js";
import {createKakaoReports} from "./kakao-reports.js";
const BASE = "/kakao-archive";
const ID = /^[a-z][a-z0-9_]{1,48}_[a-f0-9]{32}$/;
const TERMINAL_RUNS = new Set(["COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "PAUSED", "AUTH_REQUIRED"]);
const ACTIVE_RUNS = new Set(["QUEUED", "INVENTORY", "COLLECTING", "RECONCILING"]);
const MAX_PAGE = 100;
const BINDING_ID = /^kakaobinding_[a-f0-9]{32}$/;
const POLICY_ID = /^kakaopolicyrev_[a-f0-9]{32}$/;
const WORK_AREAS = [["collection", "대화 수집"], ["questions", "질문 검토"], ["reports", "보고서 초안"], ["pdf", "학생별 PDF"]];
const DENIED_RESOURCE_CODES = new Set(["PERMISSION_DENIED", "KAKAO_ARCHIVE_PERMISSION_DENIED", "HTTP_403", "HTTP_404", "HTTP_410",
  "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND", "KAKAO_ARCHIVE_RESOURCE_STALE", "API_PRECONDITION_FAILED"]);

function bootstrapBinding(value) {
  const revision = value?.policy_revision, policy = revision?.policy;
  if (value?.schema_version !== "kakao-source-binding/1.0" || !BINDING_ID.test(value.source_binding_id || "") ||
      !["DRAFT", "RETIRED"].includes(value.state) || value.capability_state !== "NOT_VERIFIED" || value.schedule_enabled !== false ||
      typeof value.display_name !== "string" || !value.display_name.trim() || [...value.display_name].length > 128 ||
      !Number.isInteger(value.resource_version) || value.resource_version < 1 || value.resource_version > 2147483647 ||
      revision?.source_binding_id !== value.source_binding_id || !POLICY_ID.test(revision?.policy_revision_id || "") ||
      !Number.isInteger(policy?.interval_minutes) || policy.interval_minutes < 60 || policy.interval_minutes > 10080 ||
      policy.include_images !== true || !["unknown", "Asia/Seoul"].includes(policy.source_timezone) || policy.question_rule_version !== "turn_v1") {
    throw new Error("채널 연결 준비 정보를 확인하지 못했습니다.");
  }
  return value;
}

function identifier(value) {
  if (typeof value !== "string" || !ID.test(value)) throw new Error("자료의 연결 정보를 확인하지 못했습니다.");
  return encodeURIComponent(value);
}

function pageValues(value) {
  if (!value || !Array.isArray(value.items) || value.items.length > MAX_PAGE ||
      !(value.next_cursor === null || (typeof value.next_cursor === "string" && value.next_cursor.length <= 2048))) {
    throw new Error("목록의 형식을 확인하지 못했습니다.");
  }
  return value;
}

function date(value) {
  const parsed = value ? new Date(value) : null;
  return parsed && Number.isFinite(parsed.getTime())
    ? parsed.toLocaleString("ko-KR", {timeZone: "Asia/Seoul", dateStyle: "medium", timeStyle: "short"})
    : "시각 확인 필요";
}

export function createKakaoArchive({document, api, setStateStatus, explainError = () => "잠시 후 다시 확인해 주세요.",
  container = null, pollMilliseconds = 8000, schedule = setTimeout, unschedule = clearTimeout}) {
  let root = container, owner = null, active = false, installed = false;
  let generation = 0, listGeneration = 0, questionListGeneration = 0, detailGeneration = 0, runGeneration = 0, timer = null;
  let permissions = new Set(), roles = new Set(), binding = null, run = null, currentRoom = null;
  let collectionIntent = null, collectionPending = false, bindingRows = new Map();
  let bindingIntent = null, bindingPending = false;
  let selectedArea = "collection", openedQuestion = null, rosterRequested = false;
  const questionRows = new Map(), questionButtons = new Map(), areas = new Map();
  const nodes = {};
  const students = createKakaoStudents({document, api, explainError});
  const roster = createKakaoRoster({document, api, explainError});
  const reports = createKakaoReports({document, api, explainError, schedule, unschedule, pollMilliseconds,
    onOpenQuestion: async saved => {
      const token = generation;
      if (!live(token) || !readReady() || saved.source_binding_id !== binding.source_binding_id) return;
      showArea("questions", true);
      if (currentRoom && currentRoom !== saved.room_id) await rooms.select(saved.room_id);
      if (!live(token)) return;
      void loadQuestions(token).catch(error => { if (live(token)) message(explainError(error), true); });
      await openQuestion(saved.question_id, saved.question_revision_id, true, saved.room_id);
    }});
  const supervised = createKakaoSupervisedRoom({document, api, explainError, schedule, unschedule,
    onReceived: () => captures.refresh(), onBindingStale: refreshSupervisedBinding});
  const periodic = createKakaoPeriodicRecovery({document, api, explainError});
  const manual = createKakaoManual({document, api, explainError, schedule, unschedule, onViewerChange: lease => {
    supervised.setLease(lease); roomCollection.setViewing(Boolean(lease));
  }, onConnectionChange: periodic.setManualOpen});
  const publications = createKakaoPublications({document, api, explainError, setStateStatus, schedule, unschedule,
    onSelectionChange: count => {
      nodes.pdfCount.textContent = count ? `질문 ${count}개` : "";
      nodes.pdfCount.hidden = !count;
    }});
  const composer = createKakaoQuestionComposer({document, api, explainError,
    captureView: () => ({generation, detailGeneration, currentRoom}), onSaved: async (result, view) => {
    const unchanged = () => view.generation === generation && view.detailGeneration === detailGeneration && view.currentRoom === currentRoom;
    if (!active || !readReady() || binding?.source_binding_id !== result.source_binding_id || (currentRoom && currentRoom !== result.room_id)) return false;
    if (!unchanged()) return false;
    const token = generation;
    await loadQuestions(token);
    if (!live(token) || !unchanged() || binding?.source_binding_id !== result.source_binding_id || (currentRoom && currentRoom !== result.room_id)) return false;
    return await openQuestion(result.outputs[0].question_id, result.outputs[0].question_revision_id) === true;
  }});
  const candidates = createKakaoQuestionCandidates({document, api, explainError,
    onOpen: reference => openQuestion(reference.question_id, reference.question_revision_id, true),
    onSaved: async question => {
      const token = generation, room = currentRoom;
      if (!live(token) || question.source_binding_id !== binding?.source_binding_id || question.room_id !== room) return false;
      await loadQuestions(token);
      if (!live(token) || currentRoom !== room || question.source_binding_id !== binding?.source_binding_id) return false;
      return await openQuestion(question.question_id, question.question_revision_id) === true;
    }});
  const roomCollection = createKakaoRoomCollection({document, api, explainError, schedule, unschedule, pollMilliseconds});
  const rooms = createKakaoRooms({document, api, explainError, onClear: () => {
    roomCollection.setScope(null, null, null, false); supervised.setRoom(null, null, false); captures.setRoom(null);
  }, onSelect: row => {
    if (!active || !readReady() || row.source_binding_id !== binding?.source_binding_id) return;
    roomCollection.setScope(owner, binding, row, mayManage());
    supervised.setRoom(binding, row, mayManage());
    captures.setRoom(row);
    const token = generation; currentRoom = row.room_id; clearDetails(); questionRows.clear(); questionButtons.clear(); candidates.setRoom(row);
    nodes.questionScope.textContent = row.display_name;
    nodes.questionFeedback.textContent = "";
    empty(nodes.questions, "이 대화방의 질문을 불러오고 있습니다.");
    void loadQuestions(token).catch(error => { if (live(token)) message(explainError(error), true); });
  }});
  const captures = createKakaoCaptures({document, api, explainError, onReceivedSources: supervised.setRetainedPhotos, onConfirmed: async (row, key) => {
    const token = generation;
    if (!live(token) || row.source_binding_id !== binding?.source_binding_id) return;
    periodic.confirmRoom(row.source_binding_id, key);
    await rooms.refresh();
    if (live(token) && row.source_binding_id === binding?.source_binding_id) await rooms.select(row.room_id);
  }});

  function node(tag, text, className = "") {
    const result = document.createElement(tag);
    if (text !== undefined) result.textContent = text;
    if (className) result.className = className;
    return result;
  }
  function button(text, callback, className = "button quiet") {
    const result = node("button", text, className); result.type = "button";
    result.addEventListener("click", callback); return result;
  }
  function message(text, error = false) {
    nodes.message.textContent = text;
    nodes.message.className = `form-message${error ? " error" : ""}`;
  }
  function status(value, domain = "kakao_archive") {
    const badge = node("span", "상태 확인 필요", "status-badge");
    if (setStateStatus) setStateStatus(badge, domain, value);
    else badge.dataset.rawState = value;
    return badge;
  }
  function allowed(key) { return permissions.has(`kakao_archive:${key}`); }
  function rosterVisible() { return allowed("qa") && (!allowed("read") || rosterRequested); }
  function syncReportView() {
    const canRead = readReady();
    reports.setContext(owner, canRead ? binding.source_binding_id : null, Boolean(canRead && allowed("edit")));
    reports.setVisible(Boolean(active && canRead && selectedArea === "reports" && !rosterVisible()));
  }
  function syncMode() {
    if (!installed) return;
    const showingRoster = rosterVisible();
    nodes.archiveWorkspace.hidden = !allowed("read") || showingRoster;
    nodes.refresh.hidden = nodes.archiveWorkspace.hidden;
    nodes.roster.hidden = !showingRoster;
    nodes.rosterToggle.hidden = !allowed("read") || !allowed("qa");
    nodes.rosterToggle.textContent = showingRoster ? "대화·질문 보관으로" : "학생 관리";
    if (active && showingRoster) void roster.open();
    else roster.close({clear: !allowed("qa")});
    syncReportView();
  }
  function mayManage() { return owner !== null && roles.has("ADMIN") && allowed("collect"); }
  // Capture/export controls still require verified capabilities; accepted question
  // history uses its separate current-authorized read path below.
  function archiveReady() { return binding?.capability_state === "VERIFIED" && binding?.state === "ACTIVE" && binding?.allowed_actions?.includes("READ_ARCHIVE"); }
  // Existing accepted content has its own current authorization. A channel which
  // cannot currently collect may still have readable history; backend ACLs decide.
  function readReady() { return allowed("read") && binding && ["DRAFT", "ACTIVE"].includes(binding.state); }
  function live(token) { return active && owner !== null && token === generation; }
  function stopTimer() { if (timer !== null) unschedule(timer); timer = null; }
  function clearDetails() {
    detailGeneration++;
    markQuestion(null);
    nodes.detail.replaceChildren(node("p", "질문을 선택하면 원문과 사진을 확인할 수 있습니다.", "empty-state"));
  }
  function clearSelection() {
    binding = null; run = null; currentRoom = null; runGeneration++; questionListGeneration++;
    periodic.setScope(null, null, false);
    void rooms.setBinding(null); questionRows.clear(); questionButtons.clear();
    void manual.setBinding(null);
    captures.setBinding(null);
    void publications.setBinding(null);
    composer.setBinding(null);
    candidates.setBinding(null);
    syncReportView();
    nodes.workflow.hidden = true;
    nodes.connection.replaceChildren(); nodes.bindingRetirement.replaceChildren(); nodes.bindingTechnical.replaceChildren();
    nodes.collectionAction.replaceChildren(); nodes.run.replaceChildren();
    nodes.questionScope.textContent = "채널 전체"; nodes.questionFeedback.textContent = "";
    nodes.questions.replaceChildren();
    clearDetails(); stopTimer();
  }
  function clearPrivateView() {
    clearSelection(); bindingRows.clear(); renderBindingOptions();
    nodes.bindingName.value = bindingIntent?.kind === "CREATE" && !bindingIntent.receipt ? bindingIntent.body.display_name : "";
    syncBootstrapControls();
    message(owner ? "연결을 선택해 주세요." : "로그인 후 학생 질문을 열어 주세요.");
  }
  function technicalDetails(entries) {
    const details = node("details", undefined, "kakao-technical");
    details.append(node("summary", "기술 정보"));
    const list = node("dl");
    for (const [label, value] of entries) {
      if (value) list.append(node("dt", label), node("dd", String(value)));
    }
    details.append(list); return details;
  }
  function empty(target, text) { target.replaceChildren(node("p", text, "empty-state")); }

  // These are views over the same mounted controllers, not collection or review states.
  function showArea(name, moveFocus = false) {
    selectedArea = name;
    for (const [key, {tab, panel}] of areas) {
      const selected = key === name;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panel.hidden = !selected;
    }
    syncReportView();
    if (moveFocus) areas.get(name).tab.focus();
  }

  function installWorkAreas() {
    nodes.workflow = node("div", undefined, "kakao-workflow"); nodes.workflow.hidden = true;
    const tabs = node("div", undefined, "kakao-tabs");
    tabs.setAttribute("role", "tablist"); tabs.setAttribute("aria-label", "KakaoTalk 작업");
    for (const [index, [key, title]] of WORK_AREAS.entries()) {
      const tab = button(title, () => showArea(key), "kakao-tab");
      tab.id = `kakao-${key}-tab`; tab.setAttribute("role", "tab");
      tab.dataset.guideKey = `kakao:${key}`;
      const panel = node("div", undefined, "kakao-tab-panel");
      panel.id = `kakao-${key}-panel`; panel.setAttribute("role", "tabpanel"); panel.setAttribute("aria-labelledby", tab.id);
      tab.setAttribute("aria-controls", panel.id);
      tab.addEventListener("keydown", event => {
        const last = WORK_AREAS.length - 1;
        const next = ({ArrowLeft: index ? index - 1 : last, ArrowRight: index === last ? 0 : index + 1, Home: 0, End: last})[event.key];
        if (!Number.isInteger(next)) return;
        event.preventDefault(); showArea(WORK_AREAS[next][0], true);
      });
      areas.set(key, {tab, panel}); tabs.append(tab);
    }
    nodes.pdfCount = node("span", undefined, "kakao-tab-count");
    nodes.pdfCount.id = "kakao-pdf-selection-count"; nodes.pdfCount.hidden = true;
    const pdfTab = areas.get("pdf").tab;
    pdfTab.setAttribute("aria-label", "학생별 PDF"); pdfTab.setAttribute("aria-describedby", nodes.pdfCount.id);
    pdfTab.append(nodes.pdfCount);
    nodes.workflow.append(tabs, ...[...areas.values()].map(({panel}) => panel));
    showArea(selectedArea);
  }

  function workPanel(title, className) {
    const section = node("section", undefined, `panel kakao-panel ${className}`);
    const heading = node("h2", title); heading.id = `${className}-title`; heading.tabIndex = -1;
    section.setAttribute("aria-labelledby", heading.id); section.append(heading);
    return {section, heading};
  }

  function install() {
    if (installed) return;
    root ||= document.querySelector("#kakao-archive-root");
    if (!root) throw new Error("학생 질문 화면이 준비되지 않았습니다.");
    installed = true; root.classList.add("kakao-archive");
    const toolbar = node("div", undefined, "kakao-toolbar");
    nodes.refresh = button("새로고침", () => void Promise.all([refresh(), students.refresh()]));
    nodes.refresh.dataset.guideKey = "kakao:refresh";
    const heading = node("h1", "KakaoTalk"); heading.id = "kakao-archive-title";
    const actions = node("div", undefined, "kakao-toolbar-actions");
    nodes.rosterToggle = button("학생 관리", () => {
      rosterRequested = !rosterRequested; syncMode();
      if (!rosterVisible() && allowed("read")) void refresh();
    });
    actions.append(nodes.rosterToggle, nodes.refresh); toolbar.append(heading, actions);
    nodes.message = node("p", "로그인 후 학생 질문을 열어 주세요.", "form-message");
    nodes.message.id = "kakao-channel-status";
    nodes.message.setAttribute("role", "status"); nodes.message.setAttribute("aria-live", "polite");
    nodes.bootstrap = node("form", undefined, "kakao-bootstrap");
    nodes.bootstrap.setAttribute("aria-label", "채널 연결 준비");
    const nameLabel = node("label", "채널 이름");
    nodes.bindingName = node("input"); nodes.bindingName.type = "text"; nodes.bindingName.maxLength = 256;
    nodes.bindingName.required = true; nodes.bindingName.autocomplete = "off"; nameLabel.append(nodes.bindingName);
    nodes.createBinding = node("button", "연결 준비 저장", "button secondary"); nodes.createBinding.type = "submit";
    nodes.bootstrap.append(nameLabel, nodes.createBinding,
      node("p", "채널 이름만 저장합니다. 로그인이나 대화 수집은 별도로 시작합니다.", "muted-label"));
    nodes.bootstrap.addEventListener("submit", event => { event.preventDefault(); void createBinding(); });
    nodes.bindingRecovery = node("div", undefined, "kakao-binding-recovery");
    const bindingLabel = node("label", "카카오 채널", "kakao-binding");
    nodes.bindings = node("select"); nodes.bindings.setAttribute("aria-label", "카카오 채널");
    nodes.bindings.dataset.guideKey = "kakao:channel";
    nodes.bindings.addEventListener("change", () => void selectBinding(nodes.bindings.value));
    bindingLabel.append(nodes.bindings);
    nodes.retiredBindings = node("details", undefined, "kakao-binding-history");
    nodes.retiredBindings.hidden = true;
    nodes.retiredBindingList = node("ul");
    nodes.retiredBindings.append(node("summary", "해제한 연결 이력"), nodes.retiredBindingList);
    nodes.connection = node("div", undefined, "kakao-connection");
    nodes.bindingRetirement = node("div", undefined, "kakao-binding-retirement");
    nodes.bindingTechnical = node("div");
    nodes.bindingSettings = node("details", undefined, "kakao-settings");
    const bindingSummary = node("summary", "연결 관리"); bindingSummary.id = "kakao-binding-settings";
    bindingSummary.dataset.guideKey = "kakao:channel";
    nodes.bindingSettings.append(bindingSummary, nodes.bootstrap, nodes.bindingRetirement, nodes.retiredBindings, nodes.bindingTechnical);
    nodes.students = node("section"); students.install(nodes.students);
    nodes.studentSettings = node("details", undefined, "kakao-settings");
    const studentSummary = node("summary", "기존 학생 이름·상태"); studentSummary.id = "kakao-student-settings";
    studentSummary.dataset.guideKey = "kakao:students";
    nodes.studentSettings.append(studentSummary, nodes.students);
    const context = node("section", undefined, "panel kakao-context"); context.setAttribute("aria-label", "채널 선택과 관리");
    const contextBar = node("div", undefined, "kakao-context-bar"), management = node("div", undefined, "kakao-management");
    management.append(nodes.bindingSettings, nodes.studentSettings);
    contextBar.append(bindingLabel, nodes.connection, management);
    context.append(contextBar, nodes.message, nodes.bindingRecovery);

    installWorkAreas();
    const collection = areas.get("collection").panel;
    nodes.collectionAction = node("div", undefined, "kakao-collection-action");
    nodes.run = node("section", undefined, "panel kakao-panel kakao-run"); nodes.run.setAttribute("aria-label", "수집 진행");
    nodes.manual = node("section", undefined, "panel kakao-panel");
    const windowControls = node("div"); supervised.install(windowControls); manual.install(nodes.manual, windowControls);
    const periodicPanel = node("section", undefined, "panel kakao-panel"); periodic.install(periodicPanel);
    nodes.captures = node("section", undefined, "panel kakao-panel"); captures.install(nodes.captures);
    const roomPanel = workPanel("대화방", "kakao-rooms");
    nodes.rooms = node("div"); nodes.rooms.dataset.kakao = "rooms";
    rooms.install(nodes.rooms);
    nodes.selectedRoomCollection = node("section", undefined, "kakao-run"); roomCollection.install(nodes.selectedRoomCollection);
    roomPanel.section.append(nodes.rooms, nodes.selectedRoomCollection);
    const collectionGrid = node("div", undefined, "kakao-collection-grid");
    collectionGrid.append(roomPanel.section, nodes.captures);
    collection.append(nodes.manual, nodes.collectionAction, nodes.run, periodicPanel, collectionGrid);

    const questions = areas.get("questions").panel;
    const scope = node("div", undefined, "kakao-question-context");
    nodes.questionScope = node("strong", "채널 전체");
    const roomContext = node("p", "보기 범위: ", "muted-label"); roomContext.append(nodes.questionScope);
    scope.append(roomContext, button("대화방 선택", () => { showArea("collection"); roomPanel.heading.focus(); }));
    nodes.questionFeedback = node("p", undefined, "form-message kakao-question-feedback"); nodes.questionFeedback.setAttribute("role", "status");
    const questionList = workPanel("질문 목록", "kakao-questions"), detail = workPanel("질문 원문", "kakao-detail");
    nodes.questions = node("div"); nodes.questions.dataset.kakao = "questions"; questionList.section.append(nodes.questions);
    nodes.detail = node("div"); nodes.detail.dataset.kakao = "detail"; detail.section.append(nodes.detail); nodes.detailHeading = detail.heading;
    const work = node("div", undefined, "kakao-workspace"); work.append(questionList.section, detail.section);
    nodes.composer = node("section", undefined, "panel kakao-panel kakao-question-composer"); composer.install(nodes.composer);
    nodes.candidates = node("section", undefined, "panel kakao-panel kakao-question-candidates"); candidates.install(nodes.candidates);
    questions.append(scope, nodes.questionFeedback, work, nodes.composer, nodes.candidates);

    reports.install(areas.get("reports").panel);
    const pdf = areas.get("pdf").panel;
    publications.install(pdf);
    nodes.archiveWorkspace = node("div");
    nodes.archiveWorkspace.append(context, nodes.workflow);
    nodes.roster = node("section", undefined, "panel kakao-panel kakao-roster");
    roster.install(nodes.roster);
    root.replaceChildren(toolbar, nodes.archiveWorkspace, nodes.roster);
    clearDetails(); syncBootstrapControls(); syncMode();
  }

  function syncBootstrapControls() {
    if (!installed) return;
    nodes.bootstrap.hidden = !mayManage();
    nodes.bindingSettings.hidden = !mayManage() && !binding && nodes.retiredBindings.hidden;
    nodes.studentSettings.hidden = !owner || !allowed("read");
    nodes.bindingName.disabled = bindingPending || (bindingIntent?.kind === "CREATE" && !bindingIntent.receipt);
    nodes.createBinding.disabled = !mayManage() || bindingPending || (bindingIntent?.kind === "RETIRE" && !bindingIntent.receipt);
    nodes.createBinding.textContent = bindingIntent?.kind === "CREATE" && !bindingIntent.receipt ? "같은 준비 요청 확인" : "연결 준비 저장";
    const retire = nodes.bindingRetirement.querySelector('[data-kakao="retire"]');
    if (retire) retire.disabled = !mayManage() || bindingPending || binding?.state !== "DRAFT";
    nodes.bindingRecovery.replaceChildren();
    const intent = bindingIntent;
    if (active && mayManage() && intent?.kind === "RETIRE" && !intent.receipt) {
      const retry = button("같은 해제 요청 확인", () => {
        if (active && mayManage() && !bindingPending && bindingIntent === intent) void mutateBinding(intent.kind, intent.path, intent.body, intent.etag);
      });
      retry.disabled = bindingPending;
      nodes.bindingRecovery.append(node("p", "앞선 해제 요청의 처리 여부를 같은 요청으로 확인합니다.", "form-message"), retry);
    }
  }

  async function createBinding() {
    if (!active || !mayManage() || bindingPending) return;
    const name = nodes.bindingName.value.trim();
    if (!name || [...name].length > 128 || /[\u0000-\u001f\u007f]/.test(name)) { message("채널 이름을 확인해 주세요.", true); return; }
    const body = {schema_version: "kakao-binding-create/1.0", action: "CREATE", display_name: name,
      policy: {interval_minutes: 1440, include_images: true, source_timezone: "unknown", question_rule_version: "turn_v1"}};
    await mutateBinding("CREATE", `${BASE}/source-bindings`, body);
  }

  async function retireBinding(selected, token) {
    if (!live(token) || !mayManage() || binding !== selected || selected.state !== "DRAFT" || bindingPending) return;
    const check = nodes.bindingRetirement.querySelector('[data-kakao="retire-confirm"]');
    if (!check?.checked) { message("연결 준비를 해제하려면 확인란을 먼저 선택해 주세요.", true); return; }
    const value = bootstrapBinding(selected);
    await mutateBinding("RETIRE", `${BASE}/source-bindings/${identifier(value.source_binding_id)}/commands`, {
      schema_version: "kakao-binding-command/1.0", action: "RETIRE",
      parent_policy_revision_id: value.policy_revision.policy_revision_id, expected_resource_version: value.resource_version,
    }, `"v${value.resource_version}"`);
  }

  async function mutateBinding(kind, path, body, etag = null) {
    const signature = JSON.stringify({path, body, etag}), capturedOwner = owner, token = generation;
    if (bindingIntent && !bindingIntent.receipt && bindingIntent.signature !== signature) {
      message("앞선 연결 요청의 처리 여부를 먼저 확인해 주세요. 같은 요청을 다시 확인할 수 있습니다.", true); return;
    }
    if (!bindingIntent || bindingIntent.signature !== signature) bindingIntent = {
      kind, signature, body, path, etag, targetId: kind === "RETIRE" ? binding?.source_binding_id : null,
      key: `kakao-binding-${globalThis.crypto.randomUUID()}`, receipt: null,
    };
    const intent = bindingIntent;
    if (intent.receipt) { await showMutatedBinding(intent.receipt.binding, token); return; }
    bindingPending = true; syncBootstrapControls(); message("연결 요청의 처리 여부를 확인하고 있습니다.");
    try {
      const headers = {"Idempotency-Key": intent.key}; if (etag) headers["If-Match"] = etag;
      const result = await api(path, {method: "POST", mutation: true, headers, body: intent.body});
      if (owner !== capturedOwner || bindingIntent !== intent) return;
      const value = bootstrapBinding(result?.binding);
      if (typeof result.replayed !== "boolean" || (kind === "CREATE" && value.state !== "DRAFT") ||
          (kind === "RETIRE" && (value.state !== "RETIRED" || value.source_binding_id !== intent.targetId))) {
        throw new Error("연결 요청의 결과를 확인하지 못했습니다.");
      }
      intent.receipt = result;
      if (live(token)) await showMutatedBinding(value, token);
    } catch (error) {
      if (live(token)) {
        if (["API_PRECONDITION_FAILED", "KAKAO_ARCHIVE_PRECONDITION_FAILED", "KAKAO_ARCHIVE_BINDING_RETIRED",
          "PERMISSION_DENIED", "KAKAO_ARCHIVE_PERMISSION_DENIED", "HTTP_403", "HTTP_412"].includes(error?.code)) {
          if (bindingIntent === intent) bindingIntent = null;
          clearSelection(); message(`연결 상태나 권한이 변경됐습니다. 새로고침한 뒤 다시 확인해 주세요. ${explainError(error)}`, true);
        } else message(`처리 여부를 확인하지 못했습니다. 같은 요청으로 다시 확인해 주세요. ${explainError(error)}`, true);
      }
    } finally {
      if (bindingIntent === intent || (owner === capturedOwner && bindingIntent === null)) bindingPending = false;
      if (owner === capturedOwner) syncBootstrapControls();
    }
  }

  async function showMutatedBinding(value, token) {
    if (!live(token)) return;
    bindingRows.set(value.source_binding_id, value);
    renderBindingOptions(value.source_binding_id);
    nodes.bindingName.value = "";
    await selectBinding(value.source_binding_id, value.state === "DRAFT");
  }

  function renderBindingOptions(selected = "") {
    const available = [];
    const counts = new Map(), ordinals = new Map();
    nodes.retiredBindingList.replaceChildren();
    for (const value of bindingRows.values()) {
      if (value.state === "RETIRED") {
        const row = node("li");
        row.append(button(`${value.display_name} · 해제됨`, () => void selectBinding(value.source_binding_id)));
        nodes.retiredBindingList.append(row);
      } else {
        available.push(value);
        counts.set(value.display_name, (counts.get(value.display_name) || 0) + 1);
      }
    }
    nodes.retiredBindings.hidden = !nodes.retiredBindingList.childElementCount;
    if (nodes.retiredBindings.hidden) nodes.retiredBindings.open = false;
    nodes.bindings.replaceChildren(node("option", "채널 선택")); nodes.bindings.firstChild.value = "";
    for (const value of available) {
      const ordinal = (ordinals.get(value.display_name) || 0) + 1; ordinals.set(value.display_name, ordinal);
      const label = counts.get(value.display_name) > 1 ? `${value.display_name} · 연결 ${ordinal}` : value.display_name;
      const option = node("option", label); option.value = value.source_binding_id; nodes.bindings.append(option);
    }
    nodes.bindings.value = bindingRows.get(selected)?.state === "RETIRED" ? "" : selected;
    return available.length > 0;
  }

  async function refresh() {
    if (!installed || !active || !owner) return;
    if (!allowed("read")) { clearPrivateView(); message("학생 질문을 볼 수 있는 권한이 없습니다.", true); return; }
    const token = generation, request = ++listGeneration;
    nodes.refresh.disabled = true;
    message("연결을 확인하고 있습니다.");
    try {
      const page = pageValues(await api(`${BASE}/source-bindings`));
      if (!live(token) || request !== listGeneration) return;
      const rows = new Map();
      for (const value of page.items) {
        if (!BINDING_ID.test(value.source_binding_id || "")) throw new Error("채널 연결 정보를 확인하지 못했습니다.");
        rows.set(value.source_binding_id, value);
      }
      bindingRows = rows;
      const hasAvailable = renderBindingOptions(binding?.source_binding_id || "");
      if (page.next_cursor) message("연결 목록 일부만 표시했습니다. 현재 운영 범위의 채널을 확인해 주세요.");
      if (binding && rows.has(binding.source_binding_id)) {
        await selectBinding(binding.source_binding_id);
      } else {
        clearSelection();
        syncBootstrapControls();
        if (!hasAvailable && mayManage()) nodes.bindingSettings.open = true;
        message(hasAvailable ? "작업할 카카오 채널을 선택해 주세요." :
          (mayManage() ? "새 채널을 사용하려면 연결 관리에서 채널 이름을 저장해 주세요." : "사용할 수 있는 채널 연결이 없습니다."));
      }
    } catch (error) {
      if (live(token) && request === listGeneration) {
        // Failed reads are not an empty archive or proof that a previous source is still authorized.
        clearPrivateView(); message(`연결을 확인하지 못했습니다. ${explainError(error)}`, true);
      }
    } finally { if (live(token) && request === listGeneration) nodes.refresh.disabled = false; }
  }

  async function refreshSupervisedBinding(id) {
    const token = generation;
    if (!live(token) || !mayManage() || binding?.source_binding_id !== id) return null;
    const detail = await api(`${BASE}/source-bindings/${identifier(id)}`);
    if (!live(token) || !mayManage() || binding?.source_binding_id !== id || detail?.source_binding_id !== id ||
        detail.state === "RETIRED" || !Number.isSafeInteger(detail.resource_version) ||
        detail.resource_version < binding.resource_version) return null;
    binding = detail;
    bindingRows.set(id, detail);
    return detail.resource_version;
  }

  async function selectBinding(value, prepared = false) {
    if (!active || !owner || !allowed("read")) return;
    generation++; listGeneration++; clearSelection();
    const row = bindingRows.get(value);
    if (!row) return;
    const token = generation;
    message("채널 정보를 불러오고 있습니다.");
    try {
      const detail = await api(`${BASE}/source-bindings/${identifier(value)}`);
      if (!live(token)) return;
      if (detail.source_binding_id !== value) throw new Error("다른 채널 정보가 반환됐습니다.");
      if (detail.capability_state === "NOT_VERIFIED") bootstrapBinding(detail);
      else if (detail.capability_state !== "VERIFIED" || detail.state !== "ACTIVE" || !detail.allowed_actions?.includes("READ_ARCHIVE")) {
        throw new Error("지원하지 않는 채널 연결 상태입니다.");
      }
      binding = detail; nodes.bindings.value = detail.state === "RETIRED" ? "" : value;
      nodes.workflow.hidden = !readReady();
      syncReportView();
      if (readReady()) empty(nodes.questions, "질문 목록을 불러오고 있습니다.");
      await rooms.setBinding(detail);
      await manual.setBinding(detail);
      captures.setBinding(detail);
      await publications.setBinding(detail);
      composer.setBinding(detail);
      candidates.setBinding(detail);
      if (!live(token)) return;
      periodic.setScope(owner, detail.source_binding_id, mayManage() && Boolean(readReady()));
      nodes.connection.replaceChildren();
      if (detail.state === "RETIRED") nodes.connection.append(node("strong", detail.display_name));
      nodes.connection.append(status(detail.state));
      if (!archiveReady()) {
        const retired = detail.state === "RETIRED";
        empty(nodes.questions, "대화를 수집한 뒤 질문을 확인할 수 있습니다.");
        if (!retired && mayManage()) {
          const label = node("label", undefined, "kakao-retire-confirm"), check = node("input");
          check.type = "checkbox"; check.dataset.kakao = "retire-confirm";
          label.append(check, node("span", "이 연결 준비를 해제합니다. 보관 이력은 삭제하지 않습니다."));
          const retire = button("연결 준비 해제", () => void retireBinding(detail, token), "button danger"); retire.dataset.kakao = "retire";
          nodes.bindingRetirement.append(label, retire);
        }
        nodes.bindingTechnical.append(technicalDetails([["연결", value], ["설정 버전", detail.resource_version], ["수집 정책", detail.policy_revision.policy_revision_id]]));
        if (!retired) nodes.collectionAction.append(node("p", "등록된 방을 선택하면 방별 수집 기능을 확인할 수 있습니다.", "muted-label"));
        syncBootstrapControls();
        message(retired ? "연결 준비를 해제했습니다." : prepared ? "채널 연결 준비만 저장했습니다. 수집은 시작되지 않았습니다." : "");
        if (!retired) {
          try { await loadQuestions(token); }
          catch (error) { if (live(token)) { empty(nodes.questions, "질문 목록을 불러오지 못했습니다."); message(explainError(error), true); } }
        }
        return;
      }
      const collect = button("전체 다시 수집", () => void collectAll(), "button primary");
      collect.dataset.kakao = "collect";
      collect.disabled = collectionPending || !allowed("collect") || !detail.allowed_actions?.includes("COLLECT");
      nodes.collectionAction.append(collect);
      if (collectionIntent?.bindingId === value && !collectionIntent.receipt) {
        collect.textContent = "같은 수집 요청 확인";
      }
      nodes.bindingTechnical.append(technicalDetails([["연결", value], ["수집 정책", detail.collection_policy_revision_id]]));
      syncBootstrapControls();
      await loadQuestions(token);
      if (live(token)) {
        message("");
        if (detail.latest_run_id) await observeRun(detail.latest_run_id, token);
      }
    } catch (error) { if (live(token)) { clearSelection(); message(`채널을 열지 못했습니다. ${explainError(error)}`, true); } }
    finally { if (live(token)) nodes.refresh.disabled = false; }
  }

  async function collectAll() {
    if (!active || !owner || !archiveReady() || !allowed("collect") || collectionPending || !binding.allowed_actions?.includes("COLLECT")) return;
    const token = generation, captured = binding, capturedOwner = owner;
    const body = {schema_version: "kakao-archive-collection-create/1.0", source_binding_id: captured.source_binding_id,
      mode: "REPEAT", collection_policy_revision_id: captured.collection_policy_revision_id};
    try { identifier(body.collection_policy_revision_id); }
    catch (error) { message(error.message, true); return; }
    const signature = JSON.stringify(body);
    if (collectionIntent && !collectionIntent.receipt && collectionIntent.signature !== signature) {
      message("앞선 수집 요청의 접수 여부를 먼저 확인해 주세요. 다른 요청을 겹쳐 만들지 않습니다.", true); return;
    }
    if (!collectionIntent || collectionIntent.signature !== signature) {
      collectionIntent = {bindingId: captured.source_binding_id, signature, key: `kakao-collect-${globalThis.crypto.randomUUID()}`, receipt: null};
    }
    const intent = collectionIntent;
    if (intent.receipt) { await observeRun(intent.receipt.resource_id, token); return; }
    collectionPending = true;
    const collect = nodes.collectionAction.querySelector('[data-kakao="collect"]'); if (collect) collect.disabled = true;
    message("수집 요청의 접수 여부를 확인하고 있습니다.");
    try {
      const reply = await api(`${BASE}/collection-runs`, {method: "POST", mutation: true, body,
        headers: {"Idempotency-Key": intent.key}});
      if (owner !== capturedOwner || collectionIntent !== intent) return;
      if (reply.resource_type !== "kakao_collection_run" || !["ACCEPTED", "COMPLETED"].includes(reply.status)) throw new Error("수집 접수 정보를 확인하지 못했습니다.");
      identifier(reply.resource_id); intent.receipt = reply;
      if (!live(token)) return;
      message("수집 요청을 접수했습니다. 완료 여부는 아래 진행 상태에서 확인할 수 있습니다.");
      await observeRun(reply.resource_id, token);
    } catch (error) {
      if (live(token)) message(`접수 여부를 확인하지 못했습니다. 같은 요청으로 다시 확인할 수 있습니다. ${explainError(error)}`, true);
    } finally {
      if (collectionIntent === intent) collectionPending = false;
      if (active && owner === capturedOwner && collectionIntent === intent && binding?.source_binding_id === intent.bindingId) {
        const currentButton = nodes.collectionAction.querySelector('[data-kakao="collect"]');
        if (currentButton) {
          currentButton.disabled = !allowed("collect") || !binding.allowed_actions?.includes("COLLECT");
          currentButton.textContent = intent.receipt ? "수집 상태 확인" : "같은 수집 요청 확인";
        }
      }
    }
  }

  async function observeRun(runId, token = generation) {
    if (!live(token) || !allowed("read") || !archiveReady()) return;
    stopTimer();
    const request = ++runGeneration;
    try {
      const value = await api(`${BASE}/collection-runs/${identifier(runId)}`);
      if (!live(token) || request !== runGeneration) return;
      if (value.run_id !== runId || value.source_binding_id !== binding?.source_binding_id) throw new Error("수집 연결 정보가 다릅니다.");
      run = value; nodes.run.replaceChildren(node("h2", "수집 진행"), status(value.state, "kakao_collection"));
      const counts = value.counters || {};
      nodes.run.append(node("p", `대화방 ${counts.rooms_exported ?? "?"} / ${counts.rooms_discovered ?? "?"}개 · 사진 ${counts.attachment_files_downloaded ?? "?"} / ${counts.attachment_files_discovered ?? "?"}개`));
      if (value.coverage?.inventory_complete !== true) nodes.run.append(node("p", "전체 방 목록이 확인되지 않았습니다. 보관된 자료만 열람할 수 있습니다.", "form-message"));
      if (value.state === "AUTH_REQUIRED") nodes.run.append(node("p", "카카오 로그인이 필요합니다. 이미 받은 자료는 보관되어 있습니다."));
      if (value.error_code) nodes.run.append(technicalDetails([["확인 코드", value.error_code]]));
      nodes.run.append(button("상태 확인", () => void observeRun(runId, token)));
      if (["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"].includes(value.state) && allowed("collect") && binding.allowed_actions?.includes("COLLECT")) {
        nodes.run.append(button("새로 수집하기", () => {
          if (!live(token) || run?.run_id !== runId || collectionPending) return;
          collectionIntent = null; void collectAll();
        }));
      }
      if (ACTIVE_RUNS.has(value.state)) timer = schedule(() => void observeRun(runId, token), pollMilliseconds);
      else if (!TERMINAL_RUNS.has(value.state)) message("수집 상태를 확인해야 합니다. 자동 새로고침을 멈췄습니다.", true);
    } catch (error) { if (live(token) && request === runGeneration) message(`수집 상태를 확인하지 못했습니다. ${explainError(error)}`, true); }
  }

  function questionKey(questionId, revisionId) { return `${questionId}:${revisionId}`; }
  function markQuestion(key) {
    questionButtons.get(openedQuestion)?.removeAttribute("aria-current");
    openedQuestion = key;
    questionButtons.get(key)?.setAttribute("aria-current", "true");
  }

  async function loadQuestions(token, cursor = null) {
    const roomId = currentRoom, request = ++questionListGeneration;
    const query = new URLSearchParams({source_binding_id: binding.source_binding_id, limit: "50"});
    if (roomId) query.set("room_id", roomId);
    if (cursor) query.set("cursor", cursor);
    const page = pageValues(await api(`${BASE}/questions?${query}`));
    if (!live(token) || currentRoom !== roomId || request !== questionListGeneration) return;
    if (!cursor) questionRows.clear();
    for (const row of page.items) {
      identifier(row.question_id); identifier(row.question_revision_id); identifier(row.room_id);
      if (row.source_binding_id !== binding.source_binding_id || (roomId && row.room_id !== roomId)) throw new Error("질문 목록의 소속이 다릅니다.");
      questionRows.set(row.question_id, row);
    }
    nodes.questions.replaceChildren(); questionButtons.clear();
    for (const row of questionRows.values()) {
      const entry = node("div", undefined, "kakao-list-row");
      const open = button(`${row.student?.display_name || "학생 미연결"}의 질문`, () => {
        if (live(token) && currentRoom === roomId && request === questionListGeneration) void openQuestion(row.question_id, row.question_revision_id, true);
      }, "button quiet kakao-question-open");
      questionButtons.set(questionKey(row.question_id, row.question_revision_id), open);
      const meta = node("div", undefined, "kakao-list-meta"); meta.append(node("small", date(row.first_student_at_utc)), status(row.review_state));
      entry.append(open, meta);
      const actions = node("div", undefined, "kakao-actions kakao-row-actions");
      if (allowed("export")) actions.append(button("자료에 넣기", () => {
        if (!live(token) || currentRoom !== roomId || request !== questionListGeneration) return;
        const {text, error} = publications.addQuestion(row);
        nodes.questionFeedback.textContent = text;
        nodes.questionFeedback.classList.toggle("error", error);
      }));
      if (allowed("edit")) actions.append(button("합칠 목록에 추가", () => {
        if (live(token) && currentRoom === roomId && request === questionListGeneration) composer.add(row);
      }));
      if (actions.childElementCount) entry.append(actions);
      nodes.questions.append(entry);
    }
    markQuestion(openedQuestion);
    if (!questionRows.size) empty(nodes.questions, "저장된 질문이 없습니다. 받은 대화에서 질문을 먼저 가져와 주세요.");
    more(nodes.questions, page.next_cursor, next => loadQuestions(token, next), token);
  }

  function more(target, cursor, fetchPage, token) {
    if (!cursor) return;
    const next = button("더 보기", async () => {
      if (next.disabled || !live(token)) return;
      next.disabled = true;
      try { await fetchPage(cursor); }
      catch (error) { if (live(token)) { message(explainError(error), true); next.disabled = false; } }
    }); target.append(next);
  }

  async function openQuestion(questionId, revisionId, focusDetail = false, expectedRoom = null) {
    if (!active || !owner || !readReady()) return false;
    const token = generation, request = ++detailGeneration;
    markQuestion(null); empty(nodes.detail, "질문을 불러오고 있습니다.");
    if (focusDetail && selectedArea === "questions") nodes.detailHeading.focus();
    try {
      const query = new URLSearchParams({source_binding_id: binding.source_binding_id});
      const roomId = expectedRoom || questionRows.get(questionId)?.room_id;
      if (roomId) query.set("room_id", roomId);
      const value = await api(`${BASE}/questions/${identifier(questionId)}/revisions/${identifier(revisionId)}?${query}`);
      if (!live(token) || request !== detailGeneration) return;
      const question = value.question;
      if (value.schema_version !== "kakao-question-view/1.0" || question?.question_id !== questionId || question.question_revision_id !== revisionId || question.source_binding_id !== binding.source_binding_id || (roomId && question.room_id !== roomId) || !Array.isArray(value.ordered_blocks)) throw new Error("질문 연결 정보가 다릅니다.");
      const meta = node("div", undefined, "kakao-list-meta");
      meta.append(node("small", date(question.first_student_at_utc)), status(question.review_state));
      nodes.detail.replaceChildren(node("h3", question.student?.display_name || "학생 연결 필요"), meta);
      for (const block of value.ordered_blocks) {
        if (block.kind === "TEXT" && typeof block.text === "string") nodes.detail.append(node("p", block.text, "kakao-message-text"));
        else if (block.kind === "IMAGE") {
          if (block.availability !== "available") {
            nodes.detail.append(node("p", "미확보 사진 · 원본을 확인하기 전에는 완성 자료에 넣을 수 없습니다.", "form-message error")); continue;
          }
          const image = node("img"); image.alt = "질문에 첨부된 사진"; image.loading = "lazy";
          const scope = new URLSearchParams({source_binding_id: question.source_binding_id, room_id: question.room_id});
          image.src = `/studio/api/v1${BASE}/questions/${identifier(questionId)}/revisions/${identifier(revisionId)}/images/${identifier(block.attachment_id)}?${scope}`;
          image.addEventListener("error", () => {
            if (live(token) && request === detailGeneration) image.replaceWith(node("p", "사진을 불러오지 못했습니다. 원본 연결 상태를 확인해 주세요.", "form-message error"));
          }); nodes.detail.append(image);
        } else throw new Error("지원하지 않는 질문 구성입니다.");
      }
      if (value.review_reasons?.length) nodes.detail.append(node("p", "학생·질문 경계 또는 사진 연결에 확인할 사항이 있습니다.", "form-message"));
      for (const notice of photoReviewNotices(value.review_reasons)) nodes.detail.append(node("p", notice, "form-message"));
      if (allowed("export") && question.student && question.review_state !== "EXCLUDED") {
        const feedback = node("p", undefined, "form-message"); feedback.setAttribute("role", "status");
        nodes.detail.append(button("이 질문을 PDF 자료에 넣기", () => {
          if (!live(token) || request !== detailGeneration) return;
          const added = publications.addQuestion(question);
          if (!added.error) showArea("pdf", true);
          feedback.textContent = added.text; feedback.classList.toggle("error", added.error);
        }), feedback);
      }
      if (allowed("edit")) {
        installQuestionReview(question, token, request);
        nodes.detail.append(button("질문 나누기 준비", () => {
          if (live(token) && request === detailGeneration) composer.split(value);
        }));
      }
      nodes.detail.append(technicalDetails([["질문", questionId], ["보관된 버전", revisionId]]));
      markQuestion(questionKey(questionId, revisionId));
      return true;
    } catch (error) {
      if (live(token) && request === detailGeneration) { empty(nodes.detail, "질문을 열지 못했습니다."); message(explainError(error), true); }
      return false;
    }
  }

  function installQuestionReview(question, token, request) {
    const form = node("form", undefined, "kakao-question-review"); form.setAttribute("aria-label", "질문 확인 저장");
    const label = node("label", "확인 메모"), reason = node("textarea"); reason.rows = 2;
    reason.placeholder = "확인한 내용이나 제외하는 이유를 적어 주세요."; label.append(reason);
    const boundaryLabel = node("label", undefined, "kakao-review-check"), boundary = node("input"); boundary.type = "checkbox";
    boundaryLabel.append(boundary, node("span", "이 내용이 하나의 질문인 것을 확인했습니다."));
    const note = node("p", "확인 상태만 저장합니다. 원문과 사진은 바뀌지 않습니다.", "muted-label"); note.setAttribute("role", "status");
    const confirm = button("질문 확인 완료", () => void save("CONFIRM"), "button primary");
    const exclude = button("출력에서 제외", () => void save("EXCLUDE"));
    form.append(label, boundaryLabel, confirm, exclude, note); nodes.detail.append(form);
    let intent = null, pending = false;
    const current = () => live(token) && request === detailGeneration && nodes.detail.contains(form) && allowed("edit");
    function controls() {
      reason.disabled = pending || intent !== null; boundary.disabled = pending || intent !== null;
      confirm.disabled = pending || (intent ? intent.action !== "CONFIRM" : !boundary.checked);
      exclude.disabled = pending || (intent !== null && intent.action !== "EXCLUDE");
      confirm.textContent = intent?.action === "CONFIRM" ? "같은 확인 저장 요청 확인" : "질문 확인 완료";
      exclude.textContent = intent?.action === "EXCLUDE" ? "같은 제외 요청 확인" : "출력에서 제외";
    }
    boundary.addEventListener("change", controls); form.addEventListener("submit", event => event.preventDefault()); controls();
    async function save(action) {
      if (!current() || pending || (intent && intent.action !== action)) return;
      if (!intent) {
        const memo = reason.value.trim();
        if (!memo || [...memo].length > 1000 || (action === "CONFIRM" && !boundary.checked)) { note.textContent = "확인 메모를 1,000자 이내로 적고, 질문 범위를 확인해 주세요."; return; }
        intent = {action, key: `kakao-review-${globalThis.crypto.randomUUID()}`,
          body: {schema_version: "kakao-question-edit/1.0", action, parent_revision_id: question.question_revision_id, reason: memo,
            ...(action === "CONFIRM" ? {boundary_confirmed: true} : {})}};
      }
      pending = true; controls(); note.textContent = "확인 내용을 저장하고 있습니다.";
      try {
        const query = new URLSearchParams({source_binding_id: question.source_binding_id, room_id: question.room_id});
        const result = await api(`${BASE}/questions/${identifier(question.question_id)}/review?${query}`, {method: "POST", mutation: true,
          headers: {"Idempotency-Key": intent.key, "If-Match": `"v${question.resource_version}"`}, body: intent.body});
        if (!current()) return;
        const saved = result.question;
        if (!saved || saved.question_id !== question.question_id || saved.source_binding_id !== question.source_binding_id || saved.room_id !== question.room_id || saved.previous_revision_id !== question.question_revision_id || saved.resource_version !== question.resource_version + 1) throw new Error("저장한 질문 버전을 확인하지 못했습니다.");
        await loadQuestions(token);
        if (current()) await openQuestion(saved.question_id, saved.question_revision_id);
      } catch (error) {
        if (current()) note.textContent = `저장 결과를 확인하지 못했습니다. 같은 요청으로 다시 확인할 수 있습니다. ${explainError(error)}`;
      } finally { pending = false; if (current()) controls(); }
    }
  }


  function setOwner(next) {
    if (next === owner) return;
    roster.setOwner(next);
    students.setOwner(next);
    rooms.setOwner(next);
    manual.setOwner(next);
    captures.setOwner(next);
    publications.setOwner(next);
    composer.setOwner(next);
    candidates.setOwner(next);
    owner = next || null; permissions = new Set(); roles = new Set(); rosterRequested = false;
    generation++; listGeneration++; collectionIntent = null; collectionPending = false; bindingIntent = null; bindingPending = false;
    if (installed) {
      clearPrivateView(); nodes.refresh.disabled = false; nodes.bindingSettings.open = false; nodes.studentSettings.open = false;
      showArea("collection"); syncMode();
    }
  }
  function setPermissions(values) {
    students.setPermissions(values);
    rooms.setPermissions(values);
    manual.setPermissions(values);
    captures.setPermissions(values);
    publications.setPermissions(values);
    composer.setPermissions(values);
    candidates.setPermissions(values);
    permissions = new Set(values);
    generation++; listGeneration++; stopTimer();
    if (installed) { clearPrivateView(); syncMode(); }
    if (active && owner && allowed("read") && !rosterVisible()) void refresh();
  }
  function setRoles(values) {
    manual.setRoles(values);
    captures.setRoles(values);
    roles = new Set(values); generation++; listGeneration++; stopTimer();
    if (installed) clearPrivateView();
    if (active && owner && allowed("read") && !rosterVisible()) void refresh();
  }
  async function open() {
    install(); active = true; generation++; syncMode();
    if (!allowed("read")) return;
    rooms.open(); manual.open(); captures.open(); publications.open(); composer.open(); candidates.open();
    if (!rosterVisible()) await Promise.all([refresh(), students.open()]);
  }
  function close() {
    students.close();
    rooms.close();
    manual.close();
    captures.close();
    publications.close();
    composer.close();
    candidates.close();
    roster.close();
    active = false; generation++; listGeneration++; stopTimer();
    if (installed) clearPrivateView();
    // A pending request keeps its key while the same owner navigates away and back.
    // Closing a view never cancels its durable collection run.
  }
  async function restoreLocation(route) {
    if (!active || !owner || !allowed("read") || rosterVisible()) return;
    const capturedOwner = owner, token = generation;
    if (route.source_binding_id && !bindingRows.has(route.source_binding_id)) {
      await refresh();
      if (!live(token) || owner !== capturedOwner) return;
    }
    if (route.source_binding_id) await selectBinding(route.source_binding_id);
    if (!active || owner !== capturedOwner || generation !== token + (route.source_binding_id ? 1 : 0) ||
        (route.source_binding_id && binding?.source_binding_id !== route.source_binding_id)) return;
    if (route.question_id && route.question_revision_id && readReady()) {
      showArea("questions");
      await openQuestion(route.question_id, route.question_revision_id);
    }
  }
  return {install, setOwner, setPermissions, setRoles, open, close, restoreLocation, refresh};
}
