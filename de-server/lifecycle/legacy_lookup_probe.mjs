// Private process, launched only after v1 preflight. No writes and no row contents on stdout.
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';
import {isDeepStrictEqual} from 'node:util';
const path=n=>'/copies/'+n;
const digest=p=>createHash('sha256').update(readFileSync(p)).digest('hex');
const requireThat=v=>{if(!v)throw Error('READER_UNCONFIRMED')};
try {
  const before=path('before.sqlite'),current=path('current.sqlite'),reader=path('followup-work.mjs');
  const pin=digest(reader);requireThat(pin==='68981b5f51e0b5b27aa7b3c1a1bf48b8d49a92a5bba42093dae34401b190780b');
  const {lookupFollowup}=await import(reader);
  const enumerate=file=>{const db=new DatabaseSync(file,{readOnly:true});try {
    db.exec('PRAGMA query_only=ON; PRAGMA trusted_schema=OFF');
    return db.prepare('SELECT recordId,ticket,attempt,binding,messageId,due,action FROM followups LIMIT 65').all().map(r=>({...r}));
  }finally{db.close()}};
  const old=enumerate(before),now=enumerate(current);requireThat(old.length<=64 && now.length>0 && now.length<=64);
  const original=new Map(old.map(r=>[r.recordId,r]));let matched=0,absent=0;
  for(const row of now){
    const {recordId,...request}=row;
    requireThat(isDeepStrictEqual(lookupFollowup(current,request),row));
    const previous=lookupFollowup(before,request);
    if(original.has(recordId)){requireThat(isDeepStrictEqual(original.get(recordId),row) && isDeepStrictEqual(previous,row));matched++;}
    else{requireThat(previous===null);absent++;}
  }
  requireThat(matched===old.length);
  console.log(JSON.stringify({format:'de-lookup-pair/1',before_sha256:digest(before),current_sha256:digest(current),reader_sha256:pin,before_matched:matched,current_matched:now.length,before_absent:absent}));
}catch{process.exitCode=2}
