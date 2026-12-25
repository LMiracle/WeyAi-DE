// Only the verified seat supplies transport. Never accept a URL, header or credential over IPC.
const validId=value=>typeof value==='string'&&/^[A-Za-z0-9_-]{1,256}$/.test(value)
const role=value=>['viewer','editor','admin'].includes(value)
const fail=error=>({ok:false,error})
function person(id,name){
 if(!validId(id)||typeof name!=='string')throw Error('invalid')
 return {id,name}
}
export async function employees(input,service,kb,current,signal){
 try{
  const {id,method,employee_id,permission}=input
  const count=Object.keys(input).length
  if(!validId(id)||!(method==='GET'&&count===2||
    method==='DELETE'&&count===3&&validId(employee_id)||
    method==='PUT'&&count===4&&validId(employee_id)&&role(permission)))return fail('invalid')
  const library=await service.handle({op:'library',id})
  if(!library.ok||library.data.library_id!==id||!library.data.actions.includes('manage_grants'))return fail('forbidden')
  if(kb.status!=='ready'||!await current())return fail('session')
  const base=`${kb.clientBaseUrl}/agent/v1/libraries/${id}/digital-employees`
  const response=await kb.fetch(method==='DELETE'?`${base}/${employee_id}`:base,{
   method,signal:AbortSignal.any([signal,AbortSignal.timeout(15000)]),
   ...(method==='PUT'?{headers:{'Content-Type':'application/json'},body:JSON.stringify({employee_id,permission})}:{})
  })
  if(!response.ok)return fail(response.status===403?'forbidden':'failed')
  const data=await response.json()
  if(!await current())return fail('session')
  if(data.can_manage!==true)return fail('forbidden')
  const employees=data.employees.map(row=>person(row.id,row.name))
  const grants=data.grants.map(({employee_id,name,permission})=>{
   if(!role(permission))throw Error('invalid')
   person(employee_id,name)
   return {employee_id,name,permission}
  })
  return {ok:true,data:{employees,grants,can_manage:true}}
 }catch{return fail('failed')}
}
