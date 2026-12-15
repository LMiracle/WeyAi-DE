import test from 'node:test';
import assert from 'node:assert/strict';
import {groupDecision} from '../../../de-client/group/addressing.mjs';
const config={orgId:'A',groupId:'g',employees:[{id:'s',aliases:['销售','核算']},{id:'f',aliases:['财务','核算']}],contactId:'s'};
const room={orgId:'A',id:'g',members:[{id:'s',kind:'agent'},{id:'f',kind:'agent'},{id:'h',kind:'human'}]};
const event={kind:'text',authorId:'h',orgId:'A',groupId:'g'};
const decide=(text,id,patch={},r=room,c=config)=>groupDecision({employeeId:id,config:c,room:r,event:{...event,text,...patch}});
const actions=(text,patch={},r=room,c=config)=>['s','f'].map(id=>decide(text,id,patch,r,c).action);
for(const [label,s,expected] of [
 ['explicit','@f 请核对退款。',['yield','work']],['role','财务，帮我核对退款。',['yield','work']],
 ['human','@h 请联系财务。',['yield','yield']],['statement','这份表是财务做的',['yield','yield']],
 ['statement starts with role','财务请假了。',['yield','yield']],['chatter','周末见。',['yield','yield']],
 ['overlap','核算，请核对退款。',['clarify','yield']],['ambiguous pronoun','你们谁来核对退款？',['clarify','yield']],
 ['quoted','他说：“财务，请核对退款。”',['yield','yield']],['unknown mention','@ff 请核对退款。',['yield','yield']],
 ['role quoted inside statement','“财务，请核对退款；销售，请统计。”是旧消息。',['yield','yield']]])
 test(label,()=>assert.deepEqual(actions(s),expected));
test('two separate tasks; no sharing the other clause',()=>{let s='销售，请统计销售；财务，请核对退款。';assert.deepEqual(actions(s),['work','work']);assert.doesNotMatch(decide(s,'f').text,/销售/);assert.doesNotMatch(decide(s,'s').text,/退款/)});
test('machine and system never initiate work or clarification',()=>{for(const p of [{authorId:'s'},{authorId:'f'},{authorId:'unknown'},{kind:'joined'}])assert.deepEqual(actions('@f 请核对退款。',p),['yield','yield'])});
test('revoked member, different company or conversation, unknown contact',()=>{for(const p of [{orgId:'B'},{groupId:'else'}])assert.deepEqual(actions('@f 请核对退款。',p),['yield','yield']);assert.deepEqual(actions('@f 请核对退款。',{}, {...room,members:room.members.filter(x=>x.id!=='f')}),['yield','yield']);assert.deepEqual(actions('核算，请核对。',{},room,{...config,contactId:'h'}),['yield','yield'])});
