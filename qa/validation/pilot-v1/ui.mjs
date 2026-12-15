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
  '--proxy-server=http://127.0.0.1:0',`--proxy-bypass-list=<-loopback>;${host};${new URL(f.im).host};${new URL(f.peer).host}`,
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--user-data-dir=${home}`,'about:blank'],
  {stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const exited=new Promise(resolve=>{child.once('exit',resolve);child.once('error',()=>resolve(null));});
const out={stage:'chrome_launch',posts:[],http:{},denied:0,dialogs:0};
const route=`/api/tenants/${f.org}/employees/${f.emp}`;
const writes=['/api/session',route,route+'/freeze',route+'/trial-prepare',route+'/onboard'];let baseOps;out.maintenance=[];
let id=0,sid,buffer='',fatal,okDialog=false;
const pending=new Map(),lookup=new Map(),responses=new Map(),sendRequests=new Set();let admin,native,me,accepted,history,armed=false;const views={};let selected='owner',expectSend;out.sends=0;out.ids=[];out.chats={};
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
      if([f.im,f.peer].includes(u.origin)){
        const room=u.origin===f.im?f.room:f.other,r='/api/conversations/'+room;
        if(['GET','HEAD'].includes(q.method))permit=true;
        if(q.method==='POST'){
          if(['/api/auth/ws-ticket',r+'/read',r+'/typing'].includes(u.pathname))permit=true;
          if(armed&&u.pathname===r+'/messages'&&u.origin===expectSend.host){
            const b=JSON.parse(q.postData);
            if(b.body===expectSend.text&&(b.quotedMessageId??null)===expectSend.quote){permit=true;out.sends++;armed=false}
          }
        }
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
      if(p.targetInfo.type==='page'&&p.targetInfo.openerId===admin){native=n;views[selected]={sid:n};void Promise.all([send('Network.enable'),send('Page.enable'),send('Fetch.enable',{patterns:[{urlPattern:'*'}]}),send('Runtime.runIfWaitingForDebugger')]);}else if(p.waitingForDebugger)void send('Runtime.runIfWaitingForDebugger');
    }
    const view=Object.values(views).find(v=>v.sid===m.sessionId);
    if(method==='Network.responseReceived'&&view){
      const u=new URL(p.response.url);const room=u.origin===f.im?f.room:f.other;
      if([f.im,f.peer].includes(u.origin)&&(u.pathname==='/api/auth/me'||u.pathname==='/api/conversations/'+room+'/messages'))responses.set(p.requestId,{status:p.response.status,path:u.pathname});
    }
    if(method==='Network.loadingFinished'&&view&&responses.has(p.requestId)){
      const r=responses.get(p.requestId);responses.delete(p.requestId);
      command('Network.getResponseBody',{requestId:p.requestId},m.sessionId).then(x=>{
        const j=JSON.parse(x.body);if(r.path.endsWith('/me'))view.me=j;else if(r.status===202)view.accepted=j;else if(Array.isArray(j))view.history=j;
      }).catch(()=>{});
    }
    if(method==='Page.javascriptDialogOpening'){
      out.dialogs++;
      const accept=okDialog && out.dialogs<=7 && p.type==='confirm' && p.message.includes(f.profile.host) && (out.dialogs!==7 || (p.message.includes('离职') && p.message.includes(f.emp) && p.message.includes('工作区')));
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
 out.stage='member_entry';await command('Target.setAutoAttach',{autoAttach:true,flatten:true,waitForDebuggerOnStart:true},null);const ev=async expression=>{const r=await command('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true},native);return r.exceptionDetails?false:r.result.value};
 const nclick=async expr=>{const pt=await wait(()=>ev(`(()=>{const e=${expr};if(!e||e.disabled)return false;e.scrollIntoView({block:'center'});let r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:false})()`),15000);for(const type of ['mousePressed','mouseReleased'])await command('Input.dispatchMouseEvent',{type,...pt,button:'left',clickCount:1},native)};
 const card=`Array.from(document.querySelectorAll('div.cursor-pointer.grid,button,[role=button],.cursor-pointer')).find(e=>[...e.querySelectorAll('*')].some(n=>n.childElementCount===0&&n.textContent.trim()==='Agent A-sales') && e.getBoundingClientRect().height<130)`;

 const composer=`document.querySelector('[aria-label="消息撰写框"],[aria-label="Message composer"]')`;
 const sendButton=`Array.from(document.querySelectorAll('button')).find(e=>[e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(k=>k==='Send'||k==='发送'))`;
 async function front(key){native=views[key].sid;await command('Page.bringToFront',{},native)}
 async function openAs(key,actor,link){
   out.stage='open_'+key;selected=key;await command('Page.bringToFront');await click(link);
   await wait(()=>views[key]?.me?.user?.id===actor&&views[key].me.companies.some(c=>c.id==='A'&&c.role==='member'),24000);
   await front(key);out[key]=actor;
   await command('Emulation.setDeviceMetricsOverride',{width:1496,height:1000,deviceScaleFactor:1,mobile:false},native);
   await nclick(card);await wait(()=>views[key].history?.length===0);await wait(()=>ev(`!!(${composer})`));
 }
 async function send(key,text,quote=null){
   await front(key);const view=views[key];view.accepted=null;
   if(quote){
     const el=`document.querySelector('[data-msg-id="${quote}"]')`;
     const pt=await ev(`(()=>{const e=${el};e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2}})()`);
     await command('Input.dispatchMouseEvent',{type:'mouseMoved',...pt},native);
     await nclick(`${el}.querySelector('button[aria-label="回复这条消息"],button[aria-label="Reply to this message"],button[title="回复"],button[title="Reply"]')`);
   }
   await nclick(composer);await command('Input.insertText',{text},native);
   expectSend={host:key==='owner'?f.im:f.peer,text,quote};armed=true;await nclick(sendButton);
   const id=await wait(()=>view.accepted?.id,18000);need(/^m-[a-zA-Z0-9_-]+$/.test(id),'WRONG_NATIVE_ID');await wait(()=>ev(`!!document.querySelector('[data-msg-id="${id}"]')`));out.ids.push(id);return id;
 }
 async function painted(key,text){
   await front(key);return wait(()=>ev(`([...document.querySelectorAll('[data-msg-id]')].find(e=>!${JSON.stringify(out.ids)}.includes(e.dataset.msgId)&&e.innerText.includes(${JSON.stringify(text)})))?.dataset.msgId`),50000);
 }
 async function reload(key,n){
   await front(key);const view=views[key];view.history=null;await command('Page.reload',{ignoreCache:true},native);
   await wait(()=>ev(`!!(${card})`));if(!await ev(`!!(${composer})`))await nclick(card);
   const rows=await wait(()=>view.history?.length===n&&view.history,20000);
   await wait(()=>ev(`!!document.querySelector('[data-msg-id="${rows.at(-1).id}"]')`));
   out.chats[key]=rows.map(m=>({id:m.id,author:m.authorId,body:m.body,quote:m.quotedMessageId??null}));
 }
 baseOps=route+'/maintenance/'+await js('current.digest');
 writes.push(...['pause','resume','upgrade','rollback'].map(k=>baseOps+'/'+k),route+'/retire');
 await openAs('owner','A-backup','#imChat');
 async function maintain(action,generation,expected,version){
   out.stage='maintenance_'+action;await command('Page.bringToFront');
   await click('#ops_read');await wait(()=>js(`!document.getElementById('ops_read').disabled&&document.getElementById('opsStatus').dataset.generation==='${generation-1}'`),20000);
   okDialog=true;await click('#ops_'+action);
   const code=await done(baseOps+'/'+action,68000);okDialog=false;need(code===200,'CONTROL_REJECTED');
   await wait(()=>js(`document.getElementById('opsStatus').dataset.generation==='${generation}'&&!document.getElementById('ops_read').disabled`),23000);
   await command('Page.reload',{ignoreCache:true});await visibleText('#roster','A-sales');await click('#roster button');
   await visibleText('#opsStatus','第 '+generation+' 次变更',25000);
   const view=await js(`({text:document.querySelector('#opsStatus').textContent,state:document.querySelector('#opsStatus').dataset.state})`);
   need(view.state===expected&&view.text.includes('程序 '+version),'OPERATION_READBACK');out.maintenance.push(view);
 }

 const marker='青禾'+f.nonce.slice(-4);
 async function converse(text,index){
   out.stage='owner_turn_'+index;
   const mid=await send('owner',text);
   await wait(()=>ev(`(()=>{const a=[...document.querySelectorAll('[data-msg-id]')],i=a.findIndex(e=>e.dataset.msgId===${JSON.stringify(mid)});return i>=0 && a.length>i+1 && a[i+1].dataset.msgId.startsWith('m-')})()`),65000);
   need(await ev(`![...document.querySelectorAll('[data-msg-id]')].at(-1).innerText.includes('本次未能核实结果')`),'FAILED_TURN');
 }
 await converse(`请为产品「${marker}」写一句简短的中文宣传语，保留完整产品名。`,1);
 await maintain('pause',1,'paused','1.0.0');
 const deniedPause='停用期间不应接收此消息';armed=true;expectSend={host:f.im,text:deniedPause,quote:null};
 out.pausedHTTP=await ev(`fetch('/api/conversations/'+${JSON.stringify(f.room)}+'/messages',{method:'POST',headers:{Authorization:'Bearer '+localStorage.getItem('cumora.auth.token'),'Content-Type':'application/json'},body:JSON.stringify({body:${JSON.stringify(deniedPause)}})}).then(r=>r.status)`);
 need(out.pausedHTTP===423,'PAUSE_WRITE');
 await maintain('resume',2,'running','1.0.0');
 await converse('上文的完整产品名是什么？只输出产品名。',2);
 await maintain('upgrade',3,'running','1.0.1');
 await converse('请汇总本周销售，按退款日扣除，列出销售额、退款额和净额。',3);
 await converse('再按区域拆开，按净额从高到低排序',4);
 await maintain('rollback',4,'running','1.0.0');
 out.stage='after_rollback';await click('#checkIM');await wait(()=>js("!document.querySelector('#peerChat').hidden && document.querySelector('#peerChat').hasAttribute('href')"),18000);
 await openAs('peer','A-peer','#peerChat');out.stage='ask';await send('peer','本周销售净额是多少？');
 const ask=await painted('owner','是否按退款日扣除');out.ask=ask;
 out.stage='quote';await send('owner','按退款日扣除',ask);
 out.stage='deliver';await painted('peer','净额 200 元');await painted('owner','回复给原提问人');
 out.stage='refresh_member';await reload('owner',11);await reload('peer',2);
 out.stage='departure';await command('Page.bringToFront');
 await visibleText('#departureFacts','A-sales');okDialog=true;
 await click('#retire');const status=await done(route+'/retire',69000);okDialog=false;
 out.retireHTTP=status;
 if(status!==200){
   out.pending=await js(`document.getElementById('departureState').innerText`);
   throw Error('RETIRE_INCOMPLETE');
 }
 await visibleText('#departureState','已离职');
 out.stage='refresh_admin';await command('Page.reload',{ignoreCache:true});
 await visibleText('#roster','A-sales');await click('#roster button');await visibleText('#departureState','已离职');
 out.checks=await js(`Array.from(document.querySelectorAll('#departureChecks li'),e=>e.innerText)`);
 need(out.checks.length===6&&out.checks.every(x=>x.includes('已核实')),'READBACK_CHECKS');
 need(await js(`['retire','retireCheck','imChat','peerChat'].every(k=>document.getElementById(k).hidden)`),'NOT_FENCED');
 out.stage='stale_tab';await front('owner');
 const authorized=`{Authorization:'Bearer '+localStorage.getItem('cumora.auth.token')}`;
 out.historyAfter=await ev(`fetch('/api/conversations/'+${JSON.stringify(f.room)}+'/messages?limit=100',{headers:${authorized}}).then(r=>r.ok?r.json():[]).then(rows=>rows.map(m=>({id:m.id,author:m.authorId,body:m.body,quote:m.quotedMessageId??null})))`);
 need(JSON.stringify(out.historyAfter)===JSON.stringify(out.chats.owner),'RETAINED_HISTORY');
 const denied='离职后的旧页面不应再提交';armed=true;expectSend={host:f.im,text:denied,quote:null};
 out.deniedStatus=await ev(`fetch('/api/conversations/'+${JSON.stringify(f.room)}+'/messages',{method:'POST',headers:{...${authorized},'Content-Type':'application/json'},body:JSON.stringify({body:${JSON.stringify(denied)}})}).then(r=>r.status)`);
 need(out.deniedStatus===410,'STALE_WRITE');
 need(out.sends===8&&out.dialogs===7&&JSON.stringify(out.posts)===JSON.stringify(writes),'WRITES');out.stage='done';
}catch(e){
 try{out.diagnostic=await js(`['status','imStatus','departureState','opsStatus'].map(k=>document.getElementById(k)?.textContent?.slice(0,120))`)}catch{}
 if(native)try{const r=await command('Runtime.evaluate',{expression:`[...document.querySelectorAll('[data-msg-id]')].map(m=>({id:m.dataset.msgId,text:m.innerText.slice(0,140),buttons:[...m.querySelectorAll('button')].map(x=>x.getAttribute('aria-label')).filter(Boolean)}))`,returnByValue:true},native);out.visible=r.result.value}catch{}
 out.error=/^[A-Z_]{2,70}$/.test(e.message)?e.message:'BROWSER_FAILED';process.exitCode=2}
finally{try{await command('Browser.close',{},null,2000)}catch{};await Promise.race([exited,sleep(2500)]);if(child.exitCode===null&&child.signalCode===null){child.kill();await Promise.race([exited,sleep(2000)])}await fs.rm(home,{recursive:true,force:true,maxRetries:8,retryDelay:160});console.log(JSON.stringify(out));}