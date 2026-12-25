// Bundled into the Cumora main process, never into the renderer.
import {createServer} from 'node:http'
import {employees} from './employee-host.mjs'
import {createHash,randomUUID} from 'node:crypto'
import {createClientApi} from '@weyai/account'
import {LoginFlow,buildAuthorizeUrl} from 'wey:account/src/loginFlow.ts'
import {knowledgeAccess,DEFAULT_KNOWLEDGE_BASE_URL} from 'wey:account/src/knowledge.ts'
import {knowledgeModels} from 'wey:account/src/knowledge-models.ts'
import {KnowledgeService} from 'wey:knowledge/src/service.ts'
const issuer='https://api.weytoken.com',clientId='weyai-desktop',limit=32*1024*1024
const fail=error=>({ok:false,error})
const matches=(subject,org,user)=>[org,user].every(n=>Number.isSafeInteger(n)&&n>0)&&createHash('sha256').update(`wey:${org}:${user}`).digest('hex')===subject
function browser(open,signal){
 return new Promise((resolve,reject)=>{
  const flow=new LoginFlow(),start=flow.begin('organization')
  let redirectUri,finished=false
  const finish=result=>{
   if(finished)return
   finished=true;clearTimeout(timer);signal.removeEventListener('abort',stop);server.close();flow.cancel()
   result?resolve({...result,redirectUri}):reject(Error('authorization'))
  }
  const stop=()=>finish(null),timer=setTimeout(stop,180000)
  const server=createServer({requestTimeout:8000,headersTimeout:5000},(req,res)=>{
   res.setHeader('Cache-Control','no-store');res.setHeader('Connection','close');res.setHeader('Content-Type','text/plain; charset=utf-8')
   if(req.method!=='GET'||!redirectUri||req.headers.host!==new URL(redirectUri).host||!req.url.startsWith('/weyai/auth/callback?'))return res.writeHead(404).end()
   const q=new URL(req.url,redirectUri).searchParams
   if(q.getAll('state').length!==1||q.get('state')!==start.state||q.getAll('code').length>1)return res.writeHead(400).end()
   const result=flow.consume(Object.fromEntries(q))
   res.end(result.kind==='code'?'已收到授权，请返回微元查看结果。':'授权已取消。')
   finish(result.kind==='code'?{code:result.code,codeVerifier:result.codeVerifier}:null)
  })
  server.on('error',stop);signal.addEventListener('abort',stop,{once:true})
  server.listen(0,'127.0.0.1',()=>{
   if(signal.aborted||finished)return stop()
   redirectUri=`http://127.0.0.1:${server.address().port}/weyai/auth/callback`
   Promise.resolve().then(()=>open(buildAuthorizeUrl(issuer,{...start,clientId,redirectUri,scopeHint:'organization',deviceName:'WeyAi IM'}))).catch(stop)
  })
 })
}
export function createSeat({subject,check,open,send=globalThis.fetch,deviceId}){
 const safe=(url,init)=>send(url,{...init,redirect:'error',credentials:'omit',cache:'no-store'})
 const api=createClientApi({baseUrl:issuer,clientId,fetch:safe})
 const controller=new AbortController(),prefs=new Map()
 let account,grant,busy,renewing
 const service=new KnowledgeService({account:()=>account,wiki:true})
 function reset(){
  const old=grant;grant=account=undefined;service.reset();prefs.clear()
  if(old)void api.logout(old.access_token).catch(()=>{})
 }
 function close(){controller.abort();reset()}
 async function valid(){return !controller.signal.aborted&&await check()&&!controller.signal.aborted}
 async function bind(tokens){
  if(controller.signal.aborted){void api.logout(tokens.access_token).catch(()=>{});return fail('session')}
  grant=tokens
  if(tokens.scope!=='organization'||!matches(subject,tokens.org_id,tokens.user_id)){reset();return fail('identity')}
  const data=await api.bootstrap(tokens.access_token)
  if(!await valid()||grant!==tokens){reset();return fail('session')}
  if(data.scope!=='organization'||!matches(subject,data.org?.id,data.user.id)||data.pending_wipes?.length){reset();return fail('identity')}
  const key=data.key
  if(key?.status!=='enabled'||!key.key){reset();return fail('key')}
  const who={scope:'organization',userId:data.user.id,orgId:data.org.id,userName:data.user.display_name||data.user.username,organization:data.org.name}
  const access={key:key.key,keyStatus:key.status,preferenceKey:subject,scope:randomUUID(),relayBaseUrl:data.relay.base_url}
  const kb=knowledgeAccess({baseUrl:DEFAULT_KNOWLEDGE_BASE_URL},who,access,issuer,key.group,safe)
  const storage={readRecord:async k=>prefs.get(k),modifyRecord:async(k,fn)=>{const old=prefs.get(k),next=await fn(old);if(grant!==tokens||prefs.get(k)!==old)throw Error('modelBindingChanged');prefs.set(k,next)}}
  account={identity:()=>who,knowledge:()=>kb,knowledgeModels:edit=>{
   if(new URL(access.relayBaseUrl).origin!==issuer)throw Error('modelCatalogUnavailable')
   return knowledgeModels(storage,()=>({access:grant===tokens?access:undefined,group:key.group,current:data.default_model||null}),edit)
  }}
  const session=service.session()
  try{await service.verify(session,service.client(session))}catch(e){reset();return fail(e.kind==='identity'?'identity':'knowledge')}
  return service.view()
 }
 async function login(){
  if(busy||renewing||account)return fail('busy')
  busy=true
  try{
   if(!await valid())return fail('session')
   const params=await browser(open,controller.signal)
   if(!await valid())return fail('session')
   return await bind(await api.exchangeCode({...params,device:{id:deviceId,name:'WeyAi IM',platform:process.platform,app_version:'2.0.0-alpha.1'}}))
  }catch(e){reset();return fail(e.message==='authorization'?'authorization':'exchange')}finally{busy=false}
 }
 async function request({route,input,bytes,name,auto}){
  if(!await valid()){close();return fail('session')}
  if(route==='login')return login()
  if(route==='disconnect'){close();return {status:'signed_out'}}
  if(busy)return fail('busy')
  if(grant&&grant.access_expires_at<=Date.now()/1000+60){
   renewing??=api.refresh(grant.refresh_token).then(bind).catch(()=>{reset();return fail('session')}).finally(()=>{renewing=null})
   await renewing
  }
  if(route==='/weyai/knowledge/state')return service.view()
  if(!account)return fail('session')
  if(route==='/weyai/knowledge/employees'){
   const owner=account
   return employees(input,service,owner.knowledge(),async()=>await valid()&&account===owner,controller.signal)
  }
  if(route==='/weyai/knowledge/op')return service.handle(input)
  const u=new URL(route,'https://local.invalid'),q=u.searchParams,id=q.get('library')
  if(u.pathname==='/weyai/knowledge/upload'&&bytes instanceof Uint8Array&&bytes.length<=limit){
   return service.upload(id,q.get('folder'),{name,size:bytes.length,async *open(){yield bytes}},auto==='preference'?'preference':auto==='1')
  }
  if(u.pathname==='/weyai/knowledge/download'){
   const result=await service.download(id,q.get('document'));if(!result.ok)return result
   const {size,body}=result.data
   if(size>limit){await body.cancel();return fail('tooLarge')}
   const out=new Uint8Array(size);let n=0
   for await(const chunk of body){out.set(chunk,n);n+=chunk.length}
   return n===size&&account&&await valid()?{bytes:out}:fail('failed')
  }
  return fail('forbidden')
 }
 return {request,login,close}
}
