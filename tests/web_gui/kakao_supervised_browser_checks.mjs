import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createServer} from "node:http";
import {createRequire} from "node:module";

const {chromium} = createRequire(import.meta.url)(process.env.EOM_WEB_PLAYWRIGHT_MODULE);
const root = new URL("../../apps/web_gui/eom_web_gui/static/", import.meta.url);
const assets = new Map(await Promise.all(["kakao-manual.js", "kakao-supervised-room.js"].map(async name => ["/"+name, await readFile(new URL(name, root), "utf8")])));
const app = `
import {createKakaoManual} from './kakao-manual.js';
import {createKakaoSupervisedRoom} from './kakao-supervised-room.js';
const id=(prefix,digit='1')=>prefix+'_'+digit.repeat(32);
const binding={source_binding_id:id('kakaobinding'),state:'DRAFT',resource_version:1};
const room={source_binding_id:binding.source_binding_id,room_id:id('kakaoroom'),display_name:'시험 방',state:'ACTIVE',identity_level:'MANUAL_CONFIRMED'};
const issuedAt=Date.now()-300;
const lease={schema_version:'kakao-manual-session/1.0',lease_id:id('kakaoremotelease'),source_binding_id:binding.source_binding_id,
  phase:'ACTIVE',grant_revision:1,resource_version:3,created_at:new Date(issuedAt).toISOString(),
  expires_at:new Date(issuedAt+30300).toISOString(),absolute_expires_at:new Date(issuedAt+1200000).toISOString(),
  ready:true,last_error:null,ended_reason:null,closed_at:null};
const f=window.fixture={calls:[],attempts:new Map(),phase:'IDLE',loseReply:true,received:0,timers:new Map(),serial:0,bindingVersion:1};
const schedule=(fn,ms)=>{const key=++f.serial; f.timers.set(key,{ms,fn}); return key;};
const unschedule=key=>f.timers.delete(key);
f.poll=()=>{const timer=[...f.timers].find(([,value])=>value.ms===3000);if(timer){f.timers.delete(timer[0]);timer[1].fn();}};
const api=async(path, options={})=>{
  const method=options.method||'GET', body=options.body, key=options.headers?.['Idempotency-Key'];
  f.calls.push({method,path,body,key});
  if(path.endsWith('/manual-sessions')) return {session:lease,replayed:false};
  if(!path.includes('/room-read')) return lease;
  if(method==='POST'&&body.action==='START'){
    if(!f.attempts.has(key) && body.expected_binding_version!==f.bindingVersion) throw Object.assign(Error('binding stale'),{code:'KAKAO_ARCHIVE_PRECONDITION_FAILED'});
    if(!f.attempts.has(key)) f.attempts.set(key,id('kakaosupervised'));
    f.phase='ACTIVE'; if(f.loseReply){f.loseReply=false;throw Error('reply lost');}
  }
  if(method==='POST'&&body.action==='STOP')f.phase='STOPPING';
  const requestedRoom=new URL(path,'http://test.invalid').searchParams.get('room_id')||body?.room_id;
  const phase=requestedRoom===room.room_id?f.phase:'IDLE';
  const outcome=phase==='STOPPED', partial=phase==='FAILED';
  return {schema_version:'kakao-supervised-room-view/1.0',lease_id:lease.lease_id,
    room_id:requestedRoom,operation_id:phase==='IDLE'?null:id('kakaosupervised'),state:phase,
    reason:outcome?'STOP_REQUESTED':partial?'TRANSFER_FAILED':null,control_restored:outcome||partial?true:null,
    csv_received:partial,photos_received:outcome?1:0,unresolved_photo_count:outcome||partial?1:0};
};
const controls=createKakaoSupervisedRoom({document,api,schedule,unschedule,explainError:error=>error.message,onReceived:()=>f.received++,
  onBindingStale:()=>f.bindingVersion});
const manual=createKakaoManual({document,api,schedule,unschedule,remoteViewEnabled:true,onViewerChange:value=>controls.setLease(value)});
const section=document.querySelector('section');
// Use the same production mount order: controls above a single persistent viewer.
const mount=document.createElement('div');controls.install(mount);manual.install(section,mount);
manual.setOwner(id('operator'));manual.setRoles(['ADMIN']);manual.setPermissions(['kakao_archive:remote']);
await manual.setBinding(binding);manual.open();controls.setRoom(binding,room,true);
f.chooseOther=()=>controls.setRoom(binding,{...room,room_id:id('kakaoroom','2'),display_name:'다른 방'},true);
f.chooseOriginal=()=>controls.setRoom(binding,room,true);
f.refreshOriginal=version=>controls.setRoom({...binding,resource_version:version},room,true);
f.photoReceipt=(roomsMatch, leaseMatches)=>controls.setRetainedPhotos({scope:{source_binding_id:binding.source_binding_id,
  room_id:roomsMatch?room.room_id:id('kakaoroom','2')},ready:[{pin:{operation_id:id('kakaosupervised'),
  manual_lease_id:leaseMatches?lease.lease_id:id('kakaoremotelease','2')},received_photos:1}]});
`;
const server=createServer((req,res)=>{
  const data=assets.get(req.url);
  if(data){res.setHeader("content-type","text/javascript");res.end(data);}
  else if(req.url==="/"){res.setHeader("content-type","text/html; charset=utf-8");res.end(`<section></section><script type=module src="/app.js"></script>`);}
  else if(req.url==="/app.js"){res.setHeader("content-type","text/javascript");res.end(app);}
  else if(req.url==="/studio/admin/remote/vnc.html"){res.end("fixture viewer");}
  else{res.writeHead(404);res.end();}
});
await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
const browser=await chromium.launch({headless:true,executablePath:process.env.EOM_WEB_PLAYWRIGHT_EXECUTABLE||undefined});
try {
  const page=await browser.newPage();
  const errors=[];page.on("pageerror",error=>errors.push(error.message));
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  await page.getByRole("button",{name:"카카오 로그인 준비"}).click();
  await page.getByText("원격 화면에서 같은 대화방을 먼저 열어 주세요.").waitFor();
  await page.evaluate(()=>{window.originalViewer=document.querySelector("iframe");});
  await page.getByRole("button",{name:"열린 창에서 이 방 수집"}).click();
  await page.evaluate(()=>fixture.refreshOriginal(2)); // An in-flight retry must keep the original body.
  await page.getByRole("button",{name:"같은 요청 확인"}).click();
  await page.getByText("열린 창에서 대화와 사진을 가져오는 중입니다.",{exact:false}).waitFor();
  const calls=await page.evaluate(()=>fixture.calls.filter(call=>call.body?.action==="START"));
  assert.equal(calls.length,2);assert.equal(calls[0].key,calls[1].key);
  assert.deepEqual(calls.map(value=>value.body.expected_binding_version), [1,1]);
  assert.equal(await page.evaluate(()=>fixture.attempts.size),1);
  await page.evaluate(()=>fixture.chooseOther());
  await page.getByRole("button",{name:"수집 중지",exact:true}).click();
  await page.getByText("새 동작을 시작하지 않고",{exact:false}).waitFor();
  await page.evaluate(()=>{fixture.phase="STOPPED"; fixture.poll();});
  await page.waitForFunction(()=>fixture.received===1);
  await page.getByText("선택한 방: 다른 방").waitFor();
  await page.evaluate(()=>{fixture.phase="FAILED"; fixture.chooseOriginal();});
  await page.getByText("대화 CSV는 보관했습니다. 사진 수집은 완료하지 못했습니다.",{exact:false}).waitFor();
  await page.waitForFunction(()=>fixture.received===2);
  await page.getByText("전체 보관 사진은 ‘받은 자료 확인’에서 확인해 주세요.",{exact:false}).waitFor();
  await page.evaluate(()=>{fixture.photoReceipt(false,true);fixture.photoReceipt(true,false);});
  assert.equal(await page.getByText("보관한 사진 1장.",{exact:false}).count(),0);
  await page.evaluate(()=>fixture.photoReceipt(true,true));
  await page.getByText("보관한 사진 1장. 화면 대상 확인 0장.",{exact:false}).waitFor();
  assert.equal(await page.getByText("사진 0개 수신",{exact:false}).count(),0);
  assert.ok(await page.evaluate(()=>window.originalViewer===document.querySelector("iframe")));
  assert.equal(await page.evaluate(()=>fixture.calls.filter(call=>call.method==="POST").length),4);
  await page.evaluate(()=>{fixture.bindingVersion=3;});
  await page.getByRole("button",{name:"열린 창에서 이 방 수집"}).click();
  await page.getByText("최신 연결 설정을 확인했습니다.",{exact:false}).waitFor();
  assert.equal(await page.evaluate(()=>fixture.calls.filter(call=>call.method==="POST").length),5);
  await page.getByRole("button",{name:"열린 창에서 이 방 수집"}).click();
  await page.getByText("열린 창에서 대화와 사진을 가져오는 중입니다.",{exact:false}).waitFor();
  const latest=await page.evaluate(()=>fixture.calls.filter(call=>call.body?.action==="START").slice(-2));
  assert.deepEqual(latest.map(value=>value.body.expected_binding_version),[1,3]);
  assert.notEqual(latest[0].key,latest[1].key);
  assert.ok(await page.evaluate(()=>window.originalViewer===document.querySelector("iframe")));
  assert.deepEqual(errors,[]);
  console.log("KAKAO_SUPERVISED_BROWSER=PASS");
} finally {await browser.close();server.close();}
