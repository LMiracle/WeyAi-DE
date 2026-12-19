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
const base=`/api/conversations/${a.direct}/uploads`,size=27*1024*1024+37,chunk=1024*1024,name='大附件.dat'
const {uploadId}=await call(base,sign(0),{size,name});assert.match(uploadId,/^[a-f0-9]{32}$/)
const at=base+'/'+uploadId,file={name,uploadId},send={clientId:'large',body:'读取',file}
await call(at,sign(1),{offset:0,dataBase64:'YQ=='},404)
await call(at,sign(0),{offset:1,dataBase64:'YQ=='},409)
await call(path,sign(0),send,409)
const raw=randomBytes(size)
for(let offset=0;offset<size;offset+=chunk){
 const part={offset,dataBase64:raw.subarray(offset,offset+chunk).toString('base64')}
 assert.equal((await call(at,sign(0),part)).offset,Math.min(size,offset+chunk))
 if(!offset)assert.equal((await call(at,sign(0),part)).offset,chunk)
}
const {id}=await call(path,sign(0),send);assert.equal((await call(path,sign(0),send)).id,id)
const download=path+'/'+id+'/files/0',incoming='/runtime/de-incoming/'+id
await call(download+'?offset=0',sign(1),undefined,404)
await call(incoming+'?offset=0',other.token,undefined,404)
const info=await call(incoming,a.token);assert.equal(info.size,size);assert.equal(info.sha256,(await import('node:crypto')).createHash('sha256').update(raw).digest('hex'))
for(let offset=0;offset<size;offset+=chunk){
 for(const [url,token] of [[download,sign(0)],[incoming,a.token]]){
 const f=await call(url+'?offset='+offset,token);assert.equal(f.name,name);assert(Buffer.from(f.data,'base64').equals(raw.subarray(offset,offset+chunk)))
 }}
console.log('PASS signed chunk upload, retries, access, SHA256, member+worker bytes',size)
