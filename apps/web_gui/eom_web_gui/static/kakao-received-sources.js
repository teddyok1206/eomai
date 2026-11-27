const PATH = "/kakao-archive/manual-captures/supervised-sources";
const OP = /^kakaosupervised_[a-f0-9]{32}$/;
const REV = /^kakaosourcerev_[a-f0-9]{32}$/;
const LEASE = /^kakaoremotelease_[a-f0-9]{32}$/;
const SHA = /^sha256:[a-f0-9]{64}$/;
const TERMINAL = Object.freeze({FILES_RECEIVED:"수집 완료", FAILED:"수집 실패 전 받은 파일", STOPPED:"중지 전 받은 파일"});
const REFUSED = new Set(["API_PRECONDITION_FAILED", "KAKAO_ARCHIVE_PRECONDITION_FAILED",
  "KAKAO_ARCHIVE_PERMISSION_DENIED", "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND", "KAKAO_ARCHIVE_BINDING_RETIRED",
  "KAKAO_ARCHIVE_ROOM_RETIRED", "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT", "KAKAO_ARCHIVE_MANUAL_CAPTURE_UNAVAILABLE",
  "KAKAO_ARCHIVE_SUPERVISED_SOURCE_INVALID"]);

const sameScope = (result, scope) => result?.source_binding_id === scope.source_binding_id && result.room_id === scope.room_id;
const count = (value, max) => Number.isInteger(value) && value >= 0 && value <= max;
const validTime = value => typeof value === "string" && Number.isFinite(Date.parse(value));
const validReceipt = entry => OP.test(entry?.operation_id) && REV.test(entry.source_revision_id) &&
  count(entry.resource_version, 2147483647) && entry.resource_version > 0 && count(entry.row_count, 100000) && validTime(entry.observed_at);

function checkedPage(value, scope) {
  const {head, ready, registered} = value || {};
  if (!sameScope(value?.scope, scope) || !count(head?.resource_version, 2147483647) ||
      !(head.resource_version === 0 ? head.source_revision_id === null : REV.test(head.source_revision_id)) ||
      !Array.isArray(ready) || ready.length > 32 || !Array.isArray(registered) || registered.length > 32 ||
      typeof value.truncated !== "boolean" || !registered.every(validReceipt) || !ready.every(entry =>
        OP.test(entry?.pin?.operation_id) && LEASE.test(entry.pin.manual_lease_id) && SHA.test(entry.pin.handoff_sha256) &&
        Object.hasOwn(TERMINAL, entry.terminal_state) && count(entry.received_photos, 6) && validTime(entry.observed_at))) {
    throw new Error("받은 자료 목록 형식이 올바르지 않습니다.");
  }
  const ids = new Set([...ready.map(row => row.pin.operation_id), ...registered.map(row => row.operation_id)]);
  if (ids.size !== ready.length + registered.length) throw new Error("중복된 수집이 표시됐습니다.");
  return value;
}

