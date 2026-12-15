// Local trusted history inbox, not an agent job queue. Only references are persisted.
import {createHash,randomUUID} from 'node:crypto';
import {positionDB,verifiedHistoryScope,authorizedHistoryPage} from './history-position.mjs';
const unable=()=>({state:'unavailable'}),changed=()=>({state:'source_changed'});
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(x);
function transaction(db,work){db.exec('BEGIN IMMEDIATE');try{const r=work();db.exec('COMMIT');return r}catch(e){db.exec('ROLLBACK');throw e}}
function tables(db){db.exec(`CREATE TABLE IF NOT EXISTS history_pending(slot INTEGER PRIMARY KEY CHECK(slot=1),ticket TEXT NOT NULL UNIQUE,binding TEXT NOT NULL,roster TEXT NOT NULL,sequence INTEGER NOT NULL,id TEXT NOT NULL,digest TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS history_inbox(ticket TEXT PRIMARY KEY,binding TEXT NOT NULL,roster TEXT NOT NULL,sequence INTEGER NOT NULL,id TEXT NOT NULL,digest TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('text','skip')), UNIQUE(binding,roster,sequence),UNIQUE(binding,roster,id));
 CREATE TRIGGER IF NOT EXISTS history_must_be_accepted BEFORE UPDATE OF sequence ON group_position
 WHEN NEW.sequence!=OLD.sequence AND (NEW.sequence!=OLD.sequence+1 OR NOT EXISTS(SELECT 1 FROM history_inbox WHERE binding=OLD.binding AND roster=OLD.roster AND sequence=NEW.sequence))
 BEGIN SELECT RAISE(ABORT,'missing durable consumer receipt'); END;`)}
const stamp=m=>createHash('sha256').update(JSON.stringify([m.id,m.sequence,m.author??null,m.text??null])).digest('hex');
const present=(state,row)=>({state,sequence:row.sequence,ticket:row.ticket});
export async function inboxStep(file,scope,ops,request){
 let db;
 try{
  const {op,ticket=null,after=null}=request;
  if(!['offer','accept','read','next'].includes(op)||((op==='accept'||op==='read')?!uuid(ticket):ticket!==null)||(op==='next'?(!Number.isSafeInteger(after)||after<0||after>2147483647):after!==null))return unable();
  const ctx=verifiedHistoryScope(scope,ops),binding=ctx.binding;db=positionDB(file);
  const pos=()=>db.prepare('SELECT binding,roster,sequence FROM group_position WHERE slot=1').get();
  const old=pos();if(old&&old.binding!==binding)return {state:'binding_changed'};
  if(!old&&op!=='offer')return unable();
  transaction(db,()=>{tables(db)});
  const pending=()=>db.prepare('SELECT * FROM history_pending WHERE slot=1').get();
  const accepted=k=>db.prepare('SELECT * FROM history_inbox WHERE ticket=? AND binding=? AND roster=?').get(k,binding,old?.roster??'');
  let entry;
  if(op==='next'){entry=db.prepare("SELECT * FROM history_inbox WHERE binding=? AND roster=? AND sequence>? AND kind='text' ORDER BY sequence LIMIT 1").get(binding,old.roster,after)}
  else if(op==='read'||op==='accept')entry=accepted(ticket);
  if(op==='read'&&!entry)return unable();
  if(op==='accept'&&!entry&&pending()?.ticket!==ticket)return unable();
  const cursor=entry?{sequence:entry.sequence-1,roster:entry.roster}:old;
  const {page,reply}=await authorizedHistoryPage(cursor,ctx,ops);ctx.still();
  const msg=page.message;const hash=msg?stamp(msg):null;
  if(entry){
   if(entry.kind!=='text'||reply.state!=='history'||msg.id!==entry.id||hash!==entry.digest)return changed();
   if(op==='read')return {state:'history',ticket:entry.ticket,message:msg};return present(op==='next'?'receipt':'already_accepted',entry);
  }
  if(op==='next')return {state:'no_receipt'};
  return transaction(db,()=>{
   ctx.still();const now=pos();
   if(!old){if(now)return {state:'position_changed'};db.prepare('INSERT INTO group_position VALUES(1,?,?,?)').run(binding,page.roster,page.next);return reply}
   if(op==='accept'){const a=accepted(ticket);if(a){if(msg?.id!==a.id||hash!==a.digest)return changed();return present('already_accepted',a)}}
   if(!now||now.binding!==binding||now.roster!==old.roster||now.sequence!==old.sequence)return {state:'position_changed'};
   const p=pending();if(p&&(p.binding!==binding||p.roster!==old.roster||p.sequence!==page.next||p.id!==msg?.id||p.digest!==hash))return changed();
   if(reply.state==='caught_up')return reply;
   const offer=p??{ticket:randomUUID(),binding,roster:old.roster,sequence:page.next,id:msg.id,digest:hash};
   if(op==='offer'&&reply.state==='history'){
    if(!p)db.prepare('INSERT INTO history_pending VALUES(1,?,?,?,?,?,?)').run(offer.ticket,binding,old.roster,page.next,msg.id,hash);
    return present('offered',offer);
   }
   if(op==='accept'&&(!p||ticket!==p.ticket))return unable();
   db.prepare('INSERT INTO history_inbox VALUES(?,?,?,?,?,?,?)').run(offer.ticket,binding,old.roster,page.next,msg.id,hash,reply.state==='skipped'?'skip':'text');
   if(db.prepare('UPDATE group_position SET sequence=? WHERE slot=1 AND binding=? AND roster=? AND sequence=?').run(page.next,binding,old.roster,old.sequence).changes!==1)throw Error('position conflict');
   if(p&&db.prepare('DELETE FROM history_pending WHERE slot=1 AND ticket=?').run(ticket).changes!==1)throw Error('pending conflict');
   return op==='accept'?present('accepted',offer):reply;
  });
 }catch{return unable()}finally{db?.close()}
}
