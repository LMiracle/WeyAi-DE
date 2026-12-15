// Real Chrome; only two ephemeral 127.0.0.1 origins; mutations are observed, never synthesized.
import fs from 'node:fs/promises';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {setTimeout as sleep} from 'node:timers/promises';
import {createHash} from 'node:crypto';
const input=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]();
const read=async()=>JSON.parse((await input.next()).value);
const f=await read();
const need=(v,c)=>{if(!v)throw Error(c)};
const emit=v=>console.log(JSON.stringify(v));
const next=async op=>{const r=await read();need(r.op===op,'OPERATOR_SEQUENCE');return r};
for(const origin of [f.origin,f.im])need(/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(origin),'LOOPBACK_ORIGIN');
const home=await fs.mkdtemp(path.join(f.temp,'chrome-'));
const child=spawn(f.chrome,['--headless=new','--remote-debugging-pipe','--no-first-run','--no-default-browser-check',
  '--disable-background-networking','--disable-component-update','--disable-sync','--disable-extensions',
  '--disable-breakpad','--disable-crash-reporter','--disable-gpu','--disable-quic',
  '--proxy-server=http://127.0.0.1:0',`--proxy-bypass-list=<-loopback>;${new URL(f.origin).host};${new URL(f.im).host}`,
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',`--user-data-dir=${home}`,'about:blank'],
  {stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const exited=new Promise(r=>{child.once('exit',r);child.once('error',()=>r(null))});
const out={stage:'chrome_launch',posts:[],http:{},denied:0,dialogs:0,member_writes:[],assets:{},quotes:[]};
const route=`/api/tenants/${f.org}/employees/${f.emp}`, room=`/api/conversations/${f.room}`;
const writes=['/api/session',route,route+'/freeze',route+'/onboard',route+'/replace-container'];
let n=0, admin, adminId, member, buffer='', fatal, confirmOnboard=false, replaceId=null, navigate=false, armed=null;
const pending=new Map(), req=new Map(), resp=new Map(), details=[];
const nav={};
const cd=(method,params={},sessionId=admin,timeout=10000)=>new Promise((ok,no)=>{
  const id=++n, t=setTimeout(()=>{pending.delete(id);no(Error('CDP_TIMEOUT'));},timeout);
  pending.set(id,{ok,no,t});child.stdio[3].write(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})})+'\0');
});
child.stdio[3].on('error',()=>{fatal='CHROME_PIPE'});
const observe=(method,p,sid)=>{
  if(method==='Target.attachedToTarget' && p.targetInfo.type==='page' && p.targetInfo.openerId===adminId){
    member=p.sessionId;const send=(m,a={})=>cd(m,a,member).catch(()=>{fatal='MEMBER_CHROME_ATTACH'});
    // A waiting popup can defer acknowledgements until resume; send together.
    void Promise.all([send('Page.enable'),send('Network.enable'),send('Fetch.enable',{patterns:[{urlPattern:'*'}]}),send('Runtime.runIfWaitingForDebugger')]);
  }else if(method==='Target.attachedToTarget'&&p.waitingForDebugger){void cd('Runtime.runIfWaitingForDebugger',{},p.sessionId).catch(()=>{});}
  if(method==='Page.javascriptDialogOpening'){
    out.dialogs++;
    const yes=p.type==='confirm'&&(confirmOnboard&&out.dialogs===1&&[f.profile.host,f.profile.name,f.profile.owner].every(x=>p.message.includes(x)) ||
      replaceId&&out.dialogs===2&&[f.profile.host,f.profile.name,replaceId].every(x=>p.message.includes(x)));
    void cd('Page.handleJavaScriptDialog',{accept:yes},sid).catch(()=>{fatal='CDP_DIALOG'});
  }
  if(method==='Fetch.requestPaused'){
    const q=p.request,u=new URL(q.url);let permit=false;
    if(u.origin===f.origin){
      permit=['GET','HEAD'].includes(q.method)&&(!u.pathname.startsWith(route+'/chat/')||navigate);
      if(q.method==='POST'&&u.pathname===writes[out.posts.length]){
        const approved=u.pathname!==route+'/replace-container'||q.postData===JSON.stringify({digest:out.digest,container_id:replaceId});
        if(approved){out.posts.push(u.pathname);permit=true;}
      }
    }
    if(navigate&&u.origin===f.im){
      permit=['GET','HEAD'].includes(q.method);
      if(q.method==='POST'){
        permit=['/api/auth/ws-ticket','/api/conversations/direct',room+'/read',room+'/typing'].includes(u.pathname);
        if(u.pathname===room+'/messages'&&armed){
          let body;try{body=JSON.parse(q.postData)}catch{}
          if(body?.body===armed&&!body.quotedMessageId){out.member_writes.push(armed);armed=null;permit=true;}
        }
      }
    }
    if(!permit)out.denied++;
    void cd(permit?'Fetch.continueRequest':'Fetch.failRequest',{requestId:p.requestId,...(permit?{}:{errorReason:'BlockedByClient'})},sid).catch(()=>{fatal='CDP_FETCH'});
  }
  const key=`${sid}/${p.requestId}`;
  if(method==='Network.requestWillBeSent'){
    req.set(key,p.request.method);
    if(p.type==='Document'&&p.redirectResponse?.url===f.origin+out.chat_path){
      out.redirect=[p.redirectResponse.status,Object.entries(p.redirectResponse.headers).find(([k])=>k.toLowerCase()==='location')?.[1]];
    }
  }
  if(method==='Network.responseReceived'){
    const u=new URL(p.response.url), verb=req.get(key), status=p.response.status;
    if(u.origin===f.origin&&verb==='POST')out.http[u.pathname]=status;
    if((u.origin===f.origin&&[route,route+'/onboard',route+'/replace-container'].includes(u.pathname)) ||
       (u.origin===f.im&&(['Document','Script','Stylesheet'].includes(p.type)||u.pathname==='/api/auth/me'||u.pathname===room+'/messages'))){
      resp.set(key,{u,verb,status,type:p.type});
    }
  }
  if(method==='Network.loadingFinished'&&resp.has(key)){
    const {u,verb,status,type}=resp.get(key);resp.delete(key);req.delete(key);
    void cd('Network.getResponseBody',{requestId:p.requestId},sid).then(r=>{
      if(u.origin===f.im&&['Document','Script','Stylesheet'].includes(type)){
        const b=Buffer.from(r.body,r.base64Encoded?'base64':'utf8');const sha=createHash('sha256').update(b).digest('hex');
        if(u.pathname!=='/'||sha===f.index_sha)out.assets[u.pathname]=sha;
        return;
      }
      const data=JSON.parse(r.body);
      if(u.origin===f.origin){
        if(u.pathname.endsWith('/onboard'))out.onboard={http:status,state:data.state,digest:data.digest,error:data.error};
        else if(u.pathname.endsWith('/replace-container'))out.replaced={http:status,state:data.state,digest:data.digest,old_id:data.old_id,container_id:data.container_id,error:data.error};
        else if(verb==='GET'&&status===200)details.push({activation:data.activation,digest:data.digest,docker:data.docker,installed:data.delivery?.state});
      }else if(u.pathname==='/api/auth/me'&&status===200){nav.me=data;}
      else if(u.pathname===room+'/messages'){
        if(verb==='POST')nav.accepted={status,id:data.id};
        else if(status===200&&Array.isArray(data))nav.history=data;
      }
    }).catch(()=>{});
  }
};
child.stdio[4].setEncoding('utf8').on('data',block=>{
  buffer+=block;let end;
  while((end=buffer.indexOf('\0'))>=0){
    let m;try{m=JSON.parse(buffer.slice(0,end))}catch{fatal='CDP_JSON'}
    buffer=buffer.slice(end+1);if(!m)continue;
    if(pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);clearTimeout(p.t);m.error?p.no(Error('CDP_ERROR')):p.ok(m.result)}
    else if(m.method){try{observe(m.method,m.params,m.sessionId)}catch{fatal='CDP_OBSERVER'}}
  }
});
const js=async(expression,sid=admin)=>{const r=await cd('Runtime.evaluate',{expression,returnByValue:true},sid);need(!r.exceptionDetails,'EVALUATE');return r.result.value};
async function wait(fn,ms=15000){const end=Date.now()+ms;while(Date.now()<end){if(fatal)throw Error(fatal);const v=await fn();if(v)return v;await sleep(100);}throw Error('DOM_OR_RECEIPT_TIMEOUT')}
const el=s=>`document.querySelector(${JSON.stringify(s)})`;
async function click(expression,sid=admin){
  const p=await wait(()=>js(`(()=>{const e=${expression};if(!e||e.disabled||e.closest('[hidden]'))return null;e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return r.width&&r.height&&e.contains(document.elementFromPoint(x,y))?{x,y}:null})()`,sid));
  for(const type of ['mousePressed','mouseReleased'])await cd('Input.dispatchMouseEvent',{type,...p,button:'left',clickCount:1},sid);
}
async function pick(sel,value){
  await wait(()=>js(`(()=>{const e=${el(sel)},v=${JSON.stringify(value)};return !e.disabled&&[...e.options].some(o=>o.value===v&&!o.disabled)})()`));
  need(await js(`(()=>{const e=${el(sel)},v=${JSON.stringify(value)};if(e.value!==v){e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));}return e.value===v})()`),'REGISTERED_OPTION');
}
const shown=(sel,text)=>wait(()=>js(`(${el(sel)}?.textContent??'').includes(${JSON.stringify(text)})`));
const card=`Array.from(document.querySelectorAll('div.cursor-pointer.grid,button,[role=button],.cursor-pointer')).find(e=>[...e.querySelectorAll('*')].some(n=>n.childElementCount===0&&n.textContent.trim()==='Agent A-sales')&&e.getBoundingClientRect().height<130)`;
const editor=`document.querySelector('[aria-label="消息撰写框"],[aria-label="Message composer"]')`;
const sendButton=`Array.from(document.querySelectorAll('button')).find(e=>[e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(k=>k==='Send'||k==='发送'))`;
const quoteView=(id,q,a)=>js(`([...document.querySelectorAll('[data-msg-id]')].find(e=>e.dataset.msgId!==${JSON.stringify(id)}&&e.innerText.includes(${JSON.stringify(q)})&&e.innerText.includes(${JSON.stringify(a)})))?.dataset.msgId`,member);
const official=()=>wait(()=>nav.me?.user?.id==='A-backup'&&nav.me.user.isAdmin!==true&&nav.me.companies.length===1&&nav.me.companies[0].id==='A'&&nav.me.companies[0].role==='member'&&out.assets['/']===f.index_sha&&Object.keys(out.assets).some(x=>x.endsWith('.js')));
async function turn(turn){
  const {question,answer}=await next('turn');const prior=out.quotes.slice();
  out.stage='member_send_'+turn;nav.accepted=null;
  await click(editor,member);await cd('Input.insertText',{text:question},member);armed=question;await click(sendButton,member);
  const {status,id}=await wait(()=>nav.accepted);need(status===202&&/^m-[A-Za-z0-9_-]+$/.test(id),'MEMBER_SEND_HTTP');
  out.stage='member_reply_'+turn;const reply=await wait(()=>quoteView(id,question,answer),75000);
  need(/^m-[A-Za-z0-9_-]+$/.test(reply),'QUOTE_ROW_ID');
  out.quotes.push({id,reply,question,answer,http:status});
  out.stage='member_readback_'+turn;nav.history=null;nav.me=null;
  await cd('Page.reload',{ignoreCache:true},member);await official();
  if(!await js(`!!(${editor})`,member))await click(card,member);
  for(const x of [...prior,out.quotes.at(-1)]){
    await wait(()=>nav.history?.some(m=>m.id===x.id&&m.conversationId===f.room&&m.authorId==='A-backup'&&m.body===x.question));
    await wait(()=>nav.history?.some(m=>m.id===x.reply&&m.conversationId===f.room&&m.authorId==='A-sales'&&m.quotedMessageId===x.id&&m.body===x.answer&&m.quoted?.body===x.question));
    need(await wait(()=>quoteView(x.id,x.question,x.answer))===x.reply,'MEMBER_PAINT_RELOAD');
  }
  emit({event:'turn',turn,quotes:out.quotes});
}
try{
  out.chrome=(await cd('Browser.getVersion',{},null,18000)).product;
  adminId=(await cd('Target.createTarget',{url:'about:blank'},null)).targetId;
  admin=(await cd('Target.attachToTarget',{targetId:adminId,flatten:true},null)).sessionId;
  for(const domain of ['Page','Runtime','Network','Fetch'])await cd(domain+'.enable',domain==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
  out.stage='draft';await cd('Page.navigate',{url:f.origin+'/#'+f.grant});delete f.grant;
  await shown('#actor',f.actor);await pick('#org',f.org);await shown('#scope',f.workspace);await click(el('#new'));
  for(const [k,v] of Object.entries({emp:f.emp,name:f.profile.name,soul:f.profile.soul})){
    await click(el('#'+k));await cd('Input.insertText',{text:v});
  }
  for(const k of ['owner','host'])await pick('#'+k,f.profile[k]);
  out.host_option=await js(`${el('#host')}.selectedOptions[0].textContent`);
  await click(el('#form button[type=submit]'));need(await wait(()=>out.http[route])===200,'SAVE_HTTP');await shown('#version','修订 1');
  await cd('Page.reload',{ignoreCache:true});await shown('#roster button',' · '+f.emp);await click(el('#roster button'));await shown('#version','修订 1');
  need(await js(`${el('#host')}.value`)===f.profile.host,'HOST_PERSISTENCE');
  out.stage='freeze';await click(el('#freeze'));need(await wait(()=>out.http[route+'/freeze'])===200,'FREEZE_HTTP');
  out.digest=await wait(async()=> (await js(`${el('#pin')}.textContent`)).match(/[a-f0-9]{64}/)?.[0]);
  need(await js(`${el('#onboard')}.disabled&&${el('#imChat')}.hidden`),'PRE_AUTH_UI');emit({event:'frozen',digest:out.digest,host_option:out.host_option});
  out.stage='authorized';await next('authorized');await click(el('#reloadDelivery'));
  await wait(()=>details.at(-1)?.activation==='prepared'&&details.at(-1)?.docker?.mode==='docker',25000);
  need(await js(`${el('#imChat')}.hidden&&!${el('#imChat')}.href`),'PRE_HEARTBEAT_LINK');
  out.stage='onboard';confirmOnboard=true;await click(el('#onboard'));await wait(()=>out.onboard,52000);confirmOnboard=false;
  need(out.onboard.http===202&&out.onboard.digest===out.digest&&out.onboard.state==='start_requested'&&out.dialogs===1,'ONBOARD_RECEIPT');
  out.chat_path=route+'/chat/'+out.digest;
  out.stage='online';
  await wait(()=>js(`!${el('#imChat')}.hidden && ${el('#imChat')}.getAttribute('href')===${JSON.stringify(out.chat_path)}`),52000);
  await wait(()=>details.at(-1)?.installed==='config_installed'&&details.at(-1)?.docker?.container_id,25000);
  await shown('#installedTarget',out.digest);
  emit({event:'online',detail:details.at(-1),onboard:out.onboard});
  out.stage='native_entry';await next('native');
  await cd('Network.setCookie',{name:'weyai_native_session',value:f.member_cookie,url:f.im+'/',httpOnly:true,sameSite:'Strict'});delete f.member_cookie;
  await cd('Target.setAutoAttach',{autoAttach:true,flatten:true,waitForDebuggerOnStart:true},null);
  navigate=true;await click(el('#imChat'));await wait(()=>out.redirect&&member,18000);need(JSON.stringify(out.redirect)===JSON.stringify([303,f.im+'/']),'NATIVE_REDIRECT');
  await cd('Emulation.setDeviceMetricsOverride',{width:1496,height:1000,deviceScaleFactor:1,mobile:false},member);await official();
  out.member='A-backup';out.stage='member_room';await click(card,member);await wait(()=>Array.isArray(nav.history)&&nav.history.length===0);
  emit({event:'member_ready',assets:out.assets,member:out.member});
  await turn(1);
  out.stage='replace';const old=await next('replace');replaceId=old.id;
  await cd('Page.bringToFront',{},admin);await click(el('#reloadDelivery'));
  await shown('#dockerFacts',replaceId);await click(el('#replaceContainer'));await wait(()=>out.replaced,52000);
  const r=out.replaced;
  need(r.http>=200&&r.http<300&&r.digest===out.digest&&r.old_id===replaceId&&r.state==='start_requested'&&
    /^[a-f0-9]{64}$/.test(r.container_id)&&r.container_id!==replaceId&&out.dialogs===2,'REPLACE_RECEIPT');
  await shown('#dockerFacts',r.container_id);
  await wait(()=>details.at(-1)?.docker?.container_id===r.container_id);
  need(await js(`${el('#imChat')}.hidden`),'REPLACEMENT_RECHECK_REQUIRED');
  emit({event:'replaced',detail:details.at(-1),receipt:r});
  await next('check');out.stage='replacement_online';await click(el('#checkIM'));
  await wait(()=>js(`!${el('#imChat')}.hidden&&${el('#imChat')}.getAttribute('href')===${JSON.stringify(out.chat_path)}`),25000);
  emit({event:'replacement_online'});
  await cd('Page.bringToFront',{},member);
  await turn(2);
  need(out.member_writes.length===2&&JSON.stringify(out.posts)===JSON.stringify(writes),'WRITE_COUNTS');out.stage='done';
}catch(e){out.error=/^[A-Z_0-9]{3,70}$/.test(e.message)?e.message:'BROWSER_FAILURE';process.exitCode=2;}
finally{
  try{await cd('Browser.close',{},null,2000)}catch{}
  await Promise.race([exited,sleep(2500)]);
  if(child.exitCode===null&&child.signalCode===null){child.kill();await Promise.race([exited,sleep(3000)]);}
  try{await fs.rm(home,{recursive:true,force:true,maxRetries:8,retryDelay:160});out.profile_removed=true}catch{out.profile_removed=false;process.exitCode=2}
  emit({event:'result',...out});process.stdin.destroy();
}
