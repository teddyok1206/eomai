import {
  externalAiArchivePictures, externalAiArchiveSource, readExternalAiArchive, readExternalAiMember,
} from "./external-ai-archive.js";

const BASE = "/external-ai-items";
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const HWPX = "application/vnd.hancom.hwpx";
const UPLOAD = "application/vnd.eom.external-ai-item";
const MIB = 1024 * 1024;
const WORKBOOK_ISSUES = Object.freeze({
  TEMPLATE: "이 화면에서 내려받은 엑셀 양식을 써 주세요. 시트명과 열 제목은 바꾸지 마세요.",
  EMPTY: "문항 정보가 비어 있습니다.",
  LIMIT: "한 파일에 최대 100문항을 넣을 수 있습니다.",
  REQUIRED: "한글 파일명, 문항 번호, 문항 제목이 모두 필요합니다.",
  FORMAT: "파일명에는 .hwpx를 포함하고, 문항 번호는 한글 본문에 적힌 숫자로 입력하세요.",
  FORMULA: "셀에 수식이 있습니다. 값만 붙여넣어 주세요.",
  DUPLICATE_FILENAME: "같은 파일명이 앞 행에 이미 있습니다.",
  EXTRA_COLUMN: "양식에 없는 열에 값이 있습니다.",
});
const INPUT_ERRORS = Object.freeze({
  EXTERNAL_AI_ITEM_TEMPLATE_UNSUPPORTED: "이 한글 문서의 문제·해설 양식을 확인해 주세요.",
  EXTERNAL_AI_ITEM_PICTURE_COUNT_MISMATCH: "문항의 그림 칸 수와 ZIP의 그림 수가 다릅니다.",
  EXTERNAL_AI_ITEM_PNG_INVALID: "지원하지 않는 PNG입니다. 그림을 다른 PNG로 저장해 다시 압축해 주세요.",
  EXTERNAL_AI_ITEM_NUMBER_MISMATCH: "엑셀과 한글 본문의 문항 번호가 다릅니다.",
  EXTERNAL_AI_ITEM_SOURCE_CHANGED: "확인 당시와 한글 파일이 달라졌습니다. ZIP을 다시 확인해 주세요.",
});

export function externalAiUploadBody(row, source, pictures) {
  const manifest = {
    schema_version: "external-ai-item-upload/1.0",
    source_sha256: row.inspection.source_sha256,
    source_bytes: source.size,
    image_bytes: pictures.map(file => file.size),
    metadata: row.metadata,
    rights_confirmed: true,
  };
  return new Blob([JSON.stringify(manifest), "\n", source, ...pictures], {type: UPLOAD});
}

