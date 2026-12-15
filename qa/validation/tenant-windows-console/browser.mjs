// Real mouse/keyboard against the Windows tenant console; only stdio carries the grant.
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {setTimeout as sleep} from 'node:timers/promises';
import assert from 'node:assert/strict';

const f=JSON.parse((await Array.fromAsync(process.stdin)).map(b=>b.toString('utf8')).join(''));
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(f.origin));
const exe=path.join(process.env.ProgramFiles,'Google/Chrome/Application/chrome.exe');
const home=await fs.mkdtemp(path.join(f.temp,'chrome-'));const [port]=f.origin.split(':').slice(-1);
const browser=spawn(exe,['--headless=new','--remote-debugging-pipe','--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync','--disable-extensions','--disable-breakpad','--disable-crash-reporter','--disable-gpu','--proxy-server=http://127.0.0.1:0','--proxy-bypass-list=<-loopback>;127.0.0.1:'+port,'--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--user-data-dir=${home}`,'about:blank'],{stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const exit=new Promise(resolve=>browser.once('exit',resolve));let seq=0,session,buffer='',stage='launch',dialogExpected=false,dialogs=0;const pending=new Map(),posts=[],denied=[];
function c(method,params={},s=session){const id=++seq;return new Promise((ok,no)=>{const t=setTimeout(()=>{pending.delete(id);no(Error('CDP_TIMEOUT'))},12000);pending.set(id,{ok,no,t});browser.stdio[3].write(JSON.stringify({id,method,params,...(s?{sessionId:s}:{})})+'\0')})}
browser.stdio[3].on('error',()=>{});browser.stdio[4].setEncoding('utf8').on('data',data=>{buffer+=data;let i;while((i=buffer.indexOf('\0'))>=0){let m=JSON.parse(buffer.slice(0,i));buffer=buffer.slice(i+1);const v=pending.get(m.id);if(v){clearTimeout(v.t);pending.delete(m.id);m.error?v.no(Error('CDP')):v.ok(m.result);continue}if(m.method==='Fetch.requestPaused'){const q=m.params.request,u=new URL(q.url);const permitted=u.origin===f.origin;if(!permitted)denied.push(u.protocol);if(permitted&&q.method==='POST')posts.push(u.pathname);c(permitted?'Fetch.continueRequest':'Fetch.failRequest',{requestId:m.params.requestId,...(permitted?{}:{errorReason:'BlockedByClient'})}).catch(()=>{})}if(m.method==='Page.javascriptDialogOpening'){const valid=dialogExpected&&m.params.type==='confirm'&&m.params.message.includes(f.host);dialogs++;c('Page.handleJavaScriptDialog',{accept:valid}).catch(()=>{})}}});
const js=async expression=>{const r=await c('Runtime.evaluate',{expression,returnByValue:true});if(r.exceptionDetails)throw Error('EVALUATE');return r.result.value};
async function until(fn,ms=12000){const end=Date.now()+ms;while(Date.now()<end){if(await fn())return;await sleep(100)}throw Error('CONDITION')}
const el=sel=>`document.querySelector(${JSON.stringify(sel)})`;
async function click(sel){let point;await until(async()=>{point=await js(`(()=>{const e=${el(sel)};if(!e||e.disabled||e.closest('[hidden]'))return null;e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:null})()`);return point});for(const type of ['mousePressed','mouseReleased'])await c('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1})}
async function key(name,code){for(const type of ['keyDown','keyUp'])await c('Input.dispatchKeyEvent',{type,key:name,code:name,windowsVirtualKeyCode:code})}
async function pick(sel,val){await js(`${el(sel)}.focus()`);const idx=await js(`[...${el(sel)}.options].findIndex(o=>o.value===${JSON.stringify(val)})`);assert(idx>=0);await key('Home',36);for(let i=0;i<idx;i++)await key('ArrowDown',40);await key('Tab',9);assert.equal(await js(`${el(sel)}.value`),val)}
async function type(sel,value){await click(sel);await c('Input.insertText',{text:value})}
const wait=expr=>until(()=>js(expr));const ro='#roster button';let result;
try{
 const t=await c('Target.createTarget',{url:'about:blank'});session=(await c('Target.attachToTarget',{targetId:t.targetId,flatten:true})).sessionId;
 for(const name of ['Page','Runtime','Fetch'])await c(name+'.enable',name==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
 await c('Page.navigate',{url:f.origin+'/#'+f.grant});delete f.grant;
 stage='select_org';await wait("!document.querySelector('#org').disabled && !!document.querySelector('#scope').textContent");await pick('#org',f.org);await wait(`${el('#scope')}.textContent.includes(${JSON.stringify(f.workspace)})`);
 stage='draft';await click('#new');await type('#emp',f.emp);await type('#name',f.name);await pick('#owner',f.owner);await pick('#host',f.host);await type('#soul',f.soul);await click('#form button[type=submit]');await wait(`${el('#version')}.textContent.includes('修订 1')`);
 stage='freeze';await click('#freeze');await wait(`!${el('#delivery')}.hidden && /[a-f0-9]{64}/.test(${el('#pin')}.textContent)`);const digest=(await js(`${el('#pin')}.textContent`)).match(/[a-f0-9]{64}/)[0];
 // Out-of-band operator independently approves the DB candidate; a separate file
 // in the private fixture directory only signals that the CLI-equivalent completed.
 stage='wait_operator';await until(async()=>{try{return JSON.parse(await fs.readFile(path.join(f.temp,'approval.json'),'utf8')).digest===digest}catch{return false}},35000);
 await click('#reloadDelivery');
 const readyAction=(f.missing_pair||f.missing_starter)?'#onboard':'#deploy';
 await wait(`!${el(readyAction)}.hidden && !${el(readyAction)}.disabled`);
 if(f.missing_pair){
  stage='no_pair_service';await wait(`!${el('#onboard')}.disabled && !${el('#onboard')}.hidden`);await click('#onboard');assert.equal(dialogs,1);assert(!posts.some(p=>p.endsWith('/onboard')));
  dialogExpected=true;await click('#onboard');await wait(`${el('#status')}.textContent.includes('配对服务未就绪') && !${el('#onboard')}.disabled`);dialogExpected=false;
  assert(await js(`${el('#imChat')}.hidden && ${el('#installedTarget')}.hidden && ${el('#deploy')}.hidden`));
  const route=`/api/tenants/${f.org}/employees/${f.emp}`;assert.deepEqual(posts,['/api/session',route,route+'/freeze',route+'/onboard']);assert.equal(dialogs,2);assert(!denied.length);
  result={status:'PASS',digest,posts,dialogs,chat_hidden:true,missing_pair_service:true};
 }else{
 if(f.missing_starter){
  stage='cancel_onboard';await click('#onboard');assert.equal(dialogs,1);assert(!posts.some(p=>p.endsWith('/onboard')));
  stage='confirm_onboard';dialogExpected=true;await click('#onboard');await wait(`${el('#status')}.textContent.includes('启动服务尚未准备好') && !${el('#reloadDelivery')}.disabled`);dialogExpected=false;
 }else{
  stage='signed_install';dialogExpected=true;await click('#deploy');await wait(`${el('#deliveryState')}.textContent.includes('已安装') && !${el('#reloadDelivery')}.disabled`);dialogExpected=false;
 }
 stage='reopen';await c('Page.reload',{ignoreCache:true});await wait(`!${el('#org')}.disabled && !!${el('#scope')}.textContent`);await pick('#org',f.org);await wait(`${el(ro)}?.textContent.includes(${JSON.stringify(f.emp)})`);await click(ro);await wait(`${el('#version')}.textContent.includes('修订 1')`);
 stage='installed_binding';const record=await js(`${el('#installedTarget')}?.textContent??''`);for(const id of [f.org,f.workspace,f.emp,f.host,digest])assert(record.includes(id),'MISSING_TARGET_READBACK');
 stage='not_online';assert((await js(`${el('#imStatus')}.textContent`)).includes(f.missing_starter?'已登记设备':'未登记'));assert(await js(`${el('#imChat')}.hidden`));assert.equal(await js(`${el('#activate')}.disabled`),!f.missing_starter);
 const route=`/api/tenants/${f.org}/employees/${f.emp}`;assert.deepEqual(posts,['/api/session',route,route+'/freeze',route+(f.missing_starter?'/onboard':'/deploy')]);assert.equal(dialogs,f.missing_starter?2:1);assert(!denied.length);
 result={status:'PASS',digest,record,posts,dialogs,chat_hidden:true,nonlocal_requests:0};
 }
}catch(e){result={status:'FAIL',stage,code:e.code==='ERR_ASSERTION'?'ASSERT':String(e.message).slice(0,45)};process.exitCode=2}
finally{try{await c('Browser.close',{},null)}catch{};await Promise.race([exit,sleep(2500)]);if(browser.exitCode===null&&browser.signalCode===null){browser.kill();await exit}await fs.rm(home,{recursive:true,force:true,maxRetries:5,retryDelay:180});console.log(JSON.stringify(result))}
