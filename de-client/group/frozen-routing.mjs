// Explicit pre-dispatch adapter only. The expected pin and scope must come from the
// trusted deployment, not the event or the candidate, and current members from authenticated IM.
import {createHash} from 'node:crypto';
import {groupDecision} from './addressing.mjs';
const quiet=Object.freeze({action:'yield'});
const id=x=>typeof x==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(x);
const keys=(o,list)=>o && Object.getPrototypeOf(o)===Object.prototype && Object.keys(o).length===list.length && list.every(k=>Object.hasOwn(o,k));
export function routeFrozenGroup(bytes,expected,room,event,detail={}){
  if(!(bytes instanceof Uint8Array)||!bytes.length||bytes.length>192000||!expected||![expected.tenant,expected.workspace,expected.employee,expected.group].every(id)||!Number.isSafeInteger(expected.revision)||expected.revision<=0||typeof expected.digest!=='string'||!/^([a-f0-9]{64})$/.test(expected.digest))return quiet;
  if(createHash('sha256').update(bytes).digest('hex')!==expected.digest)return quiet;
  let s;try{s=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes))}catch{return quiet}
  if(!keys(s,['format','revision','tenant','mode','config'])||s.format!=='de-group-routing/1'||s.tenant!==expected.tenant||s.revision!==expected.revision||!['mentions_only','mentions_and_aliases'].includes(s.mode))return quiet;
  const c=s.config;if(!keys(c,['orgId','groupId','employees','contactId'])||c.orgId!==expected.workspace||c.groupId!==expected.group||room?.orgId!==c.orgId||room?.id!==c.groupId||!Array.isArray(room.members)||!room.members.every(m=>m&&id(m.id)&&['agent','human'].includes(m.kind))||!Array.isArray(c.employees)||c.employees.length>64)return quiet;
  const ids=new Set();for(const e of c.employees){if(!keys(e,['id','aliases'])||!id(e.id)||ids.has(e.id)||!Array.isArray(e.aliases)||e.aliases.length>8||e.aliases.some(a=>typeof a!=='string'||!a.trim()||a!==a.trim()||a.normalize('NFKC')!==a||a.length>48||/[@;,，；:：、"`“”「」『』\p{C}]/u.test(a)))return quiet;ids.add(e.id)}
  if(!ids.has(expected.employee)||(c.contactId!==null&&!ids.has(c.contactId))||!event||typeof event.text!=='string'||event.text.length>4000)return quiet;
  // Filter inside the single parser: indices must still refer to original clauses.
  return groupDecision({employeeId:expected.employee,config:c,room,event},{colleague:detail.colleague,openRoom:detail.openRoom===true,freeAddress:detail.freeAddress===true,namedMentions:detail.namedMentions===true,mentionsOnly:s.mode==='mentions_only',clauseIndices:detail.clauseIndices===true});
}
