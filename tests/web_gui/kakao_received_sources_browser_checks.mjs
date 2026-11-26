import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createServer} from "node:http";
import {createRequire} from "node:module";

const require = createRequire(import.meta.url);
const {chromium} = require(process.env.EOM_WEB_PLAYWRIGHT_MODULE);
const script = await readFile(new URL("../../apps/web_gui/eom_web_gui/static/kakao-received-sources.js", import.meta.url), "utf8");
const id = (prefix, digit) => `${prefix}_${digit.repeat(32)}`;
const binding = id("kakaobinding", "a"), first = id("kakaoroom", "b"), second = id("kakaoroom", "c");
const pin = {operation_id:id("kakaosupervised", "d"), manual_lease_id:id("kakaoremotelease", "e"), handoff_sha256:`sha256:${"9".repeat(64)}`};
const head = {source_revision_id:null, resource_version:0};
const ready = {pin, observed_at:"2026-11-26T05:21:00Z", terminal_state:"FAILED", received_photos:1};
const durable = new Map(), requests = [];
const app = `import {createKakaoReceivedSources} from './sources.js';
const state=window.fixture={lose:false,hold:false,release:null};
const api=async (path, options={})=>{
  const result=await fetch('/fixture',{method:'POST',body:JSON.stringify({path,options})}).then(response=>response.json());
  if(state.lose && options.method==='POST'){state.lose=false;throw Error('LOST');}
  if(state.hold && options.method!=='POST'){state.hold=false;await new Promise(resolve=>state.release=resolve);}
  return result;
};
const controller=createKakaoReceivedSources({document,api,explainError:()=> '검증용 오류'});
controller.install(document.querySelector('#sources'));
state.open=(roomId,label)=>controller.setScope('owner',{source_binding_id:'${binding}',room_id:roomId,display_name:label,mapping:{state:'MAPPED'}});
state.logout=()=>controller.setScope(null,null);
state.reload=()=>controller.refresh();
state.open('${first}','학생 <img src=x> 방');`;

const server = createServer(async (req, res) => {
  if (req.url === "/fixture") {
    let raw = "";
    for await (const chunk of req) raw += chunk;
    const {path, options} = JSON.parse(raw);
    assert.ok(path.startsWith("/kakao-archive/manual-captures/supervised-sources"));
    res.setHeader("Content-Type", "application/json");
    if (options.method === "POST") {
      assert.equal(options.headers["If-Match"], '"v0"');
      assert.equal(options.headers["Idempotency-Key"], `kakao:supervised-source:${pin.operation_id}`);
      assert.equal(options.mutation, true);
      assert.deepEqual(options.body, {scope:{source_binding_id:binding,room_id:first},pin,expected_head:head});
      requests.push(options);
      const replayed = durable.has(pin.operation_id);
      const receipt = durable.get(pin.operation_id) || {operation_id:pin.operation_id,
        source_revision_id:id("kakaosourcerev", "f"),resource_version:1,observed_at:ready.observed_at,row_count:3};
      durable.set(pin.operation_id, receipt);
      res.end(JSON.stringify({scope:options.body.scope,receipt,replayed})); return;
    }
    const scope = Object.fromEntries(new URL(path,"http://fixture.invalid").searchParams);
    assert.equal(scope.source_binding_id, binding);
    assert.ok([first,second].includes(scope.room_id));
    const receipt = scope.room_id === first && durable.get(pin.operation_id);
    res.end(JSON.stringify({scope,head:receipt ? {source_revision_id:receipt.source_revision_id,resource_version:1} : head,
      ready:scope.room_id === first && !receipt ? [ready] : [],registered:receipt ? [receipt] : [],truncated:false})); return;
  }
  res.setHeader("Content-Type", req.url.endsWith(".js") ? "text/javascript" : "text/html; charset=utf-8");
  if (req.url === "/sources.js") res.end(script);
  else if (req.url === "/fixture.js") res.end(app);
  else res.end('<main><section id="sources"></section></main><script type="module" src="/fixture.js"></script>');
});
await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({headless:true,channel:process.env.EOM_WEB_PLAYWRIGHT_CHANNEL || undefined});
try {
  const page = await browser.newPage(), errors = [], outbound = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => {if (!request.url().startsWith("http://127.0.0.1:")) outbound.push(request.url());});
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  await page.getByText(/수집 실패 전 받은 파일 · 대화 CSV와 사진 후보 1장/).waitFor();
  assert.equal(requests.length, 0);
  assert.equal(await page.locator("#sources img").count(), 0);
  await page.evaluate(() => {fixture.lose=true;});
  await page.getByRole("button",{name:"이 수집 등록"}).click();
  await page.getByRole("button",{name:"같은 등록 요청 확인"}).click();
  await page.getByText(/등록됨 · 대화 3행/).waitFor();
  assert.equal(durable.size, 1); assert.deepEqual(requests[0], requests[1]);
  await page.reload();
  await page.getByText(/등록됨 · 대화 3행/).waitFor();
  assert.equal(requests.length, 2);
  await page.evaluate(() => {fixture.hold=true; void fixture.reload();});
  await page.waitForFunction(() => typeof fixture.release === "function");
  await page.evaluate(room => {fixture.open(room,"다른 방"); fixture.release();}, second);
  await page.getByText("선택한 대화방: 다른 방").waitFor();
  await page.getByText(/등록할 수 있는 수집이 없습니다/).waitFor();
  assert.equal(await page.getByText(/등록됨 · 대화 3행/).count(), 0);
  await page.evaluate(() => fixture.logout());
  assert.equal(await page.locator("#sources").isVisible(), false);
  assert.deepEqual(errors, []); assert.deepEqual(outbound, []);
  process.stdout.write("KAKAO_RECEIVED_SOURCES_BROWSER=PASS\n");
} finally {await browser.close(); await new Promise(resolve => server.close(resolve));}
