// Test-only employee. No database credentials, model implementation, or sales tables here.
import assert from 'node:assert/strict';
import {appendFileSync,readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {join} from 'node:path';
import {client,cleanEnv} from './http.mjs';
import {Recovery} from './recovery.mjs';
import {afterAnchor} from './window.mjs';
const home=n=>join(process.env.HOME,n), org='A', employee='A-sales', author='A-requester', question='汇总本周销售净额。';
const emit=(op,data={})=>new Promise((ok,no)=>process.send({op,...data},e=>e?no(e):ok()));
let api,device,computer,jwt,session,room,waiter;
function handoff(op){assert.ok(!waiter);return new Promise(ok=>waiter={op,ok})}
const cli=async argv=>{const r=await api('/runtime/cli',jwt,{argv});assert.equal(r.exitCode,0);return r};
const list=async(verb)=>JSON.parse((await cli([verb,room,'--json'])).text);
const journal=(k,id)=>appendFileSync(home('operations.ndjson'),JSON.stringify([k,id,process.pid])+'\n');
async function stream(url){const ctl=new AbortController(),r=await fetch(url+'/runtime/wake-stream',{headers:{authorization:'Bearer '+jwt},signal:ctl.signal,redirect:'error'});assert.equal(r.status,200);const rd=r.body.getReader(),dec=new TextDecoder();let buf='';
 async function next(kind){const t=setTimeout(()=>ctl.abort(),20000);try{for(;;){let i;while((i=buf.indexOf('\n\n'))>=0){const b=buf.slice(0,i);buf=buf.slice(i+2);if(b.startsWith('event: '+kind+'\n'))return JSON.parse(b.split('\ndata: ')[1])}const x=await rd.read();assert.ok(!x.done);buf+=dec.decode(x.value,{stream:true});assert.ok(buf.length<65536)}}finally{clearTimeout(t)}}
 assert.equal((await next('ready')).agentId,employee);return {next,ctl}}
async function processMessage(op){const live=op==='first';let mark;
 if(live){const wake=await session.next('wake');assert.equal(wake.reason,'message.new');room=wake.conversationId;const [r,...rest]=await list('messages');assert.equal(rest.length,0);assert.equal(r.author_id,author);assert.equal(r.body,question);mark={org,employee,room,id:r.id,seq:r.sequence};writeFileSync(home('anchor.json'),JSON.stringify(mark),{flag:'wx'})}
 else {mark=JSON.parse(readFileSync(home('anchor.json')));room=mark.room;const rows=await list('messages');const after=afterAnchor({org,employee,room},mark,rows);assert.equal(after.length,1);assert.equal(after[0].author_id,employee);assert.equal(after[0].quoted_message_id,mark.id)}
 const db=new Recovery(home('recovery.db'),{org,employee});const event={org,employee,room,id:mark.id,author,human:true,direct:true,source:live?'live':'catchup'};
 try {const result=await db.process(event,{
  authorize:async e=>{const members=await list('members');return members.length===2&&members.some(m=>m.id===author&&m.kind==='human')&&members.some(m=>m.id===employee&&m.kind==='agent')&&(await list('messages')).some(m=>m.id===e.id&&m.author_id===author&&m.kind==='text'&&m.body===question)},
  produce:async e=>{journal('produce',e.id);assert.ok(live);const reply=handoff('answer');await emit('prompt',{source:{org,employee,room,id:e.id,author,text:question}});return (await reply).text},
  post:async(e,draft)=>{journal('post',e.id);assert.ok(live);const r=await cli(['reply',room,draft,'--quote',e.id]);const [s]=r.sideEffects;assert.equal(r.sideEffects.length,1);const effect=Object.fromEntries(['companyId','authorId','conversationId','quotedMessageId','messageId'].map(k=>[k,s[k]]));assert.deepEqual([s.companyId,s.authorId,s.conversationId,s.quotedMessageId],[org,employee,room,e.id]);const barrier=handoff('crash');await emit('committed',{effect});await barrier;process.exit(23)},
  lookup:async(e,draft)=>{journal('lookup',e.id);assert.ok(!live);const rs=(await list('messages')).filter(m=>m.kind==='text'&&m.author_id===employee&&m.quoted_message_id===e.id&&m.body===draft);assert.equal(rs.length,1);return rs[0].id}
 });assert.equal(op,'recover');assert.equal(result.state,'sent');return result}finally{db.close()}}
process.on('message',async m=>{try{
 if(waiter){assert.equal(m.op,waiter.op);const w=waiter;waiter=null;w.ok(m);return}
 if(m.op==='pair'){cleanEnv();api=client(m.url);const p=await api('/api/computers/pair',null,{code:m.code,hostName:'a05-test-device',engines:['claude']});assert.equal(p.companyId,org);({deviceToken:device,computerId:computer}=p);writeFileSync(home('device-only'),JSON.stringify([computer,device]),{flag:'wx',mode:0o600});await emit('paired',{computer});return}
 if(m.op==='activate'||m.op==='restart'){if(m.op==='restart'){cleanEnv();api=client(m.url);[computer,device]=JSON.parse(readFileSync(home('device-only')))}assert.deepEqual((await api('/api/computers/me/agents',device)).map(x=>x.id),[employee]);jwt=(await api('/api/agents/A-sales/runtime-token',device,{})).token;const who=JSON.parse((await cli(['whoami','--json'])).text).id;assert.equal(who,employee);session=await stream(m.url);await emit('ready',{who,computer,pid:process.pid,deviceHash:createHash('sha256').update(device).digest('hex')});return}
 assert.ok(['first','recover'].includes(m.op));const result=await processMessage(m.op);session.ctl.abort();await emit('result',{result});process.exit(0)
}catch(e){await emit('error',{line:e.stack?.match(/device\.mjs:(\d+)/)?.[1]});process.exit(2)}});process.on('disconnect',()=>process.exit(2));
