import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";

const {chromium} = createRequire(import.meta.url)(process.env.EOM_WEB_PLAYWRIGHT_MODULE);
const root = new URL("../../apps/web_gui/eom_web_gui/static/", import.meta.url);
const fixture = `
import {createKakaoReports} from "./kakao-reports.js";
const id = (prefix, digit = "1") => prefix + "_" + digit.repeat(32);
const binding = id("kakaobinding"), students = [id("kakaostudent"), id("kakaostudent", "2")];
const names = ["합성 학생 가", "합성 학생 나"], batchId = id("kakaoreportbatch");
const periods = {start_date:"2026-11-15",end_date_inclusive:"2026-11-15"};
const ready = {
  source_binding_id:binding, batch_id:batchId, period:periods, created_at:"2026-11-16T00:00:00Z",
  children:[{student_id:students[1],child_id:id("kakaoreportchild", "2"),ordinal:1,state:"DRAFT_READY"},
            {student_id:students[0],child_id:id("kakaoreportchild"),ordinal:2,state:"DRAFT_READY"}],
};
const sends = [], reads = [], adoptions = [], openings = [];
let release;
async function api(path, options = {}) {
  const {body, headers} = options;
  if (path === "/kakao-archive/students?limit=50") return {items:students.map((student_id, i) => ({student_id,display_name:names[i],state:"ACTIVE"})),next_cursor:null};
  if (path === "/kakao-archive/reports") {
    sends.push({body, key:headers["Idempotency-Key"]});
    if (sends.length === 1) throw new Error("simulated response loss after acceptance");
    return {action:"BATCH",batch:ready};
  }
  if (path === "/kakao-archive/reports/adopt") {
    adoptions.push({body, key:headers["Idempotency-Key"]});
    if (adoptions.length === 1) throw new Error("simulated response loss after saving question");
    return {action:"ADOPT",source_binding_id:body.source_binding_id,batch_id:body.batch_id,
      child_id:body.child_id,group_ordinal:body.group_ordinal,replayed:true,
      room_id:id("kakaoroom"),question_id:id("kakaoquestion"),question_revision_id:id("kakaoquestionrev")};
  }
  if (path !== "/kakao-archive/reports/query" || body.source_binding_id !== binding) throw new Error("unexpected request");
  if (body.action === "LIST") return {action:"LIST",source_binding_id:binding,items:sends.length ? [ready] : [],next_cursor:null};
  if (body.action === "BATCH") return {action:"BATCH",batch:ready};
  const child = ready.children.find(row => row.child_id === body.child_id), first = child.ordinal === 1;
  reads.push(child.ordinal);
  if (first && reads.length > 2) await new Promise(resolve => { release = resolve; });
  return {action:"DRAFT",source_binding_id:binding,batch_id:batchId,child_id:child.child_id,
    student_id:child.student_id,student_name:names[first ? 1 : 0],review_required:true,media_incomplete:first,
    messages:[{key:"M0001",text:first ? "<script>별개 질문</script>" : "다른 학생만의 질문",local_date:"2026-11-15",known_role:"student",time_basis:"VERIFIED_KST"}],
    groups:[{student_message_keys:["M0001"],reply_message_keys:[]}],unresolved_message_keys:[],
    photos:first ? [{key:"P0001",relationship:"SUGGESTED",message_key:"M0001"},{key:"U0001",relationship:"UNLINKED",message_key:null}] : [],
  };
}
const controller = createKakaoReports({document,api,explainError:()=>"다시 확인",schedule:setTimeout,unschedule:clearTimeout,pollMilliseconds:5,
  onOpenQuestion:saved=>openings.push(saved)});
controller.install(document.querySelector("main")); controller.setContext("owner",binding,true); controller.setVisible(true);
window.fixture = {controller,sends,reads,adoptions,openings,release:()=>release?.()};
`;

