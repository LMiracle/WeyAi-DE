import test from 'node:test';import assert from 'node:assert/strict';
import {checkDraft} from '../../../de-client/group/draft.mjs';
const b={orgId:'A',groupId:'g',employeeId:'s',rootId:'r',cursor:'14',basis:[{id:'r',revision:'1'},{id:'other-root',revision:'3'}]};
for(const [name,edit] of Object.entries({corrected:{cursor:'15'},edited:{basis:[b.basis[0],{id:'other-root',revision:'4'}]},deleted:{basis:[b.basis[0]]},missingCursor:{cursor:null},revoked:{isMember:false},otherGroup:{groupId:'x'}}))test(name,()=>assert.notEqual(checkDraft(b,{...b,isMember:true,...edit}), 'conditional-only'));
test('only a conditional server path can finish; no transport in this module',()=>{assert.equal(checkDraft(b,{...b,isMember:true}),'conditional-only');assert.notEqual(checkDraft({...b,cursor:undefined},{...b,cursor:undefined,isMember:true}),'conditional-only')});
