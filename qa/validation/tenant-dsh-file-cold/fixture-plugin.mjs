// QA-only attachment service consumer, NOT registered as a model tool or shipped policy.
import {readFileSync,writeFileSync} from 'node:fs';
import {readMountedFile} from './dsh-file-reader.mjs';
export const name='de-qa-file-probe';export const inject=['attachments'];
export async function apply(ctx){
  const mode=readFileSync('/qa-mode','utf8');let report;
  try{
    if(mode==='seed'){
      const ref=await ctx.attachments.saveFile({name:'inspection.txt',data:readFileSync('/synthetic-input')});
      report={ok:true,ref,path:ctx.attachments.fileHostPath(ref)};
    }else if(mode==='read'){
      const verified=await readMountedFile(ctx.attachments);report={ok:true,bytes:verified.toString('base64')};
    }else throw Error('MODE');
  }catch(e){report={ok:false,error:mode==='read'?'ATTACHMENT_UNAVAILABLE':String(e?.code||'SAVE_FAILED').slice(0,60)}}
  writeFileSync('/work/out.json',JSON.stringify(report),{flag:'wx',mode:0o600});
}
