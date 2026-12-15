// Private host-facing API. Accepted history is read-only unless a distinct exact approval is present.
import {createHash,randomUUID} from 'node:crypto';
import {isDeepStrictEqual as equal} from 'node:util';
import {inboxStep} from './history-inbox.mjs';
import {verifiedHistoryScope,positionDB} from './history-position.mjs';
const uuid=v=>typeof v==='string'&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(v);
const sha=v=>createHash('sha256').update(v).digest('hex');
const no=()=>({state:'unavailable'});
function day(v){if(typeof v!=='string'||!/^20[0-9]{2}-[0-9]{2}-[0-9]{2}$/.test(v))return false;const d=new Date(v+'T00:00:00Z');return !Number.isNaN(d.valueOf())&&d.toISOString().slice(0,10)===v}
const publicRow=r=>!r?{state:'not_started'}:r.state==='completed'?{state:'completed',recordId:r.record_id}:{state:'effect_unknown'};
// The business receipt and original permit must match before touching the local execution state.
// Reauthorization is repeated after I/O; a previous successful history read is not a grant.
async function reconcileExisting(file,db,ctx,scope,ops,ticket,g,permit,m,lookup){
 const unknown={state:'effect_unknown'};
 const find=()=>db.prepare('SELECT permit,approval_id,attempt,state,record_id FROM history_effect WHERE ticket=? AND binding=?').get(ticket,ctx.binding);
 const original=find();if(!original)return {state:'not_started'};
 if(original.permit!==permit||original.approval_id!==g.approvalId)return {state:'approval_conflict'};
 if(original.state==='completed')return publicRow(original);
 if(original.state!=='effect_unknown'||original.record_id!==null||!uuid(original.attempt)||typeof lookup!=='function')return unknown;
 const req=Object.freeze({action:g.action,ticket,messageId:m.id,due:g.due,attempt:original.attempt,binding:ctx.binding});
 let receipt;try{receipt=await lookup(req)}catch{return unknown}
 if(!uuid(receipt?.recordId)||!equal(receipt,{...req,recordId:receipt.recordId}))return unknown;
 const live=await inboxStep(file,scope,ops,{op:'read',ticket});ctx.still();
 if(live.state!=='history'||live.ticket!==ticket||!equal(live.message,m))return no();
 db.exec('BEGIN IMMEDIATE');try{
  const r=find();if(!r||r.permit!==permit||r.approval_id!==g.approvalId||r.attempt!==req.attempt){db.exec('ROLLBACK');return unknown}
  if(r.state==='completed'){db.exec('ROLLBACK');return r.record_id===receipt.recordId?publicRow(r):unknown}
  if(r.state!=='effect_unknown'||r.record_id!==null){db.exec('ROLLBACK');return unknown}
  db.exec(`CREATE TABLE IF NOT EXISTS history_effect_reconciled(ticket TEXT PRIMARY KEY,attempt TEXT NOT NULL UNIQUE,record_id TEXT NOT NULL,permit TEXT NOT NULL,receipt_sha256 TEXT NOT NULL)`);
  const fingerprint=sha(JSON.stringify([req.action,ticket,req.messageId,req.due,req.attempt,req.binding,receipt.recordId]));
  db.prepare('INSERT INTO history_effect_reconciled VALUES(?,?,?,?,?)').run(ticket,req.attempt,receipt.recordId,permit,fingerprint);
  const z=db.prepare("UPDATE history_effect SET state='completed',record_id=? WHERE ticket=? AND binding=? AND approval_id=? AND attempt=? AND permit=? AND state='effect_unknown' AND record_id IS NULL").run(receipt.recordId,ticket,ctx.binding,g.approvalId,req.attempt,permit);
  if(z.changes!==1)throw Error('effect changed');db.exec('COMMIT');return {state:'completed',recordId:receipt.recordId};
 }catch{db.exec('ROLLBACK');return unknown}
}
export async function runHistoryEffect(file,scope,ops,command,perform,lookup){
 let db,claimed=false;
 try{
  const {mode,ticket}=command;if(!uuid(ticket)||!['execute','status','reconcile'].includes(mode))return no();
  const ctx=verifiedHistoryScope(scope,ops);let g,permit;
  if(mode!=='status'){
   g=structuredClone(command.grant);
   if(!g||Object.keys(g).sort().join(',')!=='action,approvalId,binding,bodySha256,due,expires,format,messageId,ticket'||g.format!=='de-history-effect/1'||g.action!=='sales.followup.register'||g.ticket!==ticket||g.binding!==ctx.binding||!uuid(g.approvalId)||!day(g.due)||!Number.isSafeInteger(g.expires)||g.expires>scope.approval.expires||(mode==='execute'&&Date.now()>=g.expires*1000))return no();
   permit=sha(JSON.stringify([g.format,g.approvalId,g.ticket,g.binding,g.messageId,g.bodySha256,g.action,g.due,g.expires]));
  }
  const input=await inboxStep(file,scope,ops,{op:'read',ticket});ctx.still();if(input.state!=='history'||input.ticket!==ticket)return no();
  const m=input.message,source=sha(JSON.stringify([m.id,m.sequence,m.author,m.text]));
  if(g&&(g.messageId!==m.id||g.bodySha256!==sha(m.text)||(mode==='execute'&&Date.now()>=g.expires*1000)))return no();
  db=positionDB(file);
  if(mode==='reconcile'){
   if(!db.prepare("SELECT 1 FROM sqlite_schema WHERE name='history_effect' AND type='table'").get())return {state:'not_started'};
   return await reconcileExisting(file,db,ctx,scope,ops,ticket,g,permit,m,lookup);
  }
  db.exec(`CREATE TABLE IF NOT EXISTS history_effect(ticket TEXT PRIMARY KEY REFERENCES history_inbox(ticket),binding TEXT NOT NULL,approval_id TEXT NOT NULL UNIQUE,permit TEXT NOT NULL,attempt TEXT NOT NULL UNIQUE,state TEXT NOT NULL CHECK(state IN ('effect_unknown','completed')),record_id TEXT, CHECK ((state='completed')=(record_id IS NOT NULL)))`);
  const read=()=>db.prepare('SELECT state,permit,record_id FROM history_effect WHERE ticket=? AND binding=?').get(ticket,ctx.binding);
  if(mode==='status')return publicRow(read());
  const attempt=randomUUID();ctx.still();if(Date.now()>=g.expires*1000)return no();
  const win=db.prepare(`INSERT INTO history_effect(ticket,binding,approval_id,permit,attempt,state)
    SELECT i.ticket,i.binding,?,?,?,'effect_unknown' FROM history_inbox i JOIN group_position p ON p.binding=i.binding AND p.roster=i.roster AND p.sequence>=i.sequence
    WHERE i.ticket=? AND i.binding=? AND i.kind='text' AND i.id=? AND i.sequence=? AND i.digest=? ON CONFLICT DO NOTHING`).run(g.approvalId,permit,attempt,ticket,ctx.binding,m.id,m.sequence,source);
  if(win.changes!==1){const r=read();return r&&r.permit===permit?publicRow(r):{state:'approval_conflict'}}
  // SQLite autocommit completed with synchronous=FULL. No cleanup or retry of this claim on error.
  claimed=true;ctx.still();if(Date.now()>=g.expires*1000)return {state:'effect_unknown'};
  const req=Object.freeze({action:g.action,ticket,messageId:m.id,due:g.due,attempt,binding:ctx.binding});
  const answer=await perform(req);if(!uuid(answer?.recordId)||!equal(answer,{...req,recordId:answer.recordId}))return {state:'effect_unknown'};
  const row=db.prepare("UPDATE history_effect SET state='completed',record_id=? WHERE ticket=? AND binding=? AND permit=? AND attempt=? AND state='effect_unknown'").run(answer.recordId,ticket,ctx.binding,permit,attempt);
  return row.changes===1?{state:'completed',recordId:answer.recordId}:{state:'effect_unknown'};
 }catch{return claimed?{state:'effect_unknown'}:no()}finally{db?.close()}
}
