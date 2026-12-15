// Service adapter for a trusted isolated recovery host. No self-enrollment, tool or network route.
import {open,realpath,lstat} from 'node:fs/promises';
import {constants} from 'node:fs';
import {readGrantedFile} from './dsh-file-cold.mjs';
const need=v=>{if(!v)throw Error('ATTACHMENT_UNAVAILABLE')};
async function frozen(path,limit,admin=false){
  need(await realpath(path)===path);const fd=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW|constants.O_NONBLOCK);
  try{const st=await fd.stat();need(st.isFile() && st.nlink===1 && st.size>0 && st.size<=limit && (!admin||(st.uid===0 && (st.mode&0o022)===0)));const data=Buffer.alloc(st.size);let n=0;while(n<data.length){const r=await fd.read(data,n,data.length-n,n);need(r.bytesRead>0);n+=r.bytesRead}const extra=await fd.read(Buffer.alloc(1),0,1,n);need(!extra.bytesRead);return data}finally{await fd.close()}
}
// /seat and /copy are separate immutable mounts. Caller may not choose a grant, root or filename.
export async function readMountedFile(attachments){
  try{
    need(process.platform==='linux' && process.getuid()>0 && process.getuid()===process.geteuid());
    const s=await lstat('/seat');need(s.isDirectory() && s.uid===0 && (s.mode&0o022)===0);
    const scope=JSON.parse(await frozen('/seat/binding.json',2048,true));
    return await readGrantedFile({scope,currentGrant:async()=>JSON.parse(await frozen('/seat/grant.json',4096,true)),clock:()=>Math.floor(Date.now()/1000),
      readLog:sid=>frozen(`/copy/dsh/sessions/--work--/${sid}/session.v4.jsonl`,1048576),
      openStream:async function*(ref){const sha=ref.attachmentId.slice(7),p=`/copy/dsh/attachments/v1/files/${sha.slice(0,2)}/${sha}/${ref.name}`;need(attachments.fileHostPath(ref)===p && await realpath(p)===p);const st=await lstat(p);need(st.isFile() && st.size===ref.bytes);yield*attachments.readFileStream(ref)}
    });
  }catch{throw Error('ATTACHMENT_UNAVAILABLE')}
}
