// QA-only adapter exposing bounded observations of real DSH services, never a model tool.
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync} from 'node:fs';
import {inspectTurn} from './upgrade-turn-read.mjs';
import {readMountedFile} from './dsh-file-reader.mjs';
export const name='de-qa-upgrade-probe';export const inject=['attachments','sessionPersistence'];
export async function apply(ctx){
  let phase='enter',result;
  try{
    if(readFileSync('/qa-mode','utf8')==='seed'){
      phase='save';const ref=await ctx.attachments.saveFile({name:'inspection.txt',data:readFileSync('/synthetic-input')});
      result={ok:true,ref,path:ctx.attachments.fileHostPath(ref)};
    }else{
      phase='session';const pin=JSON.parse(readFileSync('/seat/turn.json','utf8'));
      const projection=await inspectTurn(ctx.sessionPersistence,pin);
      phase='file';const bytes=await readMountedFile(ctx.attachments);result={ok:true,projection,file:bytes.toString('base64')};
    }
    result.memory=createHash('sha256').update(readFileSync('/approved-memory')).digest('hex');
  }catch(e){result={ok:false,phase,code:/^[A-Z_]{1,80}$/.test(e?.code||'')?e.code:'REFUSED'}}
  writeFileSync('/work/report.json',JSON.stringify(result),{flag:'wx',mode:0o600});
}