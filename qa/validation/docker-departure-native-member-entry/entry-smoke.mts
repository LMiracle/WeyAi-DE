// Transport/readiness test only: no usable IM session, workspace, DB, Redis, or model endpoint.
import {request} from 'node:http'
import {once} from 'node:events'
import {createHash,randomBytes} from 'node:crypto'
import {lstat,mkdir,access} from 'node:fs/promises'
import {networkInterfaces} from 'node:os'
import {mountNativeMember} from './mount-native.mts'
const done:string[]=[];const check=(x:unknown,code:string)=>{if(!x)throw Error(code)}
let ingress:any,stage='start',rc=1
const temp='/work/own-entry',socket=temp+'/member.sock';const token=randomBytes(32).toString('base64url')
async function denied(path:string,wrong=false){return await new Promise<number>((ok,no)=>{
 const req=request({socketPath:socket,method:'GET',path,agent:false,headers:{Host:'localhost','X-Company-Id':'ws',Authorization:'Bearer '+(wrong?randomBytes(32).toString('base64url'):token)}},res=>{res.resume();res.on('end',()=>ok(res.statusCode??0))})
 req.on('error',no);req.setTimeout(3000,()=>req.destroy(Error('socket_timeout')));req.end()
})}
try{
 check(process.getuid?.()===11003&&Object.keys(networkInterfaces()).every(x=>x==='lo'),'isolation');process.umask(0o077);await mkdir(temp,{mode:0o700});stage='mount_pinned_router'
 ingress=await mountNativeMember(temp,{workspace:'ws',room:'unissued-dm',memberPin:createHash('sha256').update(token).digest('hex'),until:Math.floor(Date.now()/1000)+75});done.push('reviewed_router_auth_and_pool_hashes_matched_native_router_loaded')
 const st=await lstat(socket);check(st.isSocket()&&st.uid===11003&&(st.mode&0o777)===0o600,'socket_metadata');done.push('dedicated_unix_socket_owner_and_private_mode')
 stage='wire_negative';for(const [p,wrong] of [['/api/health',false],['/api/auth/me',true],['/api/conversations/other/messages?limit=100',false],['/api/conversations/unissued-dm/messages?limit=100&before=0',false]] as const){check(await denied(p,wrong)===403,'denial')}
 const counts=ingress.counts();check(counts.denied===4&&counts.native===0,'unintended_dispatch');done.push('four_excluded_GETs_rejected_before_native_handler');await ingress.close();ingress=null
 try{await access(socket);throw Error('socket_remained')}catch(e){check((e as any).code==='ENOENT','close')};done.push('socket_removed_on_close');rc=0
}catch(e){process.stdout.write(JSON.stringify({failed:stage,reason: e instanceof Error&&/^[A-Za-z0-9_]{1,64}$/.test(e.message)?e.message:(e as any)?.code??'bootstrap'})+'\n')}
finally{if(ingress)await ingress.close().catch(()=>{});process.stdout.write(JSON.stringify({checks:done,exit:rc})+'\n',()=>process.exit(rc))}
