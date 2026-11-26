// Student enrollment: no access to the collector, original conversations, or photos.
const BASE = "/kakao-archive/roster";
const WRITES = new Set(["ADD_SCHOOL", "ENROLL", "SET_STAFF"]);
const FINISHED_ERRORS = new Set(["WEB_REQUEST_INVALID", "API_REQUEST_INVALID", "KAKAO_ARCHIVE_REQUEST_INVALID",
  "KAKAO_ARCHIVE_PERMISSION_DENIED", "PERMISSION_DENIED", "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT",
  "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND", "HTTP_403", "HTTP_422"]);

export function createKakaoRoster({document, api, explainError}) {
  let root, owner = null, active = false, generation = 0, channel = null;
  let schoolSequence = 0, studentSequence = 0, staffSequence = 0;
  let enrollIntent = null, enrolling = false;
  const ui = {};

  function el(tag, text, className = "") {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function addField(parent, title, control) {
    const label = el("label", title); label.append(control); parent.append(label);
    return control;
  }
  function button(text, fn, className = "button quiet") {
    const result = el("button", text, className);
    result.type = fn ? "button" : "submit";
    if (fn) result.addEventListener("click", fn);
    return result;
  }
  function input(type = "text", maxLength = 128, required = false) {
    const result = el("input"); result.type = type; result.maxLength = maxLength; result.required = required;
    result.autocomplete = "off";
    return result;
  }
  function note(value, error = false) {
    ui.note.textContent = value;
    ui.note.classList.toggle("error", error);
  }
  function live(token) { return active && owner !== null && token === generation; }
  function command({idempotency_key, ...body}) {
    const write = WRITES.has(body.action);
    const headers = write ? {"Idempotency-Key": idempotency_key ?? `kakao-roster-${globalThis.crypto.randomUUID()}`} : undefined;
    return api(BASE + (write ? "/commands" : "/query"), {method: "POST", mutation: true, body, headers});
  }
  function scoped(action, extra = {}) { return {action, source_binding_id: channel.source_binding_id, ...extra}; }
  function schoolText(row) { return row.area ? `${row.display_name} · ${row.area}` : row.display_name; }
  function option(label, value) { const node = el("option", label); node.value = value; return node; }
  function emptyList(node, text) { node.replaceChildren(el("p", text, "empty-state")); }

  function install(target) {
    root = target;
    const heading = el("h2", "학생 관리"); heading.id = "kakao-roster-heading";
    root.setAttribute("aria-labelledby", heading.id);
    ui.channels = el("select");
    ui.channels.addEventListener("change", () => selectChannel(ui.channelRows.get(ui.channels.value)));
    ui.reload = button("명부 새로고침", () => void refresh());
    const header = el("div", undefined, "kakao-panel-header"); header.append(heading, ui.reload);
    ui.note = el("p", "", "form-message"); ui.note.setAttribute("role", "status");
    const chooser = el("div", "", "form-grid"); addField(chooser, "담당 채널", ui.channels);
    ui.work = el("div", "", "kakao-roster-work"); ui.work.hidden = true;

    const schoolSearch = el("form", "", "kakao-student-edit");
    ui.schoolSearch = addField(schoolSearch, "학교 찾기", input());
    ui.find = button("찾기"); schoolSearch.append(ui.find);
    schoolSearch.addEventListener("submit", event => {
      event.preventDefault(); if (!enrollIntent) void schools(ui.schoolSearch.value.trim() || null);
    });
    const form = el("form", "", "form-grid");
    ui.name = addField(form, "학생 이름", input("text", 128, true));
    ui.phone = addField(form, "전화번호", input("tel", 32, true));
    ui.phone.minLength = 7; ui.phone.placeholder = "010-0000-0000";
    ui.school = addField(form, "학교", el("select")); ui.school.required = true;
    ui.save = button("학생 등록", null, "button primary"); form.append(ui.save);
    form.addEventListener("submit", event => { event.preventDefault(); void enroll(); });

    ui.schoolDetails = el("details", "", "kakao-settings");
    const schoolAdd = el("form", "", "kakao-student-edit");
    ui.newSchool = addField(schoolAdd, "학교 이름", input("text", 128, true));
    ui.schoolArea = addField(schoolAdd, "지역 (선택)", input("text", 96));
    ui.addSchool = button("학교 추가"); schoolAdd.append(ui.addSchool);
    ui.schoolDetails.append(el("summary", "목록에 없는 학교 추가"), schoolAdd);
    schoolAdd.addEventListener("submit", event => { event.preventDefault(); void addSchool(); });

    ui.students = el("div");
    ui.more = button("학생 더 보기", () => void students(ui.next, true)); ui.more.hidden = true;
    const studentsArea = el("section");
    studentsArea.append(el("h3", "등록 학생"), ui.students, ui.more);

    ui.staff = el("details", "", "kakao-settings"); ui.staff.hidden = true;
    ui.staff.append(el("summary", "채널 담당자 배정"),
      el("p", "관리자 설정에서 계정에 ‘Q&A’ 역할을 먼저 추가한 뒤 이 채널에 배정하세요. 담당자는 배정된 채널에서만 학생과 학교를 등록할 수 있습니다.", "muted-label"));
    ui.staffRows = el("div", "", "control-list"); ui.staff.append(ui.staffRows);
    ui.staff.addEventListener("toggle", () => { if (ui.staff.open) void staff(); });
    ui.work.append(schoolSearch, form, ui.schoolDetails, studentsArea, ui.staff);
    const access = el("p", "‘Q&A’ 역할을 받은 조교는 배정된 채널에서만 학생을 등록하고 학교 목록을 관리할 수 있습니다.", "field-help");
    root.replaceChildren(header, access, chooser, ui.note, ui.work);
  }

  function syncEnroll() {
    if (!root) return;
    for (const control of [ui.name, ui.phone, ui.school, ui.schoolSearch, ui.find, ui.addSchool]) {
      control.disabled = Boolean(enrollIntent);
    }
    ui.channels.disabled = enrolling || Boolean(enrollIntent);
    ui.save.disabled = enrolling;
    ui.save.textContent = enrollIntent && !enrolling ? "같은 등록 요청 확인" : "학생 등록";
  }

  function clearChannel({keepIntent = false} = {}) {
    channel = null; generation++; ui.work.hidden = true;
    enrolling = false;
    ui.staff.open = false; ui.staffRows.replaceChildren(); ui.students.replaceChildren();
    ui.school.replaceChildren(); ui.more.hidden = true; ui.next = null;
    if (!keepIntent) {
      enrollIntent = null; ui.name.value = ""; ui.phone.value = "";
      ui.schoolSearch.value = ""; ui.newSchool.value = ""; ui.schoolArea.value = "";
    } else if (enrollIntent) {
      ui.phone.value = "";
    }
    syncEnroll();
  }

  async function refresh() {
    if (!owner || !active) return;
    const preferred = enrollIntent?.command.source_binding_id ?? channel?.source_binding_id;
    if (enrolling) return;
    clearChannel({keepIntent: Boolean(enrollIntent)});
    const token = generation;
    ui.channels.replaceChildren(); ui.reload.disabled = true;
    note("담당 채널을 확인하고 있습니다.");
    try {
      const value = await command({action: "CHANNELS"});
      if (!live(token)) return;
      ui.channelRows = new Map(value.items.map(row => [row.source_binding_id, row]));
      ui.channels.replaceChildren(option("채널을 선택해 주세요", ""),
        ...value.items.map(row => option(row.display_name, row.source_binding_id)));
      const selected = ui.channelRows.get(preferred) ?? (value.items.length === 1 ? value.items[0] : null);
      if (selected) selectChannel(selected, {restore: Boolean(enrollIntent && selected.source_binding_id === preferred)});
      else {
        enrollIntent = null; syncEnroll();
        note(value.items.length ? "학생을 등록할 채널을 선택해 주세요." : "배정된 채널이 없습니다. 관리자에게 채널 배정을 요청해 주세요.");
      }
    } catch (error) {
      if (live(token)) note(`담당 채널을 열지 못했습니다. ${explainError(error)}`, true);
    } finally { if (active && owner !== null) ui.reload.disabled = false; }
  }

  function selectChannel(row, {restore = false} = {}) {
    clearChannel({keepIntent: restore});
    if (!row || !active) return;
    channel = row; ui.channels.value = row.source_binding_id;
    ui.work.hidden = false; ui.staff.hidden = !row.can_manage_staff;
    note(restore ? "이전에 보낸 학생 등록의 결과를 확인해 주세요." : "");
    void schools(); void students();
  }

  async function schools(search = null, added = null) {
    const token = generation, sequence = ++schoolSequence, prior = added?.school_id ?? ui.school.value;
    try {
      const value = await command(scoped("FIND_SCHOOLS", {search}));
      if (!live(token) || sequence !== schoolSequence) return;
      const entries = new Map(value.items.map(row => [row.school_id, row]));
      if (added) entries.set(added.school_id, added);
      if (enrollIntent && !entries.has(enrollIntent.command.school_id)) {
        ui.school.replaceChildren(option("기존 요청의 학교", enrollIntent.command.school_id));
      } else {
        ui.school.replaceChildren(option("학교를 선택해 주세요", ""),
          ...[...entries.values()].map(row => option(schoolText(row), row.school_id)));
      }
      ui.school.value = enrollIntent?.command.school_id ?? (entries.has(prior) ? prior : "");
      if (search && !entries.size) note("일치하는 학교가 없습니다. 이름을 다시 찾거나 학교를 추가해 주세요.");
    } catch (error) { if (live(token)) note(explainError(error), true); }
  }

  async function addSchool() {
    if (!active || !channel || enrollIntent || ui.addSchool.disabled) return;
    const token = generation;
    ui.addSchool.disabled = true;
    try {
      const value = await command({action: "ADD_SCHOOL", command: {
        schema_version: "kakao-school-create/1.0", source_binding_id: channel.source_binding_id,
        display_name: ui.newSchool.value.trim(), area: ui.schoolArea.value.trim() || null,
      }});
      if (!live(token)) return;
      ui.newSchool.value = ""; ui.schoolArea.value = ""; ui.schoolSearch.value = ""; ui.schoolDetails.open = false;
      await schools(null, value.school);
    } catch (error) { if (live(token)) note(explainError(error), true); }
    finally { if (live(token)) syncEnroll(); }
  }

  async function students(cursor = null, append = false) {
    const token = generation, sequence = ++studentSequence;
    ui.more.disabled = true;
    if (!append) emptyList(ui.students, "학생 명부를 불러오고 있습니다.");
    try {
      const value = await command(scoped("STUDENTS", {cursor}));
      if (!live(token) || sequence !== studentSequence) return;
      let box = append ? ui.students.querySelector("ul") : null;
      if (!box) { box = el("ul", "", "kakao-roster-list"); ui.students.replaceChildren(box); }
      for (const row of value.items) {
        const line = el("li"); line.append(el("strong", row.display_name),
          el("span", schoolText(row.school)), el("span", `전화 끝 ${row.phone_last4}`, "muted-label"));
        box.append(line);
      }
      if (!box.children.length) emptyList(ui.students, "등록된 학생이 없습니다.");
      ui.next = value.next_cursor; ui.more.hidden = !ui.next;
    } catch (error) { if (live(token)) note(explainError(error), true); }
    finally { if (live(token) && sequence === studentSequence) ui.more.disabled = false; }
  }

  async function enroll() {
    if (!active || !channel || enrolling || (!enrollIntent && !ui.school.value)) return;
    const token = generation;
    enrollIntent ??= {action: "ENROLL", idempotency_key: `kakao-roster-${globalThis.crypto.randomUUID()}`,
      command: {schema_version: "kakao-student-register/1.0", source_binding_id: channel.source_binding_id,
        display_name: ui.name.value.trim(), phone: ui.phone.value.trim(), school_id: ui.school.value}};
    enrolling = true; syncEnroll();
    note("학생을 등록하고 있습니다.");
    try {
      const value = await command(enrollIntent);
      if (!live(token)) return;
      enrollIntent = null;
      ui.name.value = ""; ui.phone.value = "";
      note(`${value.student.display_name} 학생을 등록했습니다.`);
      await students();
    } catch (error) {
      if (!live(token)) return;
      if (FINISHED_ERRORS.has(error?.code)) {
        enrollIntent = null;
        note(`학생을 등록하지 못했습니다. ${explainError(error)}`, true);
      } else {
        note("등록 결과를 확인하지 못했습니다. 새로 입력하지 말고 ‘같은 등록 요청 확인’을 눌러 주세요.", true);
      }
    } finally { if (live(token)) { enrolling = false; syncEnroll(); } }
  }

  async function staff() {
    if (!channel?.can_manage_staff || !active) return;
    const token = generation, sequence = ++staffSequence;
    try {
      const value = await command(scoped("STAFF"));
      if (!live(token) || sequence !== staffSequence) return;
      ui.staffRows.replaceChildren();
      if (!value.items.length) emptyList(ui.staffRows, "Q&A 역할을 가진 계정이 없습니다.");
      for (const row of value.items) {
        const line = el("div", "", "kakao-panel-header");
        const label = el("span", `${row.display_name} (${row.username})${row.granted && !row.has_qna_role ? " · 역할 없음" : ""}`);
        const action = button(row.granted ? "배정 해제" : "채널 배정", async () => {
          if (!live(token) || action.disabled) return;
          action.disabled = true;
          try {
            await command(scoped("SET_STAFF", {operator_id: row.operator_id, grant: !row.granted,
              expected_resource_version: row.resource_version}));
            if (live(token)) note(row.granted ? "채널 배정을 해제했습니다." : "채널에 담당 계정을 배정했습니다.");
          } catch (error) { if (live(token)) note(explainError(error), true); }
          finally { if (live(token)) void staff(); }
        });
        action.disabled = !row.granted && !row.has_qna_role;
        line.append(label, action); ui.staffRows.append(line);
      }
    } catch (error) { if (live(token)) note(explainError(error), true); }
  }

  return {
    install,
    setOwner(next) {
      if (owner === next) return;
      owner = next;
      if (root) { clearChannel(); ui.channels.replaceChildren(); ui.channelRows = new Map(); note(""); }
    },
    open() { if (!active) { active = true; return refresh(); } },
    close({clear = false} = {}) {
      if (root && (active || clear)) {
        active = false;
        clearChannel({keepIntent: !clear && Boolean(enrollIntent)});
      }
    },
    refresh,
  };
}
