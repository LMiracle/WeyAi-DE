import {useAuth} from '@/stores/auth'
import {getServerOrigin} from '@/api/client'

export async function scopedFetch(route:string,init:RequestInit={}){
  const {token,activeCompanyId,contextEpoch}=useAuth.getState()
  const employees=route==='/weyai/knowledge/employees'&&typeof window.deIM?.knowledge==='function'
  if(!token||!activeCompanyId||!employees&&!/^\/weyai\/knowledge\/(state|op|upload|download)(\?|$)/.test(route))throw Error('KB_SCOPE')
  const headers=new Headers(init.headers)
  headers.set('Authorization','Bearer '+token)
  headers.set('X-Company-Id',activeCompanyId)
  let response:Response
  if(window.deIM){
    if(!window.deIM.knowledge)throw Error('KB_BRIDGE')
    const file=init.body instanceof File?init.body:null
    if(file&&file.size>32*1024*1024)throw Error('KB_SIZE')
    const result=await window.deIM.knowledge({session:token,company:activeCompanyId,route,
      input:typeof init.body==='string'?JSON.parse(init.body):undefined,
      bytes:file?new Uint8Array(await file.arrayBuffer()):undefined,name:file?.name,auto:headers.get('x-weyai-wiki-auto')})
    init.signal?.throwIfAborted()
    response=result.bytes?new Response(new Blob([new Uint8Array(result.bytes)])):Response.json(result,{status:result.error?403:200})
  }else response=await fetch(getServerOrigin()+route,{...init,headers,credentials:'omit',redirect:'error',cache:'no-store'})
  const current=useAuth.getState()
  if(current.contextEpoch!==contextEpoch||current.token!==token||current.activeCompanyId!==activeCompanyId)throw Error('KB_SCOPE_CHANGED')
  return response
}
