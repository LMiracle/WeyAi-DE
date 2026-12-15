// Windows Chrome operator of the unchanged tenant console. Secrets on stdin only.
import fs from 'node:fs/promises';
import {spawn} from 'node:child_process';
import {setTimeout as sleep} from 'node:timers/promises';
import path from 'node:path';
const f=JSON.parse(Buffer.concat(await Array.fromAsync(process.stdin)));
const need=(v,code)=>{if(!v)throw Error(code)};
need(/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(f.origin),'ORIGIN');
const home=await fs.mkdtemp(path.join(f.temp,'chrome-'));
const exe='C:/Program Files/Google/Chrome/Application/chrome.exe';
const {host}=new URL(f.origin);
const child=spawn(exe,['--headless=new','--remote-debugging-pipe','--no-first-run','--no-default-browser-check',
  '--disable-background-networking','--disable-component-update','--disable-sync','--disable-extensions',
  '--disable-breakpad','--disable-crash-reporter','--disable-gpu','--disable-quic',
  '--proxy-server=http://127.0.0.1:0',`--proxy-bypass-list=<-loopback>;${host}`,
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--user-data-dir=${home}`,'about:blank'],
  {stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const exited=new Promise(resolve=>{child.once('exit',resolve);child.once('error',()=>resolve(null));});
const out={stage:'chrome_launch',posts:[],http:{},denied:0,dialogs:0};
const route=`/api/tenants/${f.org}/employees/${f.emp}`;
const writes=['/api/session',route,route+'/freeze',route+'/deploy'];
let id=0,sid,buffer='',fatal,okDialog=false;
const pending=new Map(),lookup=new Map();
function command(method,params={},sessionId=sid,timeout=10000){
  return new Promise((ok,no)=>{
    const i=++id,t=setTimeout(()=>{pending.delete(i);no(Error('CDP_TIMEOUT'))},timeout);
    pending.set(i,{ok,no,t});
    child.stdio[3].write(JSON.stringify({id:i,method,params,...(sessionId?{sessionId}:{})})+'\0');
  });
}
child.stdio[3].on('error',()=>{fatal='CHROME_PIPE'});
child.stdio[4].setEncoding('utf8').on('data',block=>{
  buffer+=block;let end;
  while((end=buffer.indexOf('\0'))>=0){
    let m;
    try{m=JSON.parse(buffer.slice(0,end))}catch{fatal='CDP_JSON'}
    buffer=buffer.slice(end+1);if(!m)continue;
    if(pending.has(m.id)){
      const p=pending.get(m.id);pending.delete(m.id);clearTimeout(p.t);
      m.error?p.no(Error('CDP_ERROR')):p.ok(m.result);continue;
    }
    const {method,params:p}=m;
    if(method==='Fetch.requestPaused'){
      const q=p.request,u=new URL(q.url),next=writes[out.posts.length];
      let permit=u.origin===f.origin && ['GET','HEAD'].includes(q.method);
      if(u.origin===f.origin && q.method==='POST' && u.pathname===next){
        out.posts.push(u.pathname);permit=true;
      }
      if(!permit)out.denied++;
      command(permit?'Fetch.continueRequest':'Fetch.failRequest',{
        requestId:p.requestId,...(permit?{}:{errorReason:'BlockedByClient'})}).catch(()=>{fatal='CDP_FETCH'});
    }
    if(method==='Network.requestWillBeSent' && p.request.method==='POST'){
      const u=new URL(p.request.url);if(u.origin===f.origin && writes.includes(u.pathname))lookup.set(p.requestId,u.pathname);
    }
    if(method==='Network.responseReceived' && lookup.has(p.requestId))out.http[lookup.get(p.requestId)]=p.response.status;
    if(method==='Page.javascriptDialogOpening'){
      out.dialogs++;
      const accept=okDialog && out.dialogs===1 && p.type==='confirm' && p.message.includes(f.profile.host);
      command('Page.handleJavaScriptDialog',{accept}).catch(()=>{fatal='CDP_DIALOG'});
    }
  }
});
const js=async expression=>{const r=await command('Runtime.evaluate',{expression,returnByValue:true});need(!r.exceptionDetails,'EVALUATE');return r.result.value};
async function wait(fn,ms=12000){const end=Date.now()+ms;while(Date.now()<end){if(fatal)throw Error(fatal);const v=await fn();if(v)return v;await sleep(90)}throw Error('DOM_OR_RECEIPT_TIMEOUT')}
const el=s=>`document.querySelector(${JSON.stringify(s)})`;
async function click(s){
  const p=await wait(()=>js(`(()=>{const e=${el(s)};if(!e||e.disabled||e.closest('[hidden]'))return null;e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return r.width&&r.height&&e.contains(document.elementFromPoint(x,y))?{x,y}:null})()`));
  for(const type of ['mousePressed','mouseReleased'])await command('Input.dispatchMouseEvent',{type,...p,button:'left',clickCount:1});
}
async function pick(sel,v){
  // Select only an actual registered option. Native change/input handlers still run.
  need(await js(`(()=>{const e=${el(sel)},v=${JSON.stringify(v)};if(e.disabled||![...e.options].some(o=>o.value===v))return false;if(e.value!==v){e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))}return true})()`),'REGISTERED_OPTION');
}
async function type(sel,v){await click(sel);await command('Input.insertText',{text:v})}
const visibleText=(sel,t,ms)=>wait(()=>js(`(${el(sel)}?.textContent??'').includes(${JSON.stringify(t)})`),ms);
const done=(url,ms=10000)=>wait(()=>out.http[url],ms);
try{
  const me=await command('Browser.getVersion',{},null);out.chrome_version=me.product;
  const {targetId}=await command('Target.createTarget',{url:'about:blank'},null);
  sid=(await command('Target.attachToTarget',{targetId,flatten:true},null)).sessionId;
  for(const domain of ['Page','Runtime','Network','Fetch'])await command(domain+'.enable',domain==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
  out.stage='draft';
  await command('Page.navigate',{url:f.origin+'/#'+f.grant});delete f.grant;
  await visibleText('#actor',f.actor);
  await wait(()=>js("!!document.querySelector('#scope')?.textContent && !document.querySelector('#org')?.disabled"));
  await pick('#org',f.org);await visibleText('#scope',f.workspace);
  await click('#new');
  for(const [k,v] of Object.entries({emp:f.emp,name:f.profile.name,soul:f.profile.soul}))await type('#'+k,v);
  for(const k of ['owner','host'])await pick('#'+k,f.profile[k]);
  await click('#form summary');
  for(const k of ['agent','memory','rules'])await type('#'+k,f.profile[k]);
  await click('#form button[type=submit]');need(await done(route)===200,'SAVE_HTTP');
  await visibleText('#version','修订 1');
  await command('Page.reload',{ignoreCache:true});
  await visibleText('#roster button',' · '+f.emp);await click('#roster button');
  await visibleText('#version','修订 1');
  for(const k of ['name','owner','host','soul','agent','memory','rules'])need(await js(`${el('#'+k)}.value`)===f.profile[k],'DRAFT_DRIFT');
  out.draft_reload=true;
  out.stage='freeze';await click('#freeze');need(await done(route+'/freeze')===200,'FREEZE_HTTP');
  const digest=await wait(async()=> (await js(`${el('#pin')}.textContent`)).match(/[a-f0-9]{64}/)?.[0]);
  need(await js(`${el('#deploy')}.disabled && ${el('#imChat')}.hidden`),'PRE_APPROVAL_GATES');
  out.stage='authorize';await fs.writeFile(path.join(f.temp,'frozen.json'),JSON.stringify({digest}),{flag:'wx'});
  await wait(async()=>{try{return JSON.parse(await fs.readFile(path.join(f.temp,'approval.json'),'utf8')).digest===digest}catch{return false}},30000);
  await click('#reloadDelivery');await wait(()=>js(`!${el('#deploy')}.disabled`));
  out.stage='deploy';okDialog=true;await click('#deploy');need(await done(route+'/deploy',50000)===200,'DEPLOY_HTTP');okDialog=false;
  await visibleText('#deliveryState','已安装');
  need(out.dialogs===1&&JSON.stringify(out.posts)===JSON.stringify(writes)&&!out.denied&&await js(`${el('#imChat')}.hidden && ${el('#activate')}.disabled`),'INSTALL_GATES');
  out.stage='installed';out.digest=digest;
}catch(e){out.error=/^[A-Z_]{3,60}$/.test(e.message)?e.message:'BROWSER_FAILURE';process.exitCode=2}
finally{
  try{await command('Browser.close',{},null,2000)}catch{}
  await Promise.race([exited,sleep(2500)]);
  if(child.exitCode===null&&child.signalCode===null){child.kill();await Promise.race([exited,sleep(3000)]);}
  out.chrome_exit=child.exitCode;out.chrome_signal=child.signalCode;
  try{await fs.rm(home,{recursive:true,force:true,maxRetries:8,retryDelay:160});out.profile_removed=true}catch{out.profile_removed=false;process.exitCode=2}
  console.log(JSON.stringify(out));
}
