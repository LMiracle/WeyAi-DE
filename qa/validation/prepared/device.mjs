// Test employee. The parent supplies only IM handles; it cannot supply authors or drafts.
import assert from 'node:assert/strict';
import {appendFileSync,readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {client,cleanEnv} from './http.mjs';
import {Recovery} from './recovery.mjs';
import {readWeeklySales} from './core.mjs';
import {currentDirectRecipient} from './current-authority.mjs';
const emp='A-sales',file=n=>join(process.env.HOME,n);
const log=(op,id,more={})=>appendFileSync(file('ops.jsonl'),JSON.stringify({op,id,pid:process.pid,...more})+'\n');
const send=(kind,extra={})=>process.send({kind,...extra});let api,device,jwt;
async function cli(argv){const r=await api('/runtime/cli',jwt,{argv});assert.equal(r.exitCode,0);return r}
const list=async(argv)=>JSON.parse((await cli([...argv,'--json'])).text);
const ask={'A-requester':'请汇总本周净额。','A-manager':'请按区域列出本周净额。'};
async function consume(event,live,onReady){const db=new Recovery(file('recovery.db'),{org:'A',employee:emp});
 const {id,room,author}=event;
 async function permitted(phase){const [members,activePeople,assigned]=await Promise.all([list(['members',room]),list(['participants']),api('/api/computers/me/agents',device)]);
   const ok=currentDirectRecipient({employeeId:emp,recipientId:author,members,activePeople,assigned});log('audience',id,{phase,ok,listed:members.some(m=>m.id===author),active:activePeople.some(p=>p.id===author)});
   if(!ok)return false;
   return (await list(['messages',room])).some(m=>m.id===id && m.kind==='text' && m.author_id===author && m.body===ask[author]);}
 try{return await db.process({...event,source:live?'live':'catchup'},{authorize:async(_,phase)=>{if(!await permitted(phase))return false;if(live&&phase==='deliver'){onReady(id);await new Promise(()=>{})}return true},
   produce:async()=>{log('produce',id);assert.ok(live);const args={dataset:'weekly-sales',view:author==='A-requester'?'total':'region'};const v=await readWeeklySales({sessionId:'qa-recovery',callId:id},args,{deploymentRoot:new URL('./cfg/',import.meta.url).pathname,dataRoot:new URL('./tables/',import.meta.url).pathname,audit:a=>log(a.type,id,a.file?{file:a.file}:{})});return JSON.stringify(v)},
   post:async(_,draft)=>{if(!await permitted('post'))throw Error('NO_AUDIENCE');log('post',id);const r=await cli(['reply',room,draft,'--quote',id]);const [s]=r.sideEffects;assert.equal(r.sideEffects.length,1);assert.deepEqual([s.companyId,s.authorId,s.conversationId,s.quotedMessageId],['A',emp,room,id]);return s.messageId},
   lookup:async()=>{log('lookup',id);throw Error('UNEXPECTED_LOOKUP')}
 })}finally{db.close()}}
process.on('message',async m=>{try{
 if(m.op==='pair'){cleanEnv();api=client(m.url);const p=await api('/api/computers/pair',null,{code:m.code,hostName:'prepared-device',engines:['claude']});assert.equal(p.companyId,'A');writeFileSync(file('device-only'),p.deviceToken,{flag:'wx',mode:0o600});return send('paired',{id:p.computerId})}
 if(m.op==='activate'){cleanEnv();api=client(m.url);device=readFileSync(file('device-only'),'utf8');assert.deepEqual((await api('/api/computers/me/agents',device)).map(a=>a.id),[emp]);jwt=(await api('/api/agents/A-sales/runtime-token',device,{})).token;assert.equal(JSON.parse((await cli(['whoami','--json'])).text).id,emp);return send('ready',{pid:process.pid})}
 if(m.op==='prepare'){assert.equal(m.handles.length,2);const events=[];for(const {room,id} of m.handles){const row=(await list(['messages',room])).find(m=>m.id===id);assert.ok(row&&row.kind==='text'&&ask[row.author_id]===row.body);events.push({org:'A',employee:emp,room,id,author:row.author_id,human:true,direct:true})}writeFileSync(file('anchors'),JSON.stringify(events),{flag:'wx'});const waiting=new Set();const barrier=id=>{waiting.add(id);if(waiting.size===2)send('prepared',{ids:[...waiting]})};await Promise.all(events.map(e=>consume(e,true,barrier)));throw Error('UNRELEASED_BARRIER')}
 assert.equal(m.op,'restore');const events=JSON.parse(readFileSync(file('anchors'),'utf8'));const results=[];for(const e of events){const first=await consume(e,false);const replay=await consume(e,false);assert.deepEqual(replay,first);results.push({id:e.id,...first})}process.send({kind:'restored',results},()=>process.exit(0));
}catch(e){process.send({kind:'error',line:e.stack?.match(/device\.mjs:(\d+)/)?.[1]},()=>process.exit(2))}});process.on('disconnect',()=>process.exit(2));
