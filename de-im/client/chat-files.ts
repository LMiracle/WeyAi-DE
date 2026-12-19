import {http} from '@/api/client'
import {useAuth} from '@/stores/auth'

const chunk = 1024 * 1024
const inline = 5 * chunk
function guard() {
  const {token, activeCompanyId, contextEpoch} = useAuth.getState()
  return () => {
    const now = useAuth.getState()
    if (!token || !activeCompanyId || now.token !== token || now.activeCompanyId !== activeCompanyId || now.contextEpoch !== contextEpoch) throw Error('登录状态已变更')
  }
}
function encode(bytes: Uint8Array) {
  let binary = ''
  for (let i=0; i<bytes.length; i+=8192) binary+=String.fromCharCode(...bytes.subarray(i,i+8192))
  return btoa(binary)
}
export async function prepareFile(room:string, file:File, progress:(n:number)=>void, signal:AbortSignal) {
  const check = guard()
  const verify = () => {signal.throwIfAborted(); check()}
  const {name,size} = file
  const descriptor = {name,size,kind:'file' as const,mime:'application/octet-stream'}
  verify()
  if (size<=inline) {
    const bytes = new Uint8Array(await file.arrayBuffer())
    verify()
    if (/\.(txt|md|csv|tsv)$/i.test(name) && size<=524288 && !bytes.includes(0)) {
      try {new TextDecoder('utf-8',{fatal:true}).decode(bytes);descriptor.mime='text/plain'} catch { /* binary */ }
    }
    return {...descriptor,url:'data:'+descriptor.mime+';base64,'+encode(bytes)}
  }
  const path='/conversations/'+encodeURIComponent(room)+'/uploads'
  const {uploadId}=await http<{uploadId:string}>(path,{method:'POST',signal,body:JSON.stringify({name,size})})
  if(typeof uploadId!=='string'||!/^[a-f0-9]{32}$/.test(uploadId)) throw Error('无效上传编号')
  for(let offset=0;offset<size;offset+=chunk){
    verify()
    const end=Math.min(size,offset+chunk)
    const bytes=new Uint8Array(await file.slice(offset,end).arrayBuffer())
    verify()
    if(bytes.length!==end-offset) throw Error('文件已更改')
    const ack=await http<{offset:number}>(path+'/'+uploadId,{method:'POST',signal,body:JSON.stringify({offset,dataBase64:encode(bytes)})})
    verify()
    if(ack.offset!==end) throw Error('上传进度不匹配，请重试')
    progress(Math.floor(end/size*100))
  }
  return {...descriptor,url:'de-upload:'+uploadId}
}

export async function readFileParts(path:string,name:string,size?:number) {
  const check=guard()
  const large=(size??0)>inline
  const parts:Blob[]=[]
  let offset=0
  do {
    check()
    const file=await http<{name:string;data:string}>(large?path+'?offset='+offset:path)
    check()
    if(file.name!==name||typeof file.data!=='string') throw Error('FILE_MISMATCH')
    const raw=atob(file.data)
    if(size!=null && raw.length!==(large?Math.min(chunk,size-offset):size)) throw Error('SIZE_MISMATCH')
    const bytes=new Uint8Array(raw.length)
    for(let i=0;i<raw.length;i++) bytes[i]=raw.charCodeAt(i)
    parts.push(new Blob([bytes]))
    offset+=bytes.length
  } while(large && offset<(size??0))
  return new Blob(parts,{type:'application/octet-stream'})
}
