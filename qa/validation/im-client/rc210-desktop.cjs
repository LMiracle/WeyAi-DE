// Real DE-IM, one real member gateway, real packaged Electron. Only MaaS identity exchange is local.
const {_electron}=require('../../../../monkey-ai/web/node_modules/playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),https=require('node:https'),http=require('node:http'),net=require('node:net'),{execFileSync}=require('node:child_process')
const base=path.resolve('dist/rc210/pc1'),tmp=fs.mkdtempSync(path.join(base,'qa-')),data=path.join(tmp,'user')
const {port,tenant,direct,group,team,imRestart,fileProbe,signal,challengeKey,actorMarker}=JSON.parse(fs.readFileSync(0,'utf8'))
const endpoints=[],sockets=new Set(),seen=new Map(),leaks=[]
const name='Alpha'
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function until(check,label){for(let i=0;i<100;i++){if(await check())return;await sleep(150)}throw Error('timeout: '+label)}
async function gateway(tls){
 const target={host:'127.0.0.1',port}
 const s=https.createServer(tls,(req,res)=>{
  if(req.url==='/qa-route'){console.log('local route proof',req.headers.origin||'host');res.setHeader('Access-Control-Allow-Origin','*');res.end(pinProof);return}
  const token=req.headers.authorization
  if(token&&seen.has(token)&&seen.get(token)!==name)leaks.push(name)
  if(token)seen.set(token,name)
  console.log('gateway',req.method,req.url.split('?')[0].slice(0,85));const upstream=http.request({...target,path:req.url,method:req.method,headers:req.headers},reply=>{res.writeHead(reply.statusCode,reply.headers);reply.pipe(res)})
  upstream.on('error',()=>res.writeHead(502).end());req.pipe(upstream)
 })
 s.on('upgrade',(r,socket,head)=>{
  const peer=net.connect(target,()=>{peer.write(`GET ${r.url} HTTP/1.1\r\n`+Object.entries(r.headers).map(([k,v])=>`${k}: ${v}\r\n`).join('')+'\r\n');if(head.length)peer.write(head);peer.pipe(socket).pipe(peer)})
  for(const p of [peer,socket]){sockets.add(p);p.on('error',()=>p.destroy());p.on('close',()=>{sockets.delete(p);(p===peer?socket:peer).destroy()})}
 });endpoints.push(s);await new Promise(r=>s.listen(443,'127.0.0.2',r));return {origin:'https://127.0.0.1:'+s.address().port,port:target.port}
}
async function main(){
 const key=tmp+'/key',cert=tmp+'/cert';execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:de.weytoken.com','-keyout',key,'-out',cert],{stdio:'ignore'})
 const tls={key:fs.readFileSync(key),cert:fs.readFileSync(cert)},pin=crypto.createHash('sha256').update(new crypto.X509Certificate(tls.cert).publicKey.export({type:'spki',format:'der'})).digest('base64')
 await gateway(tls);const origin='https://de.weytoken.com'
 const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>/^(systemroot|windir|comspec|path|pathext|programfiles|systemdrive)$/i.test(k)))
 Object.assign(env,{APPDATA:tmp,LOCALAPPDATA:tmp,USERPROFILE:tmp,TEMP:tmp,TMP:tmp})
 const exe=path.join(base,'app/WeyAi IM.exe')
 const ws=[],chats=[]
 app=await _electron.launch({executablePath:exe,args:['--user-data-dir='+data,'--host-resolver-rules=MAP de.weytoken.com 127.0.0.2, MAP * ~NOTFOUND, EXCLUDE localhost','--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking'],env,timeout:45000})
 const page=await app.firstWindow();page.setDefaultTimeout(30000)
 assert.deepEqual(await app.evaluate(({app})=>[app.isPackaged,app.getVersion(),app.getPath('userData'),app.getAppPath(),process.execPath]),[true,'2.0.0',data,path.join(base,'app/resources/app.asar'),exe])
 const lib=require.resolve('undici',{paths:[path.join(path.dirname(process.execPath),'node_modules/npm')]})
 const proof=await app.evaluate(async({shell},{lib,ca,origin})=>{
  shell.openExternal=async raw=>{globalThis.qaURL=raw}
  const {Agent,setGlobalDispatcher}=process.getBuiltinModule('module').createRequire(process.execPath)(lib)
  const tls=process.getBuiltinModule('tls')
  setGlobalDispatcher(new Agent({connect(opts,done){
   if(opts.hostname!=='de.weytoken.com'||opts.protocol!=='https:')return done(Error('nonlocal'))
   const sock=tls.connect({host:'127.0.0.2',port:443,servername:opts.hostname,ca},()=>done(null,sock))
   sock.once('error',err=>done(err))
  }}))
  return (await fetch(origin+'/qa-route',{redirect:'error'})).text()
 },{lib,ca:tls.cert.toString(),origin})
 assert.equal(proof,pinProof);assert.equal(await page.evaluate(async url=>(await fetch(url)).text(),origin+'/qa-route'),pinProof)
 console.log('PASS both transports pinned to local gateway')
 console.log('PASS isolated packaged IM 2.0.0',app.process().pid)
 page.on('websocket',socket=>{const row={host:new URL(socket.url()).host,closed:false,hello:false};ws.push(row);socket.on('close',()=>row.closed=true);socket.on('framereceived',f=>{const e=JSON.parse(f.payload);if(e.type==='hello'){row.hello=true;row.instance=e.instanceId};if(e.type==='message.new')chats.push(e.message.id)})})
 async function login(){
  await page.getByText('使用 WeyToken 登录',{exact:true}).click();await until(()=>app.evaluate(()=>!!globalThis.qaURL),'handoff')
  const u=new URL(await app.evaluate(()=>globalThis.qaURL));assert.equal(u.origin,'https://api.weytoken.com');assert.equal(u.searchParams.get('client_id'),'weyai-im-desktop')
  const cb=new URL(u.searchParams.get('redirect_uri'));assert.equal(cb.href,'http://127.0.0.1:18672/sso/desktop');cb.searchParams.set('state',u.searchParams.get('state'));cb.searchParams.set('code',crypto.createHmac('sha256',challengeKey).update(name+u.searchParams.get('code_challenge')).digest('hex'))
  const me=page.waitForResponse(r=>r.url()===origin+'/api/auth/me'&&r.request().method()==='GET');const auth=await fetch(cb);assert.equal(auth.status,200);const identity=await me;assert.equal((await identity.json()).activeCompanyId,tenant)
 await until(()=>ws.some(s=>s.hello&&!s.closed),'WSS hello')
 }
 if(!port){await page.getByText('使用 WeyToken 登录',{exact:true}).waitFor();console.log('PASS offline login UI');await app.close();app=null;return}
 await login();console.log('PASS local PKCE callback and WSS')
 await page.getByRole('button',{name:'通讯录',exact:true}).click();await page.getByLabel('搜索同事或部门').fill('RepoQA');await page.getByText('查看会话',{exact:true}).first().click()
 const input=page.locator('.rich-input[contenteditable=true]').first();await input.waitFor()
 await input.fill('REPO-PROBE first')
 const sent=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST');await input.press('Enter');const response=await sent;assert(response.ok());const {id}=await response.json()
 console.log('SENT',id)
 await page.getByText('REPO-VERIFIED',{exact:true}).first().waitFor({timeout:60000});assert(chats.includes(id));console.log('PASS visible reply',id)
 const child=app.process(),closed=new Promise(resolve=>child.once('exit',resolve));await app.evaluate(({app})=>{setImmediate(()=>app.quit())});assert.equal(await closed,0);app=null;console.log('PASS desktop closed')
}
const pinProof=crypto.randomUUID()
let app
main().catch(e=>{console.error(e.stack.split('\n').slice(0,6).join('\n').replace(/\?[^\s]+/g,'?[redacted]'));process.exitCode=1}).finally(async()=>{if(app){await app.close();console.log('PASS desktop closed')}for(const s of sockets)s.destroy();for(const s of endpoints){s.closeAllConnections();s.close()}fs.rmSync(tmp,{recursive:true,force:true,maxRetries:4})})