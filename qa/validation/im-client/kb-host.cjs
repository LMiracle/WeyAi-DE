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
  assert(auth==='Bearer test-access');if(u.pathname.endsWith('/logout'))return reply({})
  assert(u.pathname.endsWith('/bootstrap'));return reply({scope:'organization',server_time:now,user:{id:7,username:'tester'},org:{id:42,name:'QA'},relay:{base_url:'https://api.weytoken.com'},key:{status:'enabled',key:'test-device',group:'default'}})
 }
 assert.equal(u.host,'kb.weytoken.com');assert(auth==='Bearer test-device');requests++
 if(u.pathname==='/agent/v1/me')return reply({org:{org_id:'42',name:'QA',status:'active',engine_status:'ready'},user:{user_id:wrong?'8':'7',user_name:'QA',role:'member',provider_admin:false},key_fp:'qa'})
 if(u.pathname==='/agent/v1/libraries/L')return reply({library_id:'L',name:'Library',description:'',parser_id:'p',created_at:'now',updated_at:'now',owner:{user_id:'7',user_name:'QA'},owner_departed:false,my_permission:'admin',shared:true,actions:allowed?['manage_grants']:[],document_count:0})
 if(u.pathname.startsWith('/agent/v1/libraries/L/digital-employees')){
   assert(init.credentials==='omit'&&init.cache==='no-store')
   calls.push([init.method,u.pathname,init.body&&JSON.parse(init.body)])
   if(revoke)live=false
   return reply({employees:[{id:'E',name:'Ada',extra:'hidden'}],grants:[],can_manage:true,extra:'hidden'})
 }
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
let allowed=true,revoke=false
const calls=[]
;(async()=>{
 const {seat,outcome}=await login(subject)
 assert.equal(outcome.status,'ready')
 const ask=input=>seat.request({route:'/weyai/knowledge/employees',input:{id:'L',...input}})
 const path='/agent/v1/libraries/L/digital-employees'
 try{
  assert((await seat.request({route:'/weyai/knowledge/op',input:{op:'library',id:'L'}})).ok,'library fixture')
  const result=await ask({method:'GET'})
  assert.equal(calls.length,1,'authorized query')
  assert.deepEqual(result,{ok:true,data:{employees:[{id:'E',name:'Ada'}],grants:[],can_manage:true}})
  for(const permission of ['viewer','editor','admin']){
   const body={employee_id:'E',permission}
   assert((await ask({method:'PUT',...body})).ok)
   assert.deepEqual(calls.at(-1),['PUT',path,body])
  }
  assert((await ask({method:'DELETE',employee_id:'E'})).ok)
  assert.deepEqual(calls.at(-1),['DELETE',path+'/E',undefined])
  for(const input of [{method:'GET',id:'..'},{method:'GET',url:'x'},{method:'DELETE',employee_id:'../x'},{method:'PUT',employee_id:'E',permission:'owner'}])assert(!(await ask(input)).ok)
  allowed=false;assert(!(await ask({method:'GET'})).ok);assert.equal(calls.length,5)
  allowed=true;revoke=true;assert(!(await ask({method:'GET'})).ok);assert.equal(calls.length,6)
  console.log('PASS scoped Host, methods, payloads, projection, action, revocation')
 }finally{seat.close()}
})().catch(e=>{console.error(e.stack.split('\n').filter(x=>x.includes(' at ')||x.includes('authorized query')||x.includes('library fixture')).join('\n'));process.exitCode=1})
