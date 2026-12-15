// Single seat / single group. A checkpoint is a read position, never a permission or an execution claim.
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
const id=x=>typeof x==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(x);
const hex=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(x);
const seq=x=>Number.isSafeInteger(x)&&x>=0&&x<=2147483647;
const keys=(v,k)=>v!=null&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
function need(x){if(!x)throw Error('unavailable')}
export function verifiedHistoryScope(scope,ops){
  const {binding:b,approval:a}=scope,t=b.target;
  const ids=[t.tenant,t.workspace,t.employee,t.host,t.instance,b.computer,b.assignment,a.group];
  const valid=()=>Number.isSafeInteger(a.expires)&&Date.now()<a.expires*1000;
  need(ids.every(id)&&[b.public,b.digest,a.route_digest].every(hex)&&[b.revision,a.route_revision].every(x=>Number.isSafeInteger(x)&&x>0)&&valid());
  const pin=ops.pin(scope);need(hex(pin));const still=()=>need(valid()&&ops.pin(scope)===pin);
  const binding=createHash('sha256').update(JSON.stringify([...ids,b.public,b.digest,b.revision,a.route_digest,a.route_revision,pin])).digest('hex');
  return {b,a,t,binding,still};
}
export function positionDB(file){
 const db=new DatabaseSync(file);try{db.exec(`PRAGMA busy_timeout=3000; PRAGMA synchronous=FULL;
    CREATE TABLE IF NOT EXISTS group_position(slot INTEGER PRIMARY KEY CHECK(slot=1), binding TEXT NOT NULL,roster TEXT NOT NULL,sequence INTEGER NOT NULL CHECK(sequence BETWEEN 0 AND 2147483647))`);return db}catch(e){db.close();throw e}
}
export async function authorizedHistoryPage(old,ctx,ops){
  const {a,b,t,still}=ctx;if(old)need(seq(old.sequence)&&uuid(old.roster));
  const peer=await ops.connect();still();const page=await peer.read(old?{sequence:old.sequence,roster:old.roster}:null);still();
  const who={workspace:t.workspace,employee:t.employee,computer:b.computer,assignment:b.assignment,group:a.group};
  need(keys(page,[...Object.keys(who),'roster','next',...(old?['message']:[])])&&Object.entries(who).every(([k,x])=>page[k]===x)&&uuid(page.roster)&&seq(page.next));
  if(!old)return {page,reply:{state:'initialized',sequence:page.next}};
  need(page.roster===old.roster);const m=page.message;let reply;
  if(m===null){need(page.next===old.sequence);reply={state:'caught_up',sequence:old.sequence}}
  else{
   need(page.next===old.sequence+1&&id(m.id)&&m.sequence===page.next);
   if(keys(m,['id','sequence','skip'])&&m.skip===true)reply={state:'skipped',sequence:page.next};
   else{need(keys(m,['id','sequence','author','text'])&&id(m.author)&&m.author!==t.employee&&typeof m.text==='string'&&Buffer.byteLength(m.text)>0&&Buffer.byteLength(m.text)<=4000);reply={state:'history',sequence:page.next,message:m}}
  }
  return {page,reply};
}
// Compatibility reader for pre-inbox positions only; not a durable consumer.
export async function resumeStep(file,scope,ops){
 let db;try{
  const ctx=verifiedHistoryScope(scope,ops),binding=ctx.binding;db=positionDB(file);
  if(db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history_inbox'").get())return {state:'unavailable'};
  const old=db.prepare('SELECT binding,roster,sequence FROM group_position WHERE slot=1').get();
  if(old && old.binding!==binding)return {state:'binding_changed'};
  const {page,reply}=await authorizedHistoryPage(old,ctx,ops);ctx.still();
  if(!old){const z=db.prepare('INSERT INTO group_position(slot,binding,roster,sequence) VALUES(1,?,?,?) ON CONFLICT(slot) DO NOTHING').run(binding,page.roster,page.next);return z.changes===1?reply:{state:'position_changed'}}
  const claim=db.prepare('UPDATE group_position SET sequence=? WHERE slot=1 AND binding=? AND roster=? AND sequence=?').run(page.next,binding,old.roster,old.sequence);
  return claim.changes===1?reply:{state:'position_changed'};
 }catch{return {state:'unavailable'}}finally{db?.close()}
}
