// Receipt delivery is not business execution. This module imports no business tool or writer.
import {createHash,randomUUID} from 'node:crypto';
import {isDeepStrictEqual as same} from 'node:util';
import {verifiedHistoryScope,positionDB} from './history-position.mjs';
import {inboxStep} from './history-inbox.mjs';
import {submitApprovedGroupReply} from './explicit-group-reply.mjs';
const text='销售跟进已登记，待复核。',digest=s=>createHash('sha256').update(s).digest('hex'),textSha256=digest(text);
const uuid=v=>typeof v==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(v);
const id=v=>typeof v==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(v);
const unavailable=()=>({state:'unavailable'});
export async function resultReply(file,scope,ops,{mode,ticket,grant}){
 let db,claimed=false;
 try{
  if(!uuid(ticket)||!['prepare','send','verify','status'].includes(mode))return unavailable();
  const ctx=verifiedHistoryScope(scope,ops),read=()=>inboxStep(file,scope,ops,{op:'read',ticket});
  const input=await read();ctx.still();if(input.state!=='history')return unavailable();const m=input.message;
  db=positionDB(file);
  const business=()=>db.prepare("SELECT record_id FROM history_effect WHERE binding=? AND ticket=? AND state='completed'").get(ctx.binding,ticket)?.record_id;
  if(!db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='history_effect'").get())return {state:'business_unconfirmed'};
  const recordId=business();if(!uuid(recordId))return {state:'business_unconfirmed'};
  db.exec(`CREATE TABLE IF NOT EXISTS result_reply(ticket TEXT PRIMARY KEY,binding TEXT NOT NULL,room TEXT NOT NULL,root TEXT NOT NULL,seq INTEGER NOT NULL,record TEXT NOT NULL,delivery TEXT NOT NULL UNIQUE,basis TEXT NOT NULL,body_sha TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN('pending','delivery_unknown','sent','rejected')),im_id TEXT, CHECK((state='sent')=(im_id IS NOT NULL)))`);
  const row=()=>db.prepare('SELECT * FROM result_reply WHERE ticket=?').get(ticket);
  const pub=r=>r.state==='sent'?{state:'sent',id:r.im_id}:{state:r.state,delivery:r.delivery};
  let r=row(),candidate;
  if(!r&&mode==='prepare'){
   candidate=await ops.openCandidate(m);ctx.still();if(!candidate||!same(candidate.source,m)||business()!==recordId)return unavailable();const h=candidate.handle.describe();if(h.root!==m.id||h.sequence!==m.sequence)return unavailable();
   db.prepare("INSERT INTO result_reply VALUES(?,?,?,?,?,?,?,?,?,'pending',NULL) ON CONFLICT(ticket) DO NOTHING").run(ticket,ctx.binding,scope.approval.group,m.id,m.sequence,recordId,randomUUID(),JSON.stringify(h),textSha256);r=row();
  }
  if(!r)return {state:'not_prepared'};
  if(r.binding!==ctx.binding||r.room!==scope.approval.group||r.root!==m.id||r.seq!==m.sequence||r.record!==recordId||r.body_sha!==textSha256||!uuid(r.delivery))return unavailable();
  if(mode==='prepare'&&r.state==='pending')return {...pub(r),proposal:{ticket,recordId,binding:ctx.binding,group:r.room,info:JSON.parse(r.basis),text,textSha256}};
  if(mode==='status'||mode==='prepare'||r.state==='sent'||r.state==='rejected')return pub(r);
  const fixed=JSON.parse(r.basis), unknown=()=>({state:'delivery_unknown',delivery:r.delivery});
  function complete(messageId){const z=db.prepare("UPDATE result_reply SET state='sent',im_id=? WHERE ticket=? AND delivery=? AND state='delivery_unknown' AND im_id IS NULL").run(messageId,ticket,r.delivery);if(z.changes===1)return {state:'sent',id:messageId};const now=row();return now?.state==='sent'&&now.im_id===messageId?pub(now):unknown()}
  if(mode==='verify'){
   if(r.state!=='delivery_unknown')return pub(r);
   let found;try{found=await ops.lookup({room:r.room,delivery:r.delivery})}catch{return unknown()}
   if(!id(found?.id)||found.id===m.id||!same(found,{delivery:r.delivery,workspace:ctx.t.workspace,employee:ctx.t.employee,group:r.room,root:m.id,sequence:m.sequence+1,textSha256,id:found.id}))return unknown();
   const again=await read();ctx.still();if(!same(again,input)||business()!==recordId)return unavailable();return complete(found.id);
  }
  if(r.state!=='pending')return pub(r);
  if(!grant||!same(grant,{format:'de-result-notice/1',ticket,binding:ctx.binding,recordId,delivery:r.delivery,reply:{format:'de-explicit-group-reply/1',binding:scope.binding,group:r.room,...fixed,textSha256,expires:grant.reply?.expires}}))return unavailable();
  candidate=await ops.openCandidate(m);ctx.still();if(!candidate||!same(candidate.source,m)||!same(candidate.handle.describe(),fixed))return {state:'stale'};
  const response=await submitApprovedGroupReply(candidate.handle,scope,grant.reply,text,{installed:ops.pin,send:async request=>{
    ctx.still();if(business()!==recordId||Date.now()>=grant.reply.expires*1000)throw Error('not current');
    const win=db.prepare("UPDATE result_reply SET state='delivery_unknown' WHERE ticket=? AND binding=? AND delivery=? AND state='pending'").run(ticket,ctx.binding,r.delivery);
    if(win.changes!==1)throw Error('already claimed');claimed=true;return ops.send(request,r.delivery);
  }});
  if(!claimed)return pub(row());
  if(response.state==='sent')return complete(response.id);
  if(response.state==='rejected'){db.prepare("UPDATE result_reply SET state='rejected' WHERE ticket=? AND delivery=? AND state='delivery_unknown'").run(ticket,r.delivery);return pub(row())}
  return unknown();
 }catch{return claimed?{state:'delivery_unknown'}:unavailable()}finally{db?.close()}
}
