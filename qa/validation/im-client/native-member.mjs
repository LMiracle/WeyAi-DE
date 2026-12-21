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
const {direct}=await enroll('agentA','alice')
await enroll('agentB','bob')
const people=await call('/api/participants')
assert.equal(people.find(x=>x.id==='alice').department,'部门')
assert(people.some(x=>x.id==='agentA')&&!people.some(x=>x.id==='other'||'systemPrompt' in x))
for(const person of ['alice','bob','carol']){
 const roster=await call('/api/participants',person),team=(await call(rooms,person)).find(x=>x.id===group)
 for(const agent of ['agentA','agentB']){
  const author=roster.find(x=>x.id===agent);assert(author&&author.kind==='agent','missing shared group author: '+person+' / '+agent)
  assert(team.members.includes(agent));assert(!('owner' in author||'token' in author||'systemPrompt' in author))
 }
}
assert(!(await call('/api/participants','other')).some(x=>x.id==='agentA'))
console.log('PASS shared employee authors for group members, no cross-company projection')
assert.deepEqual((await call(rooms)).map(x=>x.id).sort(),[group,direct].sort())
const dm=rooms+'/'+direct+'/messages',chat=rooms+'/'+group+'/messages'
for(const id of ['bob','other'])await call(dm,id,undefined,404)
await call(chat,'other',undefined,404)
const post={body:'hello',clientId:'temp-abc'}
if(process.argv[2]==='readonly'){
  await call(rooms+'/direct','alice',{otherId:'bob'},403)
  await call(rooms,'alice',{title:'team',members:['bob','carol']},403)
  await call(dm,'alice',post,403);await call(rooms+'/'+group+'/read','alice',{},403)
  assert.equal((await call(me)).readonly,true)
  const result=await fetch(base+'8090'+ticket,{method:'POST',headers:{'authorization':auth('alice'),'content-type':'application/json'}})
  const {ticket:expired}=await result.json();assert(expired)
  await sleep(15500);await connect(expired,true)
  console.log('PASS IM03 readonly and scope');process.exit(0)
}
const mint=async id=>(await call(ticket,id,{})).ticket
async function connect(t,deny=false){
  const ws=new WebSocket('ws://127.0.0.1:8090/ws?t='+t)
  const events=[];ws.on('message',data=>events.push(JSON.parse(data)))
  const closed=new Promise(resolve=>ws.on('close',resolve));ws.on('error',()=>{})
  for(let n=0;n<100&&ws.readyState!==ws.CLOSED&&!events.length;n++)await sleep(30)
  if(deny){assert.equal(ws.readyState,ws.CLOSED);assert.equal(events.length,0);return}
  assert.equal(events[0]?.type,'hello');return {ws,events,closed}
}
const t=await mint('alice'),alice=await connect(t),bob=await connect(await mint('bob')),other=await connect(await mint('other'))
await connect(t,true)
await call(dm,'bob',post,404);await call(chat,'other',post,404)
await call(dm,'alice',{...post,attachments:[{}]},400)
// Discard the original ACK. Reconcile via the durable clientId, then retry.
await call(dm,'alice',post)
const one=await call(dm,'alice',post)
assert(one.id&&one.sequence);assert.deepEqual(await call(dm,'alice',post),one)
const two=await call(chat,'alice',post)
await call(chat,'bob',{...post,quotedMessageId:one.id},404)
assert((await call(rooms,'bob')).find(x=>x.id===group).unreadCount>0)
const sibling=await connect(await mint('bob'))
await call(rooms+'/'+group+'/read','bob',{})
for(let i=0;i<30&&!sibling.events.some(e=>e.type==='de.read');i++)await sleep(40)
const hasRead=c=>c.events.some(e=>e.type==='de.read'&&e.conversationId===group)
assert(hasRead(sibling)&&hasRead(bob),'missing read broadcast to second device')
assert(!hasRead(alice)&&!hasRead(other),'read leaked to another member')
sibling.ws.close();await sibling.closed
assert.equal((await call(rooms,'bob')).find(x=>x.id===group).unreadCount,0)
const reply=await call(chat,'bob',{...post,quotedMessageId:two.id})
for(let i=0;i<100&&!bob.events.some(e=>e.message?.id===reply.id);i++)await sleep(50)
const ids=c=>c.events.filter(e=>e.type==='message.new').map(e=>e.message.id)
assert.deepEqual(ids(alice).sort(),[one.id,two.id,reply.id].sort());assert.deepEqual(ids(bob),[two.id,reply.id]);assert.deepEqual(ids(other),[])
const history=await call(dm);assert.equal(history.filter(x=>x.clientId===post.clientId).length,1);assert.equal(history.at(-1).authorId,'alice')
assert.equal((await call(chat+'?limit=1&before='+reply.sequence))[0].id,two.id)
assert.equal((await call(chat)).at(-1).quotedMessageId,two.id)
const next=await call(dm,'alice',{body:'next',clientId:'next-dm'})
assert.equal(next.sequence,one.sequence+1,'DM sequence after duplicate')
alice.ws.close();await alice.closed
const missed=await call(chat,'bob',{...post,clientId:'temp-offline'})
const resumed=await connect(await mint('alice'))
assert.equal((await call(chat)).at(-1).id,missed.id)
const directApi=rooms+'/direct'
for(const otherId of ['agentB','alice','other','ghost'])await call(directApi,'alice',{otherId},403)
await call(directApi,'alice',{otherId:'bob',tenant:'B'},400)
const both=await Promise.all(Array.from({length:6},(_,i)=>call(directApi,i%2?'bob':'alice',{otherId:i%2?'alice':'bob'})))
const humanRoom=both[0].id, humanThread=rooms+'/'+humanRoom+'/messages'
assert(humanRoom&&both.every(x=>x.id===humanRoom))
for(const who of ['alice','bob'])assert.equal((await call(rooms,who)).filter(c=>c.id===humanRoom).length,1)
const hi=await call(humanThread,'alice',{body:'同事你好',clientId:'human-hi'})
const answer=await call(humanThread,'bob',{body:'已收到',clientId:'human-answer',quotedMessageId:hi.id})
for(let i=0;i<100&&!ids(resumed).includes(answer.id);i++)await sleep(35)
assert(ids(bob).includes(hi.id)&&ids(resumed).includes(answer.id)&&!ids(other).includes(hi.id))
for(const who of ['carol','other']){await call(humanThread,who,undefined,404);await call(humanThread,who,post,404)}
a.members[1].department='研发部';await admin('sync',a)
assert.equal((await call(directApi,'alice',{otherId:'bob'})).id,humanRoom)
assert.equal((await call(humanThread,'alice')).at(-1).quotedMessageId,hi.id)
console.log('PASS human DM concurrent open, bilateral WS, quote, transfer, isolation')
const pair=await call(rooms,'bob',{title:'跨部门',members:['alice']})
assert.equal(pair.members.length,2)
await call(rooms,'alice',{title:'空群',members:[]},400)
const team={title:'项目小组',members:['bob','carol']}
for(const unauthorized of ['agentB','other','ghost'])await call(rooms,'alice',{...team,members:['bob',unauthorized]},403)
await call(rooms,'alice',{...team,members:['bob','bob']},400)
await call(rooms,'alice',{...team,members:['alice','bob']},400)
const created=await call(rooms,'alice',team),thread=rooms+'/'+created.id+'/messages'
assert.deepEqual(created.members.sort(),['alice','bob','carol'])
assert.notEqual(created.id,group)
await admin('sync',a)
for(const id of ['alice','bob','carol'])assert((await call(rooms,id)).some(c=>c.id===created.id&&c.members.length===3))
for(const id of ['outside','other']){
 assert(!(await call(rooms,id)).some(c=>c.id===created.id));await call(thread,id,undefined,404);await call(thread,id,post,404)
}
const out=await connect(await mint('outside'))
const published=await call(thread,'carol',{body:'验收',clientId:'team-check'})
for(let i=0;i<100&&!bob.events.some(e=>e.message?.id===published.id);i++)await sleep(40)
assert(ids(bob).includes(published.id)&&ids(resumed).includes(published.id));assert(!ids(out).includes(published.id)&&!ids(other).includes(published.id))
assert.equal((await call(thread,'alice'))[0].id,published.id)
const membership=rooms+'/'+created.id+'/members'
const invite={id:'outside',action:'invite'},remove={id:'outside',action:'remove'}
assert((await call(rooms,'bob')).find(x=>x.id===created.id).canInviteMembers)
await call(membership,'outside',invite,404)
await call(membership,'bob',{...invite,id:'other'},403)
assert((await call(membership,'bob',invite)).changed)
await call(membership,'bob',remove,403)
await call(rooms+'/'+group+'/members','alice',invite,403)
const work=await call(rooms,'alice',{title:'数字员工协作',members:['agentA']})
assert(work.members.includes('agentA'))
await call(membership,'alice',{...invite,id:'agentB'},403)
assert((await call(membership,'alice',{...invite,id:'agentA'})).members.includes('agentA'))
assert(!(await call(membership,'alice',{...remove,id:'agentA'})).members.includes('agentA'))
await call(membership,'alice',{...invite,id:'other'},403)
await call(membership,'alice',{...remove,id:'alice'},403)
assert((await call(membership,'alice',invite)).members.includes('outside'))
assert.equal((await call(membership,'alice',invite)).changed,false)
const visible=await call(thread,'alice',{body:'visible',clientId:'added'})
for(let i=0;i<100&&!ids(out).includes(visible.id);i++)await sleep(35)
assert(ids(out).includes(visible.id))
assert((await call(thread,'outside')).some(x=>x.id===visible.id))
assert(!(await call(membership,'alice',remove)).members.includes('outside'))
assert.equal((await call(membership,'alice',remove)).changed,false)
await admin('sync',a)
await call(thread,'outside',undefined,404);await call(thread,'outside',post,404)
await call(thread+'/'+visible.id+'/files/0','outside',undefined,404)
const privateMsg=await call(thread,'alice',{body:'after removal',clientId:'removed'})
for(let i=0;i<100&&!ids(bob).includes(privateMsg.id);i++)await sleep(35)
assert(ids(bob).includes(privateMsg.id)&&!ids(out).includes(privateMsg.id))
assert(out.events.some(e=>e.type==='de.removed'&&e.conversationId===created.id))
assert.equal(out.ws.readyState,WebSocket.OPEN)
assert(!(await call(rooms,'outside')).some(c=>c.id===created.id))
console.log('PASS creator invite/remove, stale session, WS and resync')
out.ws.close();console.log('PASS IM06 create human group, resync, restricted history and WS')
const file={name:'source.txt',dataBase64:Buffer.from('验收资料').toString('base64')}
const upload={body:'检查',clientId:'upload-one',file}
await call(dm,'bob',upload,404);await call(dm,'alice',{...upload,file:{...file,name:'../bad.txt'}},400)
await call(dm,'alice',{...upload,file:{...file,dataBase64:'not-base64!'}},400)
for(const sample of [{name:'bytes.bin',dataBase64:'/w=='},{...file,name:'bad.exe'},{...file,name:'large.dat',dataBase64:Buffer.alloc(524289,65).toString('base64')}]){
  const saved=await call(dm,'alice',{...upload,clientId:'bytes-'+sample.name,file:sample})
  assert.deepEqual(await call(dm+'/'+saved.id+'/files/0'),{name:sample.name,data:sample.dataBase64})
}
const forbiddenShare={body:'copy',clientId:'handoff-test',share:{room:direct,mid:one.id,index:0}}
await call(chat,'alice',forbiddenShare,403)
await call(dm,'alice',forbiddenShare,403)
await call(dm,'alice',{...forbiddenShare,file},400)
const uploaded=await call(dm,'alice',upload)
assert.deepEqual(await call(dm,'alice',upload),uploaded)
await call(dm,'alice',{...upload,file:{...file,dataBase64:'YWJj'}},409)
const url=dm+'/'+uploaded.id+'/files/0'
await call(url,'bob',undefined,404)
assert.deepEqual(await call(url),{name:file.name,data:file.dataBase64})
assert.equal((await call(dm)).filter(m=>m.clientId===upload.clientId).length,1)
console.log('PASS upload scope, size, encoding, traversal, replay and exact bytes')
const secret=await call(dm,'alice',{body:'privateInvoice928',clientId:'search-case'})
const search='/api/search?q=privateInvoice928'
assert.deepEqual((await call(search)).messages.map(m=>m.id),[secret.id])
for(const id of ['bob','other'])assert.equal((await call(search,id)).messages.length,0)
await call(search+'&q=other','alice',undefined,400)
await admin('retire',{tenant:'A',employee:'agentA'})
assert.equal((await call(rooms)).find(c=>c.id===direct).readonly,true)
assert.equal((await call(dm)).at(-1).id,secret.id)
assert.deepEqual((await call(search)).messages.map(m=>m.id),[secret.id])
await call(dm,'alice',post,403);await call(url,'bob',undefined,404)
assert.deepEqual(await call(url),{name:file.name,data:file.dataBase64})
console.log('PASS scoped search, retired room read-only, authorized archived file')
const many=Array.from({length:101},(_,i)=>'peer'+i)
a.members.push(...many.map(member));await admin('sync',a)
const large=await call(rooms,'alice',{title:'全员沟通',members:many.slice(0,100)})
assert.equal(large.members.length,101)
assert.equal((await call(rooms+'/'+large.id+'/members',many[0],{id:many[100],action:'invite'})).members.length,102)
console.log('PASS two-person room, member invitations, 102 participants, outsider and removal restrictions')
const old=await mint('alice');a.members[0].weyRevision='r2';await admin('sync',a)
await call(dm,'alice',undefined,401);await connect(old,true)
assert.equal(await Promise.race([resumed.closed,sleep(3000).then(()=>0)]),4401)
const disabledTicket=await mint('bob')
a.members[1].active=false;await admin('sync',a);await call(chat,'bob',undefined,401)
await call(humanThread,'alice',post,404,auth('alice','r2'));await call(directApi,'alice',{otherId:'bob'},403,auth('alice','r2'))
a.members[1].active=true;await admin('sync',a);await connect(disabledTicket,true)
assert.equal(await Promise.race([bob.closed,sleep(3000).then(()=>0)]),4401)
other.ws.close();console.log('PASS IM04 native history, dedupe, reads, outbox, revocation');process.exit(0)
