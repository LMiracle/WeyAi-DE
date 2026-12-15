// Tail of the unchanged Windows browser preflight; this file is assembled in a disposable run.
function observe(method,p,session){
  if(method==='Network.responseReceived'){
    const u=new URL(p.response.url);
    if(u.origin===f.origin && [route+'/onboard',route].includes(u.pathname))
      raws.set(p.requestId,{url:u.pathname,session,status:p.response.status,onboard:lookup.get(p.requestId)===route+'/onboard'});
    if(canNavigate && u.origin===im && p.type==='Document')nav.nativeStatus=p.response.status;
    if(canNavigate && u.origin===im && u.pathname.startsWith('/api/'))(out.member_http??=[]).push([u.pathname,p.response.status]);
    if(f.member_cookie && canNavigate && u.origin===im && p.response.status>=200 && p.response.status<300){
      const key=p.requestId; nav.bodies??=new Map();nav.bodies.set(key,{session,kind:p.type,path:u.pathname,status:p.response.status});
    }
  }
  if(method==='Network.loadingFinished' && nav.bodies?.has(p.requestId)){
    const r=nav.bodies.get(p.requestId);nav.bodies.delete(p.requestId);
    if(['Document','Script','Stylesheet'].includes(r.kind) || r.path==='/api/auth/me' || r.path.endsWith('/messages')){
      command('Network.getResponseBody',{requestId:p.requestId},r.session).then(async data=>{
        if(['Document','Script','Stylesheet'].includes(r.kind)){
          const buf=Buffer.from(data.body,data.base64Encoded?'base64':'utf8');const {createHash}=await import('node:crypto');
          (out.native_assets??={})[r.path==='/'?'index.html':r.path.slice(1)]=createHash('sha256').update(buf).digest('hex');
        }else{const j=JSON.parse(data.body);if(r.path==='/api/auth/me')nav.me=j;
          else if(r.path==='/api/conversations/'+f.room+'/messages'){if(r.status===202)nav.accepted=j;else if(Array.isArray(j))nav.history=j;}}
      }).catch(()=>{});
    }
  }
  if(method==='Network.loadingFinished' && raws.has(p.requestId)){
    const {url,session:s,status,onboard}=raws.get(p.requestId);raws.delete(p.requestId);
    command('Network.getResponseBody',{requestId:p.requestId},s).then(r=>{
      const data=JSON.parse(r.body);
      if(onboard){out.onboard=data;out.onboard_status=status}
      else if(url===route && data.delivery)out.detail={activation:data.activation,installed:data.delivery.state,digest:data.digest};
    }).catch(()=>{});
  }
  if(method==='Network.requestWillBeSent' && canNavigate && p.type==='Document'){
    if(p.redirectResponse?.url===f.origin+out.chat_path){
      out.redirect_http=p.redirectResponse.status;
      out.redirect_location=Object.entries(p.redirectResponse.headers).find(([k])=>k.toLowerCase()==='location')?.[1];
    }
    if(p.request.url===im+'/')nav.nativeId=p.requestId;
  }
  if(method==='Network.loadingFailed' && canNavigate && nav.nativeId===p.requestId)
    nav.failure=/^net::ERR_[A-Z_]+$/.test(p.errorText)?p.errorText:'NAVIGATION_FAILURE';
  if(method==='Target.attachedToTarget'){
    const {sessionId,targetInfo}=p;
    const send=(name,arg={})=>command(name,arg,sessionId).catch(()=>{fatal='NAVIGATION_ATTACH'});
    if(targetInfo.type==='page' && targetInfo.openerId===adminTarget){
      navSid=sessionId;navTarget=targetInfo.targetId;
      // Send these together; awaiting enable before resume can deadlock Chromium.
      void Promise.all([send('Network.enable'),send('Page.enable'),
        send('Fetch.enable',{patterns:[{urlPattern:'*'}]}),send('Runtime.runIfWaitingForDebugger')]);
    }else if(p.waitingForDebugger)void send('Runtime.runIfWaitingForDebugger');
  }
}
async function cookieValue(){
  const {cookies}=await command('Network.getCookies',{urls:[f.origin+'/']});
  const matching=cookies.filter(c=>c.name.startsWith('weyde_tenant_'));
  need(matching.length===1 && matching[0].httpOnly && matching[0].sameSite==='Strict','ADMIN_COOKIE');
  return [matching[0].name,matching[0].value].join('=');
}
// BEGIN ACTIONS
  out.digest=digest;
  out.im_origin=im;
  const cookie=await cookieValue();
  await click('#reloadDelivery');
  await wait(()=>out.detail?.activation==='prepared' && out.detail.digest===digest);
  out.initial_link_hidden=await js(`${el('#imChat')}.hidden && !${el('#imChat')}.href`);
  need(out.initial_link_hidden,'PRE_HEARTBEAT_LINK');
  out.stage='onboard';okDialog=true;
  await click('#onboard');
  await wait(()=>out.onboard,53000);
  okDialog=false;
  if(out.onboard_status!==202){out.onboard_error=out.onboard?.error;throw Error('ONBOARD_HTTP')}
  need(out.onboard.digest===digest && ['start_requested','pending_reconcile'].includes(out.onboard.state),'ONBOARD_PAYLOAD');
  out.same_cookie=cookie===await cookieValue();
  need(out.same_cookie && out.dialogs===1 && JSON.stringify(out.posts)===JSON.stringify(writes),'BROWSER_WRITE_COUNTS');
  out.stage='live_gate';
  out.chat_path=route+'/chat/'+digest;
  await wait(()=>js(`!${el('#imChat')}.hidden && ${el('#imChat')}.getAttribute('href')===${JSON.stringify(out.chat_path)} && ${el('#imStatus')}.textContent.includes(${JSON.stringify(f.computer)})`),46000);
  out.online_device=f.computer;
  await wait(()=>out.detail?.installed==='config_installed' && out.detail.digest===digest);
  await visibleText('#installedTarget',digest);
  out.same_cookie=cookie===await cookieValue();
  need(out.same_cookie && out.dialogs===1 && JSON.stringify(out.posts)===JSON.stringify(writes),'BROWSER_WRITE_COUNTS');
  out.stage='official_entry';
  if(f.member_cookie){
    const val=await command('Network.setCookie',{name:'weyai_native_session',value:f.member_cookie,url:im+'/',httpOnly:true,sameSite:'Strict'});
    need(val.success!==false,'MEMBER_SESSION');
  }
  await command('Target.setAutoAttach',{autoAttach:true,flatten:true,waitForDebuggerOnStart:true},null);
  canNavigate=true;
  await click('#imChat');
  await wait(()=>out.redirect_http,18000);
  need(out.redirect_http===303 && out.redirect_location===im+'/','OFFICIAL_ENTRY_REDIRECT');
  out.stage='windows_native_navigation';
  await wait(()=>nav.failure||nav.nativeStatus,16000);
  out.native_navigation={http:nav.nativeStatus??null,failure:nav.failure??null,popup:!!navTarget};
  out.message_posts=0;
  if(!f.member_cookie){need(!nav.nativeStatus && nav.failure,'NATIVE_NAVIGATION_UNEXPECTED');throw Error('WINDOWS_NATIVE_ORIGIN_UNREACHABLE');}
  need(!nav.failure && nav.nativeStatus===200 && !!navSid,'NATIVE_NAVIGATION');
  const ev=async expression=>{const r=await command('Runtime.evaluate',{expression,returnByValue:true},navSid);return r.exceptionDetails?false:r.result.value};
  const nativeClick=async expression=>{const point=await wait(()=>ev(`(()=>{const e=${expression};if(!e||e.disabled)return false;e.scrollIntoView({block:'center'});const b=e.getBoundingClientRect(),x=b.x+b.width/2,y=b.y+b.height/2;return e.contains(document.elementFromPoint(x,y))?{x,y}:false})()`),12000);for(const type of ['mousePressed','mouseReleased'])await command('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1},navSid)};
  await command('Emulation.setDeviceMetricsOverride',{width:1496,height:1000,deviceScaleFactor:1,mobile:false},navSid);
  out.stage='native_member';await wait(()=>nav.me?.user?.id==='A-backup'&&nav.me.companies.some(x=>x.id==='A'&&x.role==='member'),18000);out.member_id=nav.me.user.id;
  const card=`Array.from(document.querySelectorAll('div.cursor-pointer.grid,button,[role=button],.cursor-pointer')).find(e=>[...e.querySelectorAll('*')].some(n=>n.childElementCount===0&&n.textContent.trim()==='Agent A-sales') && e.getBoundingClientRect().height<130)`;
  const editor=`document.querySelector('[aria-label="消息撰写框"],[aria-label="Message composer"]')`;
  out.stage='native_room_card';await nativeClick(card);out.stage='native_room_history';await wait(()=>Array.isArray(nav.history)&&nav.history.length===0);
  const question='请用一句话确认已收到租户岗位测试。',answer='已收到租户岗位测试。';
  await nativeClick(editor);await command('Input.insertText',{text:question},navSid);nav.armed=true;out.stage='native_send';
  await nativeClick(`Array.from(document.querySelectorAll('button')).find(e=>[e.title,e.getAttribute('aria-label'),e.textContent.trim()].some(k=>k==='Send'||k==='发送'))`);
  const mid=await wait(()=>nav.accepted?.id);need(/^m-[A-Za-z0-9_-]+$/.test(mid),'MESSAGE_ID');out.message_id=mid;
  out.stage='native_reply';const rid=await wait(()=>ev(`([...document.querySelectorAll('[data-msg-id]')].find(e=>e.dataset.msgId!==${JSON.stringify(mid)}&&e.innerText.includes(${JSON.stringify(question)})&&e.innerText.includes(${JSON.stringify(answer)})))?.dataset.msgId`),75000);
  need(/^m-[A-Za-z0-9_-]+$/.test(rid),'REPLY_ID');out.reply_id=rid;out.quote_visible=true;
  out.stage='member_readback';nav.history=null;await command('Page.reload',{ignoreCache:true},navSid);await wait(()=>ev(`!!(${card})`));
  if(!await ev(`!!document.querySelector('[data-msg-id="${rid}"]')`))await nativeClick(card);
  await wait(()=>nav.history?.some(x=>x.id===rid&&x.authorId==='A-sales'&&x.quotedMessageId===mid&&x.body===answer&&x.quoted?.body===question));
  need(out.message_posts===1&&out.same_cookie&&out.denied===0,'NATIVE_WRITE_COUNT');out.stage='done';
}catch(e){if(navSid){try{out.native_dom=(await command('Runtime.evaluate',{expression:`(()=>({cards:[...document.querySelectorAll('div.cursor-pointer.grid')].slice(0,10).map(e=>e.innerText.slice(0,100)),editor:!!document.querySelector('[contenteditable=true]'),page:document.title,hasEmployee:document.body.innerText.includes('A-sales'),matches:[...document.querySelectorAll('*')].filter(n=>!n.childElementCount&&n.textContent.includes('A-sales')).slice(0,4).map(n=>[n.textContent.trim().slice(0,80),n.parentElement.tagName,n.parentElement.className.toString().slice(0,120),n.parentElement.parentElement.className.toString().slice(0,120)]),width:innerWidth}))()`,returnByValue:true},navSid)).result.value}catch{}}
 out.error=/^[A-Z_]{3,60}$/.test(e.message)?e.message:'BROWSER_FAILURE';process.exitCode=2}
finally{
  try{await command('Browser.close',{},null,2000)}catch{}
  await Promise.race([exited,sleep(2500)]);
  if(child.exitCode===null&&child.signalCode===null){child.kill();await Promise.race([exited,sleep(3000)]);}
  out.chrome_exit=child.exitCode;out.chrome_signal=child.signalCode;
  try{await fs.rm(home,{recursive:true,force:true,maxRetries:8,retryDelay:160});out.profile_removed=true}catch{out.profile_removed=false;process.exitCode=2}
  console.log(JSON.stringify(out));
}
