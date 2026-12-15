// Local-only bounded verifier; this module does not authenticate human IM users or mount files.
// All callbacks and the scope must be supplied by a trusted supervisor, not an agent or message.
import {createHash} from 'node:crypto';
import {isDeepStrictEqual as equal} from 'node:util';
const unavailable=()=>new Error('ATTACHMENT_UNAVAILABLE');
const must=v=>{if(!v)throw unavailable()};
const hex=/^[a-f0-9]{64}$/, id=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$/;
const hash=b=>createHash('sha256').update(b).digest('hex');
const keys=(v,k)=>v!==null && typeof v==='object' && !Array.isArray(v) && equal(Object.keys(v).sort(),k.split(' ').sort());
const goodId=x=>typeof x==='string' && id.test(x);
const scopeOk=s=>keys(s,'tenant workspace employee instance room') && Object.values(s).every(goodId);
export const MAX_FILE=1024*1024;
function admitted(g,s,now){
  must(keys(g,'format grant_id scope session message file log_sha256 active issued expires') && g.format==='de-dsh-file-read/1' && g.active===true && goodId(g.grant_id));
  must(scopeOk(s) && scopeOk(g.scope) && equal(s,g.scope) && /^de-[a-f0-9]{24}$/.test(g.session) && goodId(g.message) && hex.test(g.log_sha256));
  must([now,g.issued,g.expires].every(Number.isSafeInteger) && g.issued<=now && now<g.expires && g.expires-g.issued<=300);
  const r=g.file;must(keys(r,'attachmentId name bytes') && typeof r.attachmentId==='string' && /^sha256:[a-f0-9]{64}$/.test(r.attachmentId) && typeof r.name==='string' && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(r.name) && !r.name.endsWith('.') && !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(r.name));
  must(Number.isSafeInteger(r.bytes) && r.bytes>0 && r.bytes<=MAX_FILE);
}
function matchLog(raw,g){
  must(Buffer.isBuffer(raw) && raw.length>0 && raw.length<=1024*1024 && raw.at(-1)===10 && hash(raw)===g.log_sha256);
  const lines=new TextDecoder('utf-8',{fatal:true}).decode(raw).trimEnd().split('\n');must(lines.length<=512 && lines.every(x=>x.length>0 && x.length<=262144));
  const [h,...events]=lines.map(s=>JSON.parse(s));must(h.type==='session' && h.version===4 && h.id===g.session && h.isSeeded===false && h.delegationDepth===0 && !h.parentSession && !h.origin);
  const rows=events.filter(e=>e.type==='user/message' && e.data.id===g.message);must(rows.length===1 && rows[0].data.source.kind==='user' && rows[0].data.role==='user');
  const files=rows[0].data.content.filter(b=>b.type==='file');must(files.length===1 && equal(files[0],{type:'file',attachment:g.file}));
  const ends=events.filter(e=>e.type==='turn/end');must(ends.length===1 && ends[0].data.reason.kind==='completed' && events.indexOf(rows[0])<events.indexOf(ends[0]));
}
export async function readGrantedFile({scope,currentGrant,clock,readLog,openStream}){
  try{
    const s=structuredClone(scope),g=structuredClone(await currentGrant());admitted(g,s,clock());matchLog(await readLog(g.session),g);
    // DSH readFileStream can yield all bytes and only then reject a corrupt object.
    const body=Buffer.alloc(g.file.bytes);let n=0;
    for await(const part of openStream({...g.file})){
      must(part instanceof Uint8Array && part.length>0 && part.length<=body.length-n);body.set(part,n);n+=part.length;
    }
    must(n===body.length && 'sha256:'+hash(body)===g.file.attachmentId);
    const live=await currentGrant();admitted(live,s,clock());must(equal(g,live));return body;
  }catch{throw unavailable()}
}
