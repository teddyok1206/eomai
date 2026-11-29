// Only operator intent is retained in this tab; Catalog remains the authority.
const BASE = "/kakao-archive/collections/periodic";
const BINDING = /^kakaobinding_[0-9a-f]{32}$/, HASH = /^sha256:[0-9a-f]{64}$/;
const RUN = /^kakaorun_[0-9a-f]{32}$/;
const CONFIRMATION = /^kakao-capture-[0-9a-f-]{36}$/;
const REQUEST = "kakao-periodic-resume/1.0";
const ROSTER_REQUEST = "kakao-roster-schedule-resume/1.0";
const HIDDEN = new Set(["KAKAO_ARCHIVE_PERIODIC_DISABLED", "HTTP_404", "HTTP_403", "PERMISSION_DENIED",
  "OPERATOR_ADMIN_REQUIRED", "KAKAO_ARCHIVE_PERMISSION_DENIED", "KAKAO_ARCHIVE_RESOURCE_NOT_FOUND",
  "KAKAO_ARCHIVE_BINDING_RETIRED"]);
const REJECTED = new Set([...HIDDEN, "KAKAO_ARCHIVE_PERIODIC_PLAN_STALE", "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED",
  "KAKAO_ARCHIVE_PRECONDITION_FAILED", "API_PRECONDITION_FAILED", "KAKAO_ARCHIVE_IDEMPOTENCY_CONFLICT",
  "KAKAO_ARCHIVE_REQUEST_INVALID", "HTTP_409", "HTTP_412", "HTTP_422"]);
const validVersion = (n, max = 2147483647) => Number.isInteger(n) && n >= 1 && n <= max;

function checkpoint(result, bindingId) {
  if (result?.schema_version !== "kakao-periodic-window-view/1.0" || result.source_binding_id !== bindingId) {
    throw new Error("다른 채널의 수집 상태가 반환됐습니다.");
  }
  const row = result.window;
  if (row !== null && (!HASH.test(row?.window_key || "") || !["OPEN", "AUTH_REQUIRED"].includes(row.state) ||
      !validVersion(row.resource_version) || !Number.isInteger(row.room_count) || row.room_count < 1 || row.room_count > 10000 ||
      !Number.isInteger(row.next_ordinal) || row.next_ordinal < 0 || row.next_ordinal >= row.room_count ||
      !Number.isInteger(row.unresolved_rooms) || row.unresolved_rooms < 0 || row.unresolved_rooms > row.next_ordinal)) {
    throw new Error("주기 수집 상태를 확인하지 못했습니다.");
  }
  return row;
}

function rosterHold(result, bindingId, receiptRun = null) {
  const run = result?.failed_roster_run_id;
  if (result?.schema_version !== "kakao-roster-auth-hold-view/1.0" || result.source_binding_id !== bindingId ||
      !(run === null || RUN.test(run || "")) ||
      (receiptRun === null ? result.accepted_at !== null :
        (run !== receiptRun || typeof result.accepted_at !== "string" || !Number.isFinite(Date.parse(result.accepted_at))))) {
    throw new Error("요청한 목록 수집 상태가 반환되지 않았습니다.");
  }
  return run;
}

function stillPaused(view, body) {
  if (body.schema_version === ROSTER_REQUEST) {
    return !view.row && view.rosterRun === body.failed_roster_run_id;
  }
  return view.row?.state === "AUTH_REQUIRED" && view.row.window_key === body.window_key &&
    view.row.resource_version === body.expected_window_version;
}

function restore(raw, bindingId) {
  const saved = JSON.parse(raw), body = saved?.body;
  if (typeof saved?.submitted !== "boolean" || body?.source_binding_id !== bindingId ||
      !CONFIRMATION.test(body.confirmation_idempotency_key || "")) return null;
  const common = {schema_version:body.schema_version, source_binding_id:bindingId, confirmation_idempotency_key:body.confirmation_idempotency_key};
  if (body.schema_version === ROSTER_REQUEST && RUN.test(body.failed_roster_run_id || "")) {
    return {submitted:saved.submitted, body:{...common, failed_roster_run_id:body.failed_roster_run_id}};
  }
  if (body.schema_version === REQUEST && HASH.test(body.window_key || "") && validVersion(body.expected_window_version, 2147483646)) {
    return {submitted:saved.submitted, body:{...common, window_key:body.window_key, expected_window_version:body.expected_window_version}};
  }
  return null;
}

