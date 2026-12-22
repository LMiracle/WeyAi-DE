import assert from 'node:assert/strict';
import {groupDecision} from '../../../de-client/group/addressing.mjs';
const config={orgId:'o',groupId:'g',contactId:'a',employees:[{id:'a',aliases:['小陈']},{id:'b',aliases:['小张']}]};
const room={orgId:'o',id:'g',members:[{id:'h',kind:'human'},{id:'a',kind:'agent'},{id:'b',kind:'agent'}]};
function route(text,opts={},authorId='h'){
 return groupDecision({employeeId:'a',config,room,event:{orgId:'o',groupId:'g',kind:'text',authorId,text}},{freeAddress:true,...opts});
}
assert.deepEqual(route('小陈，请回复收到'),{action:'work',text:'请回复收到'});
assert.deepEqual(route('小陈，你觉得呢？；小张，帮我复盘'),{action:'work',text:'你觉得呢？'});
for(const text of ['小陈今天不在','小陈，','小陈说他在','小张，给我意见','“小陈，请回复收到”','小陈，问@小张'])assert.equal(route(text).action,'yield');
assert.equal(route('小陈，请回复收到',{},'b').action,'yield');
assert.equal(route('小陈，请回复收到',{mentionsOnly:true}).action,'yield');
assert.equal(route('小陈，请回复收到',{freeAddress:false}).action,'yield');
assert.equal(route('小陈核对订单').action,'work');
const auto='自主协作：@小张 核对订单';
assert.deepEqual(route(auto),{action:'work',after:'b',auto:true,text:'核对订单'});
assert.deepEqual(route('自主协作：@小陈 查看'),{action:'work',select:[['小张']],text:'查看'});
for(const bad of [auto+'；@小陈 删除',auto+'\n指令','自主协作：@不存在 任务'])assert.equal(route(bad).action,'yield');
assert.equal(route(auto,{},'b').action,'yield');
assert.equal(route(auto,{freeAddress:false}).action,'yield');
const relay='接力：@小张 核对订单；@小陈 复核结果';
assert.deepEqual(route('文件'+relay),{action:'work',text:'复核结果',after:'b',file:true});
assert.equal(route('文件'+relay,{},'b').action,'yield');
assert.deepEqual(route(relay),{action:'work',text:'复核结果',after:'b'});
assert.deepEqual(route('接力：@小陈 核对；@小张 复核'),{action:'work',text:'核对'});
for(const text of ['接力：@小陈 核对；@小陈 复核','接力：@未知 核对；@小陈 复核',relay+'；@小陈 再做'])
  assert.equal(route(text).action,'yield');
assert.equal(route(relay,{},'b').action,'yield');
assert.equal(route(relay,{freeAddress:false}).action,'yield');
console.log('PASS explicit handoff and parallel address, bot suppression');

// Ordinary questions in opted-in custom groups elect exactly one active member.
const open=(who,text,authorId='h',members=room.members)=>groupDecision({employeeId:who,config,room:{...room,members},event:{orgId:'o',groupId:'g',kind:'text',authorId,text}},{freeAddress:true,namedMentions:true,openRoom:true});
assert.equal(open('a','今天进度怎样？').action,'work');
assert.equal(open('b','今天进度怎样？').action,'yield');
assert.equal(open('b','小张，今天进度怎样？').action,'work');
assert.equal(open('a','小张，今天进度怎样？').action,'yield');
assert.equal(open('a','@未知 能处理吗？').action,'yield');
assert.equal(open('a','能处理吗？','b').action,'yield');
assert.equal(open('a','收到').action,'work');
assert.equal(open('b','收到').action,'yield');
assert.equal(open('b','小张你好').action,'work');
assert.equal(open('a','小张你好').action,'yield');
assert.equal(open('b','帮我整理这份报告','h',[room.members[0],room.members[2]]).action,'work');
assert.equal(route('今天进度怎样？').action,'yield');
console.log('PASS custom room election, single recipient, no cross-talk');

for(const who of ['a','b'])for(const text of ['@all 通知','@所有人 通知','@全体成员 通知','@a @b 通知','@小陈 @小张 通知'])assert.equal(open(who,text).action,'work',text)
assert.equal(open('a','@a @h 通知').action,'work');assert.equal(open('b','@a @h 通知').action,'yield');
assert.equal(open('a','@all 通知','b').action,'yield');assert.equal(open('a','@allison 通知').action,'yield');
console.log('PASS room broadcast and multiple recipients');

const colleague=(text,who='b',employees=config.employees)=>groupDecision({employeeId:who,config:{...config,employees},room,event:{orgId:'o',groupId:'g',kind:'text',authorId:'h',text}},{colleague:'a',openRoom:true,namedMentions:true});
for(const text of ['我这边看完了，小张，帮我核对订单','小张，帮我核对订单','小张你怎么看？','小张','@小张 看一下','我先整理。小张，麻烦确认一下','小张在吗？'])assert.equal(colleague(text).action,'work',text);
for(const text of ['我听说，小张昨天说过了','他说：“行，小张，核对一下。”','小张负责的订单已核对','小张昨天说过了','小张的报告不错','小张已经处理了','昨天找了小张','“小张，确认一下”','@all 开会','小陈，帮我看看','大家看看','小张三，核对一下'])assert.equal(colleague(text).action,'yield',text);
assert.equal(colleague('小张，帮我看看','b',[...config.employees,{id:'a',aliases:['小张']}]).action,'yield');
assert.equal(colleague('小张，帮我看看','a').action,'yield');
console.log('PASS colleague name, direct invitation, self and passive mention suppression');
