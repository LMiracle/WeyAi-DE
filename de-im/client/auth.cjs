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
function register({ipcMain,shell,app},origin,clearNotifications){
  const flows=new Map()
  const call=async(op,body,session)=>{
    const response=await fetch(`${origin}/sso/${op}`,{method:'POST',redirect:'error',signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json',...(session?{Authorization:'Bearer '+session}:{})},body:JSON.stringify(body)})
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
    const key=sender.id,remote=new URL(origin).protocol==='https:'
    drop(key)
    const flow={nonce:randomBytes(32).toString('base64url'),expires:Date.now()+300000}
    flows.set(key,flow)
    try{
      if(remote)flow.listener=await require('./loopback.cjs').listen()
      if(flows.get(key)!==flow)throw Error('EXPIRED')
      const data=await call('start',remote?{client:'desktop',delivery:'loopback'}:{client:'desktop'})
      if(!id.test(data.nonce)||flows.get(key)!==flow)throw Error('INVALID_FLOW')
      flow.remote=data.nonce
      const url=authorize(data.url)
      if(remote)flow.listener.arm(new URL(url).searchParams.get('state'),async query=>{
        if(flows.get(key)!==flow||Date.now()>flow.expires)throw Error('EXPIRED')
        return call('complete',{nonce:flow.remote,query})
      })
      await shell.openExternal(url)
      return {nonce:flow.nonce}
    }catch(err){flow.listener?.close();if(flows.get(key)===flow)flows.delete(key);throw err}
  })
  handle('poll',async(sender,nonce)=>{
    const flow=flows.get(sender.id)
    if(!flow||flow.nonce!==nonce||Date.now()>flow.expires)throw Error('EXPIRED')
    const result=await call('poll',{nonce:flow.remote})
    if(result.pending===true)return {pending:true}
    if(!id.test(result.session)||flows.get(sender.id)!==flow)throw Error('INVALID_SESSION')
    drop(sender.id);return {session:result.session}
  })
  handle('logout',(sender,session)=>{
    if(!id.test(session))throw Error('INVALID_SESSION')
    drop(sender.id);clearNotifications();return call('logout',{},session)
  })
  app.on('web-contents-created',(_,wc)=>{
    const key=wc.id
    wc.once('destroyed',()=>drop(key))
    wc.on('will-navigate',(event,url)=>{if(!url.startsWith('app://weyai-im/'))event.preventDefault()})
    wc.on('will-attach-webview',event=>event.preventDefault())
    wc.setWindowOpenHandler(()=>({action:'deny'}))
  })
}
module.exports={register,authorize}
