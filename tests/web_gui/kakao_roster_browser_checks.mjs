import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.EOM_WEB_PLAYWRIGHT_MODULE);
const root = new URL("../../apps/web_gui/eom_web_gui/static/", import.meta.url);
const fixture = `
import {createKakaoArchive} from "./kakao-archive.js";
const id = (prefix, char = "1") => prefix + "_" + char.repeat(32);
const bindingId = id("kakaobinding"), schoolId = id("kakaoschool"), calls = [];
let school = null, student = null, sendCount = 0;
async function api(path, options = {}) {
  const {body, headers} = options;
  calls.push({path, body:structuredClone(body), key:headers?.["Idempotency-Key"]});
  if (!path.startsWith("/kakao-archive/roster/") || !options.mutation || options.method !== "POST") throw new Error("unexpected request");
  if (body.action === "CHANNELS") return {items:[{source_binding_id:bindingId,display_name:"합성 Q&A 채널",can_manage_staff:false}]};
  if (body.action === "STUDENTS") return {items:student ? [student] : [], next_cursor:null};
  if (body.action === "FIND_SCHOOLS") return {items:school ? [school] : []};
  if (body.action === "ADD_SCHOOL") {
    school = {school_id:schoolId,display_name:body.command.display_name,area:body.command.area};
    return {school};
  }
  if (body.action === "ENROLL") {
    student ||= {display_name:body.command.display_name,school,phone_last4:body.command.phone.slice(-4)};
    if (++sendCount === 1) throw new Error("synthetic lost response");
    return {student};
  }
  throw new Error("unexpected request");
}
const controller = createKakaoArchive({document,api,explainError:()=>"합성 오류"});
controller.setOwner("synthetic-operator");controller.setRoles(["QNA"]);
controller.setPermissions(["system:read","kakao_archive:qa"]);
await controller.open();
window.fixture = {controller, calls};
`;
const browser = await chromium.launch({headless:true});
try {
  const page = await browser.newPage({viewport:{width:390, height:844}});
  const errors = [], unknown = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.origin !== "https://roster.invalid") {unknown.push(url.origin);return route.abort();}
    if (url.pathname === "/") return route.fulfill({contentType:"text/html",body:`<!doctype html><html lang="ko"><meta charset="UTF-8"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="styles.css"><link rel="stylesheet" href="kakao-archive.css"><section id="kakao-archive-root"></section><script type="module" src="fixture.js"></script></html>`});
    if (url.pathname === "/fixture.js") return route.fulfill({contentType:"text/javascript",body:fixture});
    if (!/^\/(?:kakao-[a-z-]+\.js|[a-z-]+\.css)$/.test(url.pathname)) {unknown.push(url.pathname);return route.abort();}
    return route.fulfill({contentType:url.pathname.endsWith(".css") ? "text/css" : "text/javascript",
      body:await readFile(new URL(url.pathname.slice(1), root),"utf8")});
  });
  await page.goto("https://roster.invalid/");
  await page.waitForFunction(() => Boolean(window.fixture));
  const heading = page.getByRole("heading", {name:"학생 관리",exact:true});
  await heading.waitFor();
  assert.ok(await page.getByText("‘Q&A’ 역할을 받은 조교", {exact:false}).isVisible());
  assert.equal(await page.getByRole("tab").count(), 0, "Q&A alone shows no private archive tabs");
  assert.equal(await page.getByText("채널 담당자 배정").isVisible(), false);
  await page.getByText("목록에 없는 학교 추가").click();
  await page.getByLabel("학교 이름", {exact:true}).fill("합성고등학교");
  await page.getByLabel("지역 (선택)").fill("합성시");
  await page.getByRole("button", {name:"학교 추가",exact:true}).click();
  await page.waitForFunction(() => document.querySelector('.kakao-roster select[required]')?.value.startsWith("kakaoschool_"));
  await page.getByLabel("학생 이름", {exact:true}).fill("합성 학생");
  await page.getByLabel("전화번호").fill("010-0000-0000");
  await page.getByRole("button", {name:"학생 등록",exact:true}).click();
  await page.getByRole("button", {name:"같은 등록 요청 확인",exact:true}).click();
  await page.getByText("전화 끝 0000", {exact:true}).waitFor();
  assert.equal(await page.getByLabel("전화번호").inputValue(), "");
  const calls = await page.evaluate(() => fixture.calls);
  const sent = calls.filter(call => call.body.action === "ENROLL");
  assert.equal(sent.length, 2);
  assert.ok(sent[0].key.startsWith("kakao-roster-"));
  assert.deepEqual(sent[0], sent[1], "same request and key after response loss");
  assert.ok(calls.every(call => call.path.startsWith("/kakao-archive/roster/")));
  const widths = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth]);
  assert.ok(widths[1] <= widths[0] + 1);
  await page.evaluate(() => fixture.controller.setPermissions(["system:read"]));
  assert.equal(await heading.isVisible(), false);
  assert.equal(await page.getByText("전화 끝 0000", {exact:true}).count(), 0);
  assert.deepEqual(errors, []);
  assert.deepEqual(unknown, []);
  console.log("KAKAO_ROSTER_BROWSER=PASS masked enrollment replay and role withdrawal");
} finally {
  await browser.close();
}
