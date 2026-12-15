// Process-local negative gate. Never reconstruct a candidate from a public receipt.
import {createHash} from 'node:crypto';
const id=v=>typeof v==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(v);
const hash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const uuid=v=>typeof v==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(v);
const integer=v=>Number.isSafeInteger(v)&&v>0;
const keys=(o,names)=>o && typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).length===names.length&&names.every(k=>Object.hasOwn(o,k));
function need(value){if(!value)throw Error('CANDIDATE_INVALID')}
function snapshot(scope,page,ops,pin){
 const {binding:b,approval:a}=scope,t=b.target;need(hash(pin)&&integer(a.expires)&&Date.now()<a.expires*1000&&integer(b.revision)&&integer(a.route_revision)&&[t.tenant,t.workspace,t.employee,t.host,t.instance,b.computer,b.assignment,a.group].every(id)&&[b.digest,b.public,a.route_digest].every(hash));
 const scopeKeys={workspace:t.workspace,employee:t.employee,computer:b.computer,assignment:b.assignment,group:a.group};need(keys(page,[...Object.keys(scopeKeys),'next','basis','message'])&&Object.entries(scopeKeys).every(([k,v])=>page[k]===v));const m=page.message,x=page.basis;
 need(keys(x,['clock','roster','tail'])&&uuid(x.clock)&&uuid(x.roster)&&integer(page.next)&&x.tail===page.next&&keys(m,['id','sequence','author','body','agents'])&&id(m.id)&&m.sequence===page.next&&id(m.author)&&typeof m.body==='string'&&m.body.length>0&&m.body.length<=4000&&Array.isArray(m.agents)&&m.agents.every(id)&&m.agents.length<=128&&new Set(m.agents).size===m.agents.length&&m.agents.includes(t.employee)&&!m.agents.includes(m.author));
 const members=[{id:m.author,kind:'human'},...m.agents.map(id=>({id,kind:'agent'}))];const v=ops.decide(scope,{orgId:t.workspace,id:a.group,members},{orgId:t.workspace,groupId:a.group,kind:'text',authorId:m.author,text:m.body},{clauseIndices:true});need(v?.action==='work'&&typeof v.text==='string'&&v.text.length&&Array.isArray(v.clauses)&&v.clauses.length&&v.clauses.every((c,i)=>Number.isSafeInteger(c)&&c>=0&&c<m.body.split(/[;；\n]/u).length&&(!i||v.clauses[i-1]<c)));
 const info={root:m.id,sequence:m.sequence,clauses:[...v.clauses],messageVersion:x.clock,memberVersion:x.roster,routeRevision:a.route_revision,routeDigest:a.route_digest,envelope:pin};
 // Do not expose a hash of potentially guessable private text or return the selected text.
 const fingerprint=createHash('sha256').update(JSON.stringify([scope,info,m.author,m.body,[...m.agents].sort(),v.text])).digest('hex');return {info,fingerprint};
}
export function openCandidate(scope,page,ops){
 try{
  const locked=structuredClone(scope),pin=ops.installed(locked);const initial=snapshot(locked,page,ops,pin);need(ops.installed(locked)===pin);let invalid=false,busy=false;
  return Object.freeze({describe:()=>structuredClone(initial.info),async recheck(){
   if(invalid||busy){invalid=true;return 'invalidated'}busy=true;
   try{need(ops.installed(locked)===pin&&Date.now()<locked.approval.expires*1000);const now=await ops.read(initial.info.sequence-1);need(!invalid&&ops.installed(locked)===pin&&snapshot(locked,now,ops,pin).fingerprint===initial.fingerprint&&ops.installed(locked)===pin&&Date.now()<locked.approval.expires*1000);return 'unchanged_readonly'}
   catch{invalid=true;return 'invalidated'}finally{busy=false}
  }});
 }catch{return null}
}
