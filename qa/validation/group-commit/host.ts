import assert from 'node:assert/strict'
import express from 'express'
import {once} from 'node:events'
import {readFileSync,writeSync} from 'node:fs'
import {setTimeout as delay} from 'node:timers/promises'
import {api} from './server/src/api/router.js'
import {runtimeRouter} from './server/src/agents/runtime/server.js'
import {createSession} from './server/src/auth.js'
import {ensureSchemaOnce,seedCompanyWithAgent,seedUserMembership} from './server/src/__integration__/_helpers.js'
import {pool} from './server/src/db/pool.js'
import {client} from './http.mjs'

const emit=(x:unknown)=>writeSync(3,JSON.stringify(x)+'\n')
const mode=process.argv[2], org='A', sales='A-sales', user='A-requester', reviewer='A-reviewer'
let stage='schema'
try {
  await ensureSchemaOnce()
  if(mode==='candidate') await pool.query(readFileSync('group-clock.sql','utf8'))
  await seedCompanyWithAgent({companyId:org,agentId:sales,agentEmail:'sales@test.invalid'})
  for(const id of ['test-owner',user,reviewer]) await seedUserMembership(id,org,{displayName:id,email:id+'@test.invalid'})
  await pool.query("UPDATE company_members SET role='member' WHERE company_id=$1 AND user_id=ANY($2::text[])",[org,[user,reviewer]])
  const [owner,human,other]=await Promise.all(['test-owner',user,reviewer].map(async id=>(await createSession(id,{})).token))
  const app=express();app.use('/api',api);app.use('/runtime',runtimeRouter)
  const server=app.listen(0,'127.0.0.1');await once(server,'listening');const http=client('http://127.0.0.1:'+(server.address() as any).port)
  stage='starter-backfill'; await (await import('./server/src/onboardCompany.js')).backfillStarterAgents()
  async function pairDevice(label:string){const {code}=await http('/api/computers',owner,{},[201]);return http('/api/computers/pair',null,{code,hostName:label,engines:['claude']})}
  stage='bootstrap';await pairDevice('provision-only')
  stage='employee-pair';const pair=await pairDevice('commit-fixture');await http('/api/agents/'+sales+'/computer',owner,{computerId:pair.computerId,engine:'claude'});
  stage='employee-binding';assert.deepEqual((await http('/api/computers/me/agents',pair.deviceToken)).map((a:any)=>a.id),[sales]);const jwt=(await http('/api/agents/'+sales+'/runtime-token',pair.deviceToken,{})).token
  const cli=(argv:string[])=>http('/runtime/cli',jwt,{argv})
  const who=await cli(['whoami','--json']);assert.equal(JSON.parse(who.text).id,sales)
  stage='setup messages';const room=(await http('/api/conversations',human,{title:'G03 合成验收',members:[sales,reviewer]},[201])).id
  const path='/api/conversations/'+room+'/messages';const post=(body:string,quotedMessageId?:string)=>http(path,human,{body,quotedMessageId},[202]);const basis=await post('核对退款口径'),root=await post('销售请按已核口径汇总')
  async function snapshot(){const r=await cli(['messages',room,'--json','--de-snapshot']);assert.equal(r.exitCode,0);const v=JSON.parse(r.text);assert.ok(typeof v.cursor==='string' && Array.isArray(v.messages),'snapshot_contract_missing');return v}
  const reply=(c:string|null,text:string)=>cli(['reply',room,text,'--quote',root.id,...(c?['--de-cursor',c]:[])])
  stage='snapshot_contract';const before=await snapshot();assert.ok(before.messages.some((m:any)=>m.id===basis.id));assert.ok(before.messages.some((m:any)=>m.id===root.id))
  // This branch is never run against the unmodified release. It checks our candidate contract only.
  assert.equal(mode,'candidate');
  const {openGroupDraft}=await import('./conditional-reply.mjs');const open=()=>openGroupDraft(cli,{org,employee:sales,room,root:root.id});
  const originalDraft=await open(); const lock=await pool.connect();const lockPid=(await lock.query('SELECT pg_backend_pid() AS p')).rows[0].p
  const correction='更正：退款按到账日期归周',old='旧稿：退款按下单日期',fresh='已按更正改用到账日期'
  // QA-only after-insert barrier: a normal human correction is uncommitted while the later employee writer enters its own transaction.
  await lock.query(`CREATE FUNCTION qa_pause_correction() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM pg_advisory_xact_lock(897431); RETURN NULL; END $$;
    CREATE TRIGGER zz_qa_pause AFTER INSERT ON messages FOR EACH ROW WHEN (NEW.body='更正：退款按到账日期归周') EXECUTE FUNCTION qa_pause_correction()`)
  const chain=async (sql:string,args:any[])=>{const end=Date.now()+6500;while(Date.now()<end){const v=await pool.query(sql,args);if(v.rowCount)return v.rows[0].pid;await delay(20)}throw Error('barrier_not_observed')}
  await lock.query('SELECT pg_advisory_lock(897431)');let humanPid,workerPid,cor,stale
  try {
    stage='human_pending';const humanWrite=post(correction,basis.id);humanWrite.catch(()=>{})
    humanPid=await chain('SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND $1=ANY(pg_blocking_pids(pid))',[lockPid]);
    stage='worker_pending';const workerWrite=originalDraft.publish(old);workerWrite.catch(()=>{})
    workerPid=await chain('SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND $1=ANY(pg_blocking_pids(pid))',[humanPid]);assert.notEqual(workerPid,humanPid)
    stage='commit';await lock.query('SELECT pg_advisory_unlock(897431)');[cor,stale]=await Promise.all([humanWrite,workerWrite]);
  } finally {await lock.query('SELECT pg_advisory_unlock_all()');lock.release()}
  stage='stale';assert.deepEqual(stale,{state:'stale',reason:'DE_GROUP_CHANGED'})
  const current=await snapshot();assert.notEqual(current.cursor,before.cursor);assert.ok(current.messages.some((m:any)=>m.id===cor.id && m.quoted_message_id===basis.id));
  stage='missing';const missing=await reply(null,'缺少依据版本的草稿');assert.equal(missing.exitCode,2);assert.equal(missing.text,'DE_GROUP_BASELINE_REQUIRED')
  stage='publish';const revised=await open();assert.ok(revised.messages.some((m:any)=>m.id===cor.id));const good=await revised.publish(fresh);assert.equal(good.state,'sent')
  // Exercise edits and deletion using a privileged fixture maintenance connection only; not a claim that an edit/delete UI has been exercised.
  stage='edit-commit';await post('请复核修订');const editDraft=await open(); const beforeEdit=await snapshot();const edit=await pool.query('UPDATE messages SET body=$1 WHERE id=$2 AND conversation_id=$3 AND company_id=$4 RETURNING id',['退款口径已复核',basis.id,room,org]);assert.equal(edit.rowCount,1);const afterEdit=await snapshot();assert.notEqual(afterEdit.cursor,beforeEdit.cursor);const editResult=await editDraft.publish('过时的编辑前草稿');assert.equal(editResult.state,'stale')
  const disposable=await post('临时口径，无需留存');const deleteDraft=await open();const beforeDelete=await snapshot();assert.equal((await pool.query('DELETE FROM messages WHERE id=$1 AND conversation_id=$2 AND company_id=$3',[disposable.id,room,org])).rowCount,1);const afterDelete=await snapshot();assert.notEqual(beforeDelete.cursor,afterDelete.cursor);assert.ok(!afterDelete.messages.some((x:any)=>x.id===disposable.id));const deleteResult=await deleteDraft.publish('过时的删除前草稿');assert.equal(deleteResult.state,'stale')
  stage='dm';const dm=(await http('/api/conversations/direct',human,{otherId:sales},[200,201])).id;const ask=await http('/api/conversations/'+dm+'/messages',human,{body:'你好'},[202]);const dmReply=await cli(['reply',dm,'你好，已收到','--quote',ask.id]);assert.equal(dmReply.exitCode,0);const dmViews=await http('/api/conversations/'+dm+'/messages',human);assert.equal(dmViews.at(-1).id,dmReply.sideEffects[0].messageId)
  stage='readback';const history=await http(path,other);const sql=(await pool.query('SELECT id,author_id AS author,quoted_message_id AS quote,body,sequence FROM messages WHERE company_id=$1 AND conversation_id=$2 ORDER BY sequence',[org,room])).rows;assert.deepEqual(history.map((m:any)=>({id:m.id,author:m.authorId,quote:m.quotedMessageId??null,body:m.body,sequence:m.sequence})),sql)
  assert.ok(!sql.some(m=>[old,'缺少依据版本的草稿'].includes(m.body)));assert.deepEqual(sql.filter(m=>m.author===sales).map(m=>[m.id,m.quote,m.body]),[[good.id,root.id,fresh]]);assert.ok(sql.findIndex(m=>m.id===cor.id)<sql.findIndex(m=>m.id===good.id));
  emit({event:'verified',room,basis:basis.id,root:root.id,correction:cor.id,accepted:good.id,barrier:{holder:lockPid,human:humanPid,worker:workerPid},stale:stale.reason,afterEdit:editResult.reason,afterDelete:deleteResult.reason,missing:missing.text,cursors:{snapshot:before.cursor,corrected:current.cursor,preEdit:beforeEdit.cursor,postEdit:afterEdit.cursor,preDelete:beforeDelete.cursor,postDelete:afterDelete.cursor},sql,dmRows:dmViews.length,cumoraLlmCalls:Number((await pool.query('SELECT COUNT(*) AS n FROM llm_calls')).rows[0].n)});process.exit(0)
} catch(e:any) {emit({event:'failed',stage,name:e.name,code:e.code,line:e.stack?.match(/host\.ts:(\d+)/)?.[1]});process.exit(2)}
