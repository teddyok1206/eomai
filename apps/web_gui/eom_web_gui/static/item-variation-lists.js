const RESOURCE = "/item-variation-lists";
const MAX_TARGETS = 50;

export function variationTarget(value, label) {
  const target = {
    item_id: value.item_id,
    item_revision_id: value.item_revision_id,
    item_manifest_sha256: value.item_manifest_sha256,
    label: label.replace(/[\x00-\x1f\x7f]+/gu, " ").trim().slice(0, 512) || "등록 문항",
  };
  if (!/^item_[0-9a-f]{32}$/u.test(target.item_id)
    || !/^itemrev_[0-9a-f]{32}$/u.test(target.item_revision_id)
    || !/^sha256:[0-9a-f]{64}$/u.test(target.item_manifest_sha256)) {
    throw new Error("등록된 문항의 정확한 버전을 읽지 못했습니다.");
  }
  return target;
}

export function addVariationTarget(targets, target) {
  const included = targets.find(row => row.item_id === target.item_id);
  if (included) {
    if (included.item_revision_id !== target.item_revision_id
      || included.item_manifest_sha256 !== target.item_manifest_sha256) {
      throw new Error("다른 버전이 이미 담겨 있습니다. 기존 버전을 뺀 뒤 다시 담아주세요.");
    }
    return targets;
  }
  if (targets.length === MAX_TARGETS) throw new Error("한 목록에 문항을 50개까지 담을 수 있습니다.");
  return [...targets, target];
}

