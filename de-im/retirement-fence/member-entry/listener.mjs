// Dedicated host-internal member read ingress. Never register on an existing web server.
import {createServer} from 'node:http'
import {createHash,timingSafeEqual} from 'node:crypto'
import {lstat,realpath,chmod} from 'node:fs/promises'
import {isAbsolute,join} from 'node:path'
import {once} from 'node:events'

function check(v){if(!v)throw Error('MEMBER_ENTRY_REFUSED')}
const ident=/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/
const allowed=new Set(['host','authorization','x-company-id','accept','accept-encoding','cache-control','connection'])
export function makeMemberGate(enrollment,clock=()=>Math.floor(Date.now()/1000)){
  check(enrollment && Object.keys(enrollment).sort().join(',')==='memberPin,room,until,workspace')
  const {workspace,room,memberPin,until}=enrollment;const now=clock()
  check(typeof room==='string'&&ident.test(room)&&typeof workspace==='string'&&ident.test(workspace)&&
    typeof memberPin==='string'&&/^[a-f0-9]{64}$/.test(memberPin)&&Number.isSafeInteger(until)&&until>now&&until<=now+90)
  const pin=Buffer.from(memberPin,'hex'),history=`/api/conversations/${room}/messages?limit=100`,prefix=history+'&before='
  let last=now,spent=false
  return req=>{
    const n=clock();if(!Number.isSafeInteger(n)||n<last||n>=until)spent=true;last=n
    if(spent||req.method!=='GET'||typeof req.url!=='string'||!Array.isArray(req.rawHeaders)||req.rawHeaders.length%2)return false
    const url=req.url
    if(url!=='/api/auth/me' && url!==history){
      if(!url.startsWith(prefix))return false
      const cursor=url.slice(prefix.length);if(!/^[1-9][0-9]{0,9}$/.test(cursor)||Number(cursor)>2147483647)return false
    }
    const h=new Map();for(let i=0;i<req.rawHeaders.length;i+=2){const k=req.rawHeaders[i].toLowerCase(),v=req.rawHeaders[i+1];if(!allowed.has(k)||h.has(k)||typeof v!=='string')return false;h.set(k,v)}
    if(h.get('host')!=='localhost'||h.get('x-company-id')!==workspace)return false
    const match=/^Bearer ([A-Za-z0-9_-]{43})$/.exec(h.get('authorization')??'');return !!match&&timingSafeEqual(createHash('sha256').update(match[1]).digest(),pin)
  }
}

export async function openMemberSocket({directory,enrollment,nativeHandler}){
  check(process.platform==='linux'&&typeof nativeHandler==='function'&&isAbsolute(directory)&&await realpath(directory)===directory)
  const d=await lstat(directory);check(d.isDirectory()&&d.uid===process.geteuid()&&(d.mode&0o777)===0o700)
  const sock=join(directory,'member.sock');try{await lstat(sock);throw Error('MEMBER_ENTRY_OCCUPIED')}catch(e){if(e.code!=='ENOENT')throw e}
  const gate=makeMemberGate(enrollment),counts={denied:0,native:0}
  const server=createServer({maxHeaderSize:4096,headersTimeout:4000,requestTimeout:6000},(req,res)=>{
    if(!gate(req)){counts.denied++;res.writeHead(403,{'Cache-Control':'no-store','Connection':'close'});res.end();return}
    counts.native++;res.setHeader('Cache-Control','no-store');nativeHandler(req,res)
  })
  server.maxRequestsPerSocket=1;server.maxConnections=8
  for(const event of ['upgrade','connect','clientError'])server.on(event,(a,s)=>s.destroy())
  for(const event of ['checkContinue','checkExpectation'])server.on(event,(_req,res)=>{counts.denied++;res.writeHead(417,{'Connection':'close'});res.end()})
  const ready=once(server,'listening');server.listen(sock);await ready
  try{await chmod(sock,0o600);const s=await lstat(sock);check(s.isSocket()&&s.uid===d.uid&&(s.mode&0o777)===0o600)}catch(e){server.close();throw e}
  return {counts:()=>({...counts}),async close(){const done=new Promise((ok,no)=>server.close(e=>e?no(e):ok()));server.closeIdleConnections();await done}}
}
