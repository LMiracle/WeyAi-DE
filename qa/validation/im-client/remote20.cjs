// Run in a separate container network namespace with the actual desktop SSO module.
const {register}=require('/qa/auth.cjs'),assert=require('node:assert/strict')
const {EventEmitter}=require('node:events'),http=require('node:http')
const handlers=new Map(),app=new EventEmitter(),origin='https://host.docker.internal:18775'
const sender=new EventEmitter();sender.id=7;sender.mainFrame={url:'app://weyai-im/index.html'}
sender.setWindowOpenHandler=()=>{};let link
register({ipcMain:{handle:(k,v)=>handlers.set(k,v)},app,shell:{openExternal:async href=>{link=new URL(href)}}},origin,()=>{})
app.emit('web-contents-created',null,sender)
const invoke=(name,arg)=>handlers.get('de:'+name)({sender,senderFrame:sender.mainFrame},arg)
async function run(){
 const occupied=http.createServer();await new Promise(resolve=>occupied.listen(18672,'127.0.0.1',resolve))
 await assert.rejects(invoke('start'),/CALLBACK_BUSY/);assert(!link);await new Promise(resolve=>occupied.close(resolve))
 await invoke('start');await invoke('cancel');await assert.rejects(fetch(link.searchParams.get('redirect_uri')))
 const {nonce}=await invoke('start');const back=link.searchParams.get('redirect_uri');assert.equal(back,'http://127.0.0.1:18672/sso/desktop')
 assert((await invoke('poll',nonce)).pending)
 assert.equal((await fetch(back+'?state=bad&code=bad')).status,400)
 const lines=require('node:readline').createInterface({input:process.stdin})[Symbol.asyncIterator]()
 process.stdout.write(JSON.stringify(Object.fromEntries(link.searchParams))+'\n')
 const query=(await lines.next()).value;const redirect=back+'?'+query
 assert.equal((await fetch(redirect+'&state=bad')).status,400)
 const res=await fetch(redirect);assert.equal(res.status,200);await res.text()
 await assert.rejects(fetch(redirect));const session=(await invoke('poll',nonce)).session
 await assert.rejects(invoke('poll',nonce),/EXPIRED/)
 const me=()=>fetch(origin+'/api/auth/me',{headers:{authorization:'Bearer '+session}})
 const who=await me();assert.equal(who.status,200);assert.equal((await who.json()).user.name,'QA')
 await invoke('logout',session);assert.equal((await me()).status,401)
 console.error('PASS isolated loopback, cancel, collision, wrong state, duplicate, TLS, identity, logout')
}
run().then(()=>process.exit(0)).catch(e=>{console.error('remote FAIL',e.name,e.cause?.code||'',e.stack.split('\n').find(x=>x.includes('remote20.cjs')));process.exit(1)})