export function createKakaoPeriodicRecovery({document, api, explainError, storage = null}) {
  let root = null, scope = null, manualOpen = false, local = null;
  const posting = new Set();

  function remember(view, intent) {
    view.intent = intent;
    local = {key:view.key, intent};
    try {
      const store = storage ?? globalThis.sessionStorage;
      if (intent) store?.setItem(view.key, JSON.stringify(intent));
      else store?.removeItem(view.key);
    } catch { /* A blocked tab store does not affect authorization. */ }
  }
  function node(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  function button(label, action, disabled) {
    const element = node("button", label, "button quiet");
    element.type = "button"; element.disabled = disabled;
    element.addEventListener("click", () => void action());
    return element;
  }
  function draw() {
    if (!root) return;
    const view = scope;
    root.hidden = !view || view.hidden || !(view.loaded || view.intent?.submitted || view.message || view.readError);
    if (root.hidden) { root.replaceChildren(); return; }
    const row = view.row, paused = row?.state === "AUTH_REQUIRED" || Boolean(view.rosterRun), waiting = posting.has(view.key);
    const progress = view.rosterRun ? "카카오 로그인이 필요해 대화방 목록 수집이 멈췄습니다." :
      paused ? "카카오 로그인이 필요해 주기 수집이 멈췄습니다." :
      row ? "주기 수집이 진행 중입니다." : "진행 중인 주기 수집이 없습니다.";
    const live = node("p", view.message || view.readError || progress, `form-message${view.error || view.readError ? " error" : ""}`);
    live.setAttribute("role", "status"); live.setAttribute("aria-live", "polite");
    root.replaceChildren(node("h3", "주기 수집"), live);
    if (row) root.append(node("p", `${row.room_count}개 방 중 ${row.next_ordinal}개 처리 · 미확인 ${row.unresolved_rooms}개`, "muted-label"));
    if (paused && !view.intent?.submitted) root.append(node("p", view.intent ?
      (manualOpen ? "방 확인을 저장했습니다. 위에서 로그인 연결을 닫아 주세요." :
        view.rosterRun ? "방 확인을 저장했습니다. 다음 예약부터 수집을 다시 허용할 수 있습니다." :
          "방 확인을 저장했습니다. 이제 멈춘 방부터 이어서 수집할 수 있습니다.") :
      "위에서 카카오에 로그인해 같은 채널의 대화 CSV를 받은 뒤, ‘받은 자료 확인’에서 방을 확인하고 저장해 주세요.", "muted-label"));
    const actions = node("div", "", "kakao-actions");
    actions.append(button("주기 수집 상태 확인", () => observe(view), waiting || view.checking));
    if (paused || view.intent?.submitted) actions.append(button(
      view.intent?.submitted ? "같은 재개 요청 확인" : view.rosterRun ? "주기 수집 다시 허용" : "멈춘 방부터 재개",
      () => submit(view), waiting || view.checking || manualOpen || !view.intent,
    ));
    root.append(actions);
  }
  function attachConfirmation(view) {
    const key = view.confirmationKey;
    view.confirmationKey = null;
    if (!key || view.intent?.submitted) return;
    const row = view.row;
    const common = {source_binding_id:view.bindingId, confirmation_idempotency_key:key};
    if (view.rosterRun) remember(view, {submitted:false, body:{
      ...common, schema_version:ROSTER_REQUEST, failed_roster_run_id:view.rosterRun}});
    else if (row?.state === "AUTH_REQUIRED" && validVersion(row.resource_version, 2147483646)) {
      remember(view, {submitted:false, body:{...common, schema_version:REQUEST,
        window_key:row.window_key, expected_window_version:row.resource_version}});
    }
  }
  async function observe(view) {
    if (scope !== view || view.checking || posting.has(view.key)) return;
    view.checking = true; draw();
    try {
      const query = `source_binding_id=${encodeURIComponent(view.bindingId)}`;
      const row = checkpoint(await api(`${BASE}/active?${query}`), view.bindingId);
      if (scope !== view) return;
      let rosterRun = null;
      if (row === null) {
        try { rosterRun = rosterHold(await api(`${BASE}/roster-auth?${query}`), view.bindingId); }
        catch (error) { if (!HIDDEN.has(error?.code)) throw error; }
      }
      if (scope !== view) return;
      view.row = row; view.rosterRun = rosterRun; view.loaded = true; view.hidden = false; view.readError = "";
      if (view.intent && !view.intent.submitted && !stillPaused(view, view.intent.body)) remember(view, null);
      attachConfirmation(view);
    } catch (error) {
      if (scope !== view) return;
      view.hidden = HIDDEN.has(error?.code);
      if (view.hidden) view.confirmationKey = null;
      view.row = null; view.rosterRun = null;
      view.readError = view.hidden ? "" : `주기 수집 상태를 확인하지 못했습니다. ${explainError(error)}`;
    } finally { view.checking = false; draw(); }
  }
  async function submit(view) {
    if (scope !== view || view.hidden || manualOpen || view.checking || posting.has(view.key) || !view.intent ||
        (!view.intent.submitted && !stillPaused(view, view.intent.body))) return;
    const body = view.intent.body;
    const roster = body.schema_version === ROSTER_REQUEST;
    remember(view, {submitted:true, body});
    posting.add(view.key);
    view.message = roster ? "다음 예약에서 수집할 수 있는지 확인하고 있습니다." : "같은 방에서 이어서 수집할 수 있는지 확인하고 있습니다.";
    view.error = false; draw();
    let refresh = false;
    try {
      const result = await api(`${BASE}/${roster ? "roster-auth" : "resume"}`, {method:"POST", mutation:true, body,
        ...(roster ? {} : {headers:{"If-Match":`"v${body.expected_window_version}"`}})});
      let row = null;
      if (roster) rosterHold(result, view.bindingId, body.failed_roster_run_id);
      else {
        row = checkpoint(result, view.bindingId);
        if (row?.window_key !== body.window_key || row.state !== "OPEN" || row.resource_version !== body.expected_window_version + 1) {
          throw new Error("요청과 다른 재개 결과가 반환됐습니다.");
        }
      }
      remember(view, null);
      if (scope?.key === view.key) {
        scope.intent = null; scope.row = row; scope.rosterRun = null;
        scope.message = roster ? "다음 예약부터 수집을 허용했습니다. 실패한 예약은 그대로 남습니다." :
          "재개 요청을 저장했습니다. 완료된 방은 다시 수집하지 않습니다.";
        refresh = true;
      }
    } catch (error) {
      const refused = REJECTED.has(error?.code);
      if (refused) remember(view, null);
      if (scope?.key === view.key) {
        if (refused) scope.intent = null;
        scope.error = true;
        scope.message = error?.code === "KAKAO_ARCHIVE_PERIODIC_REAUTH_UNVERIFIED" ?
          "새 방 확인이나 원격 창 종료를 확인하지 못했습니다. 같은 채널에서 새 수신 자료로 다시 확인해 주세요." :
          refused ? `재개 요청을 수락하지 않았습니다. ${explainError(error)}` :
          `재개 요청의 처리 여부를 확인하지 못했습니다. 같은 요청으로 확인해 주세요. ${explainError(error)}`;
        refresh = refused;
      }
    } finally { posting.delete(view.key); draw(); }
    if (refresh && scope?.key === view.key) void observe(scope);
  }
  return {
    install(container) { root = container; root.setAttribute("aria-label", "주기 수집"); draw(); },
    setScope(owner, bindingId, allowed) {
      const key = allowed && owner && BINDING.test(bindingId || "") ? `eom-kakao-periodic-resume:${owner}:${bindingId}` : null;
      if (key && key === scope?.key) return;
      scope = null;
      if (key) {
        scope = {key, bindingId, row:null, rosterRun:null, intent:null, confirmationKey:null,
          loaded:false, hidden:false, message:"", error:false, readError:"", checking:false};
        try {
          scope.intent = local?.key === key ? local.intent : restore((storage ?? globalThis.sessionStorage)?.getItem(key), bindingId);
        } catch { /* Ignore stale or altered tab input. */ }
        void observe(scope);
      }
      draw();
    },
    setManualOpen(value) {
      if (value === manualOpen) return;
      manualOpen = value; draw();
      if (!value && scope) void observe(scope);
    },
    confirmRoom(bindingId, key) {
      if (scope?.bindingId !== bindingId || scope.hidden || scope.intent?.submitted || !CONFIRMATION.test(key)) return;
      scope.confirmationKey = key;
      if (scope.checking) return;
      // Pin the currently authorized paused version, not a cached running state.
      void observe(scope);
    },
  };
}
