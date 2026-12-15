// Separate paired device: no server/human session, DB URL, worker nonce or expected prompt.
import assert from 'node:assert/strict';
import {client,cleanEnv} from './http.mjs';
const agent='A-sales'; let stage='start',phase='pair',api,url,device,jwt,control,reader,buf='',observed;
const send=(x)=>new Promise((ok,fail)=>process.send(x,e=>e?fail(e):ok()));
async function frame(kind){
  const timer=setTimeout(()=>control.abort(),22000);const dec=new TextDecoder();
  try{for(;;){let i;while((i=buf.indexOf('\n\n'))>=0){const f=buf.slice(0,i);buf=buf.slice(i+2);if(f.startsWith('event: '+kind+'\n'))return JSON.parse(f.split('\ndata: ')[1])}
    const r=await reader.read();assert.ok(!r.done);buf+=dec.decode(r.value,{stream:true});assert.ok(buf.length<65536)
  }}finally{clearTimeout(timer)}
}
process.on('message',async m=>{try{
  assert.equal(m.op,phase); phase='busy';stage=m.op;
  if(m.op==='pair'){
    cleanEnv();url=m.url;api=client(url);
    const p=await api('/api/computers/pair',null,{code:m.code,hostName:'t03-sales-only',engines:['claude']});
    assert.equal(p.companyId,'A');device=p.deviceToken;assert.ok(device);assert.deepEqual(await api('/api/computers/me/agents',device),[]);
    phase='activate';await send({op:'paired',id:p.computerId});
  }else if(m.op==='activate'){
    assert.deepEqual((await api('/api/computers/me/agents',device)).map(x=>x.id),[agent]);
    jwt=(await api('/api/agents/A-sales/runtime-token',device,{})).token;assert.ok(jwt&&jwt!==device);
    const me=await api('/runtime/cli',jwt,{argv:['whoami','--json']});assert.equal(me.exitCode,0);assert.equal(JSON.parse(me.text).id,agent);
    control=new AbortController();const res=await fetch(url+'/runtime/wake-stream',{headers:{authorization:'Bearer '+jwt},redirect:'error',signal:control.signal});
    assert.equal(res.status,200);assert.match(res.headers.get('content-type'),/^text\/event-stream/);reader=res.body.getReader();assert.equal((await frame('ready')).agentId,agent);
    phase='observe';await send({op:'ready'});
  }else if(m.op==='observe'){
    const wake=await frame('wake');assert.deepEqual([wake.kind,wake.reason],['wake','message.new']);assert.ok(wake.conversationId);
    const ctx=await api('/runtime/context',jwt,{conversationIds:[wake.conversationId]});
    const rows=ctx.rows.filter(r=>r.company_id==='A'&&r.conversation_kind==='direct'&&r.conversation_id===wake.conversationId&&r.author_id==='A-requester'&&r.author_kind==='human'&&r.kind==='text');
    assert.equal(rows.length,1);const r=rows[0];assert.match(r.body,/^Reply with only DE-[a-f0-9]{16}\.$/);
    observed={event:'input',org_id:r.company_id,employee:agent,conversation:r.conversation_id,message_id:r.id,text:r.body};control.abort();
    phase='reply';await send({op:'observed',input:observed});
  }else if(m.op==='reply'){
    const {conversation,message_id,text}=observed;const reply=m.reply;
    assert.deepEqual(reply,{conversation,message_id,answer:text.slice('Reply with only '.length,-1)});
    // Single-use phase, no retry on an ambiguous transport result. No --as or override.
    const post=await api('/runtime/cli',jwt,{argv:['reply',conversation,reply.answer,'--quote',message_id]});
    assert.equal(post.exitCode,0);assert.equal(post.ok,true);assert.equal(post.sideEffects.length,1);const s=post.sideEffects[0];
    assert.deepEqual([s.event,s.command,s.medium,s.companyId,s.conversationId,s.authorId,s.quotedMessageId],['message.posted','reply','chat','A',conversation,agent,message_id]);
    assert.ok(s.messageId&&s.messageId!==message_id);phase='done';await send({op:'posted',answer_id:s.messageId});process.exit(0)
  }else throw Error();
}catch{await send({op:'failed',stage}).catch(()=>{});process.exit(2)}});
process.on('disconnect',()=>process.exit(2));
