// Only the paired employee's device/JWT is present here. No human tokens, SQL, oracle or model.
import assert from 'node:assert/strict';
import {client,cleanEnv} from './http.mjs';
const employee='A-sales', req='A-requester', mgr='A-manager';
const steps=['pair','activate','initial','question','confirmation','total','follow','regions'];
let step=0,api,device,jwt,requestDM,managerDM,initial,question,confirmation,follow,total;
const send=x=>new Promise((ok,no)=>process.send(x,e=>e?no(e):ok()));
async function cli(argv){const r=await api('/runtime/cli',jwt,{argv});assert.equal(r.exitCode,0);return r}
async function rows(dm){return JSON.parse((await cli(['messages',dm,'--json'])).text)}
async function members(dm,who){
  const p=JSON.parse((await cli(['members',dm,'--json'])).text);
  assert.deepEqual(p.map(x=>[x.id,x.kind]).sort(),[[who,'human'],[employee,'agent']].sort());
}
function incoming(msg,dm,who){assert.equal(msg.kind,'text');assert.equal(msg.author_id,who);assert.ok(msg.id);
  return {org_id:'A',employee,author:msg.author_id,conversation:dm,message_id:msg.id,text:msg.body};}
async function post(dm,text,quote=null){
  assert.ok(typeof text==='string' && text.length<=2400 && text.trim()===text && text.length>0 && !text.startsWith('-'));
  assert.ok(!/SYNTH-(A-MANAGER|B-DM)-ONLY|[\x00-\x08\x0b-\x1f\x7f]/.test(text));
  const r=await cli(['reply',dm,text,...(quote?['--quote',quote]:[])]);
  assert.equal(r.sideEffects.length,1);const s=r.sideEffects[0];
  assert.deepEqual([s.event,s.medium,s.companyId,s.conversationId,s.authorId,s.quotedMessageId??null,s.attachment],['message.posted','chat','A',dm,employee,quote,false]);
  assert.ok(s.messageId);return s.messageId;
}
process.on('message',async m=>{try{
  assert.equal(m.op,steps[step++]);let result={};
  if(m.op==='pair'){
    cleanEnv();api=client(m.url);const v=await api('/api/computers/pair',null,{code:m.code,hostName:'t04-sales-only',engines:['claude']});
    assert.equal(v.companyId,'A');device=v.deviceToken;assert.ok(device);assert.deepEqual(await api('/api/computers/me/agents',device),[]);result.id=v.computerId;
  }else if(m.op==='activate'){
    assert.deepEqual((await api('/api/computers/me/agents',device)).map(x=>x.id),[employee]);
    jwt=(await api('/api/agents/A-sales/runtime-token',device,{})).token;assert.ok(jwt && jwt!==device);
    assert.equal(JSON.parse((await cli(['whoami','--json'])).text).id,employee);
  }else if(m.op==='initial'){
    requestDM=m.requestDM;managerDM=m.managerDM;assert.notEqual(requestDM,managerDM);
    await members(requestDM,req);await members(managerDM,mgr);assert.deepEqual(await rows(managerDM),[]);
    const h=await rows(requestDM);assert.equal(h.length,1);initial=incoming(h[0],requestDM,req);result.input=initial;
  }else if(m.op==='question'){
    assert.deepEqual(m.source,initial);await members(managerDM,mgr);assert.deepEqual(await rows(managerDM),[]);
    question=await post(managerDM,m.text);result.id=question;
  }else if(m.op==='confirmation'){
    const h=await rows(managerDM);assert.equal(h.length,2);assert.equal(h[0].id,question);confirmation=incoming(h[1],managerDM,mgr);
    assert.deepEqual([h[1].quoted_message_id,h[1].quoted.id,h[1].quoted.authorId],[question,question,employee]);
    assert.notEqual(h[1].id,question);result.input={...confirmation,reply_to:h[1].quoted_message_id,question_id:question};
  }else if(m.op==='total'){
    assert.ok(confirmation);assert.deepEqual(m.source,initial);await members(requestDM,req);
    const h=await rows(requestDM);assert.deepEqual(h.map(x=>x.id),[initial.message_id]);total=await post(requestDM,m.text,initial.message_id);result.id=total;
  }else if(m.op==='follow'){
    const h=await rows(requestDM);assert.equal(h.length,3);assert.deepEqual(h.slice(0,2).map(x=>x.id),[initial.message_id,total]);
    follow=incoming(h[2],requestDM,req);result.input=follow;
  }else{
    assert.deepEqual(m.source,follow);await members(requestDM,req);const h=await rows(requestDM);assert.equal(h.at(-1).id,follow.message_id);
    result.id=await post(requestDM,m.text,follow.message_id);
  }
  await send({op:m.op,...result});if(m.op==='regions')process.exit(0);
}catch{await send({op:'failed'}).catch(()=>{});process.exit(2)}});
process.on('disconnect',()=>process.exit(2));