const browser = await chromium.launch({headless: true});
try {
  const page = await browser.newPage({viewport: {width: 390, height: 844}});
  const images = [], errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    assert.equal(url.origin, "https://reports.invalid");
    const asset = url.pathname.slice(1);
    if (!asset) return route.fulfill({contentType: "text/html", body: `<!doctype html><html lang="ko"><meta charset="UTF-8"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="styles.css"><link rel="stylesheet" href="kakao-archive.css"><main class="kakao-archive"></main><script type="module" src="fixture.js"></script></html>`});
    if (asset === "fixture.js") return route.fulfill({contentType: "text/javascript", body: fixture});
    if (asset.startsWith("studio/api/v1/kakao-archive/reports/")) {
      images.push(url.pathname);
      return route.fulfill({contentType: "image/png", body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aGZkAAAAASUVORK5CYII=", "base64")});
    }
    assert.match(asset, /^(?:kakao-reports\.js|[a-z-]+\.css)$/);
    return route.fulfill({contentType: asset.endsWith(".js") ? "text/javascript" : "text/css",
      body: await readFile(new URL(asset, root), "utf8")});
  });
  await page.goto("https://reports.invalid/");
  const picker = page.getByLabel("학생 선택"), add = page.getByRole("button", {name: "학생 추가"});
  for (const name of ["합성 학생 나", "합성 학생 가"]) {
    await picker.selectOption({label: name}); await add.click();
  }
  for (const name of ["시작일", "종료일"]) await page.getByLabel(name).fill("2026-11-15");
  await page.getByRole("button", {name: "초안 만들기"}).click();
  await page.getByRole("button", {name: "같은 신청 확인"}).click();
  const sends = await page.evaluate(() => fixture.sends);
  assert.equal(sends.length, 2); assert.deepEqual(sends[0], sends[1]);
  assert.ok(sends[0].body.student_ids[0].endsWith("2".repeat(32)));
  const drafts = page.getByRole("button", {name: "초안 열기"});
  await drafts.first().click();
  await page.getByText("<script>별개 질문</script>", {exact: true}).waitFor();
  assert.equal(await page.locator("main script").count(), 0);
  await page.getByText("연결 제안", {exact: true}).waitFor();
  await page.getByText("아직 연결하지 못한 사진 1개", {exact: true}).waitFor();
  await page.getByText("보관 사진 2장 · 질문·답변에 표시 1장 · 미연결 1장", {exact: true}).waitFor();
  const draft = page.getByRole("region", {name: "보고서 검토 내용"});
  assert.equal(await draft.locator(".kakao-report-group").first().evaluate(node => node.open), true);
  assert.equal(images.length, 0);
  await draft.locator(".kakao-report-message").getByRole("button", {name: "사진 보기", exact: true}).click();
  await page.waitForFunction(() => document.querySelector("main img")?.naturalWidth > 0);
  assert.equal(images.length, 1); assert.match(images[0], /\/kakaoreportchild_2{32}\/photos\/P0001$/);
  await draft.locator("details[open]").getByRole("button", {name: "사진 보기", exact: true}).click();
  await page.waitForFunction(() => [...document.querySelectorAll("main img")].filter(image => image.naturalWidth > 0).length === 2);
  assert.equal(images.length, 2); assert.match(images[1], /\/kakaoreportchild_2{32}\/photos\/U0001$/);
  await draft.getByText("검토하고 질문으로 저장", {exact: true}).click();
  await draft.getByText("사진 1 · 연결 제안", {exact: true}).click();
  const target = draft.getByLabel("사진 1 넣을 위치");
  assert.equal(await target.inputValue(), "");
  assert.equal(await draft.getByLabel("사진 2 넣을 위치").count(), 0, "out-of-scope image selectable");
  await target.selectOption("M0001");
  await draft.getByRole("button", {name: "검토한 질문으로 저장", exact: true}).click();
  await draft.getByText("저장 결과를 확인하지 못했습니다.", {exact:false}).waitFor();
  await draft.getByRole("button", {name: "검토한 질문으로 저장", exact: true}).click();
  await draft.getByRole("button", {name: "저장한 질문 열기", exact: true}).click();
  const {adoptions, openings} = await page.evaluate(() => ({adoptions:fixture.adoptions,openings:fixture.openings}));
  assert.equal(adoptions.length, 2); assert.deepEqual(adoptions[0], adoptions[1]);
  assert.deepEqual(adoptions[0].body.confirmed_photos, [{photo_key:"P0001", message_key:"M0001"}]);
  assert.equal(openings.length, 1); assert.equal(openings[0].action, "ADOPT");
  await drafts.last().click();
  await page.getByText("다른 학생만의 질문", {exact: true}).waitFor();
  await page.getByText("이 초안에서 열 수 있는 보관 사진이 없습니다.", {exact: true}).waitFor();
  assert.equal(await page.locator("main img").count(), 0);
  assert.equal(await page.getByText("<script>별개 질문</script>").count(), 0);
  await page.evaluate(() => { fixture.controller.setVisible(false); fixture.controller.setVisible(true); });
  await page.getByRole("button", {name: "신청 열기"}).click(); await drafts.first().click();
  await page.waitForFunction(() => fixture.reads.length === 3);
  await page.evaluate(() => { fixture.controller.setContext("other owner", null, false); fixture.release(); });
  assert.equal(await page.getByText("<script>별개 질문</script>").count(), 0);
  assert.equal(await page.getByRole("button", {name: "신청 열기"}).count(), 0);
  assert.deepEqual(errors, []);
  console.log("KAKAO_REPORTS_BROWSER=PASS");
} finally {
  await browser.close();
}
