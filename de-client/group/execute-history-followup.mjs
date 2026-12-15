// Linux-only opt-in. Explicit host authority is a separately read-only mount, never a member command.
import {lstatSync,realpathSync,openSync,fstatSync,readFileSync,closeSync,constants} from 'node:fs';
import {networkInterfaces} from 'node:os';
import {readInstalledRoute} from './installed-routing.mjs';
import {openResumePeer} from './observe-installed-events.mjs';
import {runHistoryEffect} from './history-effect.mjs';
import {registerFollowup,lookupFollowup} from './followup-work.mjs';
const pos='/history-position/group.sqlite',work='/followup-work/business.sqlite',permit='/effect-approval/approval.json';
function need(v){if(!v)throw Error('unavailable')}
function privateDB(path,existing){const dir=path.slice(0,path.lastIndexOf('/')),uid=process.getuid();const d=lstatSync(dir);need(d.isDirectory()&&d.uid===uid&&(d.mode&0o777)===0o700&&realpathSync(dir)===dir);try{const f=lstatSync(path);need(f.isFile()&&f.nlink===1&&f.uid===uid&&(f.mode&0o777)===0o600)}catch(e){if(existing||e.code!=='ENOENT')throw e}}
function hostGrant(){
 const dir='/effect-approval',d=lstatSync(dir);need(realpathSync(dir)===dir&&d.isDirectory()&&d.uid===0&&(d.mode&0o022)===0);const fd=openSync(permit,constants.O_RDONLY|constants.O_NOFOLLOW);try{
 const s=fstatSync(fd);need(s.isFile()&&s.uid===0&&s.nlink===1&&(s.mode&0o222)===0&&s.size>0&&s.size<=4096);
 // Require the exact operator directory to be a read-only mount, not just a read-only leaf in the employee workspace.
 need(readFileSync('/proc/self/mountinfo','utf8').split('\n').some(line=>{const f=line.split(' ');return f[4]===dir&&f[5]?.split(',').includes('ro')}));return JSON.parse(readFileSync(fd,'utf8'));
 }finally{closeSync(fd)}}
async function main(){need(process.platform==='linux'&&process.getuid()>0&&process.argv.length===2&&Object.keys(networkInterfaces()).every(k=>k==='lo'));process.umask(0o077);privateDB(pos,true);
 let data=[],n=0;for await(const c of process.stdin){n+=c.length;need(n<=8192);data.push(c)}const f=JSON.parse(Buffer.concat(data));need(Object.keys(f).sort().join(',')==='approval,binding,device_token,effect,im_base'&&Object.keys(f.effect).sort().join(',')==='mode,ticket');const {mode,ticket}=f.effect;need(['execute','status','reconcile'].includes(mode));const scope={binding:f.binding,approval:f.approval};const grant=mode==='status'?null:hostGrant();
 if(mode==='reconcile'){
  // A separate operator-approved, read-only business mount is mandatory. No writer callback is installed.
  need(readFileSync('/proc/self/mountinfo','utf8').split('\n').some(l=>{const f=l.split(' ');return f[4]==='/followup-work'&&f[5]?.split(',').includes('ro')}));
  return runHistoryEffect(pos,scope,{pin:s=>readInstalledRoute(s)?.envelope_sha256,connect:()=>openResumePeer(f)},{mode,ticket,grant},undefined,req=>{privateDB(work,true);return lookupFollowup(work,req)});
 }
 if(mode==='execute')privateDB(work,false);return runHistoryEffect(pos,scope,{pin:s=>readInstalledRoute(s)?.envelope_sha256,connect:()=>openResumePeer(f)},{mode,ticket,grant},r=>registerFollowup(work,r));
}
try{const r=await main();process.stdout.write(JSON.stringify(r)+'\n');process.exitCode=({completed:0,not_started:0,effect_unknown:3})[r.state]??2}catch{process.stdout.write('{"state":"unavailable"}\n');process.exitCode=2}
