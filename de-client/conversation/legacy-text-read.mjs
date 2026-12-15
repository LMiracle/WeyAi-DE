// Observe an isolated JSONL backend only. No migration/activation authority or raw content output.
import {createHash} from 'node:crypto';
const hash=s=>createHash('sha256').update(s,'utf8').digest('hex');
const denied=()=>new Error('LEGACY_TURN_UNCONFIRMED');
const must=v=>{if(!v)throw denied()};
const known=new Set('agent/inbox/spliced turn/start step/start system/message user/message request/header request/context session/title assistant/message step/end turn/end'.split(' '));
const root=h=>h && h.version===4 && h.cwd==='/work' && h.isSeeded===false && h.delegationDepth===0 && !h.parentSession && !h.origin;
const text=m=>{must(Array.isArray(m.content) && m.content.length===1 && m.content[0].type==='text' && typeof m.content[0].text==='string' && Buffer.byteLength(m.content[0].text)<=8192);return hash(m.content[0].text)};
export async function inspectHistoricalText(store,pin,phase){
  try{
    const p=structuredClone(pin);must(['prepare','published'].includes(phase) && /^de-[a-f0-9]{24}$/.test(p.session) && /^[A-Za-z0-9._:-]{1,160}$/.test(p.message) && [p.question_sha256,p.answer_sha256].every(s=>typeof s==='string' && /^[a-f0-9]{64}$/.test(s)));
    const physical=phase==='prepare'?3:4, status=phase==='prepare'?'migration-required':'current';
    const path=`/work/dsh/sessions/--work--/${p.session}/session.v${physical}.jsonl`;
    const check=s=>must(s?.formatStatus===status && s.location?.kind==='jsonl' && s.location.path===path && s.header?.id===p.session && root(s.header));
    check(await store.stat(p.session));const handle=await store.open(p.session,'read');
    try{
      must(handle.access==='read' && handle.id===p.session && root(handle.header) && handle.header.id===p.session);
      const {events}=await handle.read(0,513);must(Array.isArray(events) && events.length>0 && events.length<=512);
      let q,a,trace=[];
      for(const [i,e] of events.entries()){
        must(e.seq===i && known.has(e.type));const d=e.data;
        if(e.type==='turn/start'){must(d.turn===1);trace.push('start')}
        if(e.type==='user/message' && d.source.kind==='user'){must(d.role==='user' && d.id===p.message);q=text(d);trace.push('user')}
        if(e.type==='assistant/message'){must(d.turn===1 && d.message.role==='assistant');a=text(d.message);trace.push('answer')}
        if(e.type==='turn/end'){must(d.turn===1 && d.reason.kind==='completed');trace.push('end')}
      }
      must(trace.join(',')==='start,user,answer,end' && q===p.question_sha256 && a===p.answer_sha256);check(await store.stat(p.session));
      return {session:p.session,message:p.message,source_file_generation:physical,logical_generation:handle.header.version,status,question_sha256:q,answer_sha256:a,events:events.length};
    }finally{await handle.close()}
  }catch{throw denied()}
}
