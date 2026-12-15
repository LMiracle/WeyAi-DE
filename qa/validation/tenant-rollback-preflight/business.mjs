// Isolated fixture. Only the two fixed fixture origins and the one pinned follow-up reader/writer.
import {readFileSync} from 'node:fs';
import {createHash,randomUUID} from 'node:crypto';
import assert from 'node:assert/strict';
import {registerFollowup,lookupFollowup} from './followup-work.mjs';
const input=JSON.parse(readFileSync(0,'utf8'));const hash=x=>createHash('sha256').update(x).digest('hex');
if(input.op==='read_copies'){
 const [first,second]=input.expected,lookup=(name,row)=>lookupFollowup('/copies/'+name+'.sqlite',row.request);
 assert.deepEqual(lookup('before',first),{...first.request,recordId:first.recordId});assert.equal(lookup('before',second),null);for(const r of [first,second])assert.deepEqual(lookup('current',r),{...r.request,recordId:r.recordId});console.log(JSON.stringify({old_readable:1,new_readable:2,new_missing_from_before:1}));
}else{
 const {inboxStep}=await import('./history-inbox.mjs');const {runHistoryEffect}=await import('./history-effect.mjs');const {verifiedHistoryScope}=await import('./history-position.mjs');const {scope,sequence,op}=input;assert.equal(op,'add');assert.ok([1,2].includes(sequence));const m={id:'m-'+sequence,sequence,author:'owner',text:'synthetic follow-up '+sequence},t=scope.binding.target;
 const frame={workspace:t.workspace,employee:t.employee,computer:scope.binding.computer,assignment:scope.binding.assignment,group:scope.approval.group,roster:input.roster};const ops={pin:()=>input.envelope,connect:async()=>({read:async p=>{if(!p)return {...frame,next:0};assert.equal(p.sequence,sequence-1);return {...frame,next:sequence,message:m}}})};const pos='/state/group.sqlite';if(sequence===1)assert.equal((await inboxStep(pos,scope,ops,{op:'offer'})).state,'initialized');const offer=await inboxStep(pos,scope,ops,{op:'offer'});assert.equal(offer.state,'offered');const {ticket}=offer;assert.equal((await inboxStep(pos,scope,ops,{op:'accept',ticket})).state,'accepted');const binding=verifiedHistoryScope(scope,ops).binding;const grant={format:'de-history-effect/1',approvalId:randomUUID(),action:'sales.followup.register',ticket,binding,messageId:m.id,bodySha256:hash(m.text),due:'2027-01-05',expires:scope.approval.expires};let request,calls=0;const result=await runHistoryEffect(pos,scope,ops,{mode:'execute',ticket,grant},r=>{calls++;request=r;return registerFollowup('/work/business.sqlite',r)});assert.equal(result.state,'completed');assert.equal(calls,1);console.log(JSON.stringify({request,recordId:result.recordId,calls,binding}));
}
