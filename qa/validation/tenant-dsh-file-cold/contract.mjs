import assert from 'node:assert/strict';import {createHash} from 'node:crypto';import * as api from '../../../de-client/conversation/dsh-file-cold.mjs';
const h=b=>createHash('sha256').update(b).digest('hex'), bytes=Buffer.from('synthetic-data'),ref={attachmentId:'sha256:'+h(bytes),name:'note.txt',bytes:bytes.length};
const scope={tenant:'t1',workspace:'w1',employee:'sales',instance:'seat1',room:'dm'},sid='de-'+'a'.repeat(24),mid='origin-sdk';
const log=(reference=ref,source='user')=>Buffer.from([{type:'session',id:sid,version:4,isSeeded:false,delegationDepth:0,cwd:'/work'},{type:'user/message',data:{id:mid,role:'user',source:{kind:source},content:[{type:'text',text:'fixture'},{type:'file',attachment:reference}]}},{type:'turn/end',data:{reason:{kind:'completed'}}}].map(x=>JSON.stringify(x)).join('\n')+'\n');
const baseline=log(),grant={format:'de-dsh-file-read/1',scope,session:sid,message:mid,log_sha256:h(baseline),file:ref,issued:100,expires:160,active:true,grant_id:'grant-one'};
let checks=0,opens=0;let ctx={scope,currentGrant:()=>{checks++;return structuredClone(grant)},clock:()=>120,readLog:()=>baseline,openStream:async function*(){opens++;yield bytes}};
const read=()=>api.readGrantedFile(ctx);
switch(process.argv[2]){
 case 'exact': assert.deepEqual(await read(),bytes);assert.equal(checks,2);assert.equal(opens,1);break;
 case 'deny':ctx.currentGrant=()=>null;await assert.rejects(read);assert.equal(opens,0);break;
 case 'cross_scope':ctx.scope={...scope,tenant:'another'};await assert.rejects(read);assert.equal(opens,0);break;
 case 'wrong_log':ctx.readLog=()=>Buffer.concat([baseline,Buffer.from(' ')]);await assert.rejects(read);assert.equal(opens,0);break;
 case 'not_user':{let b=log(ref,'plugin:note');ctx.readLog=()=>b;ctx.currentGrant=()=>({...grant,log_sha256:h(b)});await assert.rejects(read);assert.equal(opens,0);break;}
 case 'other_message':ctx.currentGrant=()=>({...grant,message:'different'});await assert.rejects(read);assert.equal(opens,0);break;
 case 'unsafe_name':ctx.currentGrant=()=>({...grant,file:{...ref,name:'../note.txt'}});await assert.rejects(read);assert.equal(opens,0);break;
 case 'stream_error':ctx.openStream=async function*(){yield bytes;throw Error('late integrity failure')};await assert.rejects(read);break;
 case 'bad_bytes':ctx.openStream=async function*(){yield Buffer.alloc(bytes.length)};await assert.rejects(read);break;
 case 'oversize':ctx.openStream=async function*(){yield Buffer.alloc(bytes.length+1)};await assert.rejects(read);break;
 case 'revoked_late':ctx.currentGrant=()=>++checks===1?grant:null;await assert.rejects(read);assert.equal(opens,1);break;
 case 'expired_late':ctx.clock=()=>checks<2?120:160;await assert.rejects(read);break;
 default:throw Error('case');}
