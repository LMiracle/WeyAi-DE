// Ordinary HTTP clients; never import application code. Human and device processes
// have no DB/runtime signing credential. fd 3 is a private, sanitized status pipe.
import assert from 'node:assert/strict';
import {fork} from 'node:child_process';
import {once} from 'node:events';
import {readSync,writeSync,writeFileSync} from 'node:fs';
import {randomBytes} from 'node:crypto';
import {client,cleanEnv} from './http.mjs';
let stage='bootstrap',dev;
const report=s=>writeSync(3,s+'\n');
function replyLine(){const parts=[];const b=Buffer.alloc(1);for(let n=0;n<2048;n++){if(readSync(0,b,0,1,null)!==1)throw Error();if(b[0]===10)return JSON.parse(Buffer.from(parts).toString('utf8'));parts.push(b[0])}throw Error()}
process.once('message',async ({url,nonce,sessions:[owner,requester,outsider,bUser]})=>{try{
  cleanEnv();const api=client(url);assert.match(nonce,/^[0-9a-f]{16}$/);const answer='DE-'+nonce,text='Reply with only '+answer+'.';
  for(const [id,token] of [['A-requester',requester],['A-manager',outsider]]){const me=await api('/api/auth/me',token);assert.equal(me.user.id,id);assert.ok(me.companies.some(c=>c.id==='A'&&c.role==='member'))}
  const {code}=await api('/api/computers',owner,{},[201]);assert.ok(code);
  // Free-tier pairing adopts unassigned agents. Use the T02 first-computer fixture
  // before assigning the employee explicitly to the actual device.
  const initial=await api('/api/computers/pair',null,{code,hostName:'t03-initial',engines:['claude']});
  assert.deepEqual((await api('/api/computers/me/agents',initial.deviceToken)).map(a=>a.id),['A-sales']);
  dev=fork(new URL('./device.mjs',import.meta.url),[],{env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8',HOME:process.env.HOME},execArgv:[],stdio:['ignore','ignore','ignore','ipc']});
  async function device(op,want,payload={}){stage='device_'+op;const p=once(dev,'message',{signal:AbortSignal.timeout(26000)});dev.send({op,...payload});const [r]=await p;assert.equal(r.op,want);return r}
  const paired=await device('pair','paired',{url,code});stage='assign';await api('/api/agents/A-sales/computer',owner,{computerId:paired.id,engine:'claude'});await device('activate','ready');
  stage='parallel_send';const users=['A-requester','A-manager'],tokens=[requester,outsider];const marks=[answer,'DE-'+randomBytes(8).toString('hex')];assert.notEqual(marks[0],marks[1]);
  const dms=await Promise.all(tokens.map(t=>api('/api/conversations/direct',t,{otherId:'A-sales'},[200,201]).then(x=>x.id)));assert.notEqual(dms[0],dms[1]);
  const history=d=>'/api/conversations/'+encodeURIComponent(d)+'/messages';
  const sent=await Promise.all(tokens.map((t,i)=>api(history(dms[i]),t,{body:'Reply with only '+marks[i]+'.',clientId:'parallel-'+marks[i]},[202])));
  const {inputs}=await device('observe','observed');stage='observed';assert.equal(inputs.length,2);
  for(let i=0;i<2;i++)assert.deepEqual(inputs.find(x=>x.author===users[i]),{org_id:'A',employee:'A-sales',author:users[i],conversation:dms[i],message_id:sent[i].id,text:'Reply with only '+marks[i]+'.'});
  report(JSON.stringify({event:'inputs',inputs}));stage='return';const {replies}=replyLine();
  const {posted}=await device('reply','posted',{replies});stage='tenant_views';const bindings=[];
  async function tenantB(path,body,expected){const res=await fetch(url+path,{method:body?'POST':'GET',headers:{'x-company-id':'B',authorization:'Bearer '+bUser,...(body?{'content-type':'application/json'}:{})},body:body?JSON.stringify(body):undefined,redirect:'error',signal:AbortSignal.timeout(9000)});assert.ok(expected.includes(res.status));return res.json()}
  const meB=await tenantB('/api/auth/me',null,[200]);assert.equal(meB.user.id,'B-requester');const ownB=await tenantB('/api/conversations/direct',{otherId:'B-sales'},[200,201]);assert.ok(ownB.id);assert.deepEqual(await tenantB(history(ownB.id),null,[200]),[]);
  for(let i=0;i<2;i++){const t=posted.find(x=>x.conversation===dms[i]);assert.ok(t);const h=await api(history(dms[i]),tokens[i]);assert.deepEqual(h.map(x=>[x.id,x.authorId,x.body,x.conversationId]),[[sent[i].id,users[i],'Reply with only '+marks[i]+'.',dms[i]],[t.answer_id,'A-sales',marks[i],dms[i]]]);assert.equal(h[1].quotedMessageId,sent[i].id);assert.ok(!JSON.stringify(h).includes(marks[1-i]));
    for(const denied of [await api(history(dms[i]),tokens[1-i],undefined,[404]),await tenantB(history(dms[i]),null,[404])])assert.ok(!JSON.stringify(denied).includes(marks[i]));
    bindings.push({...t,author:users[i],marker:marks[i]});}
  writeFileSync(process.env.HOME+'/ids.json',JSON.stringify(bindings),{flag:'wx',mode:0o600});report('@views_ok');process.exit(0);
}catch{if(dev)dev.kill();report('@failed_'+stage);process.exit(2)}});
