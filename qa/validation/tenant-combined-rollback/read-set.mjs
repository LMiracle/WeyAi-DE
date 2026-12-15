// QA observer only. No exposed tool or endpoint. Read exact retained sessions with the fallback ELF.
import {readFileSync,writeFileSync,lstatSync,realpathSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {inspectTurn} from './upgrade-turn-read.mjs';
import {readGrantedFile} from './dsh-file-cold.mjs';
const H=b=>createHash('sha256').update(b).digest('hex');
const json=p=>JSON.parse(readFileSync(p,'utf8'));
export const name='qa-recovered-set';export const inject=['attachments','sessionPersistence'];
export async function apply(ctx){let result,phase='start';try{
 if(readFileSync('/qa-mode','utf8')==='seed'){
   const ref=await ctx.attachments.saveFile({name:'inspection.txt',data:readFileSync('/synthetic-input')});result={ok:true,ref};
 }else{
   const {decision,scope,entries}=json('/seat/set.json');if(entries.length!==2)throw Error('SET');const records=[];
   for(const [i,{turn,row}] of entries.entries()){
     phase='session';const projection=await inspectTurn(ctx.sessionPersistence,turn);
     phase='file';const grant=()=>json('/seat/grant-'+i+'.json');const file=await readGrantedFile({scope,clock:()=>Math.floor(Date.now()/1000),currentGrant:grant,readLog:s=>readFileSync(`/work/dsh/sessions/--work--/${s}/session.v4.jsonl`),openStream:async function*(ref){const d=ref.attachmentId.slice(7),p=`/copy/dsh/attachments/v1/files/${d.slice(0,2)}/${d}/${ref.name}`;if(ctx.attachments.fileHostPath(ref)!==p || realpathSync(p)!==p || lstatSync(p).size!==ref.bytes)throw Error('MOUNT');yield*ctx.attachments.readFileStream(ref)}});
     records.push({session:projection.session,message:projection.message,log:grant().log_sha256,file:H(file),bytes:file.length,row,events:projection.events,content:file.toString('base64')});
   }result={ok:true,decision,records};
 }
}catch(e){result={ok:false,phase,code:typeof e?.message==='string' && /^[A-Z_]{1,80}$/.test(e.message)?e.message:'READBACK_FAILED'}}
writeFileSync('/work/report.json',JSON.stringify(result),{flag:'wx',mode:0o600})}
