import assert from 'node:assert/strict';
export function client(url){
  assert.match(url,/^http:\/\/127\.0\.0\.1:\d+$/);
  return async(path,token,body,statuses=[200])=>{
    const headers={'x-company-id':'A'};
    if(token) headers.authorization='Bearer '+token;
    if(body!==undefined) headers['content-type']='application/json';
    const res=await fetch(url+path,{method:body===undefined?'GET':'POST',headers,redirect:'error',body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(10000)});
    assert.ok(statuses.includes(res.status));return await res.json();
  }
}
export const cleanEnv=()=>assert.deepEqual(Object.keys(process.env).sort(),['HOME','LANG','PATH']);
