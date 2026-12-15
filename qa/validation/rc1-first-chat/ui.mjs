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
  '--proxy-server=http://127.0.0.1:0',`--proxy-bypass-list=<-loopback>;${host};${new URL(f.im).host}`,
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--user-data-dir=${home}`,'about:blank'],
  {stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const exited=new Promise(resolve=>{child.once('exit',resolve);child.once('error',()=>resolve(null));});
const out={stage:'chrome_launch',posts:[],http:{},denied:0,dialogs:0};
const route=`/api/tenants/${f.org}/employees/${f.emp}`;
const writes=['/api/session',route,route+'/freeze',route+'/trial-prepare',route+'/onboard'];
let id=0,sid,buffer='',fatal,okDialog=false;
const pending=new Map(),lookup=new Map(),responses=new Map(),sendRequests=new Set();let admin,native,me,accepted,history,armed=false;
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
      if(u.origin===f.im && ['GET','HEAD'].includes(q.method))permit=true;
      if(u.origin===f.im && q.method==='POST'){
        const r='/api/conversations/'+f.room;
        if(['/api/auth/ws-ticket',r+'/read',r+'/typing'].includes(u.pathname))permit=true;
        if(armed && u.pathname===r+'/messages' && !out.sends){try{const b=JSON.parse(q.postData);if(b.body===f.question&&!b.quotedMessageId){permit=true;out.sends=1;sendRequests.add(p.requestId)}}catch{}}
      }
      if(!permit)out.denied++;
      command(permit?'Fetch.continueRequest':'Fetch.failRequest',{
        requestId:p.requestId,...(permit?{}:{errorReason:'BlockedByClient'})},m.sessionId).catch(()=>{fatal='CDP_FETCH'});
    }
    if(method==='Network.requestWillBeSent' && p.request.method==='POST'){
      const u=new URL(p.request.url);if(u.origin===f.origin && writes.includes(u.pathname))lookup.set(p.requestId,u.pathname);
    }
    if(method==='Network.responseReceived' && lookup.has(p.requestId))out.http[lookup.get(p.requestId)]=p.response.status;
    if(method==='Target.attachedToTarget'){
      const n=p.sessionId,send=(op,args={})=>command(op,args,n).catch(()=>{fatal='ATTACH'});
      if(p.targetInfo.type==='page'&&p.targetInfo.openerId===admin){native=n;void Promise.all([send('Network.enable'),send('Page.enable'),send('Fetch.enable',{patterns:[{urlPattern:'*'}]}),send('Runtime.runIfWaitingForDebugger')]);}else if(p.waitingForDebugger)void send('Runtime.runIfWaitingForDebugger');
    }
    if(method==='Network.responseReceived'&&m.sessionId===native){const u=new URL(p.response.url);if(u.origin===f.im&&(u.pathname==='/api/auth/me'||u.pathname==='/api/conversations/'+f.room+'/messages'))responses.set(p.requestId,{status:p.response.status,path:u.pathname})}
    if(method==='Network.loadingFinished'&&m.sessionId===native&&responses.has(p.requestId)){const r=responses.get(p.requestId);responses.delete(p.requestId);command('Network.getResponseBody',{requestId:p.requestId},native).then(x=>{const j=JSON.parse(x.body);if(r.path.endsWith('/me'))me=j;else if(r.status===202)accepted=j;else if(Array.isArray(j))history=j}).catch(()=>{})}
    if(method==='Page.javascriptDialogOpening'){
      out.dialogs++;
      const accept=okDialog && out.dialogs<=2 && p.type==='confirm' && p.message.includes(f.profile.host);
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
 const version=await command('Browser.getVersion',{},null,18000);out.chrome=version.product;admin=(await command('Target.createTarget',{url:'about:blank'},null)).targetId;sid=(await command('Target.attachToTarget',{targetId:admin,flatten:true},null)).sessionId;
 for(const domain of ['Page','Runtime','Network','Fetch'])await command(domain+'.enable',domain==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
 out.stage='workbench';await command('Page.navigate',{url:f.origin+'/#'+f.grant});await visibleText('#roster','A-sales');await click('#roster button');await visibleText('#heading','销售数字员工');await click('#name');await js("document.querySelector('#name').select()");await command('Input.insertText',{text:'销售体验 '+f.nonce});await pick('#owner',f.profile.owner);await pick('#host',f.profile.host);await click('#form button[type=submit]');need(await done(route)===200,'SAVE');await visibleText('#version','修订 2');await click('#freeze');need(await done(route+'/freeze')===200,'FREEZE');await wait(()=>js("!document.querySelector('#trialPrepare').hidden&&!document.querySelector('#trialPrepare').disabled"));
 out.stage='approve';okDialog=true;await click('#trialPrepare');need(await done(route+'/trial-prepare',30000)===200,'APPROVE');out.stage='onboard';await click('#onboard');need(await done(route+'/onboard',55000)===202,'ONBOARD');okDialog=false;await wait(()=>js("!document.querySelector('#imChat').hidden && document.querySelector('#imChat').hasAttribute('href')"),48000);
 out.stage='member_entry';await command('Target.setAutoAttach',{autoAttach:true,flatten:true,waitForDebuggerOnStart:true},null);await click('#imChat');await wait(()=>native&&me?.user?.id==='A-backup'&&me.companies.some(c=>c.id==='A'&&c.role==='member'),25000);out.member='A-backup';const ev=async expression=>{const r=await command('Runtime.evaluate',{expression,returnByValue:true},native);return r.exceptionDetails?false:r.result.value};
 const nclick=async expr=>{const pt=await wait(()=>ev(`(()=>{const e=${expr};if(!e||e.disabled)return false;e.scrollIntoView({block:'center'});let r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:false})()`),15000);for(const type of ['mousePressed','mouseReleased'])await command('Input.dispatchMouseEvent',{type,...pt,button:'left',clickCount:1},native)};
 await command('Emulation.setDeviceMetricsOverride',{width:1496,height:1000,deviceScaleFactor:1,mobile:false},native);const card=`Array.from(document.querySelectorAll('div.cursor-pointer.grid,button,[role=button],.cursor-pointer')).find(e=>[...e.querySelectorAll('*')].some(n=>n.childElementCount===0&&n.textContent.trim()==='Agent A-sales') && e.getBoundingClientRect().height<130)`;
 out.stage='composer';await nclick(card);await wait(()=>Array.isArray(history)&&history.length===0);await nclick(`document.querySelector('[aria-label="消息撰写框"],[aria-label="Message composer"]')`);await command('Input.insertText',{text:f.question},native);armed=true;await nclick(`Array.from(document.querySelectorAll('button')).find(e=>[e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(k=>k==='Send'||k==='发送'))`);out.stage='wait_answer';out.origin=await wait(()=>accepted?.id);const rid=await wait(()=>ev(`([...document.querySelectorAll('[data-msg-id]')].find(e=>e.dataset.msgId!==${JSON.stringify(out.origin)}&&e.innerText.includes(${JSON.stringify(f.question)})))?.dataset.msgId`),75000);out.reply=rid;
 out.stage='persistent_quote';history=null;await command('Page.reload',{ignoreCache:true},native);await wait(()=>ev(`!!(${card})`));if(!await ev(`!!document.querySelector('[data-msg-id="${rid}"]')`))await nclick(card);const stored=await wait(()=>history?.find(m=>m.id===rid&&m.authorId==='A-sales'&&m.quotedMessageId===out.origin&&m.quoted?.body===f.question));need(typeof stored.body==='string'&&stored.body.length>0&&stored.body!==f.question&&stored.body.includes(f.marker),'DYNAMIC_ANSWER');const {createHash}=await import('node:crypto');const sha=s=>createHash('sha256').update(s).digest('hex');out.question_sha=sha(f.question);out.answer_sha=sha(stored.body);out.answer=stored.body;need(out.sends===1&&out.dialogs===2&&JSON.stringify(out.posts)===JSON.stringify(writes),'WRITES');out.stage='done';
}catch(e){out.error=/^[A-Z_]{2,70}$/.test(e.message)?e.message:'BROWSER_FAILED';process.exitCode=2}
finally{try{await command('Browser.close',{},null,2000)}catch{};await Promise.race([exited,sleep(2500)]);if(child.exitCode===null&&child.signalCode===null){child.kill();await Promise.race([exited,sleep(2000)])}await fs.rm(home,{recursive:true,force:true,maxRetries:8,retryDelay:160});console.log(JSON.stringify(out));}
