// Explicit-writing entry point for a trusted seat supervisor. The ordinary observer stays read-only.
import {networkInterfaces} from 'node:os';
import {existsSync} from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';
import {runObserver,openExplicitReplyPeer} from './observe-installed-events.mjs';
import {openCandidate} from './route-candidate.mjs';
import {readInstalledRoute,routeInstalledGroup} from './installed-routing.mjs';
import {submitApprovedGroupReply} from './explicit-group-reply.mjs';
function need(x){if(!x)throw Error('CONTROL_FRAME')}
async function* frames(){let raw=Buffer.alloc(0);for await(const c of process.stdin){raw=Buffer.concat([raw,c]);need(raw.length<=16384);for(let i;(i=raw.indexOf(10))>=0;){need(i>0&&i<=12288);const v=JSON.parse(raw.subarray(0,i));raw=raw.subarray(i+1);yield v}need(raw.length<=12288)}need(!raw.length)}
async function main(){
 need(process.platform==='linux'&&process.getuid()>0&&!existsSync('/mnt')&&Object.keys(networkInterfaces()).every(k=>k==='lo'));
 const input=frames(),emit=v=>process.stdout.write(JSON.stringify(v)+'\n');const {value:f}=await input.next();need(f&&Object.keys(f).sort().join(',')==='approval,binding,device_token,im_base');const scope={binding:f.binding,approval:f.approval};let peer,done=false;
 const timeout=setTimeout(()=>{done=true;process.stdin.destroy(Error('TIME_LIMIT'))},Math.max(1,Math.min(60000,scope.approval.expires*1000-Date.now())));
 try{await runObserver(scope,{connect:async()=>peer=await openExplicitReplyPeer(f),verify:readInstalledRoute,decide:routeInstalledGroup,candidate:openCandidate,clauseIndices:true,emit,stop:()=>done,pause:()=>sleep(300),async onCandidate(h){
  emit({event:'candidate',...h.describe()});const {done:end,value:v}=await input.next();done=true;if(end||v?.op==='stop')return;need(v&&Object.keys(v).sort().join(',')==='grant,op,text'&&v.op==='submit');const root=h.describe().root;
  const result=await submitApprovedGroupReply(h,scope,v.grant,v.text,{installed:s=>readInstalledRoute(s)?.envelope_sha256,send:req=>peer.send(req)});emit({event:'commit_result',root,...result});
 }})}finally{clearTimeout(timeout);process.stdin.destroy()}
}
try{await main()}catch{process.stderr.write('GROUP_REPLY_UNAVAILABLE\n');process.exitCode=2}
