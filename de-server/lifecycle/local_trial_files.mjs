// Offline inspector for a pre-enrolled rollback. No prompt, tool, profile extension or network API.
import {readFileSync,writeFileSync,realpathSync,lstatSync} from 'node:fs';
import {createHash} from 'node:crypto';
const h=b=>createHash('sha256').update(b).digest('hex');const need=v=>{if(!v)throw Error('REFUSED')};
export const name='de-fixed-readback';export const inject=['attachments','sessionPersistence'];
export async function apply(ctx){const read=[];let ok=false;try{
 const items=JSON.parse(readFileSync('/work/items.json','utf8'));need(items.length===2);
 for(const i of items){
  const path=`/work/dsh/sessions/--work--/${i.session}/session.v4.jsonl`;
  need(realpathSync(path)===path && lstatSync(path).size<=1048576);const raw=readFileSync(path);need(h(raw)===i.log);
  const handle=await ctx.sessionPersistence.open(i.session,'read');let ref;
  try{need(handle.access==='read' && handle.id===i.session && handle.header.version===4 && handle.header.cwd==='/work' && handle.header.isSeeded===false && !handle.header.parentSession);const {events}=await handle.read(0,513);need(events.length<=512 && events.filter(e=>e.type==='turn/start').length===1 && events.filter(e=>e.type==='assistant/message').length===1 && !events.some(e=>/^(tool\/|tool-call\/|job\/|subagent\/)/.test(e.type)));const users=events.filter(e=>e.type==='user/message' && e.data.source?.kind==='user');const ends=events.filter(e=>e.type==='turn/end');need(users.length===1 && users[0].data.id===i.message && ends.length===1 && ends[0].data.reason.kind==='completed');const files=users[0].data.content.filter(x=>x.type==='file');need(files.length===1);ref=files[0].attachment}finally{await handle.close()}
  need(ref.attachmentId==='sha256:'+i.file && ref.bytes===i.bytes && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(ref.name));const p=`/copy/dsh/attachments/v1/files/${i.file.slice(0,2)}/${i.file}/${ref.name}`;need(realpathSync(p)===p && ctx.attachments.fileHostPath(ref)===p && lstatSync(p).size===i.bytes);const digest=createHash('sha256');let n=0;for await(const part of ctx.attachments.readFileStream(ref)){n+=part.length;need(n<=i.bytes);digest.update(part)}need(n===i.bytes && digest.digest('hex')===i.file);read.push(i)
 }ok=true
}catch{}writeFileSync('/work/readback.json',JSON.stringify(ok?{ok,items:read}:{ok:false}),{flag:'wx',mode:0o600})}
