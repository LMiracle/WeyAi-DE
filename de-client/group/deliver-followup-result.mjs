import {lstatSync,realpathSync,openSync,fstatSync,readFileSync,closeSync,constants} from 'node:fs';
import {networkInterfaces} from 'node:os';
import {readInstalledRoute,routeInstalledGroup} from './installed-routing.mjs';
import {openResumePeer,openExplicitReplyPeer,openDeliveryLookup} from './observe-installed-events.mjs';
import {openCandidate} from './route-candidate.mjs';
import {resultReply} from './result-reply.mjs';
const pos='/history-position/group.sqlite',permit='/reply-approval/approval.json';
function need(v){if(!v)throw Error('unavailable')}
function privateDB(path,existing){const dir=path.slice(0,path.lastIndexOf('/')),uid=process.getuid();const d=lstatSync(dir);need(d.isDirectory()&&d.uid===uid&&(d.mode&0o777)===0o700&&realpathSync(dir)===dir);try{const f=lstatSync(path);need(f.isFile()&&f.nlink===1&&f.uid===uid&&(f.mode&0o777)===0o600)}catch(e){if(existing||e.code!=='ENOENT')throw e}}
function hostGrant(){
 const dir='/reply-approval',d=lstatSync(dir);need(realpathSync(dir)===dir&&d.isDirectory()&&d.uid===0&&(d.mode&0o022)===0);const fd=openSync(permit,constants.O_RDONLY|constants.O_NOFOLLOW);try{
 const s=fstatSync(fd);need(s.isFile()&&s.uid===0&&s.nlink===1&&(s.mode&0o222)===0&&s.size>0&&s.size<=4096);
 // Require the exact operator directory to be a read-only mount, not just a read-only leaf in the employee workspace.
 need(readFileSync('/proc/self/mountinfo','utf8').split('\n').some(line=>{const f=line.split(' ');return f[4]===dir&&f[5]?.split(',').includes('ro')}));return JSON.parse(readFileSync(fd,'utf8'));
 }finally{closeSync(fd)}}
async function main(){
 need(process.platform==='linux'&&process.getuid()>0&&process.argv.length===2&&Object.keys(networkInterfaces()).every(x=>x==='lo'));privateDB(pos,true);process.umask(0o077);
 let chunks=[],n=0;for await(const c of process.stdin){n+=c.length;need(n<=8192);chunks.push(c)}const f=JSON.parse(Buffer.concat(chunks));need(Object.keys(f).sort().join(',')==='approval,binding,device_token,im_base,notice'&&Object.keys(f.notice).sort().join(',')==='mode,ticket');
 const scope={binding:f.binding,approval:f.approval},{mode,ticket}=f.notice,pin=s=>readInstalledRoute(s)?.envelope_sha256;let peer;
 const ops={pin,connect:()=>openResumePeer(f),openCandidate:async m=>{peer=await openExplicitReplyPeer(f);const page=await peer.read(m.sequence-1),x=page.message;const handle=openCandidate(scope,page,{installed:pin,decide:routeInstalledGroup,read:after=>peer.read(after)});return handle?{source:{id:x.id,sequence:x.sequence,author:x.author,text:x.body},handle}:null},
   send:(request,delivery)=>peer.send({...request,delivery}),lookup:async args=>(await openDeliveryLookup(f)).lookup(args)};
 return resultReply(pos,scope,ops,{mode,ticket,grant:mode==='send'?hostGrant():null});
}
try{const r=await main();process.stdout.write(JSON.stringify(r)+'\n');process.exitCode=['sent','pending','not_prepared','business_unconfirmed'].includes(r.state)?0:r.state==='delivery_unknown'?3:2}catch{process.stdout.write('{"state":"unavailable"}\n');process.exitCode=2}