export function createKakaoReceivedSources({document, api, explainError, onPage}) {
  let root, view = null;
  const date = new Intl.DateTimeFormat("ko-KR", {timeZone:"Asia/Seoul", dateStyle:"short", timeStyle:"short"});
  function node(tag, text, className) {
    const el = document.createElement(tag);
    el.textContent = text;
    if (className) el.className = className;
    return el;
  }
  function button(label, click, disabled = false) {
    const el = node("button", label, "button secondary");
    el.type = "button"; el.disabled = disabled; el.addEventListener("click", click);
    return el;
  }
  function render() {
    if (!root) return;
    root.hidden = !view;
    if (!view) { root.replaceChildren(); return; }
    const current = view, page = current.page;
    const status = node("p", current.feedback, "form-message"); status.setAttribute("role", "status");
    root.replaceChildren(node("h3", "학생 보관에 등록"),
      node("p", `선택한 대화방: ${current.label}`, "muted-label"), status);
    if (current.pending && !current.saving) {
      root.append(button("같은 등록 요청 확인", () => void save(current), current.loading));
    }
    if (!page) {
      if (!current.loading && !current.saving && !current.pending) {
        root.append(button("등록할 자료 다시 확인", () => void refresh()));
      }
      return;
    }
    const list = node("div", "");
    if (page.ready.length > 1) list.append(node("p", "연속 수집은 먼저 받은 자료부터 등록해 주세요.", "muted-label"));
    for (const row of page.ready) {
      const entry = node("div", "", "kakao-list-row");
      entry.append(node("span", `${date.format(new Date(row.observed_at))} · ${TERMINAL[row.terminal_state]} · 대화 CSV와 사진 후보 ${row.received_photos}장`),
        button("이 수집 등록", () => begin(current, row), current.loading || current.saving || Boolean(current.pending)));
      list.append(entry);
    }
    for (const receipt of page.registered) {
      list.append(node("p", `${date.format(new Date(receipt.observed_at))} · 등록됨 · 대화 ${receipt.row_count}행`, "kakao-list-row"));
    }
    if (!page.ready.length && !page.registered.length) list.append(node("p", current.mapped
      ? "등록할 수 있는 수집이 없습니다. 열린 창에서 받은 자료를 확인해 주세요."
      : "이 대화방에 학생을 먼저 연결해 주세요.", "empty-state"));
    if (page.truncated) list.append(node("p", "최근에 확인할 수 있는 수집만 표시합니다.", "muted-label"));
    if (page.ready.length) list.append(node("p", "위치가 확인되지 않은 사진은 질문에 붙이지 않고 검토 후보로 보관합니다.", "muted-label"));
    root.append(list);
  }
  async function refresh({preserveFeedback = false} = {}) {
    const current = view;
    if (!current || current.loading || current.saving) return;
    current.loading = true;
    if (!preserveFeedback) current.feedback = "등록할 자료와 이미 저장된 기록을 확인하고 있습니다.";
    render();
    try {
      const result = await api(`${PATH}?${new URLSearchParams(current.scope)}`);
      if (view !== current) return;
      current.page = checkedPage(result, current.scope);
      onPage?.(current.page);
      const pending = current.pending;
      if (pending && current.page.registered.some(row => row.operation_id === pending.pin.operation_id &&
          row.resource_version === pending.expected_head.resource_version + 1)) {
        current.pending = null;
        current.feedback = "같은 수집이 이미 등록된 것을 확인했습니다.";
      } else if (!preserveFeedback && !pending) current.feedback = "";
      else if (!preserveFeedback) current.feedback = "같은 등록 요청을 다시 확인할 수 있습니다.";
    } catch (error) {
      if (view !== current) return;
      current.page = null;
      current.feedback = `등록할 자료를 확인하지 못했습니다. ${explainError(error)}`;
    } finally {
      if (view === current) { current.loading = false; render(); }
    }
  }
  function begin(current, row) {
    if (view !== current || current.loading || current.saving || current.pending || !current.page?.ready.includes(row)) return;
    current.pending = {scope:current.scope, pin:row.pin, expected_head:current.page.head};
    void save(current);
  }
  async function save(current) {
    if (view !== current || !current.pending || current.saving || current.loading) return;
    const body = current.pending;
    current.saving = true; current.feedback = "선택한 수집을 확인해 학생 보관 자료로 등록하고 있습니다."; render();
    let refreshAfter = false;
    try {
      const outcome = await api(PATH, {method:"POST", mutation:true, body,
        headers:{"If-Match":`"v${body.expected_head.resource_version}"`,
          "Idempotency-Key":`kakao:supervised-source:${body.pin.operation_id}`}});
      if (view !== current) return;
      if (!sameScope(outcome?.scope, body.scope) || !validReceipt(outcome.receipt) ||
          outcome.receipt.operation_id !== body.pin.operation_id ||
          outcome.receipt.resource_version !== body.expected_head.resource_version + 1 || typeof outcome.replayed !== "boolean") {
        throw new Error("등록한 수집과 응답이 일치하지 않습니다.");
      }
      current.pending = null; current.page = null; refreshAfter = true;
      current.feedback = "원본을 등록했습니다. 학생 보관 폴더는 이어서 갱신되며, 사진 연결은 보고서 초안에서 검토할 수 있습니다.";
    } catch (error) {
      if (view !== current) return;
      if (REFUSED.has(error?.code)) {
        current.pending = null; current.page = null; refreshAfter = true;
        current.feedback = `등록하지 못했습니다. 현재 자료를 다시 확인해 주세요. ${explainError(error)}`;
      } else current.feedback = `결과를 확인하지 못했습니다. 같은 등록 요청으로 확인해 주세요. ${explainError(error)}`;
    } finally {
      if (view === current) { current.saving = false; render(); }
    }
    if (view === current && refreshAfter) await refresh({preserveFeedback:true});
  }
  return {
    install(container) {root = container; root.classList.add("kakao-bootstrap"); render();},
    setScope(owner, room) {
      const key = owner && room ? `${owner}/${room.source_binding_id}/${room.room_id}/${room.mapping?.mapping_revision_id || ""}` : null;
      if (key === (view?.key || null)) return;
      view = key ? {key, scope:{source_binding_id:room.source_binding_id, room_id:room.room_id},
        mapped:room.mapping?.state === "MAPPED", label:room.display_name, page:null, pending:null,
        loading:false, saving:false, feedback:""} : null;
      render();
      if (view) void refresh();
    },
    refresh,
  };
}
