import assert from 'node:assert/strict';import {createHash} from 'node:crypto';import * as upgrade from '../../../de-client/conversation/upgrade-turn-read.mjs';
const h=b=>createHash('sha256').update(b).digest('hex'),sid='de-'+'0'.repeat(24),mid='sdk-one',bytes=Buffer.from('solo'),file={attachmentId:'sha256:'+h(bytes),bytes:4,name:'note.txt'};
const p={session:sid,message:mid,generation:4,question_sha256:h('ask'),answer_sha256:h('done'),file};let closed=0;
const head={id:sid,version:4,isSeeded:false,delegationDepth:0,cwd:'/work'};
const rows=[{type:'turn/start',data:{turn:1}},{type:'user/message',data:{id:mid,source:{kind:'user'},role:'user',content:[{type:'text',text:'ask'},{type:'file',attachment:file}]}},{type:'assistant/message',data:{turn:1,message:{role:'assistant',content:[{type:'text',text:'done'}]}}},{type:'turn/end',data:{turn:1,reason:{kind:'completed'}}}].map((v,seq)=>({...v,seq}));const handle={id:sid,header:head,access:'read',read:async()=>({events:rows}),close:async()=>{closed++}};
let persistence={open:async(s,mode)=>{assert.equal(s,sid);assert.equal(mode,'read');return handle}};const read=()=>upgrade.inspectTurn(persistence,p);
switch(process.argv[2]){
case 'exact':{const out=await read();assert.deepEqual(out,{session:sid,message:mid,generation:4,question_sha256:h('ask'),answer_sha256:h('done'),file,events:4});assert.equal(closed,1);break;}
case 'wrong_generation':head.version=5;await assert.rejects(read);assert.equal(closed,1);break;
case 'wrong_message':rows[1].data.id='other';await assert.rejects(read);break;
case 'wrong_file':rows[1].data.content[1].attachment={...file,name:'other.txt'};await assert.rejects(read);break;
case 'wrong_reply':rows[2].data.message.content[0].text='substituted';await assert.rejects(read);break;
case 'unfinished':rows.pop();await assert.rejects(read);break;
case 'discontinuous':rows[2].seq=7;await assert.rejects(read);break;
case 'read_failure':handle.read=async()=>{throw Error('private diagnostic')};await assert.rejects(read, {message:'UPGRADE_TURN_UNAVAILABLE'});assert.equal(closed,1);break;
case 'unapproved_effect':rows.splice(2,0,{type:'tool/call',data:{}});rows.forEach((r,i)=>r.seq=i);await assert.rejects(read);break;
default:throw Error('case');}
