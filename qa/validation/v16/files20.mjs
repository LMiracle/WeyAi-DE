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
const raw=randomBytes(5*1024*1024);raw.set([0,255,128])
const file={name:'样例.html',mime:'application/octet-stream',dataBase64:raw.toString('base64')}
const send={body:'file',clientId:'sample',file}
const {id}=await call(path,sign(0),send)
const download=path+'/'+id+'/files/0',incoming='/runtime/de-incoming/'+id
assert.deepEqual(await call(download,sign(0)),{name:file.name,data:file.dataBase64})
assert.deepEqual(await call(incoming,a.token),{mid:id,name:file.name,data:file.dataBase64})
const saved=(await call(path,sign(0))).find(m=>m.id===id).attachments[0]
assert.equal(saved.kind,'file');assert.equal(saved.mime,file.mime);assert.equal(saved.size,raw.length);assert.match(saved.key,/\.bin$/)
await call(saved.url,'none',undefined,404)
console.log('PASS exact 5 MiB member -> storage -> download + assigned runtime, no static access')
assert.equal((await call(path,sign(0),send)).id,id)
await call(path,sign(0),{...send,file:{...file,dataBase64:'AQ=='}},409)
for(const [change,status] of [[{name:'../a'},400],[{dataBase64:''},400],[{dataBase64:'AB=='},400],[{dataBase64:Buffer.alloc(raw.length+1).toString('base64')},413],[{mime:'text/html'},400]]){
  await call(path,sign(0),{...send,clientId:'bad',file:{...file,...change}},status)
}
await call(download,sign(1),undefined,404);await call(download,'none',undefined,401)
await call(download,sign(0),undefined,403,'other');await call(incoming,other.token,undefined,404)
await call(incoming,'none',undefined,401)
await call(incoming,a.token,undefined,403,'other')
await call(path,sign(1),send,404)
await call(path,'none',{...send,file:{name:'a',dataBase64:'AQ=='}},401)
console.log('PASS replay, malformed, oversize, tenant, non-owner and other agent checks')
const legacy={name:'old.csv',dataBase64:Buffer.from('汉字,1').toString('base64')}
const old=await call(path,sign(0),{...send,clientId:'old',file:legacy})
assert.equal((await call(path,sign(0))).find(m=>m.id===old.id).attachments[0].mime,'text/csv')
const opaque=await call(path,sign(0),{body:'',clientId:'opaque',file:{name:'binary.txt',dataBase64:file.dataBase64}})
assert.equal((await call(path,sign(0))).find(m=>m.id===opaque.id).attachments[0].mime,file.mime)
assert.equal((await call('/runtime/de-incoming/'+opaque.id,a.token)).data,file.dataBase64)
assert.equal((await call('/runtime/de-incoming/'+old.id,a.token)).data,legacy.dataBase64)
const one={name:'README',dataBase64:'AA=='}
const shared=await call(messages(group),sign(0),{...send,clientId:'group',file:one})
assert.deepEqual(await call(messages(group)+'/'+shared.id+'/files/0',sign(1)),{name:one.name,data:one.dataBase64})
await call('/runtime/de-incoming/'+shared.id,a.token,undefined,404)
const sent=await call('/member/send',sign(0,'send'),{employee:'agent1',text:'also',file})
assert.deepEqual(await call('/member/download',sign(0,'download'),{employee:'agent1',mid:sent.id,index:0}),{name:file.name,data:file.dataBase64})
const archive=execFileSync('node',['/app/archive16.mjs','pack',tenant],{uid:11001,gid:11001,maxBuffer:64*1024*1024})
execFileSync('node',['/app/archive16.mjs','restore',tenant],{uid:11001,gid:11001,input:archive})
assert.equal((await call('/member/download',sign(0,'download'),{employee:'agent1',mid:id,index:0,archive:true})).data,file.dataBase64)
console.log('PASS no MIME file-only send, wrong tenant runtime, archive pack/restore/download')
members[0].active=false;await sync()
await call(download,sign(0),undefined,401);await call(incoming,a.token,undefined,404)
console.log('PASS legacy CSV, extensionless group, member/send + download, owner deactivation')
