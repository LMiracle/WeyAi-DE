// Observe committed events in one authorized group. No model, worker, publish or tool calls.
import {request} from 'node:http';
import {existsSync,readFileSync} from 'node:fs';
import {networkInterfaces} from 'node:os';
import {pathToFileURL} from 'node:url';
import {setTimeout as sleep} from 'node:timers/promises';
import {readInstalledRoute,routeInstalledGroup} from './installed-routing.mjs';
const id=x=>typeof x==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(x);
const keys=(v,list)=>v!==null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===list.length&&list.every(k=>Object.hasOwn(v,k));
function need(ok){if(!ok)throw Error('OBSERVATION_UNAVAILABLE')}
const validSeq=x=>Number.isSafeInteger(x)&&x>=0;

export async function runObserver(scope,ops){
 const {binding:b,approval:a}=scope,t=b.target;const shape={workspace:t.workspace,employee:t.employee,computer:b.computer,assignment:b.assignment,group:a.group};
 const approved=()=>{need(Number.isSafeInteger(a.expires)&&Date.now()<a.expires*1000&&ops.verify(scope))};
 const exact=(v,extra)=>need(keys(v,[...Object.keys(shape),'next',...extra])&&Object.entries(shape).every(([k,x])=>id(x)&&v[k]===x)&&validSeq(v.next));
 approved();const peer=await ops.connect();const base=await peer.read(null);exact(base,[]);let cursor=base.next;ops.emit({event:'ready',after:cursor});
 while(!ops.stop()){
  approved();const v=await peer.read(cursor);exact(v,ops.candidate?['message','basis']:['message']);approved();const m=v.message;
  if(m===null){need(v.next===cursor);await ops.pause();continue}
  need(v.next===cursor+1&&id(m.id)&&m.sequence===v.next);
  let action='yield',clauses=[];
  if(m.skip===true)need(keys(m,['id','sequence','skip']));
  else{
   need(keys(m,['id','sequence','author','body','agents'])&&id(m.author)&&typeof m.body==='string'&&m.body.length>0&&m.body.length<=4000&&Array.isArray(m.agents)&&m.agents.length<=128&&m.agents.every(id)&&new Set(m.agents).size===m.agents.length&&m.agents.includes(t.employee)&&!m.agents.includes(m.author));
   const members=[{id:m.author,kind:'human'},...m.agents.map(id=>({id,kind:'agent'}))];
   const verdict=ops.decide(scope,{orgId:t.workspace,id:a.group,members},{orgId:t.workspace,groupId:a.group,kind:'text',authorId:m.author,text:m.body},{clauseIndices:ops.clauseIndices===true});need(['work','clarify','yield'].includes(verdict?.action));action=verdict.action;
   if(ops.candidate && action==='work'){
    const handle=ops.candidate(scope,v,{installed:s=>ops.verify(s)?.envelope_sha256,read:n=>peer.read(n),decide:ops.decide});
    if(handle){
     await ops.onCandidate(handle);cursor=v.next;
     ops.emit({event:'candidate_closed',group:a.group,message:m.id,sequence:cursor});
     continue; // never publish the original work decision after a potentially long hold
    }
    action='yield';
   }
   if(ops.clauseIndices===true && action==='work'){
    const max=m.body.split(/[;；\n]/u).length;clauses=verdict.clauses;
    need(Array.isArray(clauses)&&clauses.length>0&&clauses.every((n,i)=>Number.isSafeInteger(n)&&n>=0&&n<max&&(!i||clauses[i-1]<n)));
   }
  }
  need(Date.now()<a.expires*1000);cursor=v.next;ops.emit({event:'observed',group:a.group,message:m.id,sequence:cursor,route_digest:a.route_digest,action,...(ops.clauseIndices===true?{clauses}:{})});
 }
}

