// Operator-owned, bounded session: only the original in-memory handle can be checked.
// stdin is private. After the bootstrap line no message, ID, path, identity or receipt is accepted.
import {existsSync} from 'node:fs';
import {networkInterfaces} from 'node:os';
import {setTimeout as sleep} from 'node:timers/promises';
import {openCandidate} from './route-candidate.mjs';
import {openNativePeer,runObserver} from './observe-installed-events.mjs';
import {readInstalledRoute,routeInstalledGroup} from './installed-routing.mjs';
function need(x){if(!x)throw Error('CANDIDATE_SESSION_STOPPED')}
async function* frames(){let pending=Buffer.alloc(0);for await(const c of process.stdin){pending=Buffer.concat([pending,c]);need(pending.length<=16384);let n;while((n=pending.indexOf(10))>=0){need(n>0&&n<=8192);const v=JSON.parse(pending.subarray(0,n));pending=pending.subarray(n+1);yield v}need(pending.length<=8192)}need(!pending.length)}
async function main(){
 need(process.platform==='linux'&&process.getuid()>0&&!existsSync('/mnt')&&Object.keys(networkInterfaces()).every(x=>x==='lo'));const input=frames(),{value:f}=await input.next();need(f&&Object.keys(f).sort().join(',')==='approval,binding,device_token,im_base');const scope={binding:f.binding,approval:f.approval};let done=false;const emit=x=>process.stdout.write(JSON.stringify(x)+'\n');
 const timeout=setTimeout(()=>{done=true;process.stdin.destroy(Error('TIME_LIMIT'))},Math.min(60000,Math.max(1,scope.approval.expires*1000-Date.now())));
 try{await runObserver(scope,{verify:readInstalledRoute,decide:routeInstalledGroup,connect:()=>openNativePeer(f,true),clauseIndices:true,candidate:openCandidate,emit,stop:()=>done,pause:()=>sleep(300),async onCandidate(handle){
  emit({event:'candidate',...handle.describe()});for(let i=0;i<12;i++){
   const {value:v,done:eof}=await input.next();if(eof){done=true;return}need(v&&Object.keys(v).join(',')==='op');
   if(v.op==='stop'){done=true;return}if(v.op==='next')return;need(v.op==='check');const state=await handle.recheck();emit({event:'recheck',root:handle.describe().root,state});
  }throw Error('CHECK_LIMIT');
 }})}finally{clearTimeout(timeout);process.stdin.destroy()}
}
try{await main()}catch{process.stderr.write('CANDIDATE_SESSION_STOPPED\n');process.exitCode=2}
