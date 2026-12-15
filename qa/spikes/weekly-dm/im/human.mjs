// Three synthetic user sessions + provisioning owner, separate from the employee process.
import assert from 'node:assert/strict';
import {fork} from 'node:child_process';
import {once} from 'node:events';
import {readSync,writeSync,writeFileSync} from 'node:fs';
import {client,cleanEnv} from './http.mjs';
const req='A-requester',mgr='A-manager',emp='A-sales',mark='SYNTH-A-MANAGER-ONLY';
const first='帮我汇总本周销售。',confirm='是，按退款日，单列退款。 '+mark,again='再按区域拆开。';
const report=s=>writeSync(3,s+'\n');let stage='setup',dev;
function cmd(op,source){const b=Buffer.alloc(1),arr=[];for(let i=0;i<32768;i++){
  assert.equal(readSync(0,b,0,1,null),1);if(b[0]===10){const m=JSON.parse(Buffer.from(arr).toString('utf8'));assert.deepEqual(Object.keys(m).sort(),['op','source','text']);assert.equal(m.op,op);assert.deepEqual(m.source,source);return m.text}arr.push(b[0]);
}throw Error()}
function projection(rows,dm){return rows.map(r=>{assert.equal(r.conversationId,dm);assert.equal(r.kind,'text');return {id:r.id,author:r.authorId,text:r.body,quote:r.quotedMessageId??null}})}
const row=(id,author,text,quote=null)=>({id,author,text,quote});
const path=dm=>'/api/conversations/'+encodeURIComponent(dm)+'/messages';
process.once('message',async({url,nonce,sessions:[owner,requester,manager,bUser]})=>{try{
  cleanEnv();const api=client(url);assert.match(nonce,/^[0-9a-f]{16}$/);
  for(const [who,session] of [[req,requester],[mgr,manager]]){const me=await api('/api/auth/me',session);assert.equal(me.user.id,who);assert.ok(me.companies.some(c=>c.id==='A'&&c.role==='member'))}
  const {code}=await api('/api/computers',owner,{},[201]);assert.ok(code);
  const init=await api('/api/computers/pair',null,{code,hostName:'t04-initial',engines:['claude']});assert.deepEqual((await api('/api/computers/me/agents',init.deviceToken)).map(x=>x.id),[emp]);
  dev=fork(new URL('./device.mjs',import.meta.url),[],{execArgv:[],env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8',HOME:process.env.HOME},stdio:['ignore','ignore','ignore','ipc']});
  async function device(op,args={}){stage='device_'+op;const pending=once(dev,'message',{signal:AbortSignal.timeout(18000)});dev.send({op,...args});const [r]=await pending;assert.equal(r.op,op);return r}
  const paired=await device('pair',{url,code});await api('/api/agents/A-sales/computer',owner,{computerId:paired.id,engine:'claude'});await device('activate');
  stage='open_dm';const dm=async token=>(await api('/api/conversations/direct',token,{otherId:emp},[200,201])).id;
  const [rDM,mDM]=await Promise.all([dm(requester),dm(manager)]);assert.notEqual(rDM,mDM);
  const history=(d,t)=>api(path(d),t);const view=async(d,t)=>projection(await history(d,t),d);
  const humanPost=async(d,t,body,label,q)=>{const v=await api(path(d),t,{body,clientId:'weekly-'+nonce+'-'+label,...(q?{quotedMessageId:q}:{})},[202]);assert.ok(v.id);return v.id};
  assert.deepEqual(await view(mDM,manager),[]);assert.deepEqual(await view(rDM,requester),[]);
  const initialId=await humanPost(rDM,requester,first,'initial');
  const {input:a}=await device('initial',{requestDM:rDM,managerDM:mDM});assert.deepEqual(a,{org_id:'A',employee:emp,author:req,conversation:rDM,message_id:initialId,text:first});
  report(JSON.stringify({event:'initial',input:a}));stage='wait_question';const question=cmd('ask',a);
  const {id:q}=await device('question',{source:a,text:question});
  stage='manager_reads_question';const seenQuestion=await view(mDM,manager);assert.deepEqual(seenQuestion,[row(q,emp,question)]);
  const c=await humanPost(mDM,manager,confirm,'confirmation',seenQuestion[0].id);
  const {input:answer}=await device('confirmation');assert.deepEqual(answer,{org_id:'A',employee:emp,author:mgr,conversation:mDM,message_id:c,text:confirm,reply_to:q,question_id:q});
  report(JSON.stringify({event:'manager',input:answer}));stage='wait_total';const total=cmd('total',a);
  const {id:t}=await device('total',{source:a,text:total});
  stage='requester_reads_total';assert.deepEqual(await view(rDM,requester),[row(initialId,req,first),row(t,emp,total,initialId)]);
  // Deliberately unquoted: an ordinary follow-up in the requester's original DM.
  const f=await humanPost(rDM,requester,again,'follow');const {input:follow}=await device('follow');assert.deepEqual(follow,{...a,message_id:f,text:again});
  report(JSON.stringify({event:'follow',input:follow}));stage='wait_regions';const regions=cmd('regions',follow);
  const {id:g}=await device('regions',{source:follow,text:regions});stage='member_histories';
  const rHist=await history(rDM,requester),mHist=await history(mDM,manager);
  const requesterRows=projection(rHist,rDM),managerRows=projection(mHist,mDM);
  assert.deepEqual(requesterRows,[row(initialId,req,first),row(t,emp,total,initialId),row(f,req,again),row(g,emp,regions,f)]);
  assert.deepEqual(managerRows,[row(q,emp,question),row(c,mgr,confirm,q)]);
  assert.ok(!JSON.stringify(rHist).includes(mark));
  stage='denials';async function asB(route,body,statuses){const res=await fetch(url+route,{method:body?'POST':'GET',headers:{authorization:'Bearer '+bUser,'x-company-id':'B',...(body?{'content-type':'application/json'}:{})},body:body&&JSON.stringify(body),redirect:'error',signal:AbortSignal.timeout(9000)});assert.ok(statuses.includes(res.status));return res.json()}
  const meB=await asB('/api/auth/me',undefined,[200]);assert.equal(meB.user.id,'B-requester');assert.ok(meB.companies.some(c=>c.id==='B'&&c.role==='member'));
  const bDM=(await asB('/api/conversations/direct',{otherId:'B-sales'},[200,201])).id;assert.ok(bDM && ![rDM,mDM].includes(bDM));assert.deepEqual(await asB(path(bDM),undefined,[200]),[]);
  for(const [d,other] of [[rDM,manager],[mDM,requester]]){
    for(const denied of [await api(path(d),other,undefined,[404]),await asB(path(d),undefined,[404])]){
      const json=JSON.stringify(denied);for(const privateText of [first,question,confirm,mark,total,again,regions])assert.ok(!json.includes(privateText));
    }
  }
  const views={requester:{conversation:rDM,rows:requesterRows},manager:{conversation:mDM,rows:managerRows},bOwn:bDM};
  writeFileSync(process.env.HOME+'/ids.json',JSON.stringify(views),{flag:'wx',mode:0o600});
  report('@views_ok');process.exit(0);
}catch{if(dev)dev.kill();report('@failed_'+stage);process.exit(2)}});