export function createItemVariationLists({
  document, api, openDb, openLegacy, openResult, canUse, canStart = () => false, confirm,
}) {
  const $ = id => document.getElementById(id);
  let current = null, targets = [], pending = null, recent = [], cursor = null;
  let active = false, busy = false, epoch = 0, saveRequest = null, selectedLegacy = null;
  let run = null, runRequest = null, runTimer = null, loadingUnits = false;
  const runStates = {QUEUED: "대기", ADMITTING: "준비 중", GENERATING: "제작 중", REGISTERED: "등록 완료", FAILED: "실패"};

  function make(tag, text = "") {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  }
  function button(label, action, disabled = false) {
    const element = make("button", label);
    element.type = "button";
    element.className = "button quiet";
    element.disabled = disabled;
    element.addEventListener("click", action);
    return element;
  }
  function message(text, danger = false) {
    $("variation-list-message").textContent = text;
    $("variation-list-message").classList.toggle("tone-danger", danger);
  }
  function input() {
    return {
      schema_version: "item-variation-list-input/1.0",
      title: $("variation-list-title").value.trim(),
      variation_level: $("variation-list-level").value,
      targets,
    };
  }
  function dirty() {
    return current
      ? JSON.stringify(input()) !== JSON.stringify(current.input)
      : Boolean(targets.length || $("variation-list-title").value.trim());
  }
  const runPending = () => run?.children.some(child => ["QUEUED", "ADMITTING", "GENERATING"].includes(child.state));
  const outputPending = () => run?.children.some(child => child.state === "REGISTERED"
    && !child.hwpx_error_code && !["SUCCEEDED", "FAILED"].includes(child.hwpx_state));
  const mergePending = () => run?.children.every(child => child.hwpx_state === "SUCCEEDED")
    && !["SUCCEEDED", "FAILED"].includes(run.merged_hwpx_state);
  function renderRun() {
    $("variation-run-panel").hidden = !current || (!canStart() && !run);
    $("variation-run-start").disabled = busy || !current || !canStart() || dirty() || runPending();
    $("variation-run-unit").disabled = busy || !canStart();
    const completed = run?.children.filter(child => child.state === "REGISTERED").length ?? 0;
    $("variation-run-summary").textContent = run
      ? `${run.variation_level === "SHALLOW" ? "Shallow" : "Deep"} · ${completed}/${run.children.length}문항 등록`
      : "저장한 목록으로 변형을 시작할 수 있습니다.";
    const merged = $("variation-merged-output");
    merged.replaceChildren();
    if (run?.merged_hwpx_state === "SUCCEEDED") {
      const download = make("a", "합본 HWPX 다운로드");
      download.className = "button primary";
      download.href = `/studio/api/v1${RESOURCE}/runs/${encodeURIComponent(run.run_id)}/hwpx`;
      merged.append(download);
    } else if (run?.merged_hwpx_state === "FAILED") {
      merged.append(make("small", `합본 제작 실패 · ${run.merged_hwpx_error_code}`));
    } else if (mergePending()) {
      merged.append(make("small", "목록 순서대로 합본을 만드는 중입니다."));
    }
    $("variation-run-results").replaceChildren(...(run?.children || []).map(child => {
      const row = make("li", `${child.ordinal}번 · ${child.source_label} · ${runStates[child.state]}`);
      if (child.error_code) row.append(make("small",
        child.error_code === "VARIATION_CURRICULUM_REQUIRED"
          ? "원본 단원 없음: 기준 단원을 선택해 주세요."
          : `기술 코드: ${child.error_code}`));
      if (child.registration && openResult) {
        row.append(button("완성 문항 열기", async () => {
          try { await openResult(child.registration); }
          catch (error) { message(`완성 문항을 열지 못했습니다: ${error.message}`, true); }
        }));
      }
      if (child.hwpx_state === "SUCCEEDED" && child.hwpx_build_id) {
        const download = make("a", "HWPX 다운로드");
        download.className = "button secondary";
        download.href = `/studio/api/v1/hwpx/builds/${encodeURIComponent(child.hwpx_build_id)}/download`;
        row.append(download);
      } else if (child.hwpx_error_code) {
        row.append(make("small", `HWPX 제작 실패 · ${child.hwpx_error_code}`));
      } else if (child.registration) {
        row.append(make("small", "HWPX 준비 중"));
      }
      return row;
    }));
  }
  function scheduleRunPoll() {
    clearTimeout(runTimer);
    if (active && (runPending() || outputPending() || mergePending())) runTimer = setTimeout(() => { void refreshRun(); }, 5000);
  }
  async function refreshRun({latest = false} = {}) {
    const listId = current?.list_id, generation = epoch, runId = run?.run_id;
    if (!listId || (!latest && !runId) || !active) return;
    const path = latest
      ? `${RESOURCE}/${encodeURIComponent(listId)}/runs/latest`
      : `${RESOURCE}/runs/${encodeURIComponent(runId)}`;
    try {
      const view = await api(path);
      if (active && generation === epoch && listId === current?.list_id) {
        run = view;
        renderRun();
      }
    } catch (error) {
      if (active && generation === epoch && listId === current?.list_id
        && error.code !== "ITEM_VARIATION_RUN_NOT_FOUND") {
        message(`변형 상태 조회 실패: ${error.message}`, true);
      }
    } finally {
      if (generation === epoch && listId === current?.list_id) scheduleRunPoll();
    }
  }
  async function loadRunUnits() {
    const select = $("variation-run-unit");
    if (loadingUnits || select.options.length > 1 || !canStart()) return;
    loadingUnits = true;
    try {
      const outline = await api("/curriculum/editorial-outline");
      for (const unit of outline?.units || []) {
        if (!["LARGE", "MIDDLE"].includes(unit.level)) continue;
        const option = make("option", `${unit.code} ${unit.label}`);
        option.value = unit.key;
        select.append(option);
      }
    } catch {
      // The existing saved-list path stays usable when the curriculum is unavailable.
    } finally {
      loadingUnits = false;
    }
  }
  async function startRun() {
    if (!active || busy || !current || dirty() || !canStart() || runPending()) return;
    const listId = current.list_id;
    const body = {
      schema_version: "item-variation-run-input/1.0",
      list_version: current.version,
      curriculum_fallback_key: $("variation-run-unit").value || null,
    };
    const fingerprint = JSON.stringify([listId, body]);
    if (runRequest?.fingerprint !== fingerprint) {
      runRequest = {fingerprint, key: `studio:variation-run:${globalThis.crypto.randomUUID()}`};
    }
    const generation = ++epoch;
    busy = true;
    render();
    try {
      const view = await api(`${RESOURCE}/${encodeURIComponent(listId)}/runs`, {
        method: "POST", mutation: true, body, headers: {"Idempotency-Key": runRequest.key},
      });
      if (generation !== epoch) return;
      run = view;
      runRequest = null;
      message("변형 작업을 접수했습니다. 이 화면을 닫아도 작업은 계속됩니다.");
      scheduleRunPoll();
    } catch (error) {
      if (generation === epoch) message(`변형 시작 실패: ${error.message}`, true);
    } finally {
      busy = false;
      render();
    }
  }
  function order(index, offset) {
    const reordered = [...targets];
    [reordered[index], reordered[index + offset]] = [reordered[index + offset], reordered[index]];
    targets = reordered;
    render();
  }
  function render() {
    const rows = $("variation-targets");
    rows.replaceChildren();
    targets.forEach((target, index) => {
      const row = make("tr");
      const number = make("th", `${index + 1}번`);
      number.scope = "row";
      const actions = make("td");
      const remove = button("빼기", () => {
        targets = targets.filter((_, position) => position !== index);
        render();
      }, busy);
      const select = button("1:1 원본 선택", () => {
        selectedLegacy = target.item_revision_id;
        render();
      }, busy || selectedLegacy === target.item_revision_id);
      actions.append(
        button("위", () => order(index, -1), busy || index === 0),
        button("아래", () => order(index, 1), busy || index === targets.length - 1),
        remove, select,
      );
      row.append(number, make("td", target.label), actions);
      rows.append(row);
    });
    $("variation-target-empty").hidden = targets.length > 0;
    $("variation-target-count").textContent = `${targets.length}문항`;
    $("variation-target-pending").hidden = !pending;
    $("variation-target-pending-name").textContent = pending?.label || "";
    $("variation-target-accept").disabled = busy;
    $("variation-target-cancel").disabled = busy;
    $("variation-list-title").disabled = busy;
    $("variation-list-level").disabled = busy;
    $("variation-list-new").disabled = busy;
    $("variation-list-db").disabled = busy;
    $("variation-list-save").disabled = busy || !targets.length || !$("variation-list-title").value.trim() || !dirty();
    $("variation-list-legacy").disabled = busy || !targets.some(value => value.item_revision_id === selectedLegacy);
    const saved = $("variation-lists-saved");
    saved.replaceChildren(...recent.map(value => {
      const row = make("li");
      const open = button(`${value.title} · ${value.target_count}문항`, () => openSaved(value.list_id), busy);
      open.setAttribute("aria-pressed", String(current?.list_id === value.list_id));
      row.append(open);
      return row;
    }));
    $("variation-lists-more").hidden = !cursor;
    $("variation-lists-more").disabled = busy;
    renderRun();
  }
  async function refresh({append = false} = {}) {
    if (!canUse()) return;
    const generation = epoch;
    const query = append && cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
    try {
      const page = await api(RESOURCE + query);
      if (!active || epoch !== generation) return;
      const base = append ? recent : [];
      recent = Array.from(new Map([...base, ...page.values].map(value => [value.list_id, value])).values());
      cursor = page.next_cursor;
      render();
    } catch (error) {
      if (active && epoch === generation) message(`저장한 목록 조회 실패: ${error.message}`, true);
    }
  }
  function load(view) {
    if (current?.list_id !== view.list_id) {
      run = null;
      runRequest = null;
    }
    current = view;
    targets = [...view.input.targets];
    $("variation-list-title").value = view.input.title;
    $("variation-list-level").value = view.input.variation_level;
    selectedLegacy = null;
    saveRequest = null;
  }
  function acceptTarget() {
    if (!pending) return;
    try {
      const next = addVariationTarget(targets, pending);
      message(next === targets ? "이미 이 목록에 담긴 문항입니다." : "문항을 담았습니다. 목록 저장을 눌러 확정해 주세요.");
      targets = next;
      pending = null;
    } catch (error) {
      message(error.message, true);
    }
    render();
  }
  function mayDiscard() {
    return !dirty() || confirm("아직 저장하지 않은 목록 변경이 있습니다. 다른 목록을 여시겠어요?");
  }
  async function openSaved(id) {
    if (busy) return;
    if (current?.list_id === id && pending) {
      acceptTarget();
      return;
    }
    if (!mayDiscard()) return;
    const generation = ++epoch;
    busy = true;
    render();
    try {
      const view = await api(`${RESOURCE}/${encodeURIComponent(id)}`);
      if (epoch !== generation) return;
      load(view);
      if (canStart()) void refreshRun({latest: true});
      if (pending) acceptTarget();
      else message("저장한 목록을 열었습니다.");
    } catch (error) {
      if (epoch === generation) message(`목록 열기 실패: ${error.message}`, true);
    } finally {
      busy = false;
      render();
    }
  }
  function newList() {
    if (busy || !mayDiscard()) return;
    current = null;
    run = null;
    runRequest = null;
    ++epoch;
    clearTimeout(runTimer);
    targets = [];
    selectedLegacy = null;
    saveRequest = null;
    $("variation-list-title").value = "";
    $("variation-list-level").value = "SHALLOW";
    if (pending) acceptTarget();
    else message("새 목록을 작성하세요.");
    render();
    $("variation-list-title").focus();
  }
  async function save(event) {
    event.preventDefault();
    if (busy || !canUse() || !targets.length || !dirty()) return;
    const body = input(), before = current;
    const fingerprint = JSON.stringify([before?.list_id, before?.version, body]);
    if (saveRequest?.fingerprint !== fingerprint) {
      saveRequest = {fingerprint, key: `studio:variation:${globalThis.crypto.randomUUID()}`};
    }
    busy = true;
    render();
    message("변형 목록을 저장하고 있습니다.");
    try {
      const headers = {"Idempotency-Key": saveRequest.key};
      if (before) headers["If-Match"] = `"v${before.version}"`;
      const path = before ? `${RESOURCE}/${encodeURIComponent(before.list_id)}` : RESOURCE;
      const value = await api(path, {method: before ? "PUT" : "POST", mutation: true, headers, body});
      load(value);
      message("변형 목록을 저장했습니다.");
      await refresh();
    } catch (error) {
      message(error.code === "ITEM_VARIATION_LIST_VERSION_STALE"
        ? "다른 창에서 목록이 바뀌었습니다. 새 목록으로 보존하거나 저장본을 다시 열어주세요."
        : `목록 저장 실패: ${error.message}`, true);
    } finally {
      busy = false;
      render();
    }
  }
  async function legacy() {
    const target = targets.find(value => value.item_revision_id === selectedLegacy);
    if (busy || !target) return;
    busy = true;
    render();
    try { await openLegacy(target); }
    catch (error) { message(error.message, true); }
    finally { busy = false; render(); }
  }
  $("variation-list-form").addEventListener("submit", save);
  $("variation-list-form").addEventListener("input", render);
  $("variation-list-new").addEventListener("click", newList);
  $("variation-list-db").addEventListener("click", openDb);
  $("variation-target-accept").addEventListener("click", acceptTarget);
  $("variation-target-cancel").addEventListener("click", () => { pending = null; render(); });
  $("variation-lists-more").addEventListener("click", () => refresh({append: true}));
  $("variation-list-legacy").addEventListener("click", legacy);
  $("variation-run-start").addEventListener("click", startRun);

  return {
    open() {
      active = true;
      render();
      void refresh();
      void loadRunUnits();
      if (current && canStart()) void refreshRun({latest: true});
    },
    close() { active = false; clearTimeout(runTimer); },
    select(value, label) {
      if (!canUse()) return false;
      pending = variationTarget(value, label);
      message("담을 목록을 선택해 주세요.");
      return true;
    },
  };
}
