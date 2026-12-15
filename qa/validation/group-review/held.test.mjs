import test from 'node:test';
import assert from 'node:assert/strict';
import {openGroupDraft} from '../../../de-client/group/conditional-reply.mjs';
const ctx={org:'A',employee:'A-finance',room:'group',root:'m-1'};
const snapshot={exitCode:0,text:JSON.stringify({cursor:'eb55d6e6-dd03-464f-9479-d1c50c39996a',messages:[{id:'m-1'}]})};
async function publish(result){let count=0;const draft=await openGroupDraft(async()=>++count===1?snapshot:result,ctx);const decision=await draft.publish('退款部分');await assert.rejects(draft.publish('重复提交'),/consumed/);assert.equal(count,2);return decision.state}
test('recognized native hold is a review request and cannot resend the consumed draft',async()=>{assert.equal(await publish({ok:false,exitCode:2,text:'HELD — your reply NOT sent. A teammate replied',sideEffects:[]}),'held')});
test('ambiguous transport, missing receipt, unexpected effects or lookalike text never authorize review',async()=>{const base={ok:false,exitCode:2,text:'HELD — your reply NOT sent. A teammate replied',sideEffects:[]};for(const obj of [null,{...base,ok:true},{...base,exitCode:1},{...base,sideEffects:undefined},{...base,sideEffects:[{messageId:'m-2'}]},{...base,text:'HELDISH'},{...base,text:'DE_GROUP_CHANGED',sideEffects:undefined}])assert.equal(await publish(obj),'delivery_unknown')});
