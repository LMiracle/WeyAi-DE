import {useLayoutEffect,useRef,useState} from 'react'

type Role='viewer'|'editor'|'admin'
type Grant={employee_id:string,name:string,permission:Role}
type Access={employees:{id:string,name:string}[],grants:Grant[],can_manage:boolean}
type Action={method:'GET'}|{method:'PUT',employee_id:string,permission:Role}|{method:'DELETE',employee_id:string}
const options=<><option value="viewer">查看</option><option value="editor">编辑</option><option value="admin">管理</option></>

export function EmployeeGrants({id}:{id:string}){
 const [data,setData]=useState<Access>()
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')
 const [selected,select]=useState('')
 const [role,setRole]=useState<Role>('viewer')
 const pending=useRef<AbortController|null>(null)
 useLayoutEffect(()=>()=>pending.current?.abort(),[])
 async function load(action:Action={method:'GET'}){
  if(pending.current)return
  const controller=new AbortController()
  pending.current=controller
  const {signal}=controller
  async function request(input:Action):Promise<Access>{
   signal.throwIfAborted()
   const res=await scopedFetch('/weyai/knowledge/employees',{body:JSON.stringify({id,...input}),signal})
   const result=await res.json()
   signal.throwIfAborted()
   if(!result.ok||result.data?.can_manage!==true)throw Error('denied')
   return result.data
  }
  setBusy(true);setError('')
  try{
   if(action.method!=='GET')await request(action)
   const next=await request({method:'GET'})
   if(action.method!=='GET'){
    const row=next.grants.find(g=>g.employee_id===action.employee_id)
    if(action.method==='DELETE'?!!row:row?.permission!==action.permission)throw Error('unconfirmed')
   }
   setData(next);select('');setRole('viewer')
  }catch{
   if(!signal.aborted){setData(undefined);setError(action.method==='GET'?'无法查询数字员工授权，请检查权限或网络。':'未能确认授权变更，请重新查询。')}
  }finally{
   pending.current=null
   if(!signal.aborted)setBusy(false)
  }
 }
 const available=data?.employees.filter(e=>!data.grants.some(g=>g.employee_id===e.id))||[]
 return <section aria-label="数字员工授权" aria-busy={busy}>
  <div className="wkb-tools">
   {data||error?<strong>数字员工</strong>:null}
   <button type="button" className="wkb-btn" disabled={busy} onClick={()=>load()}>{error?'重试查询':data?'刷新授权':'数字员工'}</button>
   {busy&&<span role="status">正在同步授权…</span>}
  </div>
  {error&&<p role="alert">{error}</p>}
  {data&&<>
   {!data.grants.length&&<p className="wkb-hint">暂未授权数字员工</p>}
   <ul className="wkb-list">{data.grants.map(g=><li key={g.employee_id}>
    <span>{g.name} · {g.employee_id}</span>
    <select className="wkb-input" aria-label={`${g.name} 的权限`} disabled={busy} value={g.permission} onChange={e=>load({method:'PUT',employee_id:g.employee_id,permission:e.target.value as Role})}>{options}</select>
    <button type="button" className="wkb-btn" disabled={busy} onClick={()=>load({method:'DELETE',employee_id:g.employee_id})}>移除授权</button>
   </li>)}</ul>
   {available.length?<div className="wkb-tools">
    <select className="wkb-input" aria-label="选择数字员工" disabled={busy} value={selected} onChange={e=>select(e.target.value)}>
     <option value="">选择数字员工</option>{available.map(e=><option value={e.id} key={e.id}>{e.name} · {e.id}</option>)}
    </select>
    <select className="wkb-input" aria-label="新增权限" disabled={busy} value={role} onChange={e=>setRole(e.target.value as Role)}>{options}</select>
    <button type="button" className="wkb-btn" disabled={busy||!selected} onClick={()=>load({method:'PUT',employee_id:selected,permission:role})}>添加授权</button>
   </div>:<p className="wkb-hint">暂无可添加的数字员工</p>}
  </>}
 </section>
}
