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
const routeFor=emp=>`/api/tenants/${f.org}/employees/${emp}`;
const roles=['A-sales','A-finance'];
const writes=['/api/session',...roles.flatMap(e=>['','/freeze','/trial-prepare','/onboard'].map(k=>routeFor(e)+k))];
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
        const room=u.origin===f.im && out.stage==='private_hello'?f.direct:f.room,r='/api/conversations/'+room;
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
      const dm=u.origin===f.im && f.direct && u.pathname==='/api/conversations/'+f.direct+'/messages';
      if([f.im,f.peer].includes(u.origin)&&(dm||u.pathname==='/api/auth/me'||u.pathname==='/api/conversations/'+room+'/messages'))responses.set(p.requestId,{status:p.response.status,path:u.pathname,dm});
    }
    if(method==='Network.loadingFinished'&&view&&responses.has(p.requestId)){
      const r=responses.get(p.requestId);responses.delete(p.requestId);
      command('Network.getResponseBody',{requestId:p.requestId},m.sessionId).then(x=>{
        const j=JSON.parse(x.body);if(r.path.endsWith('/me'))view.me=j;else if(r.status===202)view.accepted=j;else if(Array.isArray(j))view[r.dm?'direct':'history']=j;
      }).catch(()=>{});
    }
    if(method==='Page.javascriptDialogOpening'){
      out.dialogs++;
      const accept=okDialog && out.dialogs<=4 && p.type==='confirm' && p.message.includes(f.profile.host);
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
 out.stage='workbench';await command('Page.navigate',{url:f.origin+'/#'+f.grant});await visibleText('#roster','A-sales');out.online=[];
 for(const emp of roles){
   const route=routeFor(emp), title=emp==='A-sales'?'销售':'财务';f.profile.host=emp+'-linux';
   out.stage='configure_'+emp;
   const index=await js(`Array.from(document.querySelectorAll('#roster button')).findIndex(b=>b.innerText.includes('${emp}'))`);
   need(index>=0,'MISSING_EMPLOYEE');await click(`#roster button:nth-of-type(${index+1})`);
   await visibleText('#heading',title+'数字员工');await click('#name');await js("document.querySelector('#name').select()");
   await command('Input.insertText',{text:title+'体验 '+f.nonce});await pick('#owner','A-backup');await pick('#host',f.profile.host);
   need(await js(`document.querySelectorAll('#picks input[name=groups]:checked').length===1&&document.querySelector('#picks input[name=groups]:checked').value==='${f.room}'`),'GROUP_BINDING');
   await click('#form button[type=submit]');need(await done(route)===200,'SAVE');await visibleText('#version','修订 2');
   await click('#freeze');need(await done(route+'/freeze')===200,'FREEZE');
   await wait(()=>js("!document.querySelector('#trialPrepare').hidden&&!document.querySelector('#trialPrepare').disabled"));
   out.stage='approve_'+emp;okDialog=true;await click('#trialPrepare');need(await done(route+'/trial-prepare',30000)===200,'APPROVE');
   out.stage='onboard_'+emp;await click('#onboard');need(await done(route+'/onboard',55000)===202,'ONBOARD');okDialog=false;
   await wait(()=>js(`!document.querySelector('#imChat').hidden && document.querySelector('#imChat').getAttribute('href')?.includes('/${emp}/chat/')`),44000);
   out.online.push(emp);
 }
 out.stage='member_entry';await command('Target.setAutoAttach',{autoAttach:true,flatten:true,waitForDebuggerOnStart:true},null);const ev=async expression=>{const r=await command('Runtime.evaluate',{expression,returnByValue:true},native);return r.exceptionDetails?false:r.result.value};
 const nclick=async expr=>{const pt=await wait(()=>ev(`(()=>{const e=${expr};if(!e||e.disabled)return false;e.scrollIntoView({block:'center'});let r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:false})()`),15000);for(const type of ['mousePressed','mouseReleased'])await command('Input.dispatchMouseEvent',{type,...pt,button:'left',clickCount:1},native)};
 const card=`Array.from(document.querySelectorAll('div.cursor-pointer.grid,button,[role=button],.cursor-pointer')).find(e=>[...e.querySelectorAll('*')].some(n=>n.childElementCount===0&&n.textContent.trim()==='销售与财务协作') && e.getBoundingClientRect().height<130)`;

 const composer=`document.querySelector('[aria-label="消息撰写框"],[aria-label="Message composer"]')`;
 const sendButton=`Array.from(document.querySelectorAll('button')).find(e=>[e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(k=>k==='Send'||k==='发送'))`;
 async function front(key){native=views[key].sid;await command('Page.bringToFront',{},native)}
 async function openAs(key,actor,link){
   out.stage='open_'+key;selected=key;await command('Page.bringToFront');await click(link);
   await wait(()=>views[key]?.me?.user?.id===actor&&views[key].me.companies.some(c=>c.id==='A'&&c.role==='member'),24000);
   await front(key);out[key]=actor;
   await command('Emulation.setDeviceMetricsOverride',{width:1496,height:1000,deviceScaleFactor:1,mobile:false},native);
   await nclick(card);await wait(()=>Array.isArray(views[key].history));await wait(()=>ev(`!!(${composer})`));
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
 await openAs('owner','A-backup','#imChat');
 if(f.direct){
   out.stage='private_hello';await front('owner');
   const contact=card.replace('销售与财务协作','Agent A-sales');
   await nclick(contact);await wait(()=>views.owner.direct?.length===0&&ev(`!!(${composer})`));
   const text='您好！',mid=await send('owner',text);
   need(out.ids.pop()===mid,'DM_ORIGIN');
   await wait(()=>ev(`(()=>{const rows=[...document.querySelectorAll('[data-msg-id]')];return rows.length===2&&rows[0].dataset.msgId===${JSON.stringify(mid)}&&rows[1].dataset.msgId.startsWith('m-')})()`),48000);
   views.owner.direct=null;
   await command('Page.reload',{ignoreCache:true},native);
   await wait(()=>ev(`!!(${contact})`));await nclick(contact);
   const dm=await wait(()=>views.owner.direct?.length===2&&views.owner.direct,18000);
   out.greeting=dm.map(m=>({id:m.id,author:m.authorId,body:m.body,quote:m.quotedMessageId??null}));
   const [q,a]=out.greeting;
   need(q.id===mid&&q.author==='A-backup'&&q.body===text&&!q.quote&&a.author==='A-sales'&&a.quote===mid&&a.body.trim()&&!a.body.includes('本次未能核实结果'),'DIRECT_REPLY');
   await wait(()=>ev(`(()=>{const el=document.querySelector('[data-msg-id="${a.id}"]');return el?.innerText.includes(${JSON.stringify(a.body)})&&el.innerText.includes(${JSON.stringify(text)})})()`));
   out.stage='return_group';views.owner.history=null;await nclick(card);
   await wait(()=>views.owner.history?.length===0 && ev(`!!(${composer}) && !document.querySelector('[data-msg-id="${mid}"]')`));
 }
 await openAs('peer','A-peer','#peerChat');
 async function ask(who,body,authors){
   out.stage='ask_'+out.ids.length;
   const mid=await send(who,body);
   if(!authors.length)return;
   await wait(()=>ev(`(()=>{const rows=[...document.querySelectorAll('[data-msg-id]')],at=rows.findIndex(n=>n.dataset.msgId===${JSON.stringify(mid)});return at>=0&&${JSON.stringify(authors)}.every(txt=>rows.slice(at+1).some(e=>e.innerText.includes(txt)&&e.innerText.includes(${JSON.stringify(body.slice(-9))})))})()`),66000);
 }
 const sales='本周销售额230元。',finance='本周退款额30元。';
 await ask('owner','@A-sales 请核算这周销售额。'+f.nonce.slice(-5),[sales]);
 await ask('peer','@A-finance 请核对本周退款额。',[finance]);
 await ask('owner','财务，帮我核对本周退款',[finance]);
 await ask('peer','销售和财务，请分别统计本周销售额和退款额。',[sales,finance]);
 await ask('owner','运营，请核对本周退款。',['这项工作需要销售还是财务处理？']);
 await ask('peer','这份表是财务做的',[]);
 await ask('owner','周末愉快',[]);
 await ask('peer','@A-backup 请复核本周退款额。',[]);
 await ask('owner','你们谁来核对本周退款？',['这项工作需要销售还是财务处理？']);
 out.stage='reload';await reload('owner',16);await reload('peer',16);
 need(out.sends===(f.direct?10:9)&&out.dialogs===4&&JSON.stringify(out.posts)===JSON.stringify(writes),'WRITES');out.stage='done';
}catch(e){
 if(!native)try{out.admin=await js(`['imStatus','version','status'].map(k=>[k,document.getElementById(k)?.textContent?.slice(0,120)])`)}catch{}
 if(native)try{const r=await command('Runtime.evaluate',{expression:`[...document.querySelectorAll('[data-msg-id]')].map(m=>({id:m.dataset.msgId,text:m.innerText.slice(0,140),buttons:[...m.querySelectorAll('button')].map(x=>x.getAttribute('aria-label')).filter(Boolean)}))`,returnByValue:true},native);out.visible=r.result.value}catch{}
 out.error=/^[A-Z_]{2,70}$/.test(e.message)?e.message:'BROWSER_FAILED';process.exitCode=2}
finally{try{await command('Browser.close',{},null,2000)}catch{};await Promise.race([exited,sleep(2500)]);if(child.exitCode===null&&child.signalCode===null){child.kill();await Promise.race([exited,sleep(2000)])}await fs.rm(home,{recursive:true,force:true,maxRetries:8,retryDelay:160});console.log(JSON.stringify(out));}