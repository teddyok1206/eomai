const KINDS = Object.freeze({TEXTBOOK: "교과서", REFERENCE_BOOK: "참고서", WORKBOOK: "문제집", MOCK_EXAM: "모의고사", OTHER: "기타 자료"});
const TASK_KINDS = Object.freeze({PREPARE: "파일 준비", DISCOVER: "구성 확인", EXPLANATION: "설명 지식", QUESTION: "문항"});
const TERMINAL = new Set(["COMPLETED", "COMPLETED_WITH_EXCEPTIONS", "FAILED", "CANCELLED"]);
const MAX_BYTES = 256 * 1024 * 1024;
const MAX_NATIVE_SOURCE_BYTES = 50 * 1024 * 1024;
const MAX_WORKBOOK_BYTES = 8 * 1024 * 1024;
const MAX_NATIVE_METADATA_BYTES = 64 * 1024;

export function materialLearningProgress(run) {
  const counters = new Map((run.task_counts || []).map(value => [value.state, value.count]));
  const total = [...counters.values()].reduce((sum, count) => sum + count, 0);
  return total ? `${counters.get("COMPLETED") || 0}/${total} 단계` : "파일 준비 대기";
}

export function createMaterialLearning({document, api, setStateStatus, explainError = error => error.message}) {
  const $ = selector => document.querySelector(selector);
  let owner = null, active = false, version = 0, timer = null;
  let selected = null, intent = null, busy = false, receipts = new WeakMap(), detailVersion = 0;

  function node(tag, text, className = "") {
    const value = document.createElement(tag);
    value.className = className;
    if (text !== undefined) value.textContent = text;
    return value;
  }
  function message(text, error = false) {
    const value = $("#material-learning-message");
    value.className = `form-message${error ? " error" : ""}`;
    value.textContent = text;
  }
  function key() { return `material-${globalThis.crypto.randomUUID()}`; }
  function status(value) {
    const badge = node("span", undefined, "status-badge");
    setStateStatus(badge, "material_learning", value);
    return badge;
  }
  function stopTimer() { if (timer !== null) clearTimeout(timer); timer = null; }
  function date(value) { return new Date(value).toLocaleString("ko-KR", {timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit"}); }

  async function details(runId, token = version) {
    selected = runId;
    const result = await api(`/material-learning/${encodeURIComponent(runId)}`);
    if (!active || token !== version || selected !== runId) return;
    const renderVersion = ++detailVersion;
    const target = $("#material-learning-detail");
    target.replaceChildren(node("h3", `${result.run.title}${result.run.attempt > 1 ? ` · ${result.run.attempt}차 처리` : ""}`));
    target.hidden = false;
    target.append(status(result.run.state));
    if (["DISCOVERING", "PROCESSING", "WAITING_FOR_CAPACITY", "PAUSED"].includes(result.run.state)) {
      const action = result.run.state === "PAUSED" ? "RESUME" : "PAUSE";
      const button = node("button", action === "PAUSE" ? "잠시 멈추기" : "계속 학습하기", "button quiet");
      button.type = "button";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await api(`/material-learning/${encodeURIComponent(runId)}/control`, {method: "POST", mutation: true, body: {action, expected_updated_at: result.run.updated_at}});
          if (!active || token !== version || selected !== runId) return;
          message(action === "PAUSE" ? "지금 시작된 작업까지만 마친 뒤 기다립니다. 완료한 내용은 그대로 보관합니다." : "완료한 부분은 유지하고 남은 학습을 이어갑니다.");
          await refresh();
        } catch (error) {
          if (active && token === version && selected === runId) {
            message(`학습 상태를 바꾸지 못했습니다. ${explainError(error)} 진행 상태를 새로 확인해 주세요.`, true);
            button.disabled = false;
          }
        }
      });
      target.append(button);
    }
    if (result.run.error_code) target.append(node("p", `확인 코드: ${result.run.error_code}`, "form-message error"));
    const incompleteDiscovery = result.run.state === "FAILED" && result.run.error_code === "MATERIAL_NATIVE_DISCOVERY_REGION_INCOMPLETE";
    if (["FAILED", "COMPLETED_WITH_EXCEPTIONS"].includes(result.run.state) && (incompleteDiscovery || result.run.task_counts.some(value => value.state === "FAILED" && value.count > 0))) {
      const button = node("button", "오류 난 부분 다시 처리", "button quiet");
      button.type = "button";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const reply = await api(`/material-learning/${encodeURIComponent(runId)}/retry`, {method: "POST", mutation: true, body: {expected_updated_at: result.run.updated_at}});
          if (!active || token !== version || selected !== runId) return;
          selected = reply.run_id;
          message(`완료한 ${reply.reused_tasks}단계는 그대로 두고, 오류 난 ${reply.retried_tasks}단계를 다시 처리합니다. 이전 기록도 보관됩니다.`);
          await refresh();
        } catch (error) {
          if (active && token === version && selected === runId && renderVersion === detailVersion) {
            message(`다시 처리하지 못했습니다. ${explainError(error)} 원래 접수 기록은 그대로 보관됩니다.`, true);
            button.disabled = false;
          }
        }
      });
      target.append(button);
    }
    const list = node("ol", undefined, "material-learning-steps");
    for (const task of result.tasks) {
      const row = node("li");
      row.append(node("span", `${TASK_KINDS[task.task_kind] || "알 수 없는 단계"} · `), status(task.state));
      if (task.error_code) row.append(node("span", ` · 확인 코드: ${task.error_code}`, "form-message error"));
      if (["FAILED", "EXCEPTION"].includes(task.state)) {
        const button = node("button", "위치·오류 확인", "button quiet"); button.type = "button";
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            const source = await api(`/material-learning/${encodeURIComponent(runId)}/tasks/${encodeURIComponent(task.task_id)}`);
            if (!active || token !== version || selected !== runId || renderVersion !== detailVersion) return;
            const description = node("div");
            if (source.printed_label) description.append(node("p", `문항 ${source.printed_label}${source.section_path.length ? ` · ${source.section_path.join(" / ")}` : ""}`));
            if (!source.source_pages.length) description.append(node("p", "아직 원문 페이지를 확인하지 못한 단계입니다."));
            for (const page of source.source_pages) description.append(node("p", `${page.source_role === "SOLUTIONS" ? "해설 파일" : "본문 파일"} · ${page.original_filename} · ${page.physical_page}쪽`));
            row.append(description);
            button.hidden = true;
          } catch (error) {
            if (active && token === version && selected === runId && renderVersion === detailVersion) {
              message(`원문 위치를 불러오지 못했습니다. ${explainError(error)}`, true);
              button.disabled = false;
            }
          }
        });
        row.append(button);
      }
      list.append(row);
    }
    target.append(list);
    if (result.next_ordinal !== null) target.append(node("p", "앞부분 50단계를 표시했습니다. 전체 진행 상태는 위 목록에서 확인할 수 있습니다.", "muted-label"));
  }

  async function refresh() {
    if (!active || !owner) return;
    const token = version;
    stopTimer();
    try {
      const result = await api("/material-learning");
      if (!active || token !== version) return;
      const target = $("#material-learning-runs");
      target.replaceChildren();
      if (!result.runs.length) target.append(node("p", "아직 올린 자료가 없습니다.", "empty-state"));
      else {
        const table = node("table", undefined, "material-learning-table");
        const header = node("tr");
        table.setAttribute("aria-label", "올린 자료의 학습 상태");
        for (const label of ["자료", "종류", "진행 상태", "완료 단계", "올린 시각", "열기"]) {
          const cell = node("th", label); cell.setAttribute("scope", "col"); header.append(cell);
        }
        const head = node("thead"); head.append(header); table.append(head);
        const body = node("tbody");
        for (const run of result.runs) {
          const row = node("tr");
          row.setAttribute("aria-selected", String(run.run_id === selected));
          row.append(node("td", `${run.title}${run.attempt > 1 ? ` · ${run.attempt}차 처리` : ""}`), node("td", KINDS[run.material_kind] || "알 수 없는 종류"));
          const stateCell = node("td"); stateCell.append(status(run.state)); row.append(stateCell);
          row.append(node("td", materialLearningProgress(run)), node("td", date(run.created_at)));
          const action = node("td");
          const button = node("button", "상세 보기", "button quiet"); button.type = "button";
          button.addEventListener("click", () => details(run.run_id).catch(error => message(explainError(error), true)));
          action.append(button); row.append(action); body.append(row);
        }
        table.append(body); target.append(table);
      }
      if (selected && result.runs.some(run => run.run_id === selected)) await details(selected, token);
      if (active && token === version && result.runs.some(run => !TERMINAL.has(run.state))) timer = setTimeout(refresh, 8000);
    } catch (error) {
      if (active && token === version) message(`학습 상태를 불러오지 못했습니다. ${explainError(error)}`, true);
    }
  }

  async function upload(file, token) {
    const saved = receipts.get(file);
    if (saved) return saved;
    const pending = intent;
    let uploadKey = pending.keys.get(file);
    if (!uploadKey) { uploadKey = key(); pending.keys.set(file, uploadKey); }
    const result = await api(`/material-learning/sources?original_filename=${encodeURIComponent(file.name)}`, {
      method: "PUT", mutation: true, body: file,
      headers: {"Content-Type": "application/octet-stream", "Idempotency-Key": uploadKey, "X-EOM-Rights-Confirmed": "true"},
    });
    if (token !== version || !owner) throw new Error("계정이 바뀌었습니다. 다시 접속해 주세요.");
    receipts.set(file, result);
    return result;
  }

  async function submit(event) {
    event.preventDefault();
    if (busy || !owner) return;
    const form = $("#material-learning-form");
    if (!form.reportValidity()) return;
    const main = $("#material-main").files[0], solutions = $("#material-solutions").files[0] || null;
    const workbook = $("#material-workbook").files[0] || null;
    const maxSource = workbook ? MAX_NATIVE_SOURCE_BYTES : MAX_BYTES;
    if ([main, solutions].filter(Boolean).some(file => file.size < 8 || file.size > maxSource)) {
      message(workbook ? "엑셀과 함께 올리는 한글 파일은 각각 50MB 이하여야 합니다." : "파일 한 개의 크기는 256MB 이하여야 합니다.", true); return;
    }
    if (workbook && (!solutions || !/\.xlsx$/iu.test(workbook.name) || workbook.size < 8 || workbook.size > MAX_WORKBOOK_BYTES)) {
      message("문항 정보 엑셀은 8MB 이하의 .xlsx 파일을 골라 주세요. 문제·해설 한글 파일도 모두 필요합니다.", true); return;
    }
    const uploadSpec = {
      schema_version: "material-learning-upload/1.0", title: $("#material-title").value.trim(),
      material_kind: $("#material-kind").value, source_description: $("#material-description").value.trim(),
      additional_instructions: $("#material-instructions").value.trim(), curriculum_unit_hints: [], rights_confirmed: true,
    };
    const signature = JSON.stringify(uploadSpec);
    if (!intent || intent.signature !== signature || intent.main !== main || intent.solutions !== solutions || intent.workbook !== workbook) intent = {signature, main, solutions, workbook, key: key(), keys: new Map()};
    const token = version;
    const controls = [...form.elements];
    busy = true; controls.forEach(control => { control.disabled = true; });
    const status = $("#material-learning-upload-status");
    try {
      message(""); status.textContent = "본문 파일을 보관하고 있습니다…";
      const sources = [{source_role: "MAIN", source_upload: await upload(main, token)}];
      if (solutions) {
        status.textContent = "해설 파일을 보관하고 있습니다…";
        sources.push({source_role: "SOLUTIONS", source_upload: await upload(solutions, token)});
      }
      let accepted;
      if (workbook) {
        // Container detection belongs to the source owner, not a filename guess.
        if (sources.some(source => !["HWP", "HWPX"].includes(source.source_upload.source_format))) throw new Error("문항 정보 엑셀은 문제·해설이 모두 한글 파일일 때 함께 사용할 수 있습니다.");
        const metadata = {
          schema_version: "material-native-exam-upload/1.0", upload: uploadSpec, sources,
          source_namespace: "studio-native-exam", exam_key: `source-${sources[0].source_upload.original.sha256.slice(7)}`,
          workbook_filename: workbook.name,
        };
        const line = new TextEncoder().encode(JSON.stringify(metadata));
        if (line.byteLength > MAX_NATIVE_METADATA_BYTES) throw new Error("출처 정보가 너무 깁니다. 자료 제목과 설명을 줄여 주세요.");
        status.textContent = "문제·해설을 문항별 한글 파일로 준비하고 있습니다. 잠시 기다려 주세요…";
        accepted = await api("/material-learning/native-exams", {
          method: "POST", mutation: true, body: new Blob([line, "\n", workbook]),
          headers: {"Content-Type": "application/vnd.eom.native-exam", "Idempotency-Key": intent.key},
        });
      } else {
        status.textContent = "학습을 접수하고 있습니다…";
        accepted = await api("/material-learning", {method: "POST", mutation: true, body: {upload: uploadSpec, sources, idempotency_key: intent.key}});
      }
      if (token !== version) return;
      selected = accepted.run_id; intent = null; form.reset();
      message("자료를 접수했습니다. 페이지 준비부터 순서대로 처리하며, 이 화면을 닫아도 작업은 계속됩니다.");
      await refresh();
    } catch (error) {
      if (token === version) message(`자료를 접수하지 못했습니다. ${explainError(error)} 같은 파일로 다시 누르면 기존 접수를 확인합니다.`, true);
    } finally {
      busy = false; controls.forEach(control => { control.disabled = false; }); status.textContent = "";
    }
  }

  return {
    install() {
      $("#material-learning-form").addEventListener("submit", submit);
      $("#material-learning-refresh").addEventListener("click", refresh);
    },
    setOwner(value) {
      if (owner === value) return;
      owner = value; version += 1; selected = null; intent = null; receipts = new WeakMap(); stopTimer();
      $("#material-learning-runs").replaceChildren();
      $("#material-learning-detail").replaceChildren(); $("#material-learning-detail").hidden = true;
      $("#material-learning-form").reset(); message("");
    },
    open() { if (!active) { active = true; refresh(); } },
    openRun(runId) {
      if (active) details(runId).catch(error => message(explainError(error), true));
    },
    close() { active = false; version += 1; stopTimer(); },
  };
}
