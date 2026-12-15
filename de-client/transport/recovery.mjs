// Technical receipt for a single authenticated DM message, not a business task queue.
// The IM adapter supplies immutable authorized events, not model/tool arguments.
import {DatabaseSync} from 'node:sqlite';
const ident=x=>typeof x==='string'&&/^[\w.:-]{1,160}$/.test(x);
const result=(state,replyId)=>replyId?{state,replyId}:{state};
export class Recovery {
  #db; #org; #employee;
  constructor(path,{org,employee}) {
    if(!ident(org)||!ident(employee))throw Error('invalid binding');
    this.#org=org;this.#employee=employee;this.#db=new DatabaseSync(path);
    this.#db.exec(`PRAGMA busy_timeout=3000; PRAGMA synchronous=FULL; PRAGMA secure_delete=ON;
      CREATE TABLE IF NOT EXISTS dm_receipts(k TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN('effect_unknown','prepared','delivery_unknown','sent')), draft TEXT, reply_id TEXT);`);
  }
  close(){this.#db.close()}
  // lookup returns a unique committed employee reply for this exact origin AND draft,
  // never an unverified ID; absence on an eventually consistent API is not proof of noncommit.
  // Model output is never a recipient or a command. post must recheck its audience.
  async process(event,io){
    const e=Object.freeze({...event});
    if(e.org!==this.#org||e.employee!==this.#employee||!ident(e.room)||!ident(e.id)||!ident(e.author)||e.human!==true||e.author===e.employee||e.direct!==true||!['live','catchup'].includes(e.source))return result('ignored');
    const allowed=async phase=>(await io.authorize(e,phase))===true;
    if(!await allowed('read'))return result('denied');
    const db=this.#db,k=JSON.stringify([e.org,e.employee,e.room,e.id,e.author]);
    const first=db.prepare("INSERT INTO dm_receipts(k,state) VALUES(?,'effect_unknown') ON CONFLICT(k) DO NOTHING").run(k).changes;
    if(first){
      // Write-ahead claim (committed before any external effects). A crashed writer is never rerun.
      let draft;try{draft=await io.produce(e)}catch{return result('effect_unknown')}
      if(typeof draft!=='string'||draft.length===0||Buffer.byteLength(draft)>32768)return result('effect_unknown');
      db.prepare("UPDATE dm_receipts SET state='prepared',draft=? WHERE k=? AND state='effect_unknown'").run(draft,k);
    }
    const read=()=>db.prepare('SELECT state,draft,reply_id FROM dm_receipts WHERE k=?').get(k);
    const finish=id=>{if(!ident(id))return result('delivery_unknown');db.prepare("UPDATE dm_receipts SET state='sent',draft=NULL,reply_id=? WHERE k=? AND state='delivery_unknown'").run(id,k);const row=read();return result(row.state,row.reply_id)};
    const row=read();if(row.state==='sent'||row.state==='effect_unknown')return result(row.state,row.reply_id);
    if(!await allowed('deliver'))return result('denied');
    if(row.state==='delivery_unknown'){
      let id;try{id=await io.lookup(e,row.draft)}catch{return result('delivery_unknown')}
      return finish(id);
    }
    if(!db.prepare("UPDATE dm_receipts SET state='delivery_unknown' WHERE k=? AND state='prepared'").run(k).changes){const now=read();return result(now.state,now.reply_id)}
    let id;try{id=await io.post(e,row.draft)}catch{return result('delivery_unknown')}
    return finish(id);
  }
}
