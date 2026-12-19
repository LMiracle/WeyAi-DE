import {useEffect,useState} from 'react'
import {useAuth} from '@/stores/auth'
import {KnowledgePage,installStyle} from './knowledge-ui'
import {scopedFetch} from './knowledge-session'

const files={canSaveAs:false,async save(source:{name:string;read:(signal:AbortSignal)=>Promise<Blob>}){
  const epoch=useAuth.getState().contextEpoch
  const blob=await source.read(AbortSignal.timeout(120000))
  if(epoch!==useAuth.getState().contextEpoch)throw Error('KB_SCOPE_CHANGED')
  const url=URL.createObjectURL(blob)
  Object.assign(document.createElement('a'),{href:url,download:source.name}).click()
  setTimeout(()=>URL.revokeObjectURL(url),60000)
  return {status:'requested' as const}
}}
export function Knowledge(){
  const epoch=useAuth(s=>s.contextEpoch)
  return <Panel key={epoch}/>
}
function Panel(){
  const [attempt,retry]=useState(0)
  const [state,set]=useState('正在连接企业知识库…')
  const [pending,busy]=useState(false)
  async function authorize(route:'login'|'disconnect'){
    const {token,activeCompanyId}=useAuth.getState()
    busy(true)
    try{
      const result=await window.deIM?.knowledge?.({session:token,company:activeCompanyId,route})
      const errors:Record<string,string>={identity:'请选择与当前 IM 一致的企业及账号',authorization:'授权取消或已过期',exchange:'MaaS 换取授权或读取账号失败',key:'当前账号没有可用设备密钥',knowledge:'知识库身份校验失败',session:'请重新登录 IM',binding:'请升级成员登录服务并重新登录'}
      if(result?.error)set(errors[result.error]||'授权失败，请重试')
      else retry(n=>n+1)
    }catch{set('无法连接授权服务')}finally{busy(false)}
  }
  useEffect(installStyle,[])
  useEffect(()=>{
    const controller=new AbortController()
    const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(12000)])
    scopedFetch('/weyai/knowledge/state',{signal}).then(async res=>{
      const body=await res.json().catch(()=>null)
      if(!controller.signal.aborted)set(body?.error==='binding'?'请升级成员登录服务并重新登录':body?.status==='signed_out'?'请使用当前 IM 对应的企业账号授权知识库':res.status===403?'当前成员无知识库访问权限':res.status===401?'登录已失效，请重新登录':res.status===404||res.ok&&!body?.status?'当前环境未接入企业知识库服务':!res.ok?'知识库请求失败：'+res.status:'')
    }).catch(()=>{if(!controller.signal.aborted)set('无法连接企业知识库，请检查网络')})
    return ()=>controller.abort()
  },[attempt])
  if(state)return <div role="status" className="p-8">{state} {window.deIM?.knowledge&&<button disabled={pending} className="mx-4 text-skype-deep" onClick={()=>authorize('login')}>{pending?'等待浏览器授权…':'使用 WeyToken 授权'}</button>} <button disabled={pending} className="text-skype-deep" onClick={()=>retry(n=>n+1)}>重试</button></div>
  return <div className="h-full flex flex-col">{window.deIM?.knowledge&&<button className="self-end p-2 text-xs" disabled={pending} onClick={()=>authorize('disconnect')}>解除知识库授权</button>}<div className="flex-1 min-h-0"><KnowledgePage files={files} startConversation={()=>window.dispatchEvent(new Event('de:show-chat'))}/></div></div>
}
