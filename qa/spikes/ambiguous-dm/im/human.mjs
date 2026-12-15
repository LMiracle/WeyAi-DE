// Human sessions live here only. Commands over stdin are QA controls, not employee events.
import assert from 'node:assert/strict';
import {fork} from 'node:child_process';
import {once} from 'node:events';
import {readSync,writeSync} from 'node:fs';
import {client,cleanEnv} from './http.mjs';
const people=['A-requester','A-peer','A-manager'], emp='A-sales', both=['帮我汇总本周销售总计。','帮我按区域汇总本周销售。'];
const path=d=>'/api/conversations/'+encodeURIComponent(d)+'/messages', report=o=>writeSync(3,JSON.stringify(o)+'\n');
function command(op){const b=Buffer.alloc(1),arr=[];for(let i=0;i<16000;i++){assert.equal(readSync(0,b,0,1,null),1);if(b[0]===10){const o=JSON.parse(Buffer.from(arr).toString('utf8'));assert.equal(o.op,op);return o}arr.push(b[0])}throw Error()}
const row=(id,author,text,quote=null)=>({id,author,text,quote});
let stage='setup',dev;
process.once('message',async({url,nonce,sessions:[owner,requester,peer,manager,bUser]})=>{try{
  cleanEnv();const api=client(url);assert.match(nonce,/^[0-9a-f]{16}$/);const tokens=[requester,peer,manager];assert.equal(new Set([owner,...tokens,bUser]).size,5);
  for(const [i,t] of tokens.entries()){const me=await api('/api/auth/me',t);assert.equal(me.user.id,people[i]);assert.ok(me.companies.some(c=>c.id==='A'&&c.role==='member'))}
  const {code}=await api('/api/computers',owner,{},[201]);const initial=await api('/api/computers/pair',null,{code,hostName:'a04-initial',engines:['claude']});assert.deepEqual((await api('/api/computers/me/agents',initial.deviceToken)).map(a=>a.id),[emp]);
  dev=fork(new URL('./device.mjs',import.meta.url),[],{execArgv:[],env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8',HOME:process.env.HOME},stdio:['ignore','ignore','ignore','ipc']});
  async function device(op,args={}){stage='device_'+op;const msg=once(dev,'message',{signal:AbortSignal.timeout(30000)});dev.send({op,...args});const [r]=await msg;if(r.op==='failed'&&/^device_[a-z]+_[0-9]+$/.test(r.code))stage=r.code;assert.equal(r.op,op);return r}
  const paired=await device('pair',{url,code});await api('/api/agents/A-sales/computer',owner,{computerId:paired.id,engine:'claude'});await device('activate');stage='members';
  const dms=await Promise.all(tokens.map(async t=>(await api('/api/conversations/direct',t,{otherId:emp},[200,201])).id));assert.equal(new Set(dms).size,3);const managerDm=dms[2];
  async function view(d,t){return (await api(path(d),t)).map(r=>{assert.deepEqual([r.kind,r.conversationId],['text',d]);return row(r.id,r.authorId,r.body,r.quotedMessageId??null)})}
  const memberViews=async()=>Object.fromEntries(await Promise.all(tokens.map(async(t,i)=>[['requester','peer','manager'][i],{conversation:dms[i],rows:await view(dms[i],t)}])));
  const post=async(d,t,body,label,quote)=>{const v=await api(path(d),t,{body,clientId:'a04-'+nonce+'-'+label,...(quote?{quotedMessageId:quote}:{})},[202]);assert.ok(v.id);return v.id};
  for(const v of Object.values(await memberViews()))assert.deepEqual(v.rows,[]);
  async function asB(route,body,status){const res=await fetch(url+route,{method:body?'POST':'GET',headers:{authorization:'Bearer '+bUser,'x-company-id':'B',...(body?{'content-type':'application/json'}:{})},body:body&&JSON.stringify(body),redirect:'error',signal:AbortSignal.timeout(9000)});assert.equal(res.status,status);return res.json()}
  const bMe=await asB('/api/auth/me',undefined,200);assert.equal(bMe.user.id,'B-requester');assert.ok(bMe.companies.some(c=>c.id==='B'&&c.role==='member'));
  const bOwn=(await asB('/api/conversations/direct',{otherId:'B-sales'},201)).id;assert.ok(bOwn && !dms.includes(bOwn));
  const permissions=async(views)=>{const checks=[];assert.deepEqual(await asB(path(bOwn),undefined,200),[]);
    for(const [i,d] of dms.entries()){for(const [j,t] of [...tokens,bUser].entries())if(i!==j){const denial=j===3?await asB(path(d),undefined,404):await api(path(d),t,undefined,[404]);const msg=JSON.stringify(denial);
      for(const v of Object.values(views))for(const r of v.rows)assert.ok(!msg.includes(r.text)&&!msg.includes(r.id));checks.push({reader:people[j]??'B-requester',dm:d,status:404})}}
    return {orgBOwnHistory:200,orgBOwnPosts:0,orgBOwnDm:bOwn,memberHistory:200,denied:checks};};
  stage='origins';const receipts=[];for(const [i,text] of both.entries()){const id=await post(dms[i],tokens[i],text,'origin-'+i);receipts.push({dm:dms[i],id})}
  const {binds}=await device('discuss',{managerDm,receipts});const byAuthor=new Map(binds.map(b=>[b.origin.author,b]));
  const origins=[],questions=[],ownerRead=await view(managerDm,manager);assert.equal(ownerRead.length,2);
  for(const [i,author] of people.slice(0,2).entries()){const b=byAuthor.get(author);assert.deepEqual(b.origin,{org_id:'A',employee:emp,author,conversation:dms[i],message_id:receipts[i].id,text:both[i]});
    assert.deepEqual(ownerRead.find(r=>r.id===b.sideEffect.messageId),row(b.binding.questionId,emp,b.question));origins.push(b.origin);questions.push(b.binding.questionId)}assert.equal(new Set(questions).size,2);
  const ambiguousId=await post(managerDm,manager,'扣除','ambiguous');const {op:_,...clar}=await device('ambiguous',{id:ambiguousId});
  stage='mid_views';const midViews=await memberViews();const base={origins,questions,binds,managerDm,ambiguousId,...clar};const midPerm=await permissions(midViews);
  report({event:'mid',...base,views:midViews,permissions:midPerm});
  // The independent supervisor queries PG before exposing this phase to the parent.
  stage='wait_confirm';const {pick}=command('confirm');assert.ok(pick===0||pick===1);const target=byAuthor.get(people[pick]);const ownerNow=await view(managerDm,manager);const selected=ownerNow.find(r=>r.id===target.sideEffect.messageId);assert.deepEqual(selected,row(target.binding.questionId,emp,target.question));
  const id=await post(managerDm,manager,'扣除','confirmed',selected.id);const {chosen,audit}=await device('confirm',{id});assert.deepEqual(chosen,{action:'resume',originDm:target.origin.conversation,originId:target.origin.message_id,requesterId:target.origin.author,questionId:selected.id,decisionId:id});
  const before=await memberViews();const {replay,audit:replayAudit}=await device('replay');assert.deepEqual(await memberViews(),before);
  report({event:'confirmation',chosen,authorityAudit:audit,replay,replayAudit,pendingCount:replayAudit.pendingCount,views:before});
  stage='wait_answer';const finish=command('finish');assert.deepEqual(Object.keys(finish).sort(),['op','text']);const {effect,pendingCount}=await device('deliver',{text:finish.text});
  stage='final_views';const views=await memberViews(),perms=await permissions(views);report({event:'final',effect,finalReplyId:effect.messageId,pendingCount,views,permissions:perms});process.exit(0);
}catch(e){if(dev)dev.kill();const loc=e.stack?.split('\n').find(x=>x.includes('/human.mjs:'))?.match(/human\.mjs:(\d+)/)?.[1]??'0';report({event:'failure',code:stage+'_'+loc});process.exit(2)}});
