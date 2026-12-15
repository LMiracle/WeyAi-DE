import assert from 'node:assert/strict';
import {once} from 'node:events';
import {readFileSync,writeSync} from 'node:fs';
import express from 'express';
import {api} from './server/src/api/router.js';
import {runtimeRouter} from './server/src/agents/runtime/server.js';
import {createSession} from './server/src/auth.js';
import {ensureSchemaOnce,seedCompanyWithAgent,seedUserMembership} from './server/src/__integration__/_helpers.js';
import {backfillStarterAgents} from './server/src/onboardCompany.js';
import {pool} from './server/src/db/pool.js';
import {client} from './http.mjs';
import {openGroupDraft} from './conditional-reply.mjs';
import {sendGroupContribution} from './contribution.mjs';
import {readWeeklySales} from './core.mjs';

const emit=(v:unknown)=>writeSync(3,JSON.stringify(v)+'\n');
const ids=['A-sales','A-finance'], humans=['test-owner','A-requester','A-observer'];
const roster=[...ids,...humans.slice(1)].sort();let stage='schema';
try {
  await ensureSchemaOnce();await pool.query(readFileSync('group-clock.sql','utf8'));
  for(const id of ids)await seedCompanyWithAgent({companyId:'A',agentId:id,agentEmail:id+'@test.invalid'});
  for(const id of humans)await seedUserMembership(id,'A',{displayName:id,email:id+'@test.invalid'});
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='A' AND user_id=ANY($1::text[])",[humans.slice(1)]);
  await backfillStarterAgents();const [owner,requester,observer]=await Promise.all(humans.map(async id=>(await createSession(id,{})).token));
  const app=express();app.use('/api',api);app.use('/runtime',runtimeRouter);const s=app.listen(0,'127.0.0.1');await once(s,'listening');const http=client('http://127.0.0.1:'+(s.address() as any).port);
  const room=(await http('/api/conversations',requester,{title:'退款与销售并行答复',members:[...ids,humans[2]]},[201])).id,path='/api/conversations/'+room+'/messages';
  const post=async(body:string)=>http(path,requester,{body},[202]);const cli:any={},devices:any={};
  async function pair(label:string){const {code}=await http('/api/computers',owner,{},[201]);return http('/api/computers/pair',null,{code,hostName:label,engines:['claude']})}
  stage='pair';await pair('bootstrap');
  for (const id of ids){const d=await pair('review-'+id);await http('/api/agents/'+id+'/computer',owner,{computerId:d.computerId,engine:'claude'});assert.deepEqual((await http('/api/computers/me/agents',d.deviceToken)).map((a:any)=>a.id),[id]);const token=(await http('/api/agents/'+id+'/runtime-token',d.deviceToken,{})).token;cli[id]=(argv:string[])=>http('/runtime/cli',token,{argv});const who=await cli[id](['whoami','--json']);assert.equal(JSON.parse(who.text).id,id);devices[id]=d.computerId}
  assert.notEqual(devices[ids[0]],devices[ids[1]]);
  const audit:any[]=[], phaseLog:any[]=[], attempts:any[]=[], reviews:any[]=[];const first='销售，请统计本周销售；财务，请核对本周退款。';const root=(await post(first)).id;
  let resolveRead:any,resolveContinue:any;const financeRead=new Promise(r=>resolveRead=r),proceed=new Promise(r=>resolveContinue=r);
  async function handle(id:string,origin:string,input:string,withdraw=false){
    const sessionId='qa-'+id,callId=origin+'.'+id;let reads=0;
    return sendGroupContribution({
      open:async()=>{const d=await openGroupDraft(cli[id],{org:'A',employee:id,room,root:origin});reads++;return {messages:d.messages,publish:async(text:string)=>{const r=await d.publish(text);attempts.push({id,origin,read:reads,text,state:r.state,reason:r.reason??null,message:r.id??null});return r}}},
      mayDisclose:async(msgs:any[],phase:string)=>{const m=await cli[id](['members',room,'--json']);const names=JSON.parse(m.text).map((v:any)=>v.id).sort();assert.deepEqual(names,roster);phaseLog.push({id,origin,phase});return m.exitCode===0 && msgs.some(x=>x.id===origin && x.author_id==='A-requester' && x.body===input)},
      prepare:async()=>{const value=await readWeeklySales({sessionId,callId},{dataset:'weekly-sales',view:'total'},{deploymentRoot:new URL('./cfg/'+id+'/',import.meta.url).pathname,dataRoot:new URL('./tables/',import.meta.url).pathname,audit:(a:any)=>audit.push({origin,...a})});const own=id===ids[0]?value.sales:value.refunds;const text=id===ids[0]?`本周销售额为${own}元。`:`本周退款额为${own}元。`;if(id===ids[1]){if(withdraw){await post('更正：改问上期，本周退款数不要发布。')}else{resolveRead(true);await proceed}}return {text,result:{amount:own,week:'2026-11-30'}}},
      review:async(msgs:any[],result:any)=>{assert.equal(id,ids[1]);assert.equal(result.week,'2026-11-30');if(withdraw){assert.ok(msgs.some(m=>m.body==='更正：改问上期，本周退款数不要发布。'));reviews.push({id,origin,action:'yield_changed_period'});return null}const sale=msgs.find(m=>m.author_id===ids[0]&&m.quoted_message_id===origin&&m.body==='本周销售额为230元。');assert.ok(sale);reviews.push({id,origin,readPeerMessage:sale.id,action:'add_refunds'});return `补充退款部分：${result.amount}元。`}
    });
  }
  stage='two-contributions';const finance=handle(ids[1],root,first);finance.catch(()=>{});const guard=new Promise((_,reject)=>{const t=setTimeout(()=>reject(Error('peer_read_timeout')),8000);t.unref()});await Promise.race([financeRead,finance.then(()=>{throw Error('finance ended early')}),guard]);let sales;try{sales=await handle(ids[0],root,first);assert.equal(sales.state,'sent')}finally{resolveContinue(true)}const f=await finance;assert.equal(f.state,'sent');
  stage='changed-period';const q='财务，请汇总本周退款。';const second=(await post(q)).id,abandon=await handle(ids[1],second,q,true);assert.equal(abandon.state,'yield');
  stage='readback';const sql=(await pool.query('SELECT id,author_id AS author,body,sequence,quoted_message_id AS quote FROM messages WHERE company_id=$1 AND conversation_id=$2 ORDER BY sequence',['A',room])).rows;
  const view=async(token:string)=>(await http(path,token)).map((m:any)=>({id:m.id,author:m.authorId,body:m.body,sequence:m.sequence,quote:m.quotedMessageId??null}));const a=await view(requester),b=await view(observer);assert.deepEqual(a,sql);assert.deepEqual(b,sql);
  assert.deepEqual(sql.filter(m=>ids.includes(m.author)).map(m=>[m.id,m.author,m.body,m.quote]),[[sales.id,ids[0],'本周销售额为230元。',root],[f.id,ids[1],'补充退款部分：30元。',root]]);assert.equal(sql.filter(m=>m.quote===second).length,0);assert.equal(audit.filter(e=>e.type==='complete').length,3);assert.equal(new Set(audit.map(e=>e.callId)).size,3);
  for(const callId of new Set(audit.map(e=>e.callId))){const events=audit.filter(e=>e.callId===callId);assert.deepEqual(events.map(e=>e.type),['decision','data-open','data-read','data-open','data-read','complete']);assert.deepEqual(events.filter(e=>e.type==='data-read').map(e=>e.file),['sales.csv','refunds.csv'])}
  assert.deepEqual(attempts.filter(e=>e.id===ids[1]&&e.origin===root).map(e=>e.state).slice(-1),['sent']);assert.ok(['held','stale'].includes(attempts.find(e=>e.id===ids[1]&&e.origin===root).state));assert.ok(['held','stale'].includes(attempts.find(e=>e.origin===second).state));
  emit({event:'verified',layer:'real IM + actual tool core, scripted prepare/review; no DSH',room,devices,root,second,attempts,reviews,audit,phaseLog,sql,requester:a,observer:b,cumoraLlmCalls:Number((await pool.query('SELECT COUNT(*) AS n FROM llm_calls')).rows[0].n)});process.exit(0);
}catch(e:any){emit({event:'failed',stage,name:e.name,code:e.code,line:e.stack?.match(/host\.ts:(\d+)/)?.[1]});process.exit(2)}
