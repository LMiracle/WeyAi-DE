// QA-only adapter; not a tool or an externally reachable migration command.
import {readFileSync,writeFileSync,readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {inspectHistoricalText} from './legacy-text-read.mjs';
export const name='de-qa-v3-migration';export const inject=['sessionPersistence'];
export async function apply(ctx){
 const mode=readFileSync('/role','utf8'),p=JSON.parse(readFileSync('/pin','utf8')),s=ctx.sessionPersistence;
 const dir=`/work/dsh/sessions/--work--/${p.session}`, files=()=>readdirSync(dir).filter(x=>/^session\.v[0-9]+\.jsonl$/.test(x)).sort();
 const sourceHash=()=>createHash('sha256').update(readFileSync(dir+'/session.v3.jsonl')).digest('hex');
 let phase='source',report={};
 try{
   if(sourceHash()!==p.source_sha256)throw Error('PIN');report.before=files();phase='snapshot';const meta=await s.stat(p.session);report.snapshot={status:meta?.formatStatus,path:meta?.location?.path,version:meta?.header.version};
   if(mode==='publish'){
     phase='prepare';report.prepared=await inspectHistoricalText(s,p,'prepare');report.afterRead=files();
     if(JSON.stringify(report.before)!=='["session.v3.jsonl"]' || JSON.stringify(report.afterRead)!==JSON.stringify(report.before) || sourceHash()!==p.source_sha256)throw Error('READ_PUBLISHED');
     phase='publish';const writer=await s.open(p.session,'write');try{if(writer.access!=='write'||writer.header.version!==4)throw Error('WRITE_OPEN')}finally{await writer.close()}
   }else if(mode!=='cold')throw Error('MODE');
   phase='inspect-successor';report.current=await inspectHistoricalText(s,p,'published');report.after=files();report.source_sha256=sourceHash();report.ok=true;
 }catch(e){report.ok=false;report.phase=phase;report.error=[e?.code,e?.name,e?.message].map(s=>typeof s==='string'&&/^[a-zA-Z0-9_]{1,90}$/.test(s)?s:null)}
 writeFileSync('/work/report.json',JSON.stringify(report),{flag:'wx',mode:0o600});
}
