// Adapter to the pinned WeyAi 3 Host. No desktop login or API key in the memory process.
import { apply } from '/opt/weyai-memory/index.mjs'
import { randomUUID } from 'node:crypto'
import { Readable } from 'node:stream'
import { resolve } from 'node:path'
process.umask(0o077)
process.stdin.setEncoding('utf8')
let raw = ''
for await (const chunk of process.stdin) raw += chunk.toString('utf8')
const {tenant, employee, owner, room, sessionId, endpoint, authorizedModel, nonce, question, answer, mid, stamp} = JSON.parse(raw)
const identity = {scope:'organization', orgId:tenant, userId:JSON.stringify([employee,owner,room])}
const listeners = new Map(), cleanup = []
let keywordOnly = false, llmError = false
const routes=new Map()
const vectorModel=authorizedModel?'kinfra-text-embedding-4b':'bge-m3:latest'
async function relay(path,body,signal){
  const res=await fetch(endpoint+path,{method:'POST',redirect:'error',headers:{'Content-Type':'application/json',Authorization:'Bearer '+nonce},body,
    signal:AbortSignal.any([AbortSignal.timeout(30000),...(signal?[signal]:[])])})
  if(!res.ok)throw Error('MODEL_HTTP_'+res.status)
  return res
}
const account = {
  identity: () => identity, subscribe: () => () => {}, completionModels: () => authorizedModel?[authorizedModel]:[],
  async complete({model,messages,signal,temperature,maxTokens}){
    if(!authorizedModel||model!==authorizedModel)throw Error('MODEL_SCOPE')
    try {
      const res=await relay('/chat/completions',JSON.stringify({model,messages,temperature,max_tokens:maxTokens}),signal)
      const data=await res.json(),content=data.choices?.[0]?.message?.content
      if(!content)throw Error('NO_CONTENT')
      return {model,content,usage:data.usage}
    }catch(e){llmError=true;throw e}
  },
  async relayRequest({path,body,signal}) {
    if (path !== '/embeddings' || !/^http:\/\/(host\.docker\.internal|127\.0\.0\.1):[0-9]{1,5}$/.test(endpoint)) throw Error('LOCAL_ONLY')
    try {
      const res = authorizedModel?await relay(path,body,signal):await fetch(endpoint+'/v1/embeddings', {method:'POST',redirect:'error',headers:{'Content-Type':'application/json'},body,
        signal:AbortSignal.any([AbortSignal.timeout(4000),...(signal?[signal]:[])])})
      if (!res.ok) throw Error('EMBEDDING')
      return {status:res.status,body:res.body}
    } catch(e) { keywordOnly=true; throw e }
  }
}
const ctx = {
  get:key=>key==='weyaiAccount'?account:undefined, weyaiAccount:account,
  logger:{warn(...args){if(String(args[1]).includes('not running'))throw Error('MEMORY_INIT')},info(){}},
  effect(run){const stop=run();if(stop)cleanup.push(stop)},
  on(key,fn){listeners.set(key,fn);return ()=>listeners.delete(key)},
  webServer:{register(route){routes.set(route.path,route);return ()=>routes.delete(route.path)}},
  inject(deps,run){if(deps.every(k=>k==='weyaiAccount'||k==='webServer'))run(ctx)}
}
apply(ctx,{dir:resolve('.'),embeddingModel:vectorModel})
if(authorizedModel){
  const req=Readable.from([Buffer.from(JSON.stringify({enabled:true,model:authorizedModel,learning:true}))]);req.method='POST'
  let status,view
  await routes.get('/weyai/memory/settings').handler(req,{writeHead(code){status=code;return this},end(data){view=JSON.parse(data)}})
  if(status!==200||!view.settings.learning||view.settings.model!==authorizedModel||view.error)throw Error('MEMORY_SETTINGS')
}
const session={id:sessionId,header:{cwd:'/workspace'}}
const user={id:mid,role:'user',source:{kind:'user'},content:[{type:'text',text:question}]}
const messages=[user]
let notice=''
try {
  if(answer===undefined){
    const result=await listeners.get('agent/pre-step')({agent:{id:sessionId,session},messages,turn:1,step:1,signal:new AbortController().signal},async()=>({kind:'enter',messages}))
    notice=result.messages.filter(m=>m.source?.kind==='weyai-memory').map(m=>m.content[0].text).join('\n')
      .replace(/^\s*→ call `memos_get.*$/gm,'').replace(/Available follow-up tools:[\s\S]*?\[END UNTRUSTED DATA\]/,'[END UNTRUSTED DATA]')
  } else {
    // Wait for local initialization without issuing a second recall.
    if(!authorizedModel){
      let status,view
      await routes.get('/weyai/memory/state').handler({method:'GET'},{writeHead(code){status=code;return this},end(data){view=JSON.parse(data)}})
      if(status!==200||view.error||!view.settings.enabled)throw Error('MEMORY_INIT')
    }
    if(!Number.isSafeInteger(stamp))throw Error('MEMORY_STAMP')
    let seq=0
    const emit=(type,data)=>listeners.get('session/event')(session,{type,data,time:stamp,seq:++seq})
    emit('turn/start',{turn:1});emit('user/message',user)
    emit('assistant/message',{turn:1,message:{id:randomUUID(),content:[{type:'text',text:answer}]}})
    emit('turn/end',{turn:1,reason:'done'})
  }
} finally {for(const stop of cleanup.reverse()) await stop()}
process.stdout.write(JSON.stringify({notice,keywordOnly,llmError,vectorModel,learning:!!authorizedModel}))
