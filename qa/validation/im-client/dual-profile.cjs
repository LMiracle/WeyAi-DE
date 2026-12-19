// Real DE-IM, two real member gateways, real packaged Electron. Only MaaS identity exchange is local.
const {_electron}=require('../../../../monkey-ai/web/node_modules/playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),https=require('node:https'),http=require('node:http'),net=require('node:net'),{execFileSync}=require('node:child_process')
const base=path.resolve('dist/beta2'),tmp=fs.mkdtempSync(path.join(base,'dual-')),data=path.join(tmp,'user'),tag='deprofile-'+crypto.randomBytes(6).toString('hex')
const secret=()=>crypto.randomBytes(32).toString('hex'),env={...process.env,DE_INTERNAL_TOKEN:secret(),DE_IM_SIGNING_KEY:secret(),QA_KEY:secret()}
const endpoints=[],ids=[],sockets=new Set(),seen=new Map(),leaks=[]
function docker(...args){return execFileSync('docker',args,{encoding:'utf8',env,timeout:30000}).trim()}
function start(...args){const id=docker('run','--pull','never','-d','--label','qa.scope='+tag,...args);ids.push(id);return id}
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function until(check,label){for(let i=0;i<100;i++){if(await check())return;await sleep(150)}throw Error('timeout: '+label)}
async function gateway(name,tls){
 const cid=start('--network',tag+'-edge','-p','127.0.0.1::8080','-e','DE_IM_SIGNING_KEY','-e','QA_KEY','-e','QA_TENANT='+name,'-e','DE_IM_NATIVE_ORIGIN=http://127.0.0.1:18672','-e','DE_IM_CALLBACK_MODE=remote','-v',path.resolve(__dirname,'isolated-exchange.py')+':/fixture.py:ro','--entrypoint','python3','weyai-de16-member:large20','-IB','/fixture.py')
 docker('network','connect',tag,cid)
 const target={host:'127.0.0.1',port:Number(docker('port',cid,'8080/tcp').split(':')[1])}
 const s=https.createServer(tls,(req,res)=>{
  const token=req.headers.authorization
  if(token&&seen.has(token)&&seen.get(token)!==name)leaks.push(name)
  if(token)seen.set(token,name)
  const upstream=http.request({...target,path:req.url,method:req.method,headers:req.headers},reply=>{res.writeHead(reply.statusCode,reply.headers);reply.pipe(res)})
  upstream.on('error',()=>res.writeHead(502).end());req.pipe(upstream)
 })
 s.on('upgrade',(r,socket,head)=>{
  const peer=net.connect(target,()=>{peer.write(`GET ${r.url} HTTP/1.1\r\n`+Object.entries(r.headers).map(([k,v])=>`${k}: ${v}\r\n`).join('')+'\r\n');if(head.length)peer.write(head);peer.pipe(socket).pipe(peer)})
  for(const p of [peer,socket]){sockets.add(p);p.on('error',()=>p.destroy());p.on('close',()=>{sockets.delete(p);(p===peer?socket:peer).destroy()})}
 });endpoints.push(s);await new Promise(r=>s.listen(0,'127.0.0.1',r));return {origin:'https://127.0.0.1:'+s.address().port,port:target.port}
}
async function main(){
 assert.equal(docker('context','show'),'desktop-linux');docker('network','create','--internal',tag);docker('network','create',tag+'-edge')
 const im=start('--network',tag,'--network-alias','im','--tmpfs','/state:rw,size=512m','--tmpfs','/run:rw','-e','DE_INTERNAL_TOKEN','-e','DE_IM_SIGNING_KEY','weyai-de16-im:large20')
 await until(()=>docker('inspect','-f','{{.State.Health.Status}}',im)==='healthy','IM')
 const imCall=(route,body)=>JSON.parse(execFileSync('docker',['exec','-i',im,'node','-e',`const packet=JSON.parse(require('fs').readFileSync(0));fetch('http://127.0.0.1:8080/'+packet.route,{method:'POST',headers:{Authorization:'Bearer '+process.env.DE_INTERNAL_TOKEN,'Content-Type':'application/json'},body:JSON.stringify(packet.body)}).then(async r=>{if(!r.ok)throw Error('IM '+r.status);console.log(JSON.stringify(await r.json()))})`],{input:JSON.stringify({route,body}),encoding:'utf8'}))
 const key=tmp+'/key',cert=tmp+'/cert';execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',key,'-out',cert],{stdio:'ignore'})
 const tls={key:fs.readFileSync(key),cert:fs.readFileSync(cert)},pin=crypto.createHash('sha256').update(new crypto.X509Certificate(tls.cert).publicKey.export({type:'spki',format:'der'})).digest('base64')
 const routes={}
 for(const name of ['Alpha','Beta']){
  const tenant=crypto.createHash('sha256').update(name).digest('hex').slice(0,32),owner='owner'+name,employee='agent'+name
  imCall('sync',{tenant,name,members:[{id:owner,name:'QA'+name,active:true,weySubject:crypto.createHash('sha256').update('wey:'+name+':qa').digest('hex'),weyRevision:'v1'}]})
  const {direct}=imCall('enroll',{tenant,owner,employee,name:'员工'+name,role:'assistant'})
  routes[name]={...await gateway(name,tls),tenant,direct}
 }
 const profiles=JSON.parse(execFileSync(process.execPath,['qa/validation/im-client/profile-admin.cjs'],{input:JSON.stringify({Alpha:routes.Alpha.origin,Beta:routes.Beta.origin}),encoding:'utf8',timeout:130000}))
 app=await _electron.launch({executablePath:path.join(base,'verified/win-unpacked/WeyAi IM.exe'),args:['--user-data-dir='+data,'--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking'],env:{...process.env,APPDATA:tmp,LOCALAPPDATA:tmp},timeout:30000})
 const page=await app.firstWindow();page.setDefaultTimeout(12000)
 assert.deepEqual(await app.evaluate(({app})=>[app.isPackaged,app.getVersion(),app.getPath('userData')]),[true,'2.0.0-beta.2',data])
 await app.evaluate(({shell})=>{shell.openExternal=async raw=>{globalThis.qaURL=raw}})
 const ws=[],chats=[],markers=[];page.on('websocket',socket=>{const row={host:new URL(socket.url()).host,closed:false,hello:false};ws.push(row);socket.on('close',()=>row.closed=true);socket.on('framereceived',f=>{const e=JSON.parse(f.payload);if(e.type==='hello')row.hello=true;if(e.type==='message.new')chats.push(e.message.id)})})
 for(const name of ['Alpha','Beta']){
  const {origin,tenant,direct,port}=routes[name];const picker=page.waitForEvent('filechooser');await page.locator('label').filter({hasText:'企业配置'}).first().click();await (await picker).setFiles({name:'profile.json',mimeType:'application/json',buffer:Buffer.from(profiles[name])})
  await page.getByText(name+' · '+origin,{exact:true}).waitFor();await app.evaluate(()=>{globalThis.qaURL=null})
  await page.getByText('使用 WeyToken 登录',{exact:true}).click();await until(()=>app.evaluate(()=>!!globalThis.qaURL),'handoff')
  const u=new URL(await app.evaluate(()=>globalThis.qaURL));assert.equal(u.origin,'https://api.weytoken.com');assert.equal(u.searchParams.get('client_id'),'weyai-im-desktop')
  const cb=new URL(u.searchParams.get('redirect_uri'));assert.equal(cb.href,'http://127.0.0.1:18672/sso/desktop');cb.searchParams.set('state',u.searchParams.get('state'));cb.searchParams.set('code',crypto.createHmac('sha256',env.QA_KEY).update(name+u.searchParams.get('code_challenge')).digest('hex'))
  const me=page.waitForResponse(r=>r.url()===origin+'/api/auth/me'&&r.request().method()==='GET');const auth=await fetch(cb);assert.equal(auth.status,200);const identity=await me;assert.equal((await identity.json()).activeCompanyId,tenant)
  const token=await identity.request().headerValue('authorization');assert(token);await until(()=>ws.some(s=>s.host===new URL(origin).host&&s.hello&&!s.closed),'WS hello')
  await page.getByText('通讯录',{exact:true}).first().click();const history=page.waitForResponse(r=>r.url().includes('/'+direct+'/messages')&&r.request().method()==='GET');await page.getByText('查看会话').first().click();const rows=await (await history).json();assert(!markers.some(x=>JSON.stringify(rows).includes(x)))
  const marker='QA-'+name+'-'+secret().slice(0,7);markers.push(marker);const input=page.locator('.rich-input[contenteditable=true]').first();await input.fill(marker)
  const response=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST');await input.press('Enter');const sent=await response;assert(sent.ok());const {id}=await sent.json();assert(id);await until(()=>chats.includes(id),'message.new');await page.getByText(marker,{exact:true}).first().waitFor()
  const read=await fetch(`http://127.0.0.1:${port}/api/conversations/${direct}/messages`,{headers:{Authorization:token,'X-Company-Id':tenant}});assert(read.ok);assert.equal((await read.json()).filter(r=>r.id===id&&r.body===marker).length,1)
  const other=routes[name==='Alpha'?'Beta':'Alpha'];assert.equal((await fetch(`http://127.0.0.1:${other.port}/api/auth/me`,{headers:{Authorization:token}})).status,401)
  await page.getByText('我的',{exact:true}).first().click();await page.getByText('退出登录',{exact:true}).click();await page.getByText('使用 WeyToken 登录',{exact:true}).waitFor();await until(()=>ws.every(s=>s.closed),'logout socket close');assert.equal((await fetch(`http://127.0.0.1:${port}/api/auth/me`,{headers:{Authorization:token}})).status,401)
  console.log('PASS',name,'PKCE, authenticated /me, WSS hello, message id, UI and persisted read, logout 401')
 }
 assert.equal(leaks.length,0);console.log('PASS two profiles; no previous session sent to the new endpoint')
}
let app
main().catch(e=>{console.error(e.stack.split('\n').slice(0,5).join('\n').replace(/\?[^\s]+/g,'?[redacted]'));process.exitCode=1}).finally(async()=>{if(app)await app.close();for(const s of sockets)s.destroy();for(const s of endpoints){s.closeAllConnections();s.close()}for(const id of ids.reverse())docker('rm','-fv',id);for(const n of [tag,tag+'-edge'])docker('network','rm',n);fs.rmSync(tmp,{recursive:true,force:true})})
