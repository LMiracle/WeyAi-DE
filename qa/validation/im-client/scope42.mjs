import assert from 'node:assert/strict'
import {createHash,createHmac} from 'node:crypto'
import {setTimeout as sleep} from 'node:timers/promises'
import WebSocket from 'ws'
const base='http://127.0.0.1:'
for(let i=0;i<150;i++){
  if(await fetch(base+'8080/health').then(r=>r.ok,()=>false))break
  await sleep(200)
}
const hash=x=>createHash('sha256').update(x).digest('hex')
function auth(id,rev='r1',op='api',age=0){
  const msg=`${hash(id)}.${rev}.${Math.floor(Date.now()/1000)-age}`
  return 'Bearer '+msg+'.'+createHmac('sha256',process.env.DE_IM_SIGNING_KEY).update(msg+'.'+op).digest('hex')
}
async function call(path,id='alice',body,status=200,token=auth(id),port=8090){
  const res=await fetch(base+port+path,{headers:{authorization:token,'content-type':'application/json'},method:body===undefined?'GET':'POST',body:JSON.stringify(body),signal:AbortSignal.timeout(15000)})
  assert.equal(res.status,status,path+' '+id+' '+res.status)
  return res.json()
}
const admin=(path,body)=>call('/'+path,'',body,200,'Bearer '+process.env.DE_INTERNAL_TOKEN,8080)
const member=id=>({id,name:id,active:true,department:id==='bob'?'销售部':'部门',weySubject:hash(id),weyRevision:'r1'})
const a={tenant:'A',name:'甲',members:['alice','bob','carol','outside'].map(member)}
const {group}=await admin('sync',a)
await admin('sync',{tenant:'B',name:'乙',members:[member('other')]})
const me='/api/auth/me',rooms='/api/conversations', ticket='/api/auth/ws-ticket'
assert.equal((await call(me)).activeCompanyId,'A')
assert.equal((await fetch(base+'8090'+me,{headers:{'authorization':auth('alice'),'x-company-id':'B'}})).status,403)
for(const token of ['Bearer invalid',auth('alice','r1','me'),auth('alice','r1','api',100),auth('alice','stale'),auth('ghost')])await call(me,'alice',undefined,401,token)
for(const path of ['/api/agents','/api/peek/agent-chats','/api/auth/login','/api/uploads','/runtime/test','/api/conversations?tenant=B'])await call(path,'alice',undefined,404)
const enroll=(employee,owner)=>admin('enroll',{tenant:'A',employee,owner,name:employee,role:'tester'})
const {direct,token}=await enroll('agentA','alice')
await enroll('agentB','bob')
const scope=(rules,revision)=>admin('serviceScope',{tenant:'A',employee:'agentA',rules,revision})
const rules={all:false,departments:['销售部'],members:['carol'],groups:[]}
const options=await admin('serviceScope',{tenant:'A',employee:'agentA'})
assert.equal(options.revision,0);assert(options.groups.some(x=>x.id===group))
const access=async who=>(await call('/api/participants',who)).find(p=>p.id==='agentA')?.serviceAccess
await admin('employeePresence',{tenant:'A',items:[{id:'agentA',state:'paused'}]})
assert.equal((await call('/api/participants','bob')).find(p=>p.id==='agentA').runtimeState,'paused')
await admin('employeePresence',{tenant:'A',items:[{id:'agentA',state:'running'}]})
assert.equal((await call('/api/participants','bob')).find(p=>p.id==='agentA').runtimeState,'running')
assert.equal(await access('alice'),'direct');assert.equal(await access('bob'),'group')
await scope(rules,0)
assert.equal(await access('outside'),'none');assert.equal(await access('bob'),'direct');assert.equal(await access('carol'),'direct')
assert.equal(await access('alice'),'none');assert.equal(await access('other'),undefined)
await call(rooms+'/direct','outside',{otherId:'agentA'},403)
await call(rooms,'outside',{title:'unauthorized',members:['agentA']},403)
const mine=async id=>(await call(rooms,id)).find(x=>x.kind==='direct'&&x.members.includes('agentA'))
const bob=await mine('bob'),carol=await mine('carol');assert(bob&&carol&&bob.id!==carol.id&&bob.id!==direct)
assert(!await mine('outside'));assert(!await mine('alice'))
await call(rooms+'/'+bob.id+'/messages','carol',undefined,404)
await call(rooms+'/'+bob.id+'/messages','bob',{body:'私聊A',clientId:'btest'})
const read=async (room,cursor)=>{
 const r=await fetch(base+'8080/runtime/de-group-events-v2/'+room+'/'+cursor,{headers:{'X-Company-Id':'A',authorization:'Bearer '+token}});assert.equal(r.status,200);return r.json()
}
const page=await read(bob.id,0);assert.equal(page.message.body,'私聊A')
assert((await read(group,'tail')).rooms.some(x=>x.room===bob.id))
const resp=await fetch(base+'8080/runtime/de-group-reply',{method:'POST',headers:{'X-Company-Id':'A',authorization:'Bearer '+token,'content-type':'application/json'},body:JSON.stringify({room:bob.id,root:page.message.id,sequence:page.message.sequence,text:'独立回复',messageVersion:page.basis.clock,memberVersion:page.basis.roster})});assert.equal(resp.status,200);assert.equal((await resp.json()).ok,true)
assert((await call(rooms+'/'+bob.id+'/messages','bob')).some(m=>m.body==='独立回复'&&m.authorId==='agentA'))
assert(!(await call(rooms+'/'+carol.id+'/messages','carol')).some(m=>m.body==='独立回复'))
await call(rooms+'/'+bob.id+'/members','bob',{action:'invite',id:'alice'},403)
console.log('PASS real isolated agent reply, room discovery, no guest invites')
const send=(who,msg)=>call(rooms+'/'+group+'/messages',who,{body:msg,clientId:'qa-'+who+Date.now()})
let pos=(await read(group,'tail')).next;await send('outside','不授权');assert.equal((await read(group,pos)).message.skip,true)
pos=(await read(group,'tail')).next;await send('bob','按部门');assert.equal((await read(group,pos)).message.body,'按部门')
await scope({...rules,departments:[],members:[],groups:[group]},1)
assert.equal(await access('bob'),'group');assert(!await mine('bob'));await call(rooms+'/'+bob.id+'/messages','bob',undefined,404)
pos=(await read(group,'tail')).next;await send('outside','仅群聊');assert.equal((await read(group,pos)).message.body,'仅群聊')
await scope({...rules,departments:[],members:[],all:true},2);assert((await mine('bob')).id===bob.id);assert.equal(await access('outside'),'direct');assert(await mine('outside'));assert((await mine('alice')).id===direct)
await call('/serviceScope','',{tenant:'A',employee:'agentA',rules,revision:1},409,'Bearer '+process.env.DE_INTERNAL_TOKEN,8080)
console.log('PASS scope union, separate DMs, revoke, group-only, all and stale edit');process.exit(0)
