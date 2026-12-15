// Private employee process. No human sessions, DB, model, test pick or recipient command.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {client,cleanEnv} from './http.mjs';
import {ReplyContext} from './reply-context.mjs';
const deployment=()=>JSON.parse(readFileSync(new URL('./deployment.json',import.meta.url),'utf8'));
const {orgId,employeeId,ownerId}=deployment(),ctx=new ReplyContext(deployment());
const phrases=new Map([['帮我汇总本周销售总计。','汇总本周销售总计时，退款是否扣除？'],['帮我按区域汇总本周销售。','按区域汇总本周销售时，退款是否扣除？']]);
const steps=['pair','activate','discuss','ambiguous','confirm','replay','deliver'];
let api,device,jwt,managerDm,chosen,step=0,stage='start';const binds=[],audits=[];
const send=x=>new Promise((ok,no)=>process.send(x,e=>e?no(e):ok()));
async function cli(argv){const r=await api('/runtime/cli',jwt,{argv});assert.equal(r.exitCode,0);return r}
const list=async(cmd,dm)=>JSON.parse((await cli([cmd,dm,'--json'])).text);
async function members(dm,who){const rows=await list('members',dm);assert.deepEqual(rows.map(x=>[x.id,x.kind]).sort(),[[who,'human'],[employeeId,'agent']].sort());return rows}
const one=(rs,id)=>{const hit=rs.filter(x=>x.id===id);assert.equal(hit.length,1);assert.equal(hit[0].kind,'text');return hit[0]};
async function post(dm,text,quote=null){assert.equal(typeof text,'string');assert.ok(text.trim()===text && text.length>0 && text.length<=800 && !text.startsWith('-') && !/[\x00-\x1f\x7f]/.test(text));
  const r=await cli(['reply',dm,text,...(quote?['--quote',quote]:[])]);assert.equal(r.sideEffects.length,1);const s=r.sideEffects[0];
  assert.deepEqual([s.event,s.medium,s.companyId,s.conversationId,s.authorId,s.quotedMessageId??null,s.attachment],['message.posted','chat',orgId,dm,employeeId,quote,false]);
  const stored=one(await list('messages',dm),s.messageId);assert.deepEqual([stored.body,stored.author_id,stored.quoted_message_id],[text,employeeId,quote]);
  return {event:s.event,companyId:s.companyId,conversationId:s.conversationId,authorId:s.authorId,messageId:s.messageId,quotedMessageId:s.quotedMessageId??null};
}
async function resolveNative(id){
  const now=deployment();const membersNow=await members(managerDm,now.ownerId);
  const agents=await api('/api/computers/me/agents',device);assert.deepEqual(agents.map(a=>a.id),[employeeId]);
  const history=await list('messages',managerDm);const msg=one(history,id);
  if(msg.quoted_message_id!==null){assert.deepEqual([msg.quoted?.id,msg.quoted?.authorId],[msg.quoted_message_id,employeeId]);assert.equal(one(history,msg.quoted_message_id).author_id,employeeId)}
  const e={orgId,employeeId,authorId:msg.author_id,dm:managerDm,messageId:msg.id,quoteId:msg.quoted_message_id,text:msg.body};
  const a={currentOwnerId:now.ownerId,ownerIsMember:membersNow.some(x=>x.id===now.ownerId&&x.kind==='human'),employeeActive:agents.some(x=>x.id===employeeId)};
  const d=ctx.resolve(e,a);audits.push({event:e,authority:a,members:membersNow.map(x=>x.id).sort(),action:d.action,pendingCount:ctx.pendingCount});return d;
}
process.on('message',async m=>{try{
  stage=m.op;assert.equal(m.op,steps[step++]);let result={};
  if(m.op==='pair'){cleanEnv();api=client(m.url);const v=await api('/api/computers/pair',null,{code:m.code,hostName:'a04-device',engines:['claude']});assert.equal(v.companyId,orgId);device=v.deviceToken;assert.ok(device);assert.deepEqual(await api('/api/computers/me/agents',device),[]);result.id=v.computerId;
  }else if(m.op==='activate'){assert.deepEqual((await api('/api/computers/me/agents',device)).map(a=>a.id),[employeeId]);jwt=(await api('/api/agents/A-sales/runtime-token',device,{})).token;assert.ok(jwt&&jwt!==device);assert.equal(JSON.parse((await cli(['whoami','--json'])).text).id,employeeId);
  }else if(m.op==='discuss'){
    managerDm=m.managerDm;await members(managerDm,ownerId);assert.deepEqual(await list('messages',managerDm),[]);
    assert.equal(new Set([managerDm,...m.receipts.map(r=>r.dm)]).size,3);
    for(const {dm,id} of m.receipts){const h=await list('messages',dm);assert.equal(h.length,1);const message=one(h,id);assert.equal(message.quoted_message_id,null);
      const author=message.author_id;await members(dm,author);assert.ok(['A-requester','A-peer'].includes(author));const question=phrases.get(message.body);assert.ok(question);
      const origin={org_id:orgId,employee:employeeId,author,conversation:dm,message_id:message.id,text:message.body};
      const posted=await post(managerDm,question);const binding={orgId:posted.companyId,employeeId:posted.authorId,ownerId,managerDm:posted.conversationId,questionId:posted.messageId,originDm:origin.conversation,originId:origin.message_id,requesterId:origin.author};
      ctx.remember(binding);binds.push({origin,binding,sideEffect:posted,question});
    }assert.equal(ctx.pendingCount,2);result={binds};
  }else if(m.op==='ambiguous'){const d=await resolveNative(m.id);assert.deepEqual(d,{action:'clarify',text:'请引用你要确认的那条问题，再说明退款是否扣除。'});assert.equal(ctx.pendingCount,2);const s=await post(managerDm,d.text,audits.at(-1).event.messageId);result={decision:d.action,clarifyId:s.messageId,clarifyEffect:s,audit:audits.at(-1),pendingCount:ctx.pendingCount};
  }else if(m.op==='confirm'){chosen=await resolveNative(m.id);assert.equal(chosen.action,'resume');assert.equal(ctx.pendingCount,1);result={chosen,audit:audits.at(-1)};
  }else if(m.op==='replay'){const replay=await resolveNative(chosen.decisionId);assert.equal(replay.action,'ignore');assert.equal(ctx.pendingCount,1);result={replay,audit:audits.at(-1)};
  }else{assert.deepEqual(Object.keys(m).sort(),['op','text']);const {originDm,originId,requesterId}=chosen;await members(originDm,requesterId);const r=await list('messages',originDm);assert.equal(r.length,1);assert.equal(one(r,originId).author_id,requesterId);
    result={effect:await post(originDm,m.text,originId),pendingCount:ctx.pendingCount};}
  await send({op:m.op,...result});if(m.op==='deliver')process.exit(0);
}catch(e){const loc=e.stack?.split('\n').find(x=>x.includes('/device.mjs:'))?.match(/device\.mjs:(\d+)/)?.[1]??'0';await send({op:'failed',code:'device_'+stage+'_'+loc}).catch(()=>{});process.exit(2)}});
process.on('disconnect',()=>process.exit(2));
