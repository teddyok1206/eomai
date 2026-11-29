import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createServer} from "node:http";
import {createRequire} from "node:module";

const {chromium} = createRequire(import.meta.url)(process.env.EOM_WEB_PLAYWRIGHT_MODULE);
const script = await readFile(new URL("../../apps/web_gui/eom_web_gui/static/kakao-periodic-recovery.js", import.meta.url), "utf8");
const html = `<!doctype html><meta charset="utf-8"><section id="panel" hidden></section><script type="module">
import {createKakaoPeriodicRecovery} from './panel.js';
const a='kakaobinding_'+'a'.repeat(32), b='kakaobinding_'+'b'.repeat(32), hash='sha256:'+'c'.repeat(64);
const proof='kakao-capture-fc390ba5-027c-48fc-b354-f4f941afdb40';
const calls=[], posts=()=>calls.filter(call=>call.options?.method==='POST');
const initial={window_key:hash,state:'AUTH_REQUIRED',next_ordinal:1,room_count:3,unresolved_rooms:1,resource_version:17};
const rosterMode=location.search==='?roster', failed='kakaorun_'+'d'.repeat(32);
let row=sessionStorage.getItem('simulated-commit') ? {...initial,state:'OPEN',resource_version:18}:initial;
let rosterAccepted=sessionStorage.getItem('roster-commit')==='yes';
let drop=false;
const response = value=>({schema_version:'kakao-periodic-window-view/1.0',source_binding_id:a,window:value});
const rosterResponse = (run,accepted_at=null)=>({schema_version:'kakao-roster-auth-hold-view/1.0',
 source_binding_id:a,failed_roster_run_id:run,accepted_at});
const api = async (path, options) => {
 calls.push({path,options:options||null});
 if(path.endsWith(b))throw {code:'KAKAO_ARCHIVE_PERIODIC_DISABLED'};
 if(rosterMode){
   if(path.includes('/roster-auth')){
     if(options?.method==='POST'){
       rosterAccepted=true;sessionStorage.setItem('roster-commit','yes');
       if(drop){drop=false;throw Error('lost roster receipt');}
       return rosterResponse(failed,'2026-11-29T13:53:20Z');
     }
     return rosterResponse(rosterAccepted?null:failed);
   }
   return response(null);
 }
 if(options?.method==='POST'){
   if(drop){drop=false;sessionStorage.setItem('simulated-commit','yes');row={...initial,state:'OPEN',resource_version:18};throw Error('lost reply');}
   return response(row);
 }
 return response(row);
};
const ui=createKakaoPeriodicRecovery({document,api,explainError:()=>'fixture'});
ui.install(document.querySelector('#panel'));
window.fixture={calls,posts,
 scope:(owner='admin-a',id=a,allowed=true)=>ui.setScope(owner,id,allowed),
 disable:()=>ui.setScope('admin-a',b,true),
 confirm:(id=a,key=proof)=>ui.confirmRoom(id,key),
 photoOfAnotherRoom:()=>ui.confirmRoom(b,proof),
 manual:value=>ui.setManualOpen(value),
 drop:()=>{drop=true;},
 pause:()=>{row={...initial,resource_version:19};}
};
fixture.scope();
</script>`;
const server=createServer((request,response)=>{
 if(request.url==='/panel.js'){response.setHeader('Content-Type','text/javascript');response.end(script);}
 else if(request.url==='/' || request.url==='/?roster'){response.setHeader('Content-Type','text/html;charset=utf-8');response.end(html);}
 else{response.writeHead(404);response.end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const browser=await chromium.launch({headless:true,channel:process.env.EOM_WEB_PLAYWRIGHT_CHANNEL||undefined});
try{
 const page=await browser.newPage();
 const errors=[];page.on('pageerror',error=>errors.push(error.message));
 const base='http://127.0.0.1:'+server.address().port+'/';
 const button=name=>page.getByRole('button',{name,exact:true});
 await page.goto(base);
 const resume=button('멈춘 방부터 재개');
 const check=button('주기 수집 상태 확인');
 await resume.waitFor();
 assert.equal(await resume.isDisabled(),true);
 await page.evaluate(()=>{fixture.manual(true);fixture.photoOfAnotherRoom();fixture.confirm(undefined,'tampered');});
 assert.equal(await resume.isDisabled(),true);
 await page.evaluate(()=>fixture.confirm());
 await page.getByText('방 확인을 저장했습니다. 위에서 로그인 연결을 닫아 주세요.').waitFor();
 assert.equal(await resume.isDisabled(),true);
 assert.equal(await page.evaluate(()=>fixture.posts().length),0);
 await page.evaluate(()=>{fixture.manual(false);fixture.drop();});
 await resume.click();
 const retry=button('같은 재개 요청 확인');
 await retry.waitFor();
 const original=await page.evaluate(()=>fixture.posts()[0]);
 assert.equal(original.path,'/kakao-archive/collections/periodic/resume');
 assert.equal(original.options.headers['If-Match'],'"v17"');
 assert.equal(original.options.body.expected_window_version,17);
 await page.reload();
 await retry.waitFor();
 assert.equal(await page.evaluate(()=>fixture.posts().length),0);
 await page.evaluate(()=>fixture.scope('admin-b'));
 await page.getByText('주기 수집이 진행 중입니다.').waitFor();
 assert.equal(await retry.count(),0);
 await page.evaluate(()=>fixture.scope());
 await retry.click();
 await page.getByText('재개 요청을 저장했습니다. 완료된 방은 다시 수집하지 않습니다.').waitFor();
 assert.deepEqual(await page.evaluate(()=>fixture.posts()),[original]);
 await check.click();
 assert.equal(await page.evaluate(()=>fixture.posts().length),1);
 await page.evaluate(()=>fixture.pause()); await check.click();
 await resume.waitFor();
 assert.equal(await resume.isDisabled(),true);
 await page.evaluate(()=>fixture.disable());
 await page.locator('#panel').waitFor({state:'hidden'});

 await page.goto(base+'?roster');
 const roster=button('주기 수집 다시 허용');
 await roster.waitFor();
 assert.equal(await roster.isDisabled(),true);
 assert.equal(await resume.count(),0);
 await page.evaluate(()=>{fixture.manual(true);fixture.confirm();});
 await page.getByText('방 확인을 저장했습니다. 위에서 로그인 연결을 닫아 주세요.').waitFor();
 assert.equal(await roster.isDisabled(),true);
 assert.equal(await page.evaluate(()=>fixture.posts().length),0);
 await page.evaluate(()=>{fixture.manual(false);fixture.drop();});
 await roster.click();
 await retry.waitFor();
 const exact=await page.evaluate(()=>fixture.posts()[0]);
 assert.equal(exact.path,'/kakao-archive/collections/periodic/roster-auth');
 assert.equal(exact.options.body.failed_roster_run_id,'kakaorun_'+'d'.repeat(32));
 assert.equal(Object.hasOwn(exact.options.body,'window_key'),false);
 await page.reload();
 await retry.waitFor();
 assert.equal(await page.evaluate(()=>fixture.posts().length),0);
 await retry.click();
 await page.getByText('다음 예약부터 수집을 허용했습니다. 실패한 예약은 그대로 남습니다.').waitFor();
 assert.deepEqual(await page.evaluate(()=>fixture.posts()),[exact]);
 assert.deepEqual(errors,[]);
 console.log('KAKAO_PERIODIC_RECOVERY_BROWSER=PASS');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
