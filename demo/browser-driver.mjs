// Real keyboard/mouse input to an owned Chrome over a private pipe. No remote-debugging port.
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {setTimeout as pause} from 'node:timers/promises';
import assert from 'node:assert/strict';

const [mode,base,folder]=process.argv.slice(2);
assert(['check','demo','status'].includes(mode) && /^http:\/\/127\.0\.0\.1:\d+$/.test(base));
const dest=path.resolve(folder), profile=await fs.mkdtemp(path.join(dest,'browser-'));
const candidates=[process.env.ProgramFiles && path.join(process.env.ProgramFiles,'Google/Chrome/Application/chrome.exe'),process.env['ProgramFiles(x86)'] && path.join(process.env['ProgramFiles(x86)'],'Microsoft/Edge/Application/msedge.exe')];
const chrome=(await Promise.all(candidates.filter(Boolean).map(async p=>{try{await fs.access(p);return p}catch{return null}}))).find(Boolean);
assert(chrome,'Owned browser binary not found');
const p=spawn(chrome,['--headless=new','--remote-debugging-pipe','--no-first-run','--disable-background-networking','--disable-component-update','--disable-sync','--disable-breakpad','--disable-crash-reporter','--no-proxy-server','--disable-extensions','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--user-data-dir=${profile}`,'about:blank'],{stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
let closed=false;const exit=new Promise(resolve=>p.once('exit',()=>{closed=true;resolve()}));
let seq=0, session,buf='',stage='browser';const pending=new Map(),input=p.stdio[3];
function command(method,params={},sid=session){return new Promise((resolve,reject)=>{const id=++seq, t=setTimeout(()=>{pending.delete(id);reject(Error('CDP_TIMEOUT '+method))},15000);pending.set(id,{resolve,reject,t});input.write(JSON.stringify({id,method,params,...(sid?{sessionId:sid}:{})})+'\0')})}
p.stdio[4].setEncoding('utf8').on('data',chunk=>{buf+=chunk;let n;while((n=buf.indexOf('\0'))>=0){const s=buf.slice(0,n);buf=buf.slice(n+1);if(!s)continue;const m=JSON.parse(s);if(m.id&&pending.has(m.id)){const q=pending.get(m.id);pending.delete(m.id);clearTimeout(q.t);m.error?q.reject(Error('CDP_'+m.error.code)):q.resolve(m.result)}}});
input.on('error',()=>{});p.once('exit',()=>{for(const q of pending.values()){clearTimeout(q.t);q.reject(Error('BROWSER_EXIT'))}pending.clear()});
const js=async expression=>{const r=await command('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error('PAGE_EVALUATION_FAILED');return r.result.value};
async function until(f,ms=10000){const end=Date.now()+ms;while(Date.now()<end){const v=await f();if(v)return v;await pause(180)}throw Error('TIMEOUT '+stage)}
const selector=k=>'[data-demo="'+k+'"]';
async function click(sel){const point=await until(()=>js(`(()=>{const n=document.querySelector(${JSON.stringify(sel)});if(!n||n.disabled)return false;n.scrollIntoView({block:'center'});const r=n.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;if(!r.width||!r.height||!n.contains(document.elementFromPoint(x,y)))return false;return {x,y}})()`));await command('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...point});await command('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...point})}
async function key(key,code,modifiers=0){for(const type of ['keyDown','keyUp'])await command('Input.dispatchKeyEvent',{type,key,code:key.length===1?'Key'+key.toUpperCase():key,windowsVirtualKeyCode:code,modifiers})}
async function choose(k,value){const sel=selector(k);const opts=await until(()=>js(`(()=>{let n=document.querySelector(${JSON.stringify(sel)});if(!n||n.disabled||n.tagName!=='SELECT')return false;return [...n.options].map(x=>x.value)})()`));const pos=opts.indexOf(value);assert(pos>=0,'ROLE_NOT_SELECTABLE');await js(`document.querySelector(${JSON.stringify(sel)}).focus()`);await key('Home',36);for(let i=0;i<pos;i++)await key('ArrowDown',40);await key('Tab',9);await until(()=>js(`document.querySelector(${JSON.stringify(sel)})?.value===${JSON.stringify(value)}`))}
async function api(op,other={}){const r=await fetch(base+'/api',{method:'POST',headers:{'content-type':'application/json',Origin:base},body:JSON.stringify({op,...other})});const v=await r.json();assert(v.ok,'REAL_SERVICE_'+v.error);return v.data}
const state=()=>api('state'),rows=async actor=>(await api('history',{actor})).rows;
async function navigate(route){await command('Page.navigate',{url:base+route});await until(()=>js(`location.pathname===${JSON.stringify(route)} && document.readyState==='complete'`))}
async function screenshot(name){const shot=await command('Page.captureScreenshot',{format:'png'});await fs.writeFile(path.join(dest,name+'.png'),Buffer.from(shot.data,'base64'))}
async function paint(id){assert(/^[A-Za-z0-9_.:-]+$/.test(id));const sel='[data-message-id="'+id+'"]';await until(()=>js(`Boolean(document.querySelector(${JSON.stringify(sel)})?.getBoundingClientRect().height)`),12000);return sel}
async function send(actor,body,quote){await click(selector('body'));await key('a',65,2);await command('Input.insertText',{text:body});await click(selector('send'));return await until(async()=> (await rows(actor)).find(m=>m.author===actor&&m.body===body&&m.quote===(quote??null)),20000)}
const empReply=(actor,id)=>until(async()=> (await rows(actor)).find(m=>m.author==='A-sales'&&m.quote===id),110000);
async function verifyOnlinePanel(s){
 const panel=await until(()=>js(`(()=>{if(document.querySelector('#refresh-state').disabled)return false;return Object.fromEntries(['run-phase','run-owner','run-revision','run-online','run-release','run-mode','admin-error'].map(id=>[id,document.getElementById(id).textContent]))})()`));
 assert.equal(panel['admin-error'],'');assert.equal(panel['run-phase'],'已上线');assert.equal(panel['run-online'],'已在线');assert.equal(panel['run-mode'],'本地脚本（离线）');assert.equal(panel['run-owner'],s.owner);assert.equal(panel['run-revision'],String(s.revision));assert.equal(panel['run-release'],s.release);
}
const ui={status:'FAIL',stages:[],external_model_calls:0};function mark(s){stage=s;ui.stages.push(s);console.log('BROWSER',s)}
try{
 const t=await command('Target.createTarget',{url:'about:blank'});session=(await command('Target.attachToTarget',{targetId:t.targetId,flatten:true})).sessionId;await command('Page.enable');await command('Runtime.enable');await command('Emulation.setDeviceMetricsOverride',{width:1300,height:840,deviceScaleFactor:1,mobile:false});ui.browser=(await command('Browser.getVersion',{},null)).product;
 if(mode==='check'){await command('Page.navigate',{url:'data:text/html,<label>Value<input id="check"></label><button id="b">go</button>'});await click('#check');await command('Input.insertText',{text:'销售测试'});assert.equal(await js('document.querySelector("#check").value'),'销售测试');mark('driver-only');}
 else if(mode==='status'){
  mark('read-only-refresh');const s=await state();assert.equal(s.phase,'online');assert.equal(s.mode,'scripted-loopback');await navigate('/');
  const reads=()=>js(`performance.getEntriesByName(location.origin+'/api').length`);await until(async()=>(await reads())>0);const before=await reads();await click('#refresh-state');await until(async()=>(await reads())>before);await verifyOnlinePanel(s);const after=await state();assert.equal(after.release,s.release);assert.equal(after.revision,s.revision);assert.equal(after.owner,s.owner);ui.mode=s.mode;ui.refresh_verified=true;
 }
 else {
  const owner='A-peer',requester='A-requester',other='A-backup';mark('configure');await navigate('/');await choose('owner',owner);await click(selector('save'));await until(async()=>(await state()).phase==='saved');await click(selector('approve'));await until(async()=>(await state()).phase==='approved');
  mark('deploy');await click(selector('deploy'));let current;await until(async()=>{current=await state();if(current.error)throw Error('DEPLOY_'+current.error);return current.online&&current.installed&&current.owner===owner},200000);ui.release=current.release;ui.mode=current.mode;await verifyOnlinePanel(current);await screenshot('D1-installed');
  mark('explicit-sales');await navigate('/im');await choose('actor',owner);const direct=await send(owner,'汇总本周销售，按退款日扣除。');const totals=await empReply(owner,direct.id);await paint(totals.id);assert.equal((await state()).tool_calls,1);await screenshot('D2-weekly');
  mark('ask');await choose('actor',requester);const ask=await send(requester,'本周销售净额是多少？');await choose('actor',owner);const question=await until(async()=>(await rows(owner)).find(m=>m.author==='A-sales'&&m.id!==totals.id&&m.body.includes('退款')),65000);const qsel=await paint(question.id);assert(!(await rows(requester)).some(m=>m.author==='A-sales'&&m.body.includes('200')));assert.deepEqual(await rows(other),[]);assert.equal((await state()).tool_calls,1);
  mark('confirm');await click(qsel+' '+selector('quote'));const confirm=await send(owner,'按退款日扣除',question.id);const ack=await empReply(owner,confirm.id);await paint(ack.id);await choose('actor',requester);const answer=await empReply(requester,ask.id);await paint(answer.id);await screenshot('D3-confirmed');ui.origins={direct:direct.id,ask:ask.id,question:question.id,confirm:confirm.id};ui.replies={direct:totals.id,owner:ack.id,requester:answer.id};ui.views=Object.fromEntries(await Promise.all([owner,requester,other].map(async a=>[a,await rows(a)])));ui.tools=(await state()).tool_calls;assert.equal(ui.tools,2);assert.deepEqual(ui.views[other],[]);mark('readback');
 }
 ui.status='PASS';
}catch(e){ui.error=String(e.message||'ERROR').slice(0,160);console.error('FAILED',stage,ui.error);process.exitCode=2}
finally{if(!closed){try{await command('Browser.close',{},null)}catch{};await Promise.race([exit,pause(3500)]);if(!closed){p.kill();await exit}}await fs.rm(profile,{recursive:true,force:true,maxRetries:5,retryDelay:200});ui.profile_removed=true;await fs.writeFile(path.join(dest,'browser.json'),JSON.stringify(ui,null,2)+'\n');console.log('RESULT',ui.status)}
