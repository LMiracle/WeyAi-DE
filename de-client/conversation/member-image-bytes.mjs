// Byte-only child: receives neither member session nor configurable path. Read normalized objects only.
import {open,realpath} from 'node:fs/promises';import {constants} from 'node:fs';
import {readNormalizedImage} from './dsh-image-read.mjs';
const must=v=>{if(!v)throw Error('IMAGE_UNAVAILABLE')};
async function read(p,limit,admin=false){
  must(await realpath(p)===p);const fd=await open(p,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try{const s=await fd.stat();must(s.isFile()&&s.nlink===1&&s.size>0&&s.size<=limit&&(!admin||(s.uid===0&&(s.mode&0o022)===0)));const b=Buffer.alloc(s.size);let n=0;while(n<b.length){const v=await fd.read(b,n,b.length-n,n);must(v.bytesRead>0);n+=v.bytesRead}must(!(await fd.read(Buffer.alloc(1),0,1,n)).bytesRead);return b}finally{await fd.close()}
}
try{
 const scope=JSON.parse(await read('/seat/binding.json',2048,true));const bytes=await readNormalizedImage({scope,clock:()=>Math.floor(Date.now()/1000),grant:async()=>JSON.parse(await read('/seat/image-grant.json',4096,true)),log:s=>read(`/copy/dsh/sessions/--work--/${s}/session.v4.jsonl`,1048576),image:async ref=>{const h=ref.attachmentId.slice(7);return {ref,data:await read(`/copy/dsh/attachments/v1/objects/${h.slice(0,2)}/${h}`,ref.bytes)}}});process.stdout.write(bytes)
}catch{process.exitCode=2}
