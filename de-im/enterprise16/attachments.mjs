import {constants,promises as fs} from 'node:fs'
import {isUtf8} from 'node:buffer'

export const maxBytes=5*1024*1024
const binary='application/octet-stream'
function need(ok,http=400){if(!ok)throw Object.assign(Error('invalid attachment'),{http})}
export function validName(name){
  return typeof name==='string'&&name.length>0&&name.length<=200&&name.trim()===name&&
    !/[\\/:*?"<>|\p{Cc}\p{Cs}\u202a-\u202e\u2066-\u2069]/u.test(name)&&!name.endsWith('.')&&
    !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name)
}

export function decodeUpload(file){
  need(file&&['dataBase64,name','dataBase64,mime,name'].includes(Object.keys(file).sort().join(',')))
  const {name,dataBase64,mime}=file
  need(validName(name)&&typeof dataBase64==='string'&&dataBase64.length>0)
  need(dataBase64.length<=4*Math.ceil(maxBytes/3),413)
  const bytes=Buffer.from(dataBase64,'base64')
  need(bytes.length<=maxBytes,413)
  need(bytes.length&&bytes.toString('base64')===dataBase64)
  need(mime===undefined||[binary,'text/plain','text/csv','text/markdown','text/tab-separated-values'].includes(mime))
  // Only legacy UTF-8 text gets a text descriptor. Never infer a preview from an extension alone.
  const text=mime!==binary&&bytes.length<=524288&&/\.(txt|md|csv|tsv)$/i.test(name)&&!bytes.includes(0)&&isUtf8(bytes)
  return {bytes,mime:text?(/\.csv$/i.test(name)?'text/csv':'text/plain'):binary}
}

// Call only with a descriptor resolved from an authorized, persisted message.
export async function readAttachment(f,offset){
  need(f&&typeof f.key==='string'&&/^attachments\/[a-f0-9]{32}\.[a-z0-9]{1,12}$/.test(f.key)&&f.url==='/uploads/'+f.key,404)
  need(validName(f.name),404)
  need(Number.isSafeInteger(f.size)&&f.size>0&&(offset!==undefined||f.size<=maxBytes),413)
  const handle=await fs.open('/state/app/uploads/'+f.key,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK)
    .catch(()=>need(false,404))
  try{
    const stat=await handle.stat()
    need(stat.isFile()&&stat.nlink===1&&stat.size===f.size,409)
    if(offset!==undefined){
      need(Number.isSafeInteger(offset)&&offset>=0&&offset<f.size,416)
      const bytes=Buffer.alloc(Math.min(f.size-offset,1024*1024))
      let n=0
      while(n<bytes.length){const r=await handle.read(bytes,n,bytes.length-n,offset+n);need(r.bytesRead>0,409);n+=r.bytesRead}
      return bytes
    }
    const bytes=await handle.readFile();need(bytes.length===f.size,409)
    return bytes
  }finally{await handle.close()}
}
export async function runtimeAttachment(f,mid,offset){
  if(offset===undefined&&f?.size>maxBytes){
    await readAttachment(f,f.size-1)
    const sha256=await fs.readFile('/state/app/uploads/'+f.key+'.sha256','ascii')
    need(/^[a-f0-9]{64}$/.test(sha256),409)
    return {mid,name:f.name,size:f.size,sha256}
  }
  if(offset!==undefined)need(typeof offset==='string'&&/^[0-9]+$/.test(offset))
  const bytes=await readAttachment(f,offset===undefined?undefined:Number(offset))
  return {mid,name:f.name,data:bytes.toString('base64')}
}
