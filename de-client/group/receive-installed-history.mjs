// Explicit foreground read-only catch-up entry. Host mounts a dedicated private position directory.
import {lstatSync,realpathSync} from 'node:fs';
import {networkInterfaces} from 'node:os';
import {readInstalledRoute} from './installed-routing.mjs';
import {openResumePeer} from './observe-installed-events.mjs';
import {inboxStep} from './history-inbox.mjs';
const dir='/history-position',file=dir+'/group.sqlite';
function need(v){if(!v)throw Error('UNAVAILABLE')}
async function main(){
 const uid=process.getuid();need(process.platform==='linux'&&uid>0&&process.argv.length===2&&Object.keys(networkInterfaces()).every(x=>x==='lo'));
 const st=lstatSync(dir);need(st.isDirectory()&&realpathSync(dir)===dir&&st.uid===uid&&(st.mode&0o777)===0o700);process.umask(0o077);
 try{const s=lstatSync(file);need(s.isFile()&&s.nlink===1&&s.uid===uid&&(s.mode&0o777)===0o600)}catch(e){if(e.code!=='ENOENT')throw e}
 const chunks=[];let total=0;for await(const c of process.stdin){total+=c.length;need(total<=8192);chunks.push(c)}
 const f=JSON.parse(Buffer.concat(chunks));const fields=Object.keys(f).sort().join(',');need(fields==='approval,binding,device_token,im_base'||fields==='approval,binding,consumer,device_token,im_base');
 const command=fields.includes('consumer')?f.consumer:{op:'offer'};need(command&&typeof command==='object'&&!Array.isArray(command));const names=Object.keys(command).sort().join(',');
 need((command.op==='offer'&&names==='op')||(command.op==='next'&&names==='after,op')||(['accept','read'].includes(command.op)&&names==='op,ticket'));
 const scope={binding:f.binding,approval:f.approval};return inboxStep(file,scope,{pin:s=>readInstalledRoute(s)?.envelope_sha256,connect:()=>openResumePeer(f)},command);
}
try{const r=await main();process.stdout.write(JSON.stringify(r)+'\n');if(['unavailable','binding_changed','position_changed','source_changed'].includes(r.state))process.exitCode=2}catch{process.stdout.write('{"state":"unavailable"}\n');process.exitCode=2}
