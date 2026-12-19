// Run only via files20.sh in a fresh network-disabled IM container.
import assert from 'node:assert/strict'
import {createHmac,randomBytes} from 'node:crypto'
import {execFileSync} from 'node:child_process'
const {DE_INTERNAL_TOKEN:admin,DE_IM_SIGNING_KEY:key}=process.env
const tenant='a'.repeat(32),members=['alice','bob'].map(id=>({id,name:id,active:true,weySubject:randomBytes(32).toString('hex'),weyRevision:'v1'}))
function sign(i,op='api'){
  const payload=`${members[i].weySubject}.v1.${Math.floor(Date.now()/1000)}`
  return payload+'.'+createHmac('sha256',key).update(payload+'.'+op).digest('hex')
}
async function call(path,token,body,status=200,company=tenant){
  const port=path.startsWith('/api/')?8090:8080
  const res=await fetch(`http://127.0.0.1:${port}${path}`,{method:body?'POST':'GET',headers:{Authorization:`Bearer ${token}`,'X-Company-Id':company,'Content-Type':'application/json'},body:JSON.stringify(body)})
  assert.equal(res.status,status,path+' '+res.status)
  if(status===200){
    assert.match(res.headers.get('content-type'),/^application\/json/)
    assert.match(res.headers.get('cache-control'),/no-store/)
    assert.equal(res.headers.get('x-content-type-options'),'nosniff')
    return res.json()
  }
  await res.arrayBuffer()
}
const sync=()=>call('/sync',admin,{tenant,name:'test',members})
const {group}=await sync()
const enroll=employee=>call('/enroll',admin,{tenant,name:employee,employee,owner:'alice',role:'assistant',resident:true})
const a=await enroll('agent1'),other=await enroll('agent2')
const messages=room=>`/api/conversations/${room}/messages`,path=messages(a.direct)
const control=process.env.DE_TRANSFER_KEY
const op='/transfer-runtime',tail='/runtime/de-group-events-v2/'+group+'/tail'
const move={tenant,employee:'agent1',owner:'alice',computer:a.computer,assignment:a.assignment,targetNode:'nodeB',requestId:randomBytes(16).toString('hex')}
const proof=x=>({tenant,employee:'agent1',owner:'alice',computer:x.computer,assignment:x.assignment})
const first=await call(tail,a.token);assert.equal(first.assignment,a.assignment)
const msg=await call(path,sign(0),{clientId:'before',body:'queued before migration'})
await call(op,admin,move,401)
await call(op,a.token,move,401)
await call(op,control,{...move,tenant:'different'},403)
await call(op,control,{...move,owner:'bob'},403)
const [left,right]=await Promise.all([move,{...move,requestId:randomBytes(16).toString('hex'),targetNode:'nodeC'}].map(async body=>{
 const res=await fetch('http://127.0.0.1:8080'+op,{method:'POST',headers:{Authorization:'Bearer '+control,'Content-Type':'application/json'},body:JSON.stringify(body)})
 return {body,status:res.status,result:await res.json()}
}))
assert.deepEqual([left.status,right.status].sort(),[200,409]);const winner=left.status===200?left:right
const x=winner.result;assert.notEqual(x.assignment,a.assignment);assert.equal(x.direct,a.direct)
assert.equal((await call(op,control,winner.body)).assignment,x.assignment)
await call('/enroll',admin,{tenant,name:'agent1',employee:'agent1',owner:'alice',role:'assistant',resident:true},409)
await call(op,control,{...winner.body,requestId:randomBytes(16).toString('hex')},409)
await call(op,control,{...winner.body,targetNode:'wrong'},409)
await call(tail,a.token,undefined,403)
await call('/runtime-renew',a.renewalKey,proof(a),403)
await call('/runtime-renew',a.renewalKey,proof(x),403)
const reply={argv:['reply',a.direct,'--quote',msg.id,'--','migrated']}
await call('/runtime/cli',a.token,reply,403)
assert.equal((await call(tail,x.token)).assignment,x.assignment)
const renewed=await call('/runtime-renew',x.renewalKey,proof(x));assert.equal((await call(tail,renewed.token)).assignment,x.assignment)
const result=await call('/runtime/cli',x.token,reply);assert(result.ok)
const history=await call(path,sign(0));assert.equal(history.filter(r=>r.body==='migrated'&&r.authorId==='agent1').length,1)
assert.equal((await call(tail,other.token)).assignment,other.assignment)
const back=await call(op,control,{...move,assignment:x.assignment,requestId:randomBytes(16).toString('hex'),targetNode:'nodeA'})
assert.notEqual(back.assignment,a.assignment);await call(tail,x.token,undefined,403);await call(tail,a.token,undefined,403)
await call(op,control,winner.body,409);assert.equal((await call(tail,back.token)).assignment,back.assignment)
console.log('PASS A/B/A generation, concurrent conflict, old read/write/renew denied, one reply, other employee unchanged')
