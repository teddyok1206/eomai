// This controller never owns the remote frame or starts another browser.
const OPERATION = /^kakaosupervised_[a-f0-9]{32}$/;
const ACTIVE = new Set(["ACTIVE", "STOPPING"]);
const LABEL = Object.freeze({IDLE:"원격 화면에서 같은 대화방을 먼저 열어 주세요.",
  ACTIVE:"열린 창에서 대화와 사진을 가져오는 중입니다. 화면은 계속 볼 수 있어요.",
  STOPPING:"새 동작을 시작하지 않고, 진행 중인 다운로드를 정리합니다.",
  FILES_RECEIVED:"파일을 받았습니다. ‘받은 자료 확인’에서 내용을 확인해 주세요.",
  STOPPED:"수집을 중지했습니다.", FAILED:"수집을 완료하지 못했습니다."});
const REASON = Object.freeze({ROOM_NOT_OPEN:"원격 화면에서 아래에 표시된 방을 열어 주세요.",
  DEADLINE:"수집에 허용된 시간이 끝났습니다.", SESSION_ENDING:"원격 연결이 종료 중입니다.",
  MANUAL_TRANSFER_BUSY:"앞서 누른 다운로드가 끝난 뒤 다시 시도해 주세요.",
  CAPTURE_LIMIT:"이 연결에서 받을 수 있는 파일 한도에 도달했습니다.",
  INPUT_UNAVAILABLE:"원격 화면의 조작을 안전하게 전환하지 못했습니다."});

