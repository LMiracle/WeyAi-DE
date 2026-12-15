// Return only the normalized version of one image. Trusted host supplies immutable snapshots and callbacks.
import {createHash} from 'node:crypto';
import {isDeepStrictEqual as equal} from 'node:util';
const unavailable=()=>new Error('IMAGE_UNAVAILABLE');
const need=v=>{if(!v)throw unavailable()};
const keys=(o,k)=>o && typeof o==='object' && !Array.isArray(o) && equal(Object.keys(o).sort(),k.split(' ').sort());
const hash=b=>createHash('sha256').update(b).digest('hex');
const hex=x=>typeof x==='string' && /^[a-f0-9]{64}$/.test(x);
const id=x=>typeof x==='string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$/.test(x);
const size=x=>Number.isSafeInteger(x)&&x>0&&x<=4096;
function check(g,s,now){
  need(keys(g,'format scope grant_id session message issued expires active source_sha256 log_sha256 image') && g.format==='de-normalized-image-read/1' && g.active===true && id(g.grant_id) && id(g.message) && /^de-[a-f0-9]{24}$/.test(g.session));
  need([g.issued,now,g.expires].every(Number.isSafeInteger) && g.issued<=now && now<g.expires && g.expires-g.issued<=300 && keys(s,'tenant workspace employee instance room') && Object.values(s).every(id) && equal(s,g.scope) && hex(g.log_sha256) && hex(g.source_sha256));
  const r=g.image;need(r && keys(r,'attachmentId bytes height mediaType width'+(r.name===undefined?'':' name')+(r.originalDimensions===undefined?'':' originalDimensions')) && typeof r.attachmentId==='string' && /^sha256:[a-f0-9]{64}$/.test(r.attachmentId) && ['image/jpeg','image/png','image/webp'].includes(r.mediaType) && Number.isSafeInteger(r.bytes) && r.bytes>0 && r.bytes<=1048576 && size(r.width) && size(r.height));
  if(r.name!==undefined)need(typeof r.name==='string' && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(r.name));
  if(r.originalDimensions)need(keys(r.originalDimensions,'width height') && size(r.originalDimensions.width) && size(r.originalDimensions.height) && r.originalDimensions.width>=r.width && r.originalDimensions.height>=r.height);
}
export async function readNormalizedImage({scope,clock,grant,log,image}){
  try{
    const s=structuredClone(scope),g=structuredClone(await grant());check(g,s,clock());
    const b=await log(g.session);need(Buffer.isBuffer(b) && b.length>0 && b.length<=1048576 && b.at(-1)===10 && hash(b)===g.log_sha256);
    const lines=new TextDecoder('utf-8',{fatal:true}).decode(b).slice(0,-1).split('\n');need(lines.length<=512 && lines.every(x=>x.length>0 && x.length<=262144));
    const [h,...events]=lines.map(line=>JSON.parse(line));need(h.type==='session' && h.version===4 && h.id===g.session && h.cwd==='/work' && h.isSeeded===false && h.delegationDepth===0 && !h.origin && !h.parentSession);
    const u=events.filter(e=>e.type==='user/message' && e.data?.source?.kind==='user');need(u.length===1 && u[0].data.id===g.message && u[0].data.role==='user');
    const embeds=u[0].data.content.filter(x=>x.type!=='text');need(embeds.length===1 && equal(embeds[0],{type:'image',attachment:g.image}));const ends=events.filter(e=>e.type==='turn/end');need(ends.length===1 && ends[0].data.reason.kind==='completed' && events.indexOf(u[0])<events.indexOf(ends[0]));
    const obj=await image(structuredClone(g.image));need(equal(obj.ref,g.image) && obj.data instanceof Uint8Array && obj.data.byteLength===g.image.bytes);
    const result=Buffer.from(obj.data);need('sha256:'+hash(result)===g.image.attachmentId);const live=await grant();check(live,s,clock());need(equal(live,g));return result;
  }catch{throw unavailable()}
}
