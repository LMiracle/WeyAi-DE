// Offline OAuth contract peers; exercises real PKCE callback, SDK, scope and catalog.
const assert=require('node:assert/strict'),crypto=require('node:crypto'),path=require('node:path')
const {createSeat}=require(path.resolve(process.argv[2],'electron/knowledge.cjs'))
const hash=s=>crypto.createHash('sha256').update(s).digest('hex')
const now=Math.floor(Date.now()/1000),subject=hash('wey:42:7')
let opened,wrong=false,requests=0,live=true
const reply=data=>Response.json(data)
async function peer(url,init){
 const u=new URL(url),auth=new Headers(init.headers).get('authorization')
 assert.equal(init.redirect,'error')
 if(u.host==='api.weytoken.com'){
  if(u.pathname.endsWith('/auth/token')){
   const b=JSON.parse(init.body);assert.equal(b.code,'test-code');assert.equal(b.redirect_uri,opened.get('redirect_uri'))
   assert.equal(crypto.createHash('sha256').update(b.code_verifier).digest('base64url'),opened.get('code_challenge'))
   return reply({access_token:'test-access',refresh_token:'test-refresh',access_expires_at:now+3600,refresh_expires_at:now+7200,server_time:now,user_id:7,org_id:42,scope:'organization'})
  }
  assert.equal(auth,'Bearer test-access');if(u.pathname.endsWith('/logout'))return reply({})
  assert(u.pathname.endsWith('/bootstrap'));return reply({scope:'organization',server_time:now,user:{id:7,username:'tester'},org:{id:42,name:'QA'},relay:{base_url:'https://api.weytoken.com'},key:{status:'enabled',key:'test-device',group:'default'}})
 }
 assert.equal(u.host,'kb.weytoken.com');assert.equal(auth,'Bearer test-device');requests++
 if(u.pathname==='/agent/v1/me')return reply({org:{org_id:'42',name:'QA',status:'active',engine_status:'ready'},user:{user_id:wrong?'8':'7',user_name:'QA',role:'member',provider_admin:false},key_fp:'qa'})
 if(u.pathname==='/agent/v1/libraries')return reply({libraries:[]})
 if(u.pathname.endsWith('/default'))return new Response(null,{status:409})
 throw Error('unexpected '+u.pathname)
}
async function login(expected){
 const seat=createSeat({subject:expected,check:async()=>live,open:async url=>{const u=new URL(url);assert.equal(u.origin,'https://api.weytoken.com');opened=u.searchParams},send:peer,deviceId:crypto.randomUUID()})
 const done=seat.login();while(!opened)await new Promise(r=>setImmediate(r))
 const cb=new URL(opened.get('redirect_uri'));assert.equal(cb.hostname,'127.0.0.1');cb.searchParams.set('state','wrong');cb.searchParams.set('code','test-code');assert.equal((await fetch(cb)).status,400)
 cb.searchParams.set('state',opened.get('state'));await fetch(cb);const outcome=await done;opened=null;return {seat,outcome}
}
;(async()=>{
 const bad=await login(hash('wey:43:7'));assert.equal(bad.outcome.error,'identity');assert.equal(requests,0);bad.seat.close()
 wrong=true;const mismatch=await login(subject);assert.equal(mismatch.outcome.error,'identity');mismatch.seat.close();wrong=false
 const {seat,outcome}=await login(subject);assert.equal(outcome.status,'ready',JSON.stringify(outcome));const result=await seat.request({route:'/weyai/knowledge/op',input:{op:'catalog'}});assert.equal(result.ok,true,JSON.stringify(result));assert(!JSON.stringify([outcome,result]).includes('test-'))
 live=false;const before=requests;assert.equal((await seat.request({route:'/weyai/knowledge/state'})).error,'session');assert.equal(requests,before);seat.close();console.log('PASS PKCE, IM/KB identity mismatch, catalog, revocation, no key in responses')
})().catch(e=>{console.error(e);process.exitCode=1})