export function createKakaoSupervisedRoom({document, api, explainError, schedule, unschedule, onReceived, onBindingStale}) {
  let root = null, lease = null, selected = null, scope = null, timer = null;
  const nodes = {};
  function node(tag, text, className = "") {
    const element = document.createElement(tag); element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  function draw() {
    if (!root) return;
    root.hidden = !lease;
    nodes.room.textContent = scope ? `선택한 방: ${scope.roomName}` : "아래 대화방 목록에서 수집할 방을 선택해 주세요.";
    const value = scope?.value, running = ACTIVE.has(value?.state), busy = scope?.busy;
    const retry = scope?.pending;
    nodes.start.textContent = retry ? "같은 요청 확인" : "열린 창에서 이 방 수집";
    nodes.start.hidden = !scope || (running && !retry) || value?.control_restored === false;
    nodes.start.disabled = Boolean(busy || (!value && !retry));
    nodes.stop.hidden = !running;
    nodes.stop.disabled = Boolean(busy || value?.state === "STOPPING");
    nodes.refresh.hidden = !scope || Boolean(busy) || (Boolean(value) && !scope.message && !running);
    const retained = scope?.retained?.operation === value?.operation_id ? scope?.retained?.count : undefined;
    const files = retained === undefined ? "전체 보관 사진은 ‘받은 자료 확인’에서 확인해 주세요."
      : `보관한 사진 ${retained}장.`;
    const result = value?.csv_received || value?.photos_received ?
      ` 대화 CSV ${value.csv_received ? 1 : 0}개 보관. ${files} 화면 대상 확인 ${value.photos_received}장. 대화 속 위치와 전체 수집 범위는 별도 확인이 필요합니다.` : "";
    const unresolved = value?.unresolved_photo_count ? ` 화면 대상을 확인하지 못한 사진 후보 ${value.unresolved_photo_count}개.` : "";
    const reason = value?.reason === "TRANSFER_FAILED" ? (value.csv_received ?
      "대화 CSV는 보관했습니다. 사진 수집은 완료하지 못했습니다." :
      "대화 CSV를 받지 못했습니다. 원격 화면에 내보내기 메뉴가 열려 있다면 닫아 주세요.") :
      REASON[value?.reason] || "";
    const control = value?.control_restored === true ? " 원격 창을 다시 조작할 수 있습니다." :
      value?.control_restored === false ? " 원격 조작 복귀를 확인하지 못했습니다. 로그인 연결 상태를 확인해 주세요." : "";
    nodes.status.textContent = scope?.message || (value ?
      `${LABEL[value.state]} ${reason}${result}${unresolved}${control}`.trim() : "");
  }
  function watch() {
    if (timer !== null) unschedule(timer);
    timer = scope && ACTIVE.has(scope.value?.state) ? schedule(() => {timer = null; void request(scope, "STATUS");}, 3000) : null;
  }
  function synchronize() {
    if (scope && scope.leaseId === lease?.lease_id && (scope.pending || ACTIVE.has(scope.value?.state))) return;
    const key = selected && lease?.source_binding_id === selected.bindingId ? `${lease.lease_id}:${selected.roomId}` : null;
    if (key !== (scope?.key ?? null)) {
      scope = key ? {...selected, key, leaseId:lease.lease_id, value:null, message:"", busy:false, pending:null} : null;
      watch(); draw();
      if (scope) void request(scope, "STATUS");
    } else if (scope && selected) {
      // A fresh binding for the same open room applies to the next START only.
      scope.bindingVersion = selected.bindingVersion;
      scope.roomName = selected.roomName;
    }
    draw();
  }
  async function request(view, action) {
    if (!view || scope !== view || view.busy) return;
    if (action === "START" && !view.pending) {
      if (!view.value || ACTIVE.has(view.value.state) || view.value.control_restored === false) return;
      view.pending = {key:`kakao-window-${crypto.randomUUID()}`, body:{action, room_id:view.roomId, expected_binding_version:view.bindingVersion}};
    }
    if (action === "STOP" && view.value?.state !== "ACTIVE") return;
    const previous = view.value?.operation_id;
    const path = `/kakao-archive/manual-sessions/${view.leaseId}/room-read`;
    const query = new URLSearchParams({room_id:view.roomId});
    if (previous && ACTIVE.has(view.value?.state)) query.set("operation_id", previous);
    const pending = action === "STOP" ? {key:`kakao-stop-${previous}`, body:{action, room_id:view.roomId, operation_id:previous}} : view.pending;
    view.busy = true; view.message = ""; draw();
    try {
      const result = action === "STATUS" ? await api(`${path}?${query}`) : await api(path, {method:"POST", mutation:true,
        body:pending.body, headers:{"Idempotency-Key":pending.key}});
      if (scope !== view) return;
      if (result?.schema_version !== "kakao-supervised-room-view/1.0" || result.lease_id !== view.leaseId ||
          result.room_id !== view.roomId || !Object.hasOwn(LABEL, result.state) ||
          (result.state === "IDLE" ? result.operation_id !== null || action !== "STATUS" : !OPERATION.test(result.operation_id)) ||
          (action === "STOP" && result.operation_id !== previous)) throw new Error("다른 수집 상태가 반환됐습니다.");
      const newlyReceived = (result.csv_received || result.photos_received) &&
        (!view.value?.csv_received && !view.value?.photos_received || previous !== result.operation_id);
      view.value = result;
      if (action === "START") view.pending = null;
      if (newlyReceived) void onReceived?.();
    } catch (error) {
      if (scope !== view) return;
      if (action === "START" && ["KAKAO_ARCHIVE_SUPERVISED_LIMIT", "KAKAO_ARCHIVE_PRECONDITION_FAILED",
          "KAKAO_ARCHIVE_REMOTE_LEASE_EXPIRED", "KAKAO_ARCHIVE_REQUEST_INVALID", "KAKAO_ARCHIVE_PERMISSION_DENIED"].includes(error?.code)) view.pending = null;
      view.message = action === "START" && view.pending ? `접수 여부를 확인하지 못했습니다. 같은 요청으로 확인해 주세요. ${explainError(error)}` : explainError(error);
      if (action === "START" && error?.code === "KAKAO_ARCHIVE_PRECONDITION_FAILED" && onBindingStale) {
        try {
          const version = await onBindingStale(view.bindingId);
          if (scope === view && selected?.bindingId === view.bindingId && selected.roomId === view.roomId &&
              Number.isSafeInteger(version) && version > selected.bindingVersion) {
            selected = {...selected, bindingVersion:version};
            view.message = "최신 연결 설정을 확인했습니다. 원격 창을 닫지 않고 수집 버튼을 다시 누를 수 있습니다.";
          }
        } catch { /* The definitive precondition error stays visible; do not submit a new START. */ }
      }
    } finally {
      view.busy = false;
      if (scope === view) {
        synchronize();
        if (scope === view) {watch(); draw();}
      }
    }
  }
  return {
    install(container) {
      root = container; root.className = "kakao-supervised";
      nodes.room = node("p", "", "muted-label");
      nodes.status = node("p", "", "form-message"); nodes.status.setAttribute("role", "status");
      const actions = node("div", "", "kakao-actions");
      for (const [key, label, action] of [["start", "열린 창에서 이 방 수집", "START"], ["stop", "수집 중지", "STOP"], ["refresh", "수집 상태 확인", "STATUS"]]) {
        const button = node("button", label, key === "start" ? "button secondary" : "button quiet");
        button.type = "button"; button.addEventListener("click", () => void request(scope, action));
        nodes[key] = button; actions.append(button);
      }
      root.append(nodes.room, actions, nodes.status); draw();
    },
    setLease(value) {lease = value; synchronize();},
    setRetainedPhotos(page) {
      const value = scope?.value;
      if (!value?.operation_id || page?.scope?.source_binding_id !== scope.bindingId || page.scope.room_id !== scope.roomId) return;
      const entry = page.ready.find(row => row.pin.operation_id === value.operation_id && row.pin.manual_lease_id === scope.leaseId);
      if (entry && entry.received_photos >= value.photos_received) {
        scope.retained = {operation:value.operation_id, count:entry.received_photos};
        draw();
      }
    },
    setRoom(binding, room, permitted) {
      selected = permitted && room?.state === "ACTIVE" && room.identity_level === "MANUAL_CONFIRMED" &&
        room.source_binding_id === binding?.source_binding_id ? {bindingId:room.source_binding_id, roomId:room.room_id,
          roomName:room.display_name, bindingVersion:binding.resource_version} : null;
      synchronize();
    },
  };
}
