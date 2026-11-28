// Report review is local to one selected student and never edits collected records.
const BASE = "/kakao-archive/reports";
const STUDENTS = "/kakao-archive/students";
const BIND = /^kakaobinding_[0-9a-f]{32}$/;
const STUDENT = /^kakaostudent_[0-9a-f]{32}$/;
const BATCH = /^kakaoreportbatch_[0-9a-f]{32}$/;
const CHILD = /^kakaoreportchild_[0-9a-f]{32}$/;
const PHOTO = /^[PU][0-9]{4}$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const STATUSES = {
  WAITING: "차례 대기", PREPARED: "자료 준비됨", SUBMITTED: "작업 대기 · 분석 중",
  DRAFT_READY: "검토 가능", FAILED: "준비하지 못함",
};
const STATE_NOTE = {
  KAKAO_REPORT_STUDENT_SOURCE_NOT_READY: "이 채널에서 수락한 학생 자료가 아직 없습니다.",
  KAKAO_REPORT_PERIOD_NO_EVIDENCE: "선택한 기간에 확인할 대화가 없습니다.",
  KAKAO_REPORT_SOURCE_ACCESS_REVOKED: "이 학생의 원본 접근 권한이 변경되었습니다.",
  KAKAO_REPORT_SOURCE_SCOPE_CHANGED: "학생과 대화방의 연결이 변경되었습니다.",
  KAKAO_REPORT_INPUT_LIMIT: "기간 또는 자료가 너무 큽니다. 기간을 나눠 주세요.",
};
const ROLE = {student: "학생", staff: "조교", unknown: "역할 미확인", system: "시스템"};
const PHOTO_ROLE = {SOURCE: "원본에서 확인", SUGGESTED: "연결 제안", UNLINKED: "연결 미확정"};
const DENIED = new Set(["PERMISSION_DENIED", "KAKAO_ARCHIVE_PERMISSION_DENIED", "HTTP_403"]);
const REJECTED_INTENT = new Set(["KAKAO_ARCHIVE_REQUEST_INVALID", "HTTP_422",
  "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT", "KAKAO_ARCHIVE_BINDING_RETIRED"]);

