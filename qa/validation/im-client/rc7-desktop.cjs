// Real DE-IM, one real member gateway, real packaged Electron. Only MaaS identity exchange is local.
const {_electron}=require('../../../../monkey-ai/web/node_modules/playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),https=require('node:https'),http=require('node:http'),net=require('node:net'),{execFileSync}=require('node:child_process')
const base=path.resolve('dist/rc7'),tmp=fs.mkdtempSync(path.join(base,'qa-')),data=path.join(tmp,'user')
const {port,tenant,direct,group,team,imRestart,fileProbe,signal,challengeKey,actorMarker}=JSON.parse(fs.readFileSync(0,'utf8'))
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
 execFileSync(process.execPath,['de-im/client/sign-profile.cjs','dist/rc7/key',name,origin,new Date(Date.now()+60*60*1000).toISOString(),profile],{stdio:'ignore'})
 const profiles={Alpha:fs.readFileSync(profile,'utf8')}
 const env={...process.env,APPDATA:tmp,LOCALAPPDATA:tmp};delete env.QA_KEY;delete env.DE_BOOTSTRAP_TOKEN;delete env.DE_INTERNAL_TOKEN;delete env.DE_IM_SIGNING_KEY
 const restart=process.env.DE_RC7_RESTART==='1'
 const exe=path.join(base,restart?'nsis-readback/app/WeyAi IM.exe':'pc/release/win-unpacked/WeyAi IM.exe')
 const ws=[],chats=[],pids=new Set();let page
 async function start(){
 app=await _electron.launch({executablePath:exe,args:['--user-data-dir='+data,'--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking'],env,timeout:30000})
 page=await app.firstWindow();page.setDefaultTimeout(12000)
 assert.deepEqual(await app.evaluate(({app})=>[app.isPackaged,app.getVersion(),app.getPath('userData')]),[true,'2.0.0-rc.7',data])
 await app.evaluate(({shell})=>{shell.openExternal=async raw=>{globalThis.qaURL=raw}})
 page.on('websocket',socket=>{const row={host:new URL(socket.url()).host,closed:false,hello:false};ws.push(row);socket.on('close',()=>row.closed=true);socket.on('framereceived',f=>{const e=JSON.parse(f.payload);if(e.type==='hello'){row.hello=true;row.instance=e.instanceId};if(e.type==='message.new')chats.push(e.message.id)})})
  const pid=app.process().pid;assert(!pids.has(pid));pids.add(pid)
  assert.equal(await app.evaluate(()=>process.execPath),exe)
 }
 async function stop(){
  assert(sockets.size>=2);const child=app.process(),closed=new Promise(resolve=>child.once('exit',resolve))
  await app.evaluate(({app})=>{setImmediate(()=>app.quit())});assert.equal(await closed,0);app=null
  await until(()=>sockets.size===0,'gateway sockets after exit')
  console.log('PASS old gateway sockets closed, renderer close observed',ws.every(s=>s.closed));ws.length=0;chats.length=0
 }
 async function login(){
  await page.getByText(name+' · '+origin,{exact:true}).waitFor();await app.evaluate(()=>{globalThis.qaURL=null})
  await page.getByText('使用 WeyToken 登录',{exact:true}).click();await until(()=>app.evaluate(()=>!!globalThis.qaURL),'handoff')
  const u=new URL(await app.evaluate(()=>globalThis.qaURL));assert.equal(u.origin,'https://api.weytoken.com');assert.equal(u.searchParams.get('client_id'),'weyai-im-desktop')
  const cb=new URL(u.searchParams.get('redirect_uri'));assert.equal(cb.href,'http://127.0.0.1:18672/sso/desktop');cb.searchParams.set('state',u.searchParams.get('state'));cb.searchParams.set('code',crypto.createHmac('sha256',challengeKey).update(name+u.searchParams.get('code_challenge')).digest('hex'))
  const me=page.waitForResponse(r=>r.url()===origin+'/api/auth/me'&&r.request().method()==='GET');const auth=await fetch(cb);assert.equal(auth.status,200);const identity=await me;assert.equal((await identity.json()).activeCompanyId,tenant)
 await until(()=>ws.some(s=>s.hello&&!s.closed),'WSS hello')
 }
 await start()
const picker=page.waitForEvent('filechooser');await page.locator('label').filter({hasText:'企业配置'}).first().click();await (await picker).setFiles({name:'profile.json',mimeType:'application/json',buffer:Buffer.from(profiles[name])})
 await login()
 await page.getByRole('button',{name:'通讯录',exact:true}).click();await page.getByLabel('搜索同事或部门').fill('QAEmployee');await page.getByText('查看会话',{exact:true}).first().click()
 const input=page.locator('.rich-input[contenteditable=true]').first();await input.waitFor()
 const marker=actorMarker+'-desktop'
 await input.fill('NODE-PROBE '+marker)
 const sent=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST');await input.press('Enter');const response=await sent;assert(response.ok());const {id}=await response.json()
 await page.getByText('NODE-VERIFIED '+marker,{exact:true}).first().waitFor({timeout:45000})
 assert(chats.includes(id));console.log('PASS packaged RC.7 profile, PKCE, WSS, directory, Worker response on screen')
 if(fileProbe){
  const command='请读取附件中的订单号，创建 result.txt 文件发给我，内容仅为订单号本身，不加换行。'
  const chooser=page.waitForEvent('filechooser');await page.locator('input[aria-label=选择附件] + button').click()
  await (await chooser).setFiles({name:'order.txt',mimeType:'text/plain',buffer:Buffer.from('订单号：'+fileProbe)})
  await page.locator('main [role=listitem]').filter({hasText:'text/plain'}).last().waitFor()
  await input.fill(command)
  const sending=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST')
  await input.press('Enter');const receipt=await sending;assert(receipt.ok());const originId=(await receipt.json()).id
  console.log('PASS desktop order uploaded',originId)
  const download=page.getByRole('button',{name:'下载 · result.txt',exact:true});await download.waitFor({timeout:70000})
  const target=path.join(data,'result.txt')
  await app.evaluate(({session},dest)=>session.defaultSession.once('will-download',(_,item)=>{
   item.setSavePath(dest);item.once('done',(_,state)=>{globalThis.delivery={state,name:item.getFilename()}})
  })&&true,target)
  await download.click();await until(()=>app.evaluate(()=>!!globalThis.delivery),'file delivery')
  assert.deepEqual(await app.evaluate(()=>globalThis.delivery),{state:'completed',name:'result.txt'})
  assert.deepEqual(fs.readFileSync(target),Buffer.from(fileProbe));console.log('PASS desktop result.txt exact bytes',originId)
 }
 await page.getByText('RC7项目组',{exact:true}).first().click()
 const groupInput=page.locator('.rich-input[contenteditable=true]').first();await groupInput.waitFor()
 const post=async()=>{
   const pending=page.waitForResponse(r=>r.url().endsWith('/'+group+'/messages')&&r.request().method()==='POST')
   await groupInput.press('Enter');const res=await pending;assert(res.ok());const msg=await res.json()
   await page.locator('[data-msg-id="'+msg.id+'"]').waitFor();return msg.id
 }
 await groupInput.fill('@QAEmployee NODE-PROBE '+actorMarker+'-group')
 const groupId=await post();await page.getByText('NODE-VERIFIED '+actorMarker+'-group',{exact:true}).first().waitFor({timeout:45000})
 assert(chats.includes(groupId));console.log('PASS desktop group and live reply',groupId)
 if(team){
  await groupInput.fill('@QAEmployee ASK-LIU 订单 37 件，请找同事核对')
  const root=await post();await page.getByText('小刘，帮我核对一下这个订单。',{exact:true}).first().waitFor({timeout:45000})
  await page.getByText('小黄，核对过了，订单是 37 件。',{exact:true}).first().waitFor({timeout:45000})
  console.log('PASS desktop colleague handoff',root)
 }
 const pickerFile=page.waitForEvent('filechooser');await page.locator('input[aria-label=选择附件] + button').click()
 await (await pickerFile).setFiles({name:'rc7.txt',mimeType:'text/plain',buffer:Buffer.from('RC7-'+actorMarker)})
 await page.locator('main [role=listitem]').filter({hasText:'text/plain'}).last().waitFor()
 await groupInput.fill('文件核对 '+actorMarker);const fileId=await post()
 const source=page.locator('[data-msg-id="'+fileId+'"]');await source.getByText('预览',{exact:true}).click()
 assert.equal(await source.locator('pre').innerText(),'RC7-'+actorMarker);await source.getByText('关闭预览').click()
 console.log('PASS desktop group attachment preview',fileId)
 if(restart){
  await stop();await start()
  await page.getByText(name+' · '+origin,{exact:true}).waitFor()
  await page.getByText('使用 WeyToken 登录',{exact:true}).waitFor()
  assert(!(await page.locator('body').innerText()).includes(actorMarker))
  await login()
  await page.getByText('RC7项目组',{exact:true}).first().click()
  const recovered=page.locator('[data-msg-id="'+fileId+'"]');await recovered.getByText('预览',{exact:true}).click()
  assert.equal(await recovered.locator('pre').innerText(),'RC7-'+actorMarker);await recovered.getByText('关闭预览').click()
  await page.getByText('NODE-VERIFIED '+actorMarker+'-group',{exact:true}).first().waitFor()
  await page.getByRole('button',{name:'通讯录',exact:true}).click();await page.getByLabel('搜索同事或部门').fill('QAEmployee');await page.getByText('查看会话',{exact:true}).first().click()
  await page.locator('[data-msg-id="'+id+'"]').waitFor()
  const resumed=page.locator('.rich-input[contenteditable=true]').first();await resumed.fill('NODE-PROBE '+actorMarker+'-restart')
  const pending=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST');await resumed.press('Enter')
  const res=await pending;assert(res.ok());const mid=(await res.json()).id
  await page.getByText('NODE-VERIFIED '+actorMarker+'-restart',{exact:true}).first().waitFor({timeout:45000});assert(chats.includes(mid))
  console.log('PASS NSIS payload cold restart, profile retained, fresh PKCE, group history, attachment and DM',Array.from(pids),mid)
 }
 if(signal){
  assert(restart)
  const sync=async phase=>{
   fs.writeFileSync(path.join(signal,phase),'ready',{flag:'wx'})
   await page.waitForTimeout(10)
   for(let i=0;i<450;i++){if(fs.existsSync(path.join(signal,phase+'.ok')))return;await sleep(200)}
   throw Error('timeout: '+phase)
  }
  if(imRestart){
   const old=ws.find(s=>s.hello&&!s.closed);assert(old?.instance)
   const pid=app.process().pid
   await sync('imrestart')
   await until(()=>old.closed&&ws.some(s=>s.hello&&!s.closed&&s.instance&&s.instance!==old.instance),'IM instance reconnect')
   assert.equal(app.process().pid,pid)
   const online=ws.find(s=>s.hello&&!s.closed)
   console.log('PASS automatic WSS reconnect, same desktop PID',pid,old.instance,online.instance)
   await sync('connected')
   await page.getByText('NODE-VERIFIED '+actorMarker+'-queued',{exact:true}).first().waitFor({timeout:45000})
   const composer=page.locator('.rich-input[contenteditable=true]').first()
   await composer.fill('NODE-PROBE '+actorMarker+'-imback')
   const postAck=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST')
   await composer.press('Enter');const posted=await postAck;assert(posted.ok());const live=(await posted.json()).id
   await page.getByText('NODE-VERIFIED '+actorMarker+'-imback',{exact:true}).first().waitFor({timeout:45000})
   assert(chats.includes(live));console.log('PASS PC original DM after IM restart without login',live)
  }
  await sync('revoke')
  const box=page.locator('.rich-input[contenteditable=true]').first()
  await box.fill('NODE-PROBE '+actorMarker+'-regrant')
  const ack=page.waitForResponse(r=>r.url().endsWith('/'+direct+'/messages')&&r.request().method()==='POST')
  await box.press('Enter');const sentAgain=await ack;assert(sentAgain.ok());const message=await sentAgain.json()
  await page.getByText('NODE-VERIFIED '+actorMarker+'-regrant',{exact:true}).first().waitFor({timeout:45000})
  assert(chats.includes(message.id));console.log('PASS PC regrant original DM',message.id)
  await sync('archive')
  const synced=page.waitForResponse(r=>r.url()===origin+'/api/conversations'&&r.request().method()==='GET')
  await page.reload();await login()
  const archived=(await (await synced).json()).find(r=>r.id===direct);assert(archived?.readonly&&archived.retired)
  console.log('PASS desktop reload retired DM readonly')
 }
 await page.getByRole('button',{name:'我的',exact:true}).click();await page.getByText('退出登录',{exact:true}).click();await page.getByText('使用 WeyToken 登录',{exact:true}).waitFor();await until(()=>ws.every(s=>s.closed)&&sockets.size===0,'logout');console.log('PASS logout and gateway disconnect')
}
let app
main().catch(e=>{console.error(e.stack.split('\n').slice(0,6).join('\n').replace(/\?[^\s]+/g,'?[redacted]'));process.exitCode=1}).finally(async()=>{if(app){await app.close();console.log('PASS desktop closed')}for(const s of sockets)s.destroy();for(const s of endpoints){s.closeAllConnections();s.close()}fs.rmSync(tmp,{recursive:true,force:true,maxRetries:4})})