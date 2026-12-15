import assert from 'node:assert/strict';import {createHash} from 'node:crypto';import * as x from '../../../de-client/conversation/legacy-text-read.mjs';
const h=v=>createHash('sha256').update(v).digest('hex'),sid='de-'+'a'.repeat(24),pin={session:sid,message:'fixture',question_sha256:h('Q'),answer_sha256:h('A')};const hdr={id:sid,version:4,cwd:'/work',isSeeded:false,delegationDepth:0};let meta={header:hdr,formatStatus:'migration-required',location:{kind:'jsonl',path:`/work/dsh/sessions/--work--/${sid}/session.v3.jsonl`}};
const rows=[['turn/start',{turn:1}],['user/message',{id:'fixture',source:{kind:'user'},role:'user',content:[{type:'text',text:'Q'}]}],['assistant/message',{turn:1,message:{role:'assistant',content:[{type:'text',text:'A'}]}}],['turn/end',{turn:1,reason:{kind:'completed'}}]].map(([type,data],seq)=>({type,data,seq}));let opens=0,closes=0;const svc={stat:async()=>meta,open:async(id,access)=>{assert.equal(access,'read');opens++;return {id,header:hdr,access,read:async()=>({events:rows}),close:async()=>{closes++}}}};const inspect=(phase='prepare')=>x.inspectHistoricalText(svc,pin,phase);
switch(process.argv[2]){
case 'prepared':{let r=await inspect();assert.equal(r.source_file_generation,3);assert.equal(r.logical_generation,4);assert.equal(r.message,pin.message);assert.equal(r.answer_sha256,pin.answer_sha256);assert.equal(r.events,4);assert.deepEqual([opens,closes],[1,1]);break;}
case 'published':meta.formatStatus='current';meta.location.path=meta.location.path.replace('.v3.','.v4.');assert.equal((await inspect('published')).source_file_generation,4);break;
case 'status_is_not_artifact':meta.location.path=meta.location.path.replace('.v3.','.v4.');await assert.rejects(inspect);assert.equal(opens,0);break;
case 'different_session':meta.location.path=meta.location.path.replace(sid,'other');await assert.rejects(inspect);break;
case 'no_custom_generation':await assert.rejects(inspect('select-latest'));break;
case 'no_new_turn':rows.push({type:'turn/start',data:{turn:2},seq:4});await assert.rejects(inspect);assert.equal(closes,1);break;
case 'wrong_origin':rows[1].data.source={kind:'plugin:history'};await assert.rejects(inspect);break;
case 'wrong_content':rows[2].data.message.content[0].text='different';await assert.rejects(inspect);break;
case 'no_effects':rows[1].type='tool/call';await assert.rejects(inspect);break;
default:throw Error('case');}
