// Read-only, one known completed turn. This result does not authorize a file download or activation.
import {createHash} from 'node:crypto';
import {isDeepStrictEqual as equal} from 'node:util';
const denied=()=>new Error('UPGRADE_TURN_UNAVAILABLE');
const must=v=>{if(!v)throw denied()};
const hash=text=>createHash('sha256').update(text,'utf8').digest('hex');
const known=new Set('agent/inbox/spliced turn/start step/start system/message user/message request/header request/context session/title assistant/message step/end turn/end'.split(' '));
export async function inspectTurn(service,pin){
  try{
    const p=structuredClone(pin);
    must(/^de-[0-9a-f]{24}$/.test(p.session) && typeof p.message==='string' && /^[A-Za-z0-9_.:-]{1,160}$/.test(p.message) && p.generation===4);
    const handle=await service.open(p.session,'read');
    try{
      const hdr=handle.header;
      must(handle.access==='read' && handle.id===p.session && hdr.id===p.session && hdr.version===p.generation && hdr.cwd==='/work' && !hdr.parentSession && !hdr.origin && hdr.isSeeded===false && hdr.delegationDepth===0);
      const {events}=await handle.read(0,513);must(Array.isArray(events) && events.length>0 && events.length<=512);
      let trace=[],q,a,file;
      for(const [i,e] of events.entries()){
        must(e.seq===i && known.has(e.type));const d=e.data;
        if(e.type==='turn/start'){must(d.turn===1);trace.push('start')}
        if(e.type==='user/message' && d.source.kind==='user'){
          must(d.id===p.message && d.role==='user' && d.content.length===2 && d.content[0].type==='text' && typeof d.content[0].text==='string' && equal(d.content[1],{type:'file',attachment:p.file}));
          q=hash(d.content[0].text);file=structuredClone(d.content[1].attachment);trace.push('question');
        }
        if(e.type==='assistant/message'){
          const m=d.message;must(d.turn===1 && m.role==='assistant' && m.content.length===1 && m.content[0].type==='text' && typeof m.content[0].text==='string');a=hash(m.content[0].text);trace.push('answer');
        }
        if(e.type==='turn/end'){must(d.turn===1 && d.reason.kind==='completed');trace.push('end')}
      }
      must(equal(trace,['start','question','answer','end']) && q===p.question_sha256 && a===p.answer_sha256);
      return {session:hdr.id,message:p.message,generation:hdr.version,question_sha256:q,answer_sha256:a,file,events:events.length};
    }finally{await handle.close()}
  }catch{throw denied()}
}