function localJson(port,workspace,path,token,body){
 need(typeof token==='string'&&/^[!-~]{1,8192}$/.test(token));const bytes=body===undefined?null:Buffer.from(JSON.stringify(body));
 return new Promise((ok,bad)=>{const req=request({hostname:'127.0.0.1',port,path,method:bytes?'POST':'GET',agent:false,signal:AbortSignal.timeout(7000),headers:{'x-company-id':workspace,authorization:'Bearer '+token,...(bytes?{'content-type':'application/json','content-length':bytes.length}:{})}},res=>{
  const scoped404=res.statusCode===404&&path==='/runtime/de-group-reply'&&bytes!==null&&/^application\/json(?:;|$)/i.test(res.headers['content-type']??'');
  if(res.statusCode!==200&&!scoped404){res.destroy();bad(Error('IM_READ_DENIED'));return}const chunks=[];let size=0;res.on('error',bad);res.on('data',x=>{size+=x.length;if(size>65536){res.destroy();bad(Error('IM_READ_LIMIT'))}else chunks.push(x)});res.on('end',()=>{try{const v=JSON.parse(Buffer.concat(chunks));if(!scoped404){ok(v);return}if(keys(v,['code','error'])&&v.code==='DE_GROUP_NOT_AVAILABLE'&&v.error==='group not available'){ok({ok:false,exitCode:2,text:'DE_GROUP_NOT_AVAILABLE',sideEffects:[]});return}bad(Error('IM_READ_DENIED'))}catch{bad(Error('IM_READ_FORMAT'))}})
 });req.on('error',bad);req.end(bytes)})
}
export async function openNativePeer(f,versioned=false){return nativePeer(f,versioned,false)}
export async function openExplicitReplyPeer(f){return nativePeer(f,true,true)}
export async function openDeliveryLookup(f){return nativePeer(f,false,false,false,true)}
export async function openResumePeer(f){return nativePeer(f,false,false,true)}
async function nativePeer(f,versioned,explicit,resume=false,receiptOnly=false){
 const {binding,approval}=f,m=/^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})$/.exec(f.im_base);need(m&&Number(m[1])<=65535);const port=Number(m[1]),emp=binding.target.employee,ws=binding.target.workspace;need(id(emp)&&id(ws)&&id(approval.group));
const d=await localJson(port,ws,'/api/computers/me/agents',f.device_token);need(Array.isArray(d)&&d.length===1&&d[0]?.id===emp);const auth=await localJson(port,ws,'/api/agents/'+emp+'/runtime-token',f.device_token,{});need(auth?.token&&auth.token!==f.device_token);if(receiptOnly)return {lookup:async ({room,delivery})=>{need(room===approval.group&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(delivery));return localJson(port,ws,'/runtime/de-result-receipt/'+room+'/'+delivery,auth.token)}};if(resume){const path='/runtime/de-group-resume/'+approval.group+'/';return {read:anchor=>{if(anchor===null)return localJson(port,ws,path+'tail',auth.token);need(keys(anchor,['sequence','roster'])&&validSeq(anchor.sequence)&&anchor.sequence<=2147483647&&typeof anchor.roster==='string'&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(anchor.roster));return localJson(port,ws,path+anchor.sequence+'/'+anchor.roster,auth.token)}}}
 const root=(versioned?'/runtime/de-group-events-v2/':'/runtime/de-group-events/')+approval.group+'/';return {read:after=>localJson(port,ws,root+(after===null?'tail':String(after)),auth.token),...(explicit?{send:payload=>localJson(port,ws,'/runtime/de-group-reply',auth.token,payload)}:{})}
}
async function main(){
 need(process.platform==='linux'&&process.getuid()>0&&!existsSync('/mnt')&&Object.keys(networkInterfaces()).every(x=>x==='lo'));const chunks=[];let size=0;for await(const c of process.stdin){size+=c.length;need(size<=8192);chunks.push(c)}const f=JSON.parse(Buffer.concat(chunks));need(keys(f,['binding','approval','device_token','im_base']));const {binding,approval}=f,scope={binding,approval};const connect=()=>openNativePeer(f);
 need(process.argv.length===2 || (process.argv.length===3&&process.argv[2]==='--clause-indices'));
 const deadline=Date.now()+60000;let done=false;process.once('SIGTERM',()=>{done=true});
 await runObserver(scope,{connect,clauseIndices:process.argv[2]==='--clause-indices',verify:s=>!!readInstalledRoute(s),decide:routeInstalledGroup,stop:()=>done||Date.now()>=deadline,pause:()=>sleep(350),emit:r=>process.stdout.write(JSON.stringify(r)+'\n')});
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){try{await main()}catch{process.stderr.write('GROUP_OBSERVATION_UNAVAILABLE\n');process.exitCode=2}}
