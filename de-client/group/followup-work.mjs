// One fixed internal business action: create a follow-up for review, never send or call another tool.
import {DatabaseSync} from 'node:sqlite';
import {randomUUID} from 'node:crypto';
import {isDeepStrictEqual as equal} from 'node:util';
export function registerFollowup(file,request){
 const db=new DatabaseSync(file);try{
  db.exec(`PRAGMA synchronous=FULL; PRAGMA busy_timeout=3000; CREATE TABLE IF NOT EXISTS followups(
    recordId TEXT PRIMARY KEY,ticket TEXT NOT NULL UNIQUE,attempt TEXT NOT NULL UNIQUE,binding TEXT NOT NULL,messageId TEXT NOT NULL,due TEXT NOT NULL,action TEXT NOT NULL CHECK(action='sales.followup.register'),status TEXT NOT NULL CHECK(status='needs_review'))`);
  const recordId=randomUUID();const {ticket,attempt,binding,messageId,due,action}=request;
  db.prepare("INSERT INTO followups VALUES(?,?,?,?,?,?,?,'needs_review')").run(recordId,ticket,attempt,binding,messageId,due,action);
  const row=db.prepare("SELECT recordId,ticket,attempt,binding,messageId,due,action FROM followups WHERE recordId=? AND status='needs_review'").get(recordId);
  if(!row||!equal({...row},{...request,recordId}))throw Error('FOLLOWUP_UNCONFIRMED');return {...row};
 }finally{db.close()}
}

// Reconciliation never opens this database writable (including when the file is absent).
// Search both independent unique keys. A split match or a duplicate must not be silently picked.
export function lookupFollowup(file,request){
 const db=new DatabaseSync(file,{readOnly:true});
 try{
  db.exec('PRAGMA query_only=ON; PRAGMA trusted_schema=OFF');
  const table=db.prepare("SELECT type FROM sqlite_schema WHERE name='followups'").get();if(table?.type!=='table')return null;
  const rows=db.prepare('SELECT recordId,ticket,attempt,binding,messageId,due,action,status FROM followups WHERE attempt=? OR ticket=? LIMIT 2').all(request.attempt,request.ticket);
  if(rows.length!==1)return null;
  const {status,...receipt}=rows[0];return status==='needs_review'&&equal(receipt,{...request,recordId:receipt.recordId}) ? receipt : null;
 }finally{db.close()}
}
