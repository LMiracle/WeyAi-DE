// Real DE-IM, two real member gateways, real packaged Electron. Only MaaS identity exchange is local.
const {_electron}=require('../../../../monkey-ai/web/node_modules/playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),https=require('node:https'),http=require('node:http'),net=require('node:net'),{execFileSync}=require('node:child_process')
const base=path.resolve('dist/rc1'),tmp=fs.mkdtempSync(path.join(base,'qa-')),data=path.join(tmp,'user')
const {port,tenant,direct,challengeKey,actorMarker}=JSON.parse(fs.readFileSync(0,'utf8'))
const endpoints=[],sockets=new Set(),seen=new Map(),leaks=[]
const name='Alpha'
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function until(check,label){for(let i=0;i<100;i++){if(await check())return;await sleep(150)}throw Error('timeout: '+label)}
async function gateway(tls){
 const target={host:'127.0.0.1',port}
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
 const key=tmp+'/key',cert=tmp+'/cert';execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',key,'-out',cert],{stdio:'ignore'})
 const tls={key:fs.readFileSync(key),cert:fs.readFileSync(cert)},pin=crypto.createHash('sha256').update(new crypto.X509Certificate(tls.cert).publicKey.export({type:'spki',format:'der'})).digest('base64')
 const {origin}=await gateway(tls)
 const profile=tmp+'/profile.json'
 execFileSync(process.execPath,['de-im/client/sign-profile.cjs','.de16/profile-qa/key',name,origin,new Date(Date.now()+3600000).toISOString(),profile],{stdio:'ignore'})
 const profiles={Alpha:fs.readFileSync(profile,'utf8')}
 const env={...process.env,APPDATA:tmp,LOCALAPPDATA:tmp};delete env.QA_KEY;delete env.DE_BOOTSTRAP_TOKEN;delete env.DE_INTERNAL_TOKEN;delete env.DE_IM_SIGNING_KEY
 app=await _electron.launch({executablePath:path.join(base,'payload/app/WeyAi IM.exe'),args:['--user-data-dir='+data,'--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking'],env,timeout:30000})
 const page=await app.firstWindow();page.setDefaultTimeout(12000)
 assert.deepEqual(await app.evaluate(({app})=>[app.isPackaged,app.getVersion(),app.getPath('userData')]),[true,'2.0.0-rc.1',data])
 await app.evaluate(({shell})=>{shell.openExternal=async raw=>{globalThis.qaURL=raw}})
 const ws=[],chats=[],markers=[];page.on('websocket',socket=>{const row={host:new URL(socket.url()).host,closed:false,hello:false};ws.push(row);socket.on('close',()=>row.closed=true);socket.on('framereceived',f=>{const e=JSON.parse(f.payload);if(e.type==='hello')row.hello=true;if(e.type==='message.new')chats.push(e.message.id)})})
const picker=page.waitForEvent('filechooser');await page.locator('label').filter({hasText:'企业配置'}).first().click();await (await picker).setFiles({name:'profile.json',mimeType:'application/json',buffer:Buffer.from(profiles[name])})
  await page.getByText(name+' · '+origin,{exact:true}).waitFor();await app.evaluate(()=>{globalThis.qaURL=null})
  await page.getByText('使用 WeyToken 登录',{exact:true}).click();await until(()=>app.evaluate(()=>!!globalThis.qaURL),'handoff')
  const u=new URL(await app.evaluate(()=>globalThis.qaURL));assert.equal(u.origin,'https://api.weytoken.com');assert.equal(u.searchParams.get('client_id'),'weyai-im-desktop')
  const cb=new URL(u.searchParams.get('redirect_uri'));assert.equal(cb.href,'http://127.0.0.1:18672/sso/desktop');cb.searchParams.set('state',u.searchParams.get('state'));cb.searchParams.set('code',crypto.createHmac('sha256',challengeKey).update(name+u.searchParams.get('code_challenge')).digest('hex'))
  const me=page.waitForResponse(r=>r.url()===origin+'/api/auth/me'&&r.request().method()==='GET');const auth=await fetch(cb);assert.equal(auth.status,200);const identity=await me;assert.equal((await identity.json()).activeCompanyId,tenant)
 await until(()=>ws.some(s=>s.hello&&!s.closed),'WSS hello')
 await page.getByRole('button',{name:'通讯录',exact:true}).click();await page.getByLabel('搜索同事或部门').fill('QAEmployee');await page.getByText('查看会话',{exact:true}).first().click()
 const input=page.locator('.rich-input[contenteditable=true]').first();await input.waitFor()
 const marker=actorMarker+'-desktop'
 await input.fill('NODE-PROBE '+marker)
 const sent=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST');await input.press('Enter');const response=await sent;assert(response.ok());const {id}=await response.json()
 await page.getByText('NODE-VERIFIED '+marker,{exact:true}).first().waitFor({timeout:45000})
 assert(chats.includes(id));console.log('PASS packaged RC.1 profile, PKCE, WSS, directory, Worker response on screen')
 await page.getByRole('button',{name:'我的',exact:true}).click();await page.getByText('退出登录',{exact:true}).click();await page.getByText('使用 WeyToken 登录',{exact:true}).waitFor();await until(()=>ws.every(s=>s.closed),'logout')
}
let app
main().catch(e=>{console.error(e.stack.split('\n').slice(0,6).join('\n').replace(/\?[^\s]+/g,'?[redacted]'));process.exitCode=1}).finally(async()=>{if(app)await app.close();for(const s of sockets)s.destroy();for(const s of endpoints){s.closeAllConnections();s.close()}fs.rmSync(tmp,{recursive:true,force:true,maxRetries:4})})
