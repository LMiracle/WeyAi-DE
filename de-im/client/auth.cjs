// Only main holds the SSO poll nonce. No openExternal(url) API for the page.
const {randomBytes}=require('node:crypto')
const id=/^[\w-]{43}$/
function authorize(raw){
  const u=new URL(raw), q=u.searchParams
  const rules={client_id:'weyai-im-desktop',scope_hint:'organization',code_challenge_method:'S256',device_name:'DE-IM desktop',redirect_uri:'http://127.0.0.1:18672/sso/desktop'}
  if(u.origin!=='https://api.weytoken.com'||u.pathname!=='/client/authorize'||u.username||u.password||u.hash||q.size!==7||
    !Object.entries(rules).every(([k,v])=>q.get(k)===v)||!id.test(q.get('state')||'')||!id.test(q.get('code_challenge')||''))throw Error('INVALID_AUTH_URL')
  return u.href
}
function register({ipcMain,shell,app,net},endpoint,clearNotifications){
  const current=()=>typeof endpoint==='function'?endpoint():endpoint
  const send=typeof endpoint==='function'?net.fetch.bind(net):fetch
  const flows=new Map(),members=new Map()
  if(typeof endpoint==='function')endpoint.canChange=()=>!flows.size&&!members.size
  function clearSeat(key){members.get(key)?.seat?.close();members.delete(key)}
  function device(){
    const fs=require('node:fs'),file=require('node:path').join(app.getPath('userData'),'kb-device-id')
    if(!fs.existsSync(file))fs.writeFileSync(file,require('node:crypto').randomUUID(),{flag:'wx',mode:0o600})
    const value=fs.readFileSync(file,'utf8')
    if(!/^[a-f0-9-]{36}$/.test(value))throw Error('DEVICE')
    return value
  }
  const call=async(op,body,session)=>{
    const response=await send(`${current()}/sso/${op}`,{method:'POST',redirect:'error',signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json',...(session?{Authorization:'Bearer '+session}:{})},body:JSON.stringify(body)})
    const data=await response.json()
    if(!response.ok)throw Error(['EXPIRED','NOT_BOUND','DENIED','EXCHANGE_FAILED','IM_UNAVAILABLE','BUSY'].includes(data.error)?data.error:'SSO_UNAVAILABLE')
    return data
  }
  const handle=(name,fn)=>ipcMain.handle('de:'+name,async(event,arg)=>{
    if(event.senderFrame!==event.sender.mainFrame||event.senderFrame.url.split('#')[0]!=='app://weyai-im/index.html'||event.senderFrame.url.includes('#notifications'))throw Error('INVALID_SOURCE')
    return fn(event.sender,arg)
  })
  function drop(key){const f=flows.get(key);flows.delete(key);f?.listener?.close()}
  handle('cancel',sender=>drop(sender.id))
  handle('start',async sender=>{
    const origin=current()
    const key=sender.id,remote=new URL(origin).protocol==='https:'
    drop(key);clearSeat(key)
    const flow={origin,nonce:randomBytes(32).toString('base64url'),expires:Date.now()+300000}
    flows.set(key,flow)
    try{
      if(remote)flow.listener=await require('./loopback.cjs').listen()
      if(flows.get(key)!==flow)throw Error('EXPIRED')
      const data=await call('start',remote?{client:'desktop',delivery:'loopback'}:{client:'desktop'})
      if(flow.origin!==current()||!id.test(data.nonce)||flows.get(key)!==flow)throw Error('INVALID_FLOW')
      flow.remote=data.nonce
      const url=authorize(data.url)
      if(remote)flow.listener.arm(new URL(url).searchParams.get('state'),async query=>{
        if(flow.origin!==current()||flows.get(key)!==flow||Date.now()>flow.expires)throw Error('EXPIRED')
        return call('complete',{nonce:flow.remote,query})
      })
      await shell.openExternal(url)
      return {nonce:flow.nonce}
    }catch(err){flow.listener?.close();if(flows.get(key)===flow)flows.delete(key);throw err}
  })
  handle('poll',async(sender,nonce)=>{
    const flow=flows.get(sender.id)
    if(!flow||flow.origin!==current()||flow.nonce!==nonce||Date.now()>flow.expires)throw Error('EXPIRED')
    const result=await call('poll',{nonce:flow.remote})
    if(result.pending===true)return {pending:true}
    if(flow.origin!==current()||!id.test(result.session)||flows.get(sender.id)!==flow)throw Error('INVALID_SESSION')
    drop(sender.id);clearSeat(sender.id)
    members.set(sender.id,{origin:flow.origin,session:result.session,subject:result.memberBinding})
    return {session:result.session}
  })
  handle('knowledge',async(sender,arg)=>{
    const member=members.get(sender.id)
    if(!member||member.origin!==current()||member.session!==arg?.session)return {error:'session'}
    if(!/^[0-9a-f]{64}$/.test(member.subject||''))return {error:'binding'}
    const check=async()=>{
      const res=await send(member.origin+'/api/auth/me',{headers:{Authorization:'Bearer '+member.session},signal:AbortSignal.timeout(12000),credentials:'omit',redirect:'error',cache:'no-store'})
      if(res.status===401||res.status===403)clearSeat(sender.id)
      if(!res.ok)throw Error('IM')
      const me=await res.json()
      return members.get(sender.id)===member&&me.activeCompanyId===arg.company&&!!me.user?.id
    }
    try{
      if(!member.seat){
        member.company=arg.company
        member.seat=require('./knowledge.cjs').createSeat({subject:member.subject,check,deviceId:device(),open:url=>shell.openExternal(url)})
      }
      if(member.company!==arg.company)return {error:'session'}
      const value=await member.seat.request(arg)
      if(members.get(sender.id)!==member)return {error:'session'}
      if(arg.route==='disconnect')member.seat=null
      return value
    }catch{return {ok:false,error:'failed'}}
  })
  handle('logout',(sender,session)=>{
    if(typeof endpoint==='function'&&members.get(sender.id)?.origin!==current())throw Error('INVALID_SESSION')
    clearSeat(sender.id)
    if(!id.test(session))throw Error('INVALID_SESSION')
    drop(sender.id);clearNotifications();return call('logout',{},session)
  })
  app.on('web-contents-created',(_,wc)=>{
    const key=wc.id
    wc.once('destroyed',()=>{drop(key);clearSeat(key)})
    wc.on('did-start-navigation',(_,url,inPlace,main)=>{if(main&&!inPlace){drop(key);clearSeat(key)}})
    wc.on('will-navigate',(event,url)=>{if(!url.startsWith('app://weyai-im/'))event.preventDefault()})
    wc.on('will-attach-webview',event=>event.preventDefault())
    wc.setWindowOpenHandler(()=>({action:'deny'}))
  })
}
module.exports={register,authorize}