export function createExternalAiItemIntake({document, api, showRun}) {
  const $ = selector => document.querySelector(selector);
  let owner = null, version = 0, busy = false, archive = null, rows = [];
  let unitListState = "idle";

  function node(tag, text = "", className = "") {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function message(text, error = false) {
    const target = $("#external-ai-message");
    target.textContent = text;
    target.classList.toggle("error", error);
  }

  function showIssues(issues) {
    const target = $("#external-ai-issues");
    target.replaceChildren(...issues.map(issue => node("li",
      (issue.row_number === null ? "" : "엑셀 " + issue.row_number + "행: ") +
      (WORKBOOK_ISSUES[issue.code] || "입력 내용을 확인해 주세요."))));
    target.hidden = issues.length === 0;
  }

  const ready = row => !row.receipt && !row.inputRejected && Boolean(row.inspection);
  const needsReplay = row => !row.receipt && Boolean(row.requestKey);

  function syncControls() {
    const waitingReplay = rows.some(needsReplay);
    const count = rows.filter(ready).length;
    const accepted = rows.filter(row => row.receipt).length;
    $("#external-ai-count").textContent = rows.length + "문항 · 준비 " + count + " · 접수 " + accepted;
    $("#external-ai-read").disabled = busy || waitingReplay;
    $("#external-ai-workbook").disabled = busy || waitingReplay;
    $("#external-ai-archive").disabled = busy || waitingReplay;
    $("#external-ai-rights").disabled = busy;
    $("#external-ai-submit").disabled = busy || !count || !$("#external-ai-rights").checked;
    $("#external-ai-submit").textContent = waitingReplay ? "같은 등록 요청 다시 확인" :
      count ? "준비된 " + count + "문항 등록 요청" : "준비된 문항 등록 요청";
  }

  function renderRow(row) {
    const {metadata, element} = row;
    const info = [metadata.filename, metadata.unit, metadata.source, metadata.classification].filter(Boolean);
    element.replaceChildren(node("h3", metadata.item_number + "번 · " + metadata.title),
      node("p", info.join(" · "), "muted-label"));
    if (row.receipt) {
      element.append(node("p", "접수 완료 · 자료 학습에서 등록 결과를 확인할 수 있습니다."));
      const open = node("button", "등록 진행 보기", "button secondary");
      open.type = "button";
      open.addEventListener("click", () => showRun(row.receipt.run_id));
      element.append(open);
      return;
    }
    if (row.error) element.append(node("p", row.error, "form-message error"));
    if (!row.inspection) return;
    const figures = row.pictures.map((picture, index) => {
      const slot = row.inspection.slots[index];
      return (slot.label || "그림 " + slot.ordinal) + " → " + picture.name;
    });
    element.append(node("p", figures.length ? figures.join(" · ") : "따로 넣을 그림이 없습니다."));
  }

  function resetResults() {
    archive = null;
    rows = [];
    $("#external-ai-rights").checked = false;
    $("#external-ai-rows").replaceChildren();
    $("#external-ai-items-panel").hidden = true;
    showIssues([]);
  }

  async function loadUnitGuide() {
    if (!owner || unitListState !== "idle") return;
    const token = version;
    const status = $("#external-ai-unit-status"), list = $("#external-ai-unit-list");
    const retry = $("#external-ai-unit-retry");
    unitListState = "loading";
    retry.hidden = true;
    status.textContent = "시스템 단원을 불러오고 있습니다.";
    try {
      const outline = await api("/curriculum/editorial-outline");
      if (token !== version) return;
      const unitNodes = new Map();
      for (const unit of outline.units) {
        const entry = node("li");
        entry.append(node("span", unit.label));
        if (unit.code) entry.append(node("small", " · " + unit.code, "muted-label"));
        unitNodes.set(unit.key, {entry, children: null});
      }
      const root = document.createDocumentFragment();
      for (const unit of outline.units) {
        const current = unitNodes.get(unit.key);
        const parent = unitNodes.get(unit.parent_key);
        if (!parent) root.append(current.entry);
        else {
          if (!parent.children) {
            parent.children = node("ul");
            parent.entry.append(parent.children);
          }
          parent.children.append(current.entry);
        }
      }
      list.replaceChildren(root);
      unitListState = "ready";
      status.textContent = outline.units.length ? outline.subject_label + " · " + outline.units.length + "개 단원"
        : "현재 불러올 수 있는 단원이 없습니다.";
    } catch (error) {
      if (token !== version) return;
      unitListState = "idle";
      status.textContent = "단원 목록을 불러오지 못했습니다. " + error.message;
      retry.hidden = false;
    }
  }

  async function inspectRow(input, token) {
    const {metadata, row_number: rowNumber} = input;
    const row = {metadata, element: node("li"), pictures: [], inspection: null, source: null,
      requestKey: null, receipt: null, inputRejected: false, error: ""};
    try {
      const source = externalAiArchiveSource(archive, metadata.filename);
      const file = await readExternalAiMember(archive, source.member, 8 * MIB, HWPX);
      if (token !== version) return null;
      const inspected = await api(BASE + "/inspect", {
        method: "POST", mutation: true, body: file, headers: {"Content-Type": HWPX},
      });
      if (token !== version) return null;
      if (inspected.item_number !== metadata.item_number) {
        throw new Error("한글 본문은 " + inspected.item_number + "번이고, 엑셀에는 " + metadata.item_number + "번이 적혀 있습니다.");
      }
      const pictures = externalAiArchivePictures(source, inspected.slots);
      if (pictures.some(member => member.size < 45 || member.size > 5 * MIB)) {
        throw new Error("그림 파일은 한 장에 5MB 이하의 PNG여야 합니다.");
      }
      if (source.member.size + pictures.reduce((size, member) => size + member.size, 0) + 8193 > 24 * MIB) {
        throw new Error("한 문항의 한글과 그림을 합쳐 24MB 이하로 준비해 주세요.");
      }
      row.source = source.member;
      row.pictures = pictures;
      row.inspection = inspected;
    } catch (error) {
      row.error = "엑셀 " + rowNumber + "행: " + (INPUT_ERRORS[error.code] || error.message);
    }
    if (token !== version) return null;
    renderRow(row);
    return row;
  }

  async function inspectFiles(event) {
    event.preventDefault();
    if (!owner || busy || $("#external-ai-read").disabled) return;
    const workbook = $("#external-ai-workbook").files[0], zip = $("#external-ai-archive").files[0];
    if (!workbook || workbook.size < 8 || workbook.size > MIB || !/\.xlsx$/i.test(workbook.name)) {
      message("1MB 이하의 엑셀(.xlsx) 파일을 골라 주세요.", true);
      return;
    }
    if (!zip || !/\.zip$/i.test(zip.name)) {
      message("문항 폴더가 들어 있는 ZIP 파일을 골라 주세요.", true);
      return;
    }
    const token = version;
    busy = true;
    resetResults();
    syncControls();
    try {
      message("엑셀과 ZIP의 문항 정보를 확인하고 있습니다.");
      const indexed = await readExternalAiArchive(zip);
      if (token !== version) return;
      archive = indexed;
      const result = await api(BASE + "/metadata", {
        method: "POST", mutation: true, body: workbook, headers: {"Content-Type": XLSX},
      });
      if (token !== version) return;
      if (result.issues.length) {
        showIssues(result.issues);
        message("엑셀 내용을 고친 뒤 다시 확인해 주세요.", true);
        return;
      }
      const list = $("#external-ai-rows");
      $("#external-ai-items-panel").hidden = false;
      for (const [index, entry] of result.rows.entries()) {
        message("한글과 그림을 대조하고 있습니다. " + (index + 1) + "/" + result.rows.length);
        const row = await inspectRow(entry, token);
        if (!row || token !== version) return;
        rows.push(row);
        list.append(row.element);
      }
      const count = rows.filter(ready).length;
      const unlisted = archive.sources.size - result.rows.filter(
        ({metadata}) => archive.sources.has(metadata.filename)).length;
      const remaining = rows.length - count;
      message(count + "문항을 연결했습니다." + (remaining ? " 확인이 필요한 " + remaining + "문항은 아래 안내를 봐 주세요." : "") +
        (unlisted ? " 엑셀에 없는 한글 파일 " + unlisted + "개는 제외했습니다." : ""), Boolean(remaining));
    } catch (error) {
      if (token === version) message("파일을 확인하지 못했습니다. " + error.message, true);
    } finally {
      if (token === version) { busy = false; syncControls(); }
    }
  }

  async function submit() {
    if (busy || !owner || !archive || !$("#external-ai-rights").checked) return;
    const awaitingReplay = rows.filter(needsReplay);
    const pending = awaitingReplay.length ? awaitingReplay : rows.filter(ready);
    if (!pending.length) return;
    const token = version;
    busy = true;
    syncControls();
    let count = 0;
    try {
      for (const row of pending) {
        if (token !== version) return;
        row.error = "";
        message(row.metadata.item_number + "번 문항을 접수하고 있습니다.");
        let body;
        try {
          const source = await readExternalAiMember(archive, row.source, 8 * MIB, HWPX);
          const figures = [];
          for (const entry of row.pictures) {
            if (token !== version) return;
            figures.push(await readExternalAiMember(archive, entry, 5 * MIB, "image/png"));
          }
          if (token !== version) return;
          body = externalAiUploadBody(row, source, figures);
          if (body.size > 24 * MIB) throw new Error("한 문항의 한글과 그림을 합쳐 24MB 이하여야 합니다.");
        } catch (error) {
          if (token !== version) return;
          row.error = error.message;
          row.inputRejected = !row.requestKey;
          renderRow(row);
          continue;
        }
        try {
          row.requestKey ||= "external-ai-" + globalThis.crypto.randomUUID();
          row.receipt = await api(BASE, {method: "POST", mutation: true, body,
            headers: {"Content-Type": UPLOAD, "Idempotency-Key": row.requestKey}});
          if (token !== version) return;
          count++;
        } catch (error) {
          if (token !== version) return;
          const correction = INPUT_ERRORS[error.code];
          row.error = correction || "접수 상태를 확인하지 못했습니다. " + error.message + " 같은 등록 요청을 다시 확인할 수 있습니다.";
          if (correction) {
            row.requestKey = null;
            row.inputRejected = true;
          }
        }
        renderRow(row);
      }
      message(count + "문항을 접수했습니다." + (count < pending.length ? " 나머지는 각 문항의 안내를 확인해 주세요." : " 실제 등록 결과는 자료 학습에서 확인할 수 있습니다."), count < pending.length);
    } finally {
      if (token === version) { busy = false; syncControls(); }
    }
  }

  return {
    install() {
      $("#external-ai-workbook-form").addEventListener("submit", inspectFiles);
      for (const selector of ["#external-ai-workbook", "#external-ai-archive"]) {
        $(selector).addEventListener("change", () => {
          if (busy || rows.some(needsReplay)) return;
          resetResults();
          message("");
          syncControls();
        });
      }
      $("#external-ai-rights").addEventListener("change", syncControls);
      $("#external-ai-submit").addEventListener("click", submit);
      $("#external-ai-unit-guide").addEventListener("toggle", (event) => {
        if (event.target.open) loadUnitGuide();
      });
      $("#external-ai-unit-retry").addEventListener("click", loadUnitGuide);
    },
    setOwner(value) {
      if (owner === value) return;
      owner = value;
      version++;
      busy = false;
      unitListState = "idle";
      $("#external-ai-unit-guide").open = false;
      $("#external-ai-unit-status").textContent = "";
      $("#external-ai-unit-list").replaceChildren();
      $("#external-ai-unit-retry").hidden = true;
      resetResults();
      $("#external-ai-workbook-form").reset();
      message("");
      syncControls();
    },
  };
}
