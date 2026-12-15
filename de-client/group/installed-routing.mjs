// Call only inside the prepared seat. Bindings are from the trusted host; no generic
// filename, shell, clock, signer or callback is accepted from room/event data.
import {spawnSync} from 'node:child_process';
import {routeFrozenGroup} from './frozen-routing.mjs';
const quiet=Object.freeze({action:'yield'});
export function readInstalledRoute({binding,approval}){
  try{
    const z=spawnSync('/usr/bin/python3',['-IB','/svc/tenant_route_receiver.py','read'],{input:JSON.stringify({binding,approval}),encoding:'utf8',env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8'},timeout:5000,maxBuffer:2<<20});if(z.error||z.status!==0)return null;
    const r=JSON.parse(z.stdout);const now=Math.floor(Date.now()/1000);return typeof r.route==='string'&&r.expires===approval.expires&&r.issued<=now&&now<r.expires?r:null;
  }catch{return null}
}
export function routeInstalledGroup({binding,approval},room,event,detail={}){
  try{
    if(room?.id!==approval.group||room.orgId!==binding.target.workspace||event?.orgId!==room.orgId||event.groupId!==room.id)return quiet;
    const r=readInstalledRoute({binding,approval});if(!r)return quiet;
    const t=binding.target;return routeFrozenGroup(Buffer.from(r.route,'utf8'),{tenant:t.tenant,workspace:t.workspace,employee:t.employee,group:approval.group,revision:approval.route_revision,digest:approval.route_digest},room,event,detail);
  }catch{return quiet}
}
