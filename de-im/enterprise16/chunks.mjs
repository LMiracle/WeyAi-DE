// Chunked uploads are private until the original authenticated sender commits a message.
import {constants as C,promises as fs} from 'node:fs'
import {randomBytes,createHash} from 'node:crypto'
import {validName} from './attachments.mjs'
import {grantAttachment} from './server/src/attachments/grants.js'
import {pool} from './server/src/db/pool.js'
const folder='/state/app/uploads/attachments/',chunk=1024*1024
const requireOk=(ok,http=400)=>{if(!ok)throw Object.assign(Error('attachment transfer'),{http})}
const binding=(p,room)=>JSON.stringify([p.tenant,p.uid,p.weysub,p.weyrev,room])
const sessions=new Map()
const ttl=24*3600*1000
async function discard(id,s){
  sessions.delete(id)
  if(!s.published)await fs.unlink(s.file).catch(()=>{})
}
setInterval(()=>{for(const [id,s] of sessions)if(!s.busy&&s.at<Date.now()-ttl)void discard(id,s)},60000).unref()
export async function initUploads(){
  await fs.mkdir(folder,{recursive:true})
  // After a restart only unreachable staging objects are discarded, never committed objects.
  for(const name of await fs.readdir(folder))if(/^[a-f0-9]{32}\.part$/.test(name))await fs.unlink(folder+name)
}
function session(id,p,room){
  const s=sessions.get(id)
  requireOk(s&&s.scope===binding(p,room),404)
  s.at=Date.now();return s
}
export async function receive(p,room,id,b){
  if(!id){
    requireOk(validName(b.name)&&Number.isSafeInteger(b.size)&&b.size>0)
    const scope=binding(p,room)
    requireOk(sessions.size<4096&&Array.from(sessions.values()).filter(s=>s.scope===scope).length<16,429)
    const uploadId=randomBytes(16).toString('hex'),file=folder+uploadId+'.part'
    await (await fs.open(file,'wx',0o600)).close()
    sessions.set(uploadId,{scope,file,name:b.name,size:b.size,at:Date.now(),offset:0,hash:createHash('sha256')})
    return {uploadId}
  }
  const s=session(id,p,room),{offset,dataBase64}=b
  requireOk(!s.published&&Number.isSafeInteger(offset)&&offset>=0&&offset<=s.offset,409)
  requireOk(typeof dataBase64==='string'&&dataBase64.length<=4*Math.ceil(chunk/3))
  const bytes=Buffer.from(dataBase64,'base64')
  requireOk(bytes.length&&bytes.length<=chunk&&bytes.toString('base64')===dataBase64&&offset+bytes.length<=s.size)
  if(offset!==s.offset){
    requireOk(s.last===offset&&s.lastDigest===createHash('sha256').update(bytes).digest('hex'),409)
    return {offset:s.offset}
  }
  const fd=await fs.open(s.file,C.O_WRONLY|C.O_NOFOLLOW|C.O_NONBLOCK)
  try{
    const info=await fd.stat();requireOk(info.isFile()&&info.nlink===1&&info.size===offset,409)
    const space=await fs.statfs(folder)
    requireOk(space.bavail*space.bsize>bytes.length+64*1024*1024,507)
    try{
      let n=0
      while(n<bytes.length){const r=await fd.write(bytes,n,bytes.length-n,offset+n);requireOk(r.bytesWritten,507);n+=r.bytesWritten}
      if(offset+n===s.size)await fd.sync()
    }catch(e){await fd.truncate(offset);throw e}
    s.last=offset;s.lastDigest=createHash('sha256').update(bytes).digest('hex')
    s.hash.update(bytes);s.offset+=bytes.length
    return {offset:s.offset}
  }finally{await fd.close()}
}
export async function publish(p,room,file,clientId,send){
  const s=session(file.uploadId,p,room)
  requireOk(s.name===file.name&&s.size===s.offset&&(!s.clientId||s.clientId===clientId),409)
  s.busy=true;s.clientId=clientId
  try{
    const key='attachments/'+file.uploadId+'.bin',dst=folder+file.uploadId+'.bin'
    if(!s.published){
      await fs.rename(s.file,dst);s.published=true
      s.digest=s.hash.digest('hex')
    }
    await fs.writeFile(dst+'.cumora-mime','application/octet-stream',{flag:'wx'}).catch(e=>{if(e.code!=='EEXIST')throw e})
    await fs.writeFile(dst+'.sha256',s.digest,{flag:'wx'}).catch(e=>{if(e.code!=='EEXIST')throw e})
    await grantAttachment(pool,p.tenant,key)
    const result=await send({key,url:'/uploads/'+key,size:s.size,kind:'file',mime:'application/octet-stream',name:s.name})
    sessions.delete(file.uploadId);return result
  }finally{s.busy=false}
}
