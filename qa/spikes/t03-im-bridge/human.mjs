// Ordinary HTTP clients; never import application code. Human and device processes
// have no DB/runtime signing credential. fd 3 is a private, sanitized status pipe.
import assert from 'node:assert/strict';
import {fork} from 'node:child_process';
import {once} from 'node:events';
import {readSync,writeSync,writeFileSync} from 'node:fs';
import {client,cleanEnv} from './http.mjs';
let stage='bootstrap',dev;
const report=s=>writeSync(3,s+'\n');
function replyLine(){const parts=[];const b=Buffer.alloc(1);for(let n=0;n<2048;n++){if(readSync(0,b,0,1,null)!==1)throw Error();if(b[0]===10)return JSON.parse(Buffer.from(parts).toString('utf8'));parts.push(b[0])}throw Error()}
process.once('message',async ({url,nonce,sessions:[owner,requester,outsider]})=>{try{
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
  stage='send';const dm=(await api('/api/conversations/direct',requester,{otherId:'A-sales'},[200,201])).id;
  const history='/api/conversations/'+encodeURIComponent(dm)+'/messages';const sent=await api(history,requester,{body:text,clientId:'t03-'+nonce},[202]);
  const {input}=await device('observe','observed');stage='binding';assert.deepEqual(input,{event:'input',org_id:'A',employee:'A-sales',conversation:dm,message_id:sent.id,text});
  report(JSON.stringify(input));stage='worker_input';let reply;
  try{reply=replyLine();assert.deepEqual(reply,{conversation:dm,message_id:sent.id,answer})}catch{dev.kill();process.exit(23)}
  const {answer_id}=await device('reply','posted',{reply});
  stage='history';const hist=await api(history,requester);assert.equal(hist.length,2);
  assert.deepEqual(hist.map(m=>[m.id,m.conversationId,m.authorId,m.body,m.kind]),[[sent.id,dm,'A-requester',text,'text'],[answer_id,dm,'A-sales',answer,'text']]);
  assert.equal(hist[1].quotedMessageId,sent.id);assert.ok(hist[1].sequence>hist[0].sequence);
  stage='outsider';const denied=await api(history,outsider,undefined,[404]);assert.ok(!JSON.stringify(denied).includes(answer));assert.ok(!JSON.stringify(denied).includes(answer_id));
  writeFileSync(process.env.HOME+'/ids.json',JSON.stringify({dm,message:sent.id,reply:answer_id}),{flag:'wx',mode:0o600});
  report('@history_ok');process.exit(0);
}catch{if(dev)dev.kill();report('@failed_'+stage);process.exit(2)}});
