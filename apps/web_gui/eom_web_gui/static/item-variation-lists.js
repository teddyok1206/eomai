import {authoringMaterialRequirement, normalizeAuthoringGuidance, syncMaterialControls} from "./authoring-form.js";

const RESOURCE = "/item-variation-lists";
const MAX_TARGETS = 50;
const MODE_LABELS = {NEW: "신규", SHALLOW: "Shallow 변형", DEEP: "Deep 변형"};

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
  let current = null, entries = [], pending = null, recent = [], cursor = null;
  let active = false, busy = false, epoch = 0, saveRequest = null, selectedLegacy = null;
  let run = null, runRequest = null, runTimer = null, unitRequest = null;
  let preparation = null, preparationTimer = null;
  let editedEntry = null;
  let unitLabels = new Map();
  const runStates = {QUEUED: "대기", ADMITTING: "준비 중", GENERATING: "제작 중", REGISTERED: "등록 완료", FAILED: "실패"};
  const mode = () => $("variation-list-level").value;
  const targets = () => entries.flatMap(entry => entry.source ? [entry.source] : []);
  const manualCount = () => mode() === "NEW" ? entries.filter(entry => entry.settings).length : 0;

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
    const request = guidance();
    return {
      schema_version: "item-production-list-input/2.0",
      title: $("variation-list-title").value.trim(),
      mode: mode(),
      guidance: manualCount() && (request?.length || 0) < 10 ? null : request,
      entries: entries.map(({source, settings}) => ({source, settings})),
    };
  }
  function editable(saved) {
    if (saved.schema_version === "item-production-list-input/2.0") {
      return {schema_version: saved.schema_version, title: saved.title, mode: saved.mode,
        guidance: saved.guidance ?? null, entries: saved.entries};
    }
    return {
      schema_version: "item-production-list-input/2.0", title: saved.title,
      mode: saved.variation_level,
      guidance: null,
      entries: saved.targets.map(source => ({source, settings: null})),
    };
  }
  function dirty() {
    return current
      ? current.input.schema_version !== "item-production-list-input/2.0"
        || JSON.stringify(input()) !== JSON.stringify(editable(current.input))
      : Boolean(entries.length || $("variation-list-title").value.trim() || guidance());
  }
  function guidance() {
    return normalizeAuthoringGuidance($("variation-list-guidance").value) || null;
  }
  const prepared = () => !manualCount() && preparation?.state === "READY"
    && preparation.settings.length === entries.length && preparation.list_id === current?.list_id
    && preparation.list_version === current?.version && !dirty();
  function launchSchema() {
    if (entries.length && manualCount() === entries.length) return "item-production-run-input/3.0";
    return prepared() ? "item-production-run-input/2.0" : null;
  }
  const runPending = () => run?.children.some(child => ["QUEUED", "ADMITTING", "GENERATING"].includes(child.state));
  const outputPending = () => run?.children.some(child => child.state === "REGISTERED"
    && !child.hwpx_error_code && !["SUCCEEDED", "FAILED"].includes(child.hwpx_state));
  const mergePending = () => run?.children.every(child => child.hwpx_state === "SUCCEEDED")
    && !["SUCCEEDED", "FAILED"].includes(run.merged_hwpx_state);
  function renderRun() {
    $("variation-run-panel").hidden = !current || (!canStart() && !run);
    $("variation-run-start").disabled = busy || !current || !canStart() || !launchSchema() || dirty() || runPending();
    const completed = run?.children.filter(child => child.state === "REGISTERED").length ?? 0;
    $("variation-run-summary").textContent = run
      ? `${MODE_LABELS[run.variation_level]} · ${completed}/${run.children.length}문항 등록`
      : launchSchema() && !dirty() ? "준비된 설정으로 최대 3문항씩 제작합니다."
        : "설정이 준비되면 제작할 수 있습니다.";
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
      const row = make("li");
      const heading = make("div");
      heading.className = "variation-result-heading";
      const badge = make("span", runStates[child.state] || "확인 필요");
      badge.className = `status-badge ${child.state === "FAILED" ? "tone-danger" : child.state === "REGISTERED" ? "tone-success" : "tone-neutral"}`;
      heading.append(make("strong", `${child.ordinal}번 · ${child.source_label}`), badge);
      row.append(heading);
      const code = child.error_code || child.preparation_error_code || child.hwpx_error_code;
      if (code) {
        const technical = make("details");
        technical.className = "technical-details";
        technical.append(make("summary", child.preparation_error_code && !child.error_code
          ? "같은 요청을 다시 확인 중" : "오류 정보"), make("small", code));
        row.append(technical);
      }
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
      } else if (child.registration && !child.hwpx_error_code) {
        row.append(make("small", "HWPX 준비 중"));
      }
      return row;
    }));
  }
  function schedulePreparationPoll() {
    clearTimeout(preparationTimer);
    if (active && !manualCount() && preparation?.state === "PREPARING") {
      preparationTimer = setTimeout(() => { void refreshPreparation(); }, 5000);
    }
  }
  async function refreshPreparation({start = false} = {}) {
    if (!active || !current || !canStart() || manualCount() || (start && (busy || dirty()))) return;
    const {list_id: id, version} = current, generation = epoch;
    if (start) { busy = true; render(); }
    try {
      const view = await api(`${RESOURCE}/${encodeURIComponent(id)}/preparation`, start ? {
        method: "POST", mutation: true, headers: {"If-Match": `"v${version}"`},
      } : undefined);
      if (active && epoch === generation && current?.list_id === id && current.version === version) {
        preparation = view.list_version === version ? view : null;
        if (!preparation) message("다른 창에서 목록이 바뀌었습니다. 저장한 목록을 다시 열어주세요.", true);
      }
    } catch (error) {
      if (active && epoch === generation) message(`설정 준비 확인 실패: ${error.message}`, true);
    } finally {
      if (start) busy = false;
      if (active && epoch === generation) { render(); schedulePreparationPoll(); }
    }
  }
  function renderPreparation() {
    const manual = manualCount();
    const state = !dirty() ? preparation?.state : null;
    const ready = state === "READY";
    $("variation-prepare").hidden = manual > 0;
    $("variation-prepare").disabled = busy || !canStart() || !current || dirty()
      || (mode() === "NEW" && !guidance())
      || ["PREPARING", "READY", "FAILED"].includes(state);
    $("variation-preparation-message").textContent = manual
      ? `${manual}/${entries.length}문항 직접 설정 · ${manual < entries.length
        ? "남은 문항의 설정을 입력해 주세요." : dirty() ? "목록을 저장하면 제작할 수 있습니다." : "그대로 제작에 사용할 수 있습니다."}`
      : !current || dirty()
      ? "제작 목록을 먼저 저장해 주세요."
      : state === "PREPARING" ? "출제 도우미가 문항별 설정을 채우고 있습니다."
      : ready ? `${preparation.settings.length}문항의 설정을 준비했습니다. 목록에서 확인할 수 있습니다.`
      : state === "FAILED" ? "설정을 준비하지 못했습니다. 목록을 수정해 저장한 뒤 다시 준비해 주세요."
      : "출제 도우미가 문항을 만들기 전에 단원·난이도·자료 형식을 채웁니다.";
    $("variation-preparation-error").hidden = manual > 0 || state !== "FAILED";
    $("variation-preparation-error-code").textContent = !manual && state === "FAILED" ? preparation.error_code : "";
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
  function loadUnits() {
    if (unitLabels.size) return Promise.resolve();
    if (unitRequest === null) unitRequest = api("/curriculum/editorial-outline").then(outline => {
      if (!outline?.units?.length) throw new Error("교육과정 목록을 불러오지 못했습니다.");
      unitLabels = new Map(outline.units.map(unit => [unit.key, unit.label]));
      if (active) render();
    }).finally(() => { unitRequest = null; });
    return unitRequest;
  }
  function showSettings(index) {
    const settings = prepared() ? preparation.settings[index] : null;
    if (!settings) return;
    $("variation-settings-title").textContent = `${index + 1}번 문항의 출제 설정`;
    $("variation-settings-form").hidden = true;
    $("variation-settings-fields").hidden = false;
    const label = (field, value) => Array.from($("draft-form").elements[field].options)
      .find(option => option.value === String(value))?.textContent || "—";
    const material = settings.material_requirement;
    const pairs = [
      ["단원", unitLabels.get(settings.curriculum_unit_key) || "분류 이름 불러오는 중"],
      ["세부 주제", settings.topic || "—"],
      ["과제 유형", label("task_type", settings.task_type)],
      ["난이도", label("difficulty", settings.difficulty)],
      ["자료 형식", label("material_form", material.form)],
      ...(material.panel_count ? [["자료 수", label("material_panel_count", material.panel_count)]] : []),
      ...(material.image_supporting_data ? [["그림과 별도 자료", label("image_supporting_data", material.image_supporting_data)]] : []),
      ["출제 요구", settings.authoring_guidance],
    ];
    $("variation-settings-fields").replaceChildren(...pairs.flatMap(([key, value]) => [make("dt", key), make("dd", value)]));
    $("variation-settings-dialog").showModal();
  }
  async function editSettings(index) {
    const entry = entries[index], generation = epoch;
    if (!active || !entry || busy || mode() !== "NEW") return;
    try { await loadUnits(); }
    catch (error) {
      if (active && generation === epoch) message(error.message, true);
      return;
    }
    const dialog = $("variation-settings-dialog");
    if (!active || generation !== epoch || busy || entries[index] !== entry || dialog.open) return;
    const form = $("variation-settings-form"), fields = form.elements;
    const settings = entry.settings || (prepared() ? preparation.settings[index] : null);
    const unitOptions = [new Option("대단원 또는 중단원 선택", "")];
    for (const [key, name] of unitLabels) {
      if (/^eom\.is\.(large\.[1-6]|middle\.[1-6]-[1-7])$/u.test(key)) {
        unitOptions.push(new Option(key.includes(".middle.") ? `\u00a0\u00a0${name}` : name, key));
      }
    }
    fields.curriculum_unit_key.replaceChildren(...unitOptions);
    for (const field of ["task_type", "difficulty", "material_form", "material_panel_count", "image_supporting_data"]) {
      fields[field].replaceChildren(...Array.from($("draft-form").elements[field].options, option => option.cloneNode(true)));
    }
    fields.curriculum_unit_key.value = settings?.curriculum_unit_key || "";
    fields.topic.value = settings?.topic || "";
    fields.task_type.value = settings?.task_type || "conceptual";
    fields.difficulty.value = settings?.difficulty || "medium";
    fields.material_form.value = settings?.material_requirement.form || "AUTO";
    fields.material_panel_count.value = String(settings?.material_requirement.panel_count || 1);
    fields.image_supporting_data.value = settings?.material_requirement.image_supporting_data || "NONE";
    fields.authoring_guidance.value = settings?.authoring_guidance || "";
    syncMaterialControls(form);
    editedEntry = {index, entry};
    $("variation-settings-title").textContent = `${index + 1}번 신규 문항 설정`;
    $("variation-settings-fields").hidden = true;
    $("variation-settings-message").textContent = prepared()
      ? "저장하면 자동으로 준비한 설정을 이 목록에 옮기고, 지금 고친 내용을 반영합니다." : "";
    form.hidden = false;
    dialog.showModal();
  }
  function saveSettings(event) {
    event.preventDefault();
    if (!editedEntry || entries[editedEntry.index] !== editedEntry.entry || busy || mode() !== "NEW") return;
    const form = event.currentTarget, fields = form.elements;
    const request = normalizeAuthoringGuidance(fields.authoring_guidance.value);
    if (request.length < 10 || request.length > 2000) {
      $("variation-settings-message").textContent = "이 문항의 출제 요구를 10~2,000자로 적어주세요.";
      fields.authoring_guidance.focus();
      return;
    }
    const settings = {
      curriculum_unit_key: fields.curriculum_unit_key.value,
      topic: fields.topic.value.trim() || null,
      task_type: fields.task_type.value,
      difficulty: fields.difficulty.value,
      material_requirement: authoringMaterialRequirement(form),
      authoring_guidance: request,
    };
    const autoSettings = prepared() ? preparation.settings : null;
    entries = entries.map((entry, index) => index === editedEntry.index
      ? {...entry, settings} : autoSettings ? {...entry, settings: autoSettings[index]} : entry);
    $("variation-settings-dialog").close();
    message("문항 설정을 반영했습니다. 목록 저장을 눌러 확정해 주세요.");
    render();
  }
  function addNew() {
    if (busy || mode() !== "NEW") return;
    if (entries.length === MAX_TARGETS) { message("한 목록에는 최대 50문항을 담을 수 있습니다.", true); return; }
    entries = [...entries, {source: null, settings: null}];
    render();
  }
  async function startRun() {
    const schema = launchSchema();
    if (!active || busy || !current || !schema || dirty() || !canStart() || runPending()) return;
    const listId = current.list_id;
    const body = {
      schema_version: schema,
      list_version: current.version,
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
      message("문항 제작을 접수했습니다. 이 화면을 닫아도 작업은 계속됩니다.");
      scheduleRunPoll();
    } catch (error) {
      if (generation === epoch) message(`제작 시작 실패: ${error.message}`, true);
    } finally {
      busy = false;
      render();
    }
  }
  function order(index, offset) {
    const reordered = [...entries];
    [reordered[index], reordered[index + offset]] = [reordered[index + offset], reordered[index]];
    entries = reordered;
    render();
  }
  function render() {
    const ready = prepared();
    const isNew = mode() === "NEW";
    const rows = $("variation-targets");
    rows.replaceChildren();
    entries.forEach(({source, settings: saved}, index) => {
      const settings = saved || (ready ? preparation.settings[index] : null);
      const row = make("tr");
      const number = make("th", `${index + 1}번`);
      number.scope = "row";
      const actions = make("td");
      const remove = button("빼기", () => {
        entries = entries.filter((_, position) => position !== index);
        render();
      }, busy);
      actions.append(
        button("위", () => order(index, -1), busy || index === 0),
        button("아래", () => order(index, 1), busy || index === entries.length - 1),
        remove,
      );
      if (source) actions.append(button("1:1 원본 선택", () => {
        selectedLegacy = source.item_revision_id;
        render();
      }, busy || selectedLegacy === source.item_revision_id));
      const options = make("td");
      if (settings) {
        options.append(make("small", unitLabels.get(settings.curriculum_unit_key) || "설정 완료"));
      } else {
        options.append(make("small", "미준비"));
      }
      if (isNew) options.append(button(settings ? "설정 편집" : "설정 입력", () => { void editSettings(index); }, busy));
      else if (ready) options.append(button("설정 보기", () => showSettings(index), busy));
      row.append(number, make("td", source?.label || settings?.topic || "신규 문항"), options, actions);
      rows.append(row);
    });
    $("variation-target-empty").hidden = entries.length > 0;
    $("variation-target-count").textContent = `${entries.length}문항`;
    $("variation-target-pending").hidden = !pending;
    $("variation-target-pending-name").textContent = pending?.label || "";
    $("variation-target-accept").disabled = busy || isNew;
    $("variation-target-cancel").disabled = busy;
    $("variation-list-title").disabled = busy;
    $("variation-list-guidance").disabled = busy;
    $("variation-guidance-field").hidden = manualCount() > 0;
    $("variation-guidance-label").textContent = isNew ? "공통 출제 요청 (자동 설정용)" : "추가 요청 (선택)";
    $("variation-list-guidance").placeholder = isNew
      ? "예: 지구시스템의 상호작용을 묻는 개념형 2문항" : "예: 원본 난이도는 유지하고 상황을 바꿔주세요";
    $("variation-list-level").disabled = busy;
    for (const option of $("variation-list-level").options) {
      option.disabled = Boolean(entries.length && (option.value === "NEW") !== (mode() === "NEW"));
    }
    $("variation-level-guide").hidden = mode() === "NEW";
    $("variation-list-new").disabled = busy;
    $("variation-list-new-item").disabled = busy || Boolean(pending);
    $("variation-list-db").disabled = busy;
    $("variation-list-db").hidden = mode() === "NEW";
    $("variation-list-add-new").hidden = mode() !== "NEW";
    $("variation-list-add-new").disabled = busy || entries.length === MAX_TARGETS;
    $("variation-list-save").disabled = busy || !entries.length || !$("variation-list-title").value.trim() || !dirty();
    $("variation-list-legacy").hidden = mode() === "NEW";
    $("variation-list-legacy").disabled = busy || !targets().some(value => value.item_revision_id === selectedLegacy);
    const saved = $("variation-lists-saved");
    $("variation-lists-empty").hidden = recent.length > 0;
    saved.replaceChildren(...recent.map(value => {
      const row = make("li");
      const open = button("", () => openSaved(value.list_id), busy);
      open.classList.add("variation-saved-button");
      open.append(make("strong", value.title), make("small", `${MODE_LABELS[value.variation_level] || "변형"} · ${value.target_count}문항`));
      open.setAttribute("aria-pressed", String(current?.list_id === value.list_id));
      row.append(open);
      return row;
    }));
    $("variation-lists-more").hidden = !cursor;
    $("variation-lists-more").disabled = busy;
    renderPreparation();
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
    if (current?.list_id !== view.list_id || current?.version !== view.version) {
      preparation = null;
      clearTimeout(preparationTimer);
    }
    if (current?.list_id !== view.list_id) {
      run = null;
      runRequest = null;
    }
    current = view;
    const saved = editable(view.input);
    entries = [...saved.entries];
    $("variation-list-title").value = saved.title;
    $("variation-list-level").value = saved.mode;
    $("variation-list-guidance").value = saved.guidance || "";
    selectedLegacy = null;
    saveRequest = null;
  }
  function acceptTarget() {
    if (!pending) return;
    if (mode() === "NEW") { message("원본은 변형 목록에만 담을 수 있습니다.", true); return; }
    try {
      const previous = targets(), next = addVariationTarget(previous, pending);
      if (next !== previous) entries = [...entries, {source: pending, settings: null}];
      message(next === previous ? "이미 이 목록에 담긴 문항입니다." : "원본을 담았습니다. 목록 저장을 눌러 확정해 주세요.");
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
      if (canStart()) {
        void refreshRun({latest: true});
        void refreshPreparation();
      }
      if (pending) acceptTarget();
      else message("저장한 목록을 열었습니다.");
    } catch (error) {
      if (epoch === generation) message(`목록 열기 실패: ${error.message}`, true);
    } finally {
      busy = false;
      render();
    }
  }
  function newList(newMode) {
    if (busy || !mayDiscard()) return;
    current = null;
    run = null;
    preparation = null;
    runRequest = null;
    ++epoch;
    clearTimeout(runTimer);
    clearTimeout(preparationTimer);
    entries = newMode === "NEW" ? [{source: null, settings: null}] : [];
    selectedLegacy = null;
    saveRequest = null;
    $("variation-list-title").value = "";
    $("variation-list-level").value = newMode;
    $("variation-list-guidance").value = "";
    if (pending) acceptTarget();
    else message("새 목록을 작성하세요.");
    render();
    $("variation-list-title").focus();
  }
  async function save(event) {
    event.preventDefault();
    if (busy || !canUse() || !entries.length || !dirty()) return;
    const body = input(), before = current;
    if (((body.mode === "NEW" && !manualCount()) || body.guidance) && (body.guidance?.length || 0) < 10) {
      message("만들고 싶은 문항이나 추가 요청을 10자 이상 적어주세요.", true);
      $("variation-list-guidance").focus();
      return;
    }
    const fingerprint = JSON.stringify([before?.list_id, before?.version, body]);
    if (saveRequest?.fingerprint !== fingerprint) {
      saveRequest = {fingerprint, key: `studio:variation:${globalThis.crypto.randomUUID()}`};
    }
    busy = true;
    render();
    message("제작 목록을 저장하고 있습니다.");
    try {
      const headers = {"Idempotency-Key": saveRequest.key};
      if (before) headers["If-Match"] = `"v${before.version}"`;
      const path = before ? `${RESOURCE}/${encodeURIComponent(before.list_id)}` : RESOURCE;
      const value = await api(path, {method: before ? "PUT" : "POST", mutation: true, headers, body});
      load(value);
      message(manualCount() ? "문항별 설정과 목록 순서를 저장했습니다."
        : "목록을 저장했습니다. 다음으로 ‘설정 준비’를 누르세요.");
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
    const target = targets().find(value => value.item_revision_id === selectedLegacy);
    if (busy || !target) return;
    busy = true;
    render();
    try { await openLegacy(target); }
    catch (error) { message(error.message, true); }
    finally { busy = false; render(); }
  }
  $("variation-list-form").addEventListener("submit", save);
  $("variation-list-form").addEventListener("input", render);
  $("variation-list-new").addEventListener("click", () => newList("SHALLOW"));
  $("variation-list-new-item").addEventListener("click", () => newList("NEW"));
  $("variation-list-db").addEventListener("click", openDb);
  $("variation-list-add-new").addEventListener("click", addNew);
  $("variation-settings-close").addEventListener("click", () => $("variation-settings-dialog").close());
  $("variation-settings-dialog").addEventListener("close", () => { editedEntry = null; });
  $("variation-settings-form").addEventListener("submit", saveSettings);
  $("variation-settings-form").elements.material_form.addEventListener("change", () => syncMaterialControls($("variation-settings-form")));
  $("variation-prepare").addEventListener("click", () => { void refreshPreparation({start: true}); });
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
      void loadUnits().catch(() => {});
      if (current && canStart()) {
        void refreshRun({latest: true});
        void refreshPreparation();
      }
    },
    close() {
      active = false;
      clearTimeout(runTimer);
      clearTimeout(preparationTimer);
      if ($("variation-settings-dialog").open) $("variation-settings-dialog").close();
    },
    select(value, label) {
      if (!canUse()) return false;
      pending = variationTarget(value, label);
      message("담을 목록을 선택해 주세요.");
      return true;
    },
  };
}