export function createKakaoReports({document, api, explainError, schedule, unschedule, pollMilliseconds, onOpenQuestion = () => {}}) {
  const view = {};
  let owner = null, binding = null, allowed = false, visible = false, generation = 0;
  let studentRows = new Map(), history = new Map(), selectedStudents = [], currentBatch = null;
  let studentCursor = null, historyCursor = null, activeIntent = null, pending = false;
  let studentLoading = false, historyLoading = false, timer = null, draftRequest = 0, batchRequest = 0;
  const live = token => token === generation && visible && allowed && !!owner && !!binding;
  const ready = () => live(generation);

  function el(tag, value, className = "") {
    const node = document.createElement(tag);
    if (value !== undefined) node.textContent = value;
    if (className) node.className = className;
    return node;
  }
  function button(text, act, className = "button quiet") {
    const node = el("button", text, className); node.type = "button";
    node.addEventListener("click", act);
    return node;
  }
  function labeled(text, input) {
    const label = el("label", text);
    label.append(input); return label;
  }
  function note(text, isError = false) {
    view.note.textContent = text; view.note.className = `form-message${isError ? " error" : ""}`;
  }
  function stopped() {
    if (timer !== null) unschedule(timer);
    timer = null;
  }
  function scopeQuery(action, data = {}) {
    return api(BASE + "/query", {method: "POST", mutation: true, body: {action, source_binding_id: binding, ...data}});
  }
  function controls() {
    const locked = pending || !!activeIntent || !ready();
    view.picker.disabled = locked || selectedStudents.length >= 20;
    view.add.disabled = view.picker.disabled || !view.picker.value;
    view.start.disabled = locked; view.end.disabled = locked;
    view.submit.disabled = pending || !ready() || (!activeIntent && !selectedStudents.length);
    view.submit.textContent = activeIntent ? "같은 신청 확인" : "초안 만들기";
    view.moreStudents.hidden = !studentCursor; view.moreStudents.disabled = studentLoading;
    view.moreHistory.hidden = !historyCursor; view.moreHistory.disabled = historyLoading;
  }
  function install(panel) {
    view.root = panel;
    panel.classList.add("kakao-report-workspace");
    const formPanel = el("section", undefined, "panel kakao-panel kakao-report-panel");
    const form = el("form", undefined, "form-grid");
    view.picker = el("select"); view.picker.setAttribute("aria-label", "학생 선택");
    view.picker.addEventListener("change", controls);
    view.add = button("학생 추가", addStudent);
    view.moreStudents = button("학생 더 보기", () => void fetchStudents(true));
    view.selection = el("ol", undefined, "kakao-report-selection wide");
    view.start = el("input"); view.start.type = "date"; view.start.required = true;
    view.end = el("input"); view.end.type = "date"; view.end.required = true;
    view.submit = el("button", "초안 만들기", "button primary"); view.submit.type = "submit";
    const pickerActions = el("div", undefined, "form-actions wide");
    pickerActions.append(labeled("학생", view.picker), view.add, view.moreStudents);
    form.append(pickerActions, view.selection, labeled("시작일", view.start), labeled("종료일", view.end), view.submit);
    form.addEventListener("submit", event => { event.preventDefault(); void submit(); });
    view.note = el("p", undefined, "form-message"); view.note.setAttribute("role", "status");
    formPanel.append(el("h2", "학생별 보고서 초안"), el("p", "학생을 추가한 순서대로 처리합니다. 날짜는 한국 시간 기준이며 종료일도 포함합니다.", "muted-label"), form, view.note);
    const historyPanel = el("section", undefined, "panel kakao-panel");
    view.history = el("div", undefined, "control-list");
    view.moreHistory = button("이전 신청 더 보기", () => void fetchHistory(true));
    historyPanel.append(el("h2", "신청 이력"), button("이력 새로고침", () => void fetchHistory()), view.history, view.moreHistory);
    view.batch = el("section", undefined, "panel kakao-panel");
    view.draft = el("section", undefined, "panel kakao-panel");
    view.draft.setAttribute("aria-label", "보고서 검토 내용");
    panel.replaceChildren(formPanel, historyPanel, view.batch, view.draft);
    renderStudents(); renderHistory(); resetOpen();
  }
  function resetOpen() {
    stopped(); currentBatch = null; batchRequest++; draftRequest++;
    view.batch.replaceChildren(); view.draft.replaceChildren();
    view.batch.hidden = true; view.draft.hidden = true;
  }
  function clearPrivate() {
    generation++; stopped(); if (!view.root) return;
    studentRows = new Map(); history = new Map(); selectedStudents = [];
    studentCursor = null; historyCursor = null; studentLoading = false; historyLoading = false;
    pending = false; activeIntent = null; view.start.value = ""; view.end.value = "";
    resetOpen(); renderStudents(); renderHistory(); note(""); controls();
  }
  function setContext(nextOwner, nextBinding, enabled) {
    const safe = BIND.test(nextBinding || "") ? nextBinding : null;
    if (owner === nextOwner && binding === safe && allowed === enabled) return;
    owner = nextOwner; binding = safe; allowed = enabled;
    clearPrivate(); if (ready()) void initial();
  }
  function setVisible(next) {
    if (visible === next) return;
    visible = next;
    if (!view.root) return;
    stopped();
    if (!next) { resetOpen(); return; }
    if (ready()) void initial();
    else note("이 채널의 보고서 작업에 필요한 권한이 있어야 합니다.");
  }
  async function initial() {
    await Promise.all([fetchStudents(), fetchHistory()]);
  }
  function renderStudents() {
    const prior = view.picker.value;
    view.picker.replaceChildren(el("option", "학생을 선택하세요"));
    view.picker.firstChild.value = "";
    for (const student of studentRows.values()) {
      if (student.state !== "ACTIVE" || selectedStudents.includes(student.student_id)) continue;
      const option = el("option", student.display_name); option.value = student.student_id;
      view.picker.append(option);
    }
    if (prior) view.picker.value = prior;
    view.selection.replaceChildren();
    selectedStudents.forEach((id, index) => {
      const row = el("li", undefined, "control-row");
      row.append(el("span", studentRows.get(id)?.display_name || `학생 ${index + 1}`));
      const remove = button("빼기", () => {
        if (pending || activeIntent) return;
        selectedStudents = selectedStudents.filter(value => value !== id); renderStudents();
      });
      remove.disabled = pending || !!activeIntent;
      row.append(remove); view.selection.append(row);
    });
    controls();
  }
  function addStudent() {
    const id = view.picker.value;
    if (!ready() || pending || activeIntent || !studentRows.has(id) || selectedStudents.includes(id) || selectedStudents.length >= 20) return;
    selectedStudents.push(id); renderStudents();
  }
  async function fetchStudents(append = false) {
    if (!ready() || studentLoading || (append && !studentCursor)) return;
    const token = generation; studentLoading = true; controls();
    try {
      const cursor = append ? `&cursor=${encodeURIComponent(studentCursor)}` : "";
      const result = await api(`${STUDENTS}?limit=50${cursor}`);
      if (!live(token)) return;
      if (!Array.isArray(result?.items) || result.items.length > 50 ||
          (result.next_cursor !== null && !STUDENT.test(result.next_cursor || ""))) throw new Error("학생 목록 오류");
      const rows = append ? new Map(studentRows) : new Map();
      for (const row of result.items) {
        if (!STUDENT.test(row?.student_id || "") || typeof row.display_name !== "string") throw new Error("학생 정보 오류");
        rows.set(row.student_id, row);
      }
      studentRows = rows; studentCursor = result.next_cursor; renderStudents();
      if (currentBatch) renderBatch(currentBatch);
    } catch (error) {
      if (live(token)) {
        if (DENIED.has(error?.code)) clearPrivate();
        note(`학생 목록을 확인하지 못했습니다. ${explainError(error)}`, true);
      }
    } finally {
      if (token === generation) { studentLoading = false; controls(); }
    }
  }
  function period(batch) { return `${batch.period.start_date} ~ ${batch.period.end_date_inclusive}`; }
  function batchShape(item) {
    if (!BATCH.test(item?.batch_id || "") || item.source_binding_id !== binding ||
        !DATE.test(item.period?.start_date || "") || !DATE.test(item.period?.end_date_inclusive || "") ||
        !Array.isArray(item.children) || !item.children.length || item.children.length > 20 ||
        item.children.some((v, index) => !CHILD.test(v.child_id || "") || !STUDENT.test(v.student_id || "") ||
          v.ordinal !== index + 1 || !Object.hasOwn(STATUSES, v.state))) throw new Error("보고서 신청 정보 오류");
    return item;
  }
  function renderHistory() {
    view.history.replaceChildren();
    for (const row of history.values()) {
      const timestamp = new Date(row.created_at);
      const label = Number.isNaN(timestamp.getTime()) ? "" : timestamp.toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul", dateStyle: "short", timeStyle: "short",
      });
      const text = `${period(row)} · 학생 ${row.children.length}명${label ? ` · 신청 ${label}` : ""}`;
      const block = el("div", undefined, "control-row");
      block.append(el("span", text), button("신청 열기", () => openBatch(row))); view.history.append(block);
    }
    if (!history.size) view.history.append(el("p", "아직 표시할 신청이 없습니다.", "empty-state"));
    controls();
  }
  async function fetchHistory(append = false) {
    if (!ready() || historyLoading || (append && !historyCursor)) return;
    const token = generation; historyLoading = true; controls();
    try {
      const page = await scopeQuery("LIST", {before_batch_id: append ? historyCursor : null});
      if (!live(token)) return;
      if (page?.action !== "LIST" || page.source_binding_id !== binding || !Array.isArray(page.items) || page.items.length > 20 ||
          (page.next_cursor !== null && !BATCH.test(page.next_cursor || ""))) throw new Error("보고서 이력 정보 오류");
      history = new Map([...(append ? history : []), ...page.items.map(item => {
        const checked = batchShape(item); return [checked.batch_id, checked];
      })]);
      historyCursor = page.next_cursor; renderHistory();
    } catch (error) {
      if (live(token)) {
        if (DENIED.has(error?.code)) clearPrivate();
        note(error?.code === "CATALOG_APPLICATION_UNAVAILABLE"
          ? "지금은 보고서 초안 기능을 사용할 수 없습니다." : `신청 이력을 확인하지 못했습니다. ${explainError(error)}`, true);
      }
    } finally {
      if (token === generation) { historyLoading = false; controls(); }
    }
  }
  async function submit() {
    if (!ready() || pending) return;
    if (!activeIntent) {
      const start = view.start.value, end = view.end.value;
      const length = (Date.parse(end) - Date.parse(start)) / 86400000 + 1;
      if (!selectedStudents.length || !DATE.test(start) || !DATE.test(end) || !(length >= 1 && length <= 92)) {
        note("학생을 선택하고 최대 92일의 기간을 지정해 주세요.", true); return;
      }
      activeIntent = {key: globalThis.crypto.randomUUID(), body: {
        schema_version: "kakao-report-batch-create/1.0", source_binding_id: binding,
        student_ids: [...selectedStudents], period: {start_date: start, end_date_inclusive: end},
      }};
    }
    const intent = activeIntent, token = generation;
    pending = true; renderStudents(); note("초안 요청을 접수하고 있습니다.");
    try {
      const result = await api(BASE, {method: "POST", mutation: true, body: intent.body, headers: {"Idempotency-Key": intent.key}});
      if (!live(token) || intent !== activeIntent) return;
      const row = batchShape(result?.batch);
      if (result.action !== "BATCH" || row.children.map(v => v.student_id).join() !== intent.body.student_ids.join() ||
          row.period.start_date !== intent.body.period.start_date || row.period.end_date_inclusive !== intent.body.period.end_date_inclusive) throw new Error("다른 보고서 신청이 반환됐습니다.");
      history = new Map([[row.batch_id, row], ...[...history].filter(([key]) => key !== row.batch_id)]);
      activeIntent = null; selectedStudents = []; renderHistory(); openBatch(row);
      note("신청이 접수됐습니다. 작업은 이 화면을 닫아도 계속됩니다.");
    } catch (error) {
      if (live(token)) {
        if (DENIED.has(error?.code)) clearPrivate();
        else if (REJECTED_INTENT.has(error?.code)) activeIntent = null;
        note(`신청 결과를 확인하지 못했습니다. ${activeIntent ? "같은 신청을 다시 확인할 수 있습니다. " : ""}${explainError(error)}`, true);
      }
    } finally { if (token === generation) { pending = false; renderStudents(); } }
  }
  function openBatch(row) {
    if (!ready()) return;
    resetOpen(); currentBatch = row; renderBatch(row); void refreshBatch();
  }
  function renderBatch(row) {
    view.batch.hidden = false;
    view.batch.replaceChildren(el("h2", `신청 진행 · ${period(row)}`), button("진행 상태 확인", () => void refreshBatch()));
    const rows = el("ol", undefined, "control-list");
    for (const child of row.children) {
      const line = el("li", undefined, "control-row");
      line.append(el("strong", studentRows.get(child.student_id)?.display_name || `학생 ${child.ordinal}`),
        el("span", STATUSES[child.state], "status-badge"));
      if (child.state === "FAILED") line.append(el("span", STATE_NOTE[child.error_code] || "기존 기록은 보존됩니다.", "muted-label"));
      if (child.state === "DRAFT_READY") line.append(button("초안 열기", () => void openDraft(row.batch_id, child)));
      rows.append(line);
    }
    view.batch.append(rows);
  }
  async function refreshBatch() {
    if (!currentBatch || !ready()) return;
    const token = generation, request = ++batchRequest, id = currentBatch.batch_id;
    stopped();
    try {
      const result = await scopeQuery("BATCH", {batch_id: id});
      if (!live(token) || request !== batchRequest) return;
      const fresh = batchShape(result?.batch);
      if (result.action !== "BATCH" || fresh.batch_id !== id) throw new Error("다른 신청이 반환됐습니다.");
      currentBatch = fresh; history.set(id, fresh); renderBatch(fresh);
      if (fresh.children.some(row => ["WAITING", "PREPARED", "SUBMITTED"].includes(row.state))) {
        timer = schedule(() => { timer = null; void refreshBatch(); }, pollMilliseconds);
      }
    } catch (error) {
      if (live(token) && request === batchRequest) {
        if (DENIED.has(error?.code)) clearPrivate();
        else if (["KAKAO_ARCHIVE_RESOURCE_NOT_FOUND", "HTTP_404"].includes(error?.code)) resetOpen();
        note(`진행 상태를 읽지 못했습니다. ${explainError(error)}`, true);
      }
    }
  }
  async function openDraft(id, child) {
    const token = generation, request = ++draftRequest;
    view.draft.hidden = false; view.draft.replaceChildren(el("p", "선택한 학생의 초안을 읽고 있습니다."));
    try {
      const draft = await scopeQuery("DRAFT", {batch_id: id, child_id: child.child_id});
      if (!live(token) || request !== draftRequest || currentBatch?.batch_id !== id) return;
      if (draft?.action !== "DRAFT" || draft.source_binding_id !== binding || draft.batch_id !== id ||
          draft.child_id !== child.child_id || draft.student_id !== child.student_id || draft.review_required !== true ||
          ![draft.messages, draft.groups, draft.photos, draft.unresolved_message_keys].every(Array.isArray)) throw new Error("다른 학생 초안이 반환됐습니다.");
      renderDraft(draft);
    } catch (error) {
      if (live(token) && request === draftRequest) {
        const text = `초안을 열지 못했습니다. ${explainError(error)}`;
        if (DENIED.has(error?.code)) { clearPrivate(); note(text, true); }
        else view.draft.replaceChildren(el("p", text, "form-message error"));
      }
    }
  }
  function photoCard(draft, photo) {
    if (!PHOTO.test(photo.key || "") || !Object.hasOwn(PHOTO_ROLE, photo.relationship)) throw new Error("사진 표시 정보 오류");
    const entry = el("figure", undefined, "kakao-report-photo");
    const open = button("사진 보기", () => {
      if (!ready() || draft.source_binding_id !== binding || !entry.isConnected) return;
      const image = el("img"); image.alt = "보고서 근거 사진"; image.loading = "lazy";
      image.addEventListener("error", () => { image.replaceWith(el("p", "현재 이 사진을 열 수 없습니다.", "muted-label")); });
      image.src = `/studio/api/v1${BASE}/${draft.batch_id}/children/${draft.child_id}/photos/${photo.key}?source_binding_id=${encodeURIComponent(binding)}`;
      open.replaceWith(image);
    });
    entry.append(el("figcaption", PHOTO_ROLE[photo.relationship]), open);
    return entry;
  }
  function reviewGroup(draft, group, ordinal, byMessage, photos) {
    const section = el("details", undefined, "kakao-report-review");
    section.append(el("summary", "검토하고 질문으로 저장"));
    section.addEventListener("toggle", () => {
      if (!section.open || section.childElementCount !== 1) return;
      const inputs = el("fieldset", undefined, "kakao-question-review");
      inputs.append(el("legend", "저장할 질문과 답변"),
        el("p", "학생과 조교의 글을 확인하세요. 사진은 대화 위치를 직접 고른 경우에만 연결합니다.", "muted-label"));
      const suggestedRoles = new Map([...group.student_message_keys.map(key => [key, "student"]),
        ...group.reply_message_keys.map(key => [key, "staff"])]);
      const roles = new Map();
      let order = 0;
      for (const key of [...suggestedRoles.keys()].sort()) {
        const message = byMessage.get(key), select = el("select");
        select.setAttribute("aria-label", `대화 ${++order}의 역할`);
        for (const [value, title] of [["", "넣지 않기"], ["student", "학생 질문"], ["staff", "조교 답변"]]) {
          if (value && message.known_role !== "unknown" && message.known_role !== value) continue;
          const option = el("option", title); option.value = value; select.append(option);
        }
        select.value = suggestedRoles.get(key); roles.set(key, {select, order});
        inputs.append(labeled(`${order}. ${message.text.slice(0, 76) || "사진 메시지"}`, select));
      }
      const photoTargets = new Map();
      for (const [index, photo] of photos) {
        const line = el("details");
        line.append(el("summary", `사진 ${index + 1} · ${PHOTO_ROLE[photo.relationship]}`),
          photoCard(draft, photo));
        const target = el("select"); target.setAttribute("aria-label", `사진 ${index + 1} 넣을 위치`);
        photoTargets.set(photo.key, target);
        line.append(labeled("사진 넣을 위치", target)); inputs.append(line);
      }
      function syncTargets() {
        for (const target of photoTargets.values()) {
          const previous = target.value;
          target.replaceChildren(el("option", "연결하지 않음")); target.firstChild.value = "";
          for (const [key, {select, order}] of roles) {
            if (!select.value) continue;
            const option = el("option", `대화 ${order} · ${ROLE[select.value]}`);
            option.value = key; target.append(option);
          }
          if (Array.from(target.options).some(option => option.value === previous)) target.value = previous;
        }
      }
      for (const {select} of roles.values()) select.addEventListener("change", syncTargets);
      syncTargets();
      const feedback = el("p", undefined, "form-message"); feedback.setAttribute("role", "status");
      let working = false;
      const save = button("검토한 질문으로 저장", async () => {
        const token = generation, request = draftRequest;
        const current = () => live(token) && request === draftRequest && section.isConnected;
        if (working || !current()) return;
        const keys = role => [...roles].filter(([, entry]) => entry.select.value === role).map(([key]) => key);
        const student = keys("student"), reply = keys("staff");
        if (!student.length || (reply.length && reply[0] < student[0])) {
          feedback.textContent = "첫 대화를 학생 질문으로 포함하고 질문·답변 순서를 확인해 주세요."; return;
        }
        const body = {
          schema_version: "kakao-report-adoption/1.0", source_binding_id: draft.source_binding_id,
          batch_id: draft.batch_id, child_id: draft.child_id, group_ordinal: ordinal,
          student_message_keys: student, reply_message_keys: reply,
          confirmed_photos: [...photoTargets].filter(([, target]) => target.value)
            .map(([photo_key, target]) => ({photo_key, message_key: target.value})),
        };
        working = true; save.disabled = true; inputs.disabled = true;
        feedback.textContent = "검토한 질문을 저장하고 있습니다.";
        try {
          // Same scope and exact selection keep their key across redirects, reloads and retries.
          const bytes = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(body)));
          if (!current()) return;
          const key = "kakao-adopt-" + Array.from(new Uint8Array(bytes), v => v.toString(16).padStart(2, "0")).join("");
          const saved = await api(BASE + "/adopt", {method: "POST", mutation: true, body, headers: {"Idempotency-Key": key}});
          if (!current()) return;
          if (saved?.action !== "ADOPT" || saved.source_binding_id !== binding || saved.batch_id !== draft.batch_id ||
              saved.child_id !== draft.child_id || saved.group_ordinal !== ordinal ||
              !/^kakaoroom_[0-9a-f]{32}$/.test(saved.room_id) || !/^kakaoquestion_[0-9a-f]{32}$/.test(saved.question_id) ||
              !/^kakaoquestionrev_[0-9a-f]{32}$/.test(saved.question_revision_id)) throw new Error("다른 질문이 반환됐습니다.");
          feedback.textContent = "질문을 저장했습니다. 질문 검토에서 수정하거나 PDF 자료에 넣을 수 있습니다.";
          save.replaceWith(button("저장한 질문 열기", () => { if (current()) void onOpenQuestion(saved); }, "button primary"));
        } catch (error) {
          if (!current()) return;
          if (DENIED.has(error?.code)) { clearPrivate(); note("이 채널의 질문을 저장할 권한이 없습니다.", true); return; }
          feedback.textContent = {
            KAKAO_ARCHIVE_CANDIDATE_ALREADY_REGISTERED: "이미 저장된 질문입니다. 질문 검토에서 기존 질문을 열어 주세요.",
            KAKAO_REPORT_REVIEW_SELECTION_INVALID: "질문·답변의 순서나 사진 위치를 확인해 주세요. 다른 대화 범위의 사진은 붙일 수 없습니다.",
          }[error?.code] || `저장 결과를 확인하지 못했습니다. 같은 내용으로 다시 확인할 수 있습니다. ${explainError(error)}`;
          save.disabled = false; inputs.disabled = false;
        } finally { working = false; }
      }, "button primary");
      section.append(inputs, save, feedback);
    });
    return section;
  }
  function renderDraft(draft) {
    const byMessage = new Map(draft.messages.map(message => [message.key, message]));
    const photos = new Map(), unlinked = [];
    for (const photo of draft.photos) {
      if (photo.message_key === null) unlinked.push(photo);
      else {
        const list = photos.get(photo.message_key) || [];
        list.push(photo); photos.set(photo.message_key, list);
      }
    }
    function message(key) {
      const item = byMessage.get(key); if (!item) throw new Error("메시지 표시 정보 오류");
      const block = el("div", undefined, "kakao-report-message");
      block.append(el("span", `${ROLE[item.known_role] || "역할 미확인"} · ${item.local_date}${item.time_basis === "VERIFIED_KST" ? "" : " (기록 날짜 미검증)"}`, "muted-label"),
        el("p", item.text || (item.kind === "PHOTO_MARKER" ? "사진 메시지" : "내용 없음")));
      for (const photo of photos.get(key) || []) block.append(photoCard(draft, photo));
      return block;
    }
    view.draft.replaceChildren(el("h2", `${draft.student_name} · 검토 초안`),
      el("p", "자동으로 묶은 질문·답변 후보입니다. 사람 검토 전이며 정본이나 PDF로 확정되지 않았습니다.", "muted-label"));
    if (draft.photos.length) {
      view.draft.append(el("p", `보관 사진 ${draft.photos.length}장 · 질문·답변에 표시 ${draft.photos.length - unlinked.length}장 · 미연결 ${unlinked.length}장`, "muted-label"));
    } else {
      view.draft.append(el("p", "이 초안에서 열 수 있는 보관 사진이 없습니다.", "muted-label"));
    }
    if (draft.media_incomplete) view.draft.append(el("p", "받지 못했거나 연결을 확인하지 못한 사진이 있습니다.", "form-message"));
    if (unlinked.length) {
      const details = el("details", undefined, "kakao-report-group");
      details.open = true;
      details.append(el("summary", `아직 연결하지 못한 사진 ${unlinked.length}개`), el("p", "어느 질문에 속하는지 확정하지 않았으며, 기간도 확인되지 않았을 수 있습니다.", "muted-label"),
        ...unlinked.map(photo => photoCard(draft, photo))); view.draft.append(details);
    }
    draft.groups.forEach((group, index) => {
      const card = el("section", undefined, "kakao-report-group");
      card.append(el("h3", `질문 후보 ${index + 1}`), ...group.student_message_keys.map(message),
        el("h4", "답변 후보"), ...(group.reply_message_keys.length ? group.reply_message_keys.map(message) : [el("p", "연결된 답변이 없습니다.", "muted-label")]));
      const messages = new Set([...group.student_message_keys, ...group.reply_message_keys]);
      const choices = draft.photos.entries();
      const reviewPhotos = [...choices].filter(([, photo]) => photo.key.startsWith("P") &&
        (photo.relationship === "UNLINKED" || (photo.relationship === "SUGGESTED" && messages.has(photo.message_key))));
      card.append(reviewGroup(draft, group, index + 1, byMessage, reviewPhotos));
      view.draft.append(card);
    });
    if (!draft.groups.length) view.draft.append(el("p", "자동으로 묶은 질문이 없습니다. 아래 미분류 자료를 확인할 수 있습니다.", "empty-state"));
    if (draft.unresolved_message_keys.length) {
      const details = el("details", undefined, "kakao-report-group");
      details.append(el("summary", `미분류 대화 ${draft.unresolved_message_keys.length}개`), ...draft.unresolved_message_keys.map(message)); view.draft.append(details);
    }
  }
  return {install, setContext, setVisible};
}
