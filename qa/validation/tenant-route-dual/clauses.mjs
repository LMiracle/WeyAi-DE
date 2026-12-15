import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {groupDecision} from '../../../de-client/group/addressing.mjs';
import {routeFrozenGroup} from '../../../de-client/group/frozen-routing.mjs';
import {runObserver} from '../../../de-client/group/observe-installed-events.mjs';
const mode=process.argv[2],room={id:'desk',orgId:'ws',members:[{id:'h',kind:'human'},{id:'sales',kind:'agent'},{id:'fin',kind:'agent'}]},config={groupId:'desk',orgId:'ws',employees:[{id:'sales',aliases:['销售','运营']},{id:'fin',aliases:['财务','运营']}],contactId:'sales'},evt=text=>({kind:'text',text,authorId:'h',groupId:'desk',orgId:'ws'});
const args=(employeeId,text)=>({employeeId,config,room,event:evt(text)});const text='财务，请核对退款；销售，请统计销量；财务，请核对运费';
if(mode==='selection'){
 assert.deepEqual(groupDecision(args('fin',text),{clauseIndices:true}),{action:'work',text:'请核对退款；请核对运费',clauses:[0,2]});assert.deepEqual(groupDecision(args('sales',text),{clauseIndices:true}),{action:'work',text:'请统计销量',clauses:[1]});assert.deepEqual(groupDecision(args('sales',text)),{action:'work',text:'请统计销量'});
 for(const [id,action] of [['sales','clarify'],['fin','yield']])assert.deepEqual(groupDecision(args(id,'财务，请核对退款；运营，请核对库存'),{clauseIndices:true}),{action});
}
if(mode==='positions'){
 const body='\n@h 请看；;财务，请核对退款；@sales 请统计销量；@fin 请核对运费';const bytes=Buffer.from(JSON.stringify({format:'de-group-routing/1',tenant:'corp',revision:2,mode:'mentions_only',config}));const scope={tenant:'corp',workspace:'ws',group:'desk',revision:2,digest:createHash('sha256').update(bytes).digest('hex')};
 for(const [id,part,idx] of [['sales','请统计销量',4],['fin','请核对运费',5]])assert.deepEqual(routeFrozenGroup(bytes,{...scope,employee:id},room,evt(body),{clauseIndices:true}),{action:'work',text:part,clauses:[idx]});
}
if(mode==='receipt'){
 const observed=[],target={tenant:'corp',workspace:'ws',employee:'fin'},binding={target,computer:'d',assignment:'g'},approval={group:'desk',route_digest:'a'.repeat(64),expires:Math.floor(Date.now()/1000)+100},scope={binding,approval};let cnt=0;const base={workspace:'ws',employee:'fin',group:'desk',assignment:'g',computer:'d'};
 await runObserver(scope,{verify:()=>true,connect:async()=>({read:async n=>n===null?{...base,next:0}:{...base,next:1,message:{id:'m1',sequence:1,body:text,author:'h',agents:['sales','fin']}}}),stop:()=>cnt++>0,pause:async()=>{},clauseIndices:true,decide:(s,r,e,detail)=>groupDecision({employeeId:'fin',config,room:r,event:e},detail),emit:x=>observed.push(x)});
 assert.deepEqual(observed[1],{event:'observed',group:'desk',message:'m1',sequence:1,route_digest:approval.route_digest,action:'work',clauses:[0,2]});assert(!JSON.stringify(observed).includes('核对'));
}
console.log(JSON.stringify({ok:true,mode}));
