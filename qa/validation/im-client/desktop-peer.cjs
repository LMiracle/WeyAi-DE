// Test-only OS handoff interception: PKCE is issued by the real main process.
const {_electron}=require(process.env.DE_PLAYWRIGHT||'playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
const readline=require('node:readline').createInterface({input:process.stdin})[Symbol.asyncIterator]()
async function main(){
 const notify=process.env.DE_IM_NOTIFY==='1'
 const exe=path.resolve('dist/im20-lf/'+'release-work'+'/win-unpacked/WeyAi IM.exe')
 const data=fs.mkdtempSync(path.join(path.dirname(path.dirname(exe)),'peer-'))
 const a=await _electron.launch({executablePath:exe,timeout:35000,env:{...process.env,APPDATA:data,LOCALAPPDATA:data},args:['--user-data-dir='+data,'--disable-background-networking','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=127.0.0.1']})
 try{
 const p=await a.firstWindow();p.setDefaultTimeout(20000)
 const forbidden=new Set()
 p.context().on('request',req=>{
   const url=new URL(req.url());if(!['https:','http:'].includes(url.protocol))return
   if(url.origin!=='http://127.0.0.1:18772'||!/^\/api\/(auth\/(me|ws-ticket)|participants|conversations(?:\/[\w.-]+\/(messages|read))?)$/.test(url.pathname))forbidden.add(url.hostname+url.pathname.split('/').slice(0,3).join('/'))
 })
 const frames=[],messages=[],progress=[];p.on('websocket',ws=>ws.on('framereceived',f=>{const ev=JSON.parse(f.payload);frames.push(ev.type);if(ev.type==='de.work')progress.push(ev);if(ev.type==='message.new')messages.push(ev.message)}))
 p.on('response',r=>{if(r.url().includes('/api/'))console.error('desktop API',new URL(r.url()).pathname,r.status())})
 await a.evaluate(({shell})=>{shell.openExternal=async u=>{globalThis.handoff=u}})
 await p.getByText('使用 WeyToken 登录').click()
 let handoff
 for(let i=0;i<60&&!handoff;i++){await p.waitForTimeout(150);handoff=await a.evaluate(()=>globalThis.handoff)}
 if(!handoff){console.error('desktop status',await p.locator('[role=status]').innerText());throw Error('No system handoff')}
 const url=new URL(handoff);assert.equal(url.origin,'https://api.weytoken.com');assert.equal(url.searchParams.get('client_id'),'weyai-im-desktop')
 process.stdout.write(JSON.stringify(Object.fromEntries(url.searchParams))+'\n')
 await p.getByText('通讯录',{exact:true}).first().click()
 const history=p.waitForResponse(r=>r.url().includes('/messages')&&r.request().method()==='GET');await p.getByText('查看会话').first().click();assert((await history).ok())
 if(process.env.DE_IM_READ==='1')await p.getByText('知识库',{exact:true}).first().click()
 let toast
 if(notify){
   await p.locator('.rich-input[contenteditable=true]').first().fill('未发送的桌面草稿')
   await p.getByText('知识库',{exact:true}).first().click()
   await p.waitForTimeout(650)
   toast=a.waitForEvent('window',{timeout:90000}).then(async panel=>{
     await panel.getByText('收到一条新消息',{exact:true}).first().click({timeout:12000})
     console.error('desktop PASS notification click')
     return true
   }).catch(e=>{console.error('desktop FAIL toast',e.message.split('\n')[0]);return false})
   await a.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].hide());await p.waitForTimeout(700)
 }
 process.stdout.write('ready\n')
 if(process.env.DE_IM_GROUP==='1'){
  const mid=(await readline.next()).value
  await p.getByText('QA 项目组',{exact:true}).first().click()
  await p.locator('[data-msg-id="'+mid+'"]').waitFor();assert(frames.includes('de.rooms'))
  await p.getByText('通讯录',{exact:true}).first().click();await p.getByText('查看会话').first().click()
  frames.length=0;messages.length=0;process.stdout.write('group-ok\n')
 }
 const marker=(await readline.next()).value
 if(notify){
   assert(await toast)
   const input=p.locator('.rich-input[contenteditable=true]').first();await input.waitFor()
   assert.equal((await input.innerText()).trim(),'未发送的桌面草稿')
   assert(await a.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().some(w=>w.isVisible()&&!w.webContents.getURL().includes('#notifications'))))
   console.error('desktop PASS notification focus, draft restored')
 }
 const reverse=process.env.DE_IM_REVERSE==='1'
 if(reverse){
   const input=p.locator('.rich-input[contenteditable=true]').first()
   await input.fill('请使用 read 读取本条附件，提取订单号，用 write 创建 result.txt，内容只写订单号本身，不要换行。最后只回复文件名 result.txt。')
   const chooser=p.waitForEvent('filechooser');await p.locator('input[aria-label=选择文本附件] + button').click()
   await (await chooser).setFiles({name:'source.txt',mimeType:'text/plain',buffer:Buffer.from('订单号：'+marker)})
   await p.locator('main [role=listitem]').filter({hasText:'text/plain'}).last().waitFor()
   const pending=p.waitForResponse(r=>r.url().endsWith('/messages')&&r.request().method()==='POST')
   await input.press('Enter');const sent=await pending;assert(sent.ok());const id=(await sent.json()).id
   process.stdout.write(id+'\n')
   const source=p.locator('[data-msg-id="'+id+'"]');await source.getByText('预览',{exact:true}).click()
   assert.equal(await source.locator('pre').innerText(),'订单号：'+marker);await source.getByText('关闭预览').click()
   console.error('desktop PASS upload and preview',id)
   assert.equal((await readline.next()).value,'delivered')
 }
 if(process.env.DE_IM_READ==='1'){
   const read=p.waitForResponse(r=>r.url().endsWith('/read')&&r.request().method()==='POST')
   await p.bringToFront();await a.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].focus())
   await p.getByText('消息',{exact:true}).first().click()
   assert((await read).ok());assert(frames.includes('de.read')||await p.waitForTimeout(800).then(()=>frames.includes('de.read')))
   console.error('desktop PASS foreground read receipt')
 }
 if(process.env.DE_IM_FILE_QA==='1'){
   const button=p.getByRole('button',{name:'下载 · result.txt'})
   await button.waitFor({timeout:100000})
   const target=path.join(data,'result.txt')
   await a.evaluate(({session},dest)=>{
     session.defaultSession.once('will-download',(_,item)=>{
       globalThis.saveResult={name:item.getFilename(),state:'started'}
       item.setSavePath(dest)
       item.once('done',(_,state)=>{globalThis.saveResult.state=state})
     })
   },target)
   await button.click()
   let saved
   for(let i=0;i<75;i++){await p.waitForTimeout(200);saved=await a.evaluate(()=>globalThis.saveResult);if(saved&&saved.state!=='started')break}
   console.error('desktop download',saved?.state,saved?.name==='result.txt');assert.equal(saved?.state,'completed');assert.equal(saved.name,'result.txt');assert.equal(fs.readFileSync(target,'utf8'),marker)
   assert.equal(messages.length,3);assert.equal(messages.filter(m=>m.authorId!==messages[0].authorId&&m.quotedMessageId===messages[0].id).length,2)
   console.error('desktop PASS download bytes, quoted messages',messages[0].id)
   if(reverse){
     process.stdout.write('downloaded\n')
     await p.getByText('员工已离职，此会话仅供查阅').waitFor({timeout:60000})
     assert.equal(await p.locator('.rich-input[contenteditable=true]').count(),0)
     const file=p.locator('[data-msg-id="'+messages[1].id+'"]')
     await file.getByText('预览',{exact:true}).click();assert.equal(await file.locator('pre').innerText(),marker)
     console.error('desktop PASS retired read-only and authorized preview')
     await p.getByText('我的',{exact:true}).first().click()
     await p.getByText('退出登录',{exact:true}).click()
     await p.getByRole('button',{name:'使用 WeyToken 登录'}).waitFor()
     console.error('desktop PASS logout')
   }
   return
 }
 async function verifyReply(count){
  for(let i=0;i<180&&messages.length<count;i++)await p.waitForTimeout(300)
  const reply=messages[count-1];console.error('desktop evidence',frames.length,messages.length,reply?.id,reply?.body?.includes(marker),await p.locator('[data-msg-id]').count());assert(reply?.body.includes(marker))
  const row=p.locator('[data-msg-id="'+reply.id+'"]');await row.waitFor({timeout:8000});assert((await row.innerText()).includes(marker))
 }
 await verifyReply(2)
 assert(frames.filter(x=>x==='message.new').length>=2)
 const box=p.locator('.rich-input[contenteditable=true]').first();await box.fill('请只回复上一次给你的代号。')
 const response=p.waitForResponse(r=>r.url().endsWith('/messages')&&r.request().method()==='POST');await box.press('Enter');const sent=await response;assert(sent.ok());process.stdout.write((await sent.json()).id+'\n')
 for(let i=0;i<210 && frames.filter(x=>x==='message.new').length<4;i++)await p.waitForTimeout(250)
 await p.waitForTimeout(800);console.error('desktop frames',frames,'marker count',await p.getByText(marker,{exact:true}).count());assert.equal(frames.filter(x=>x==='message.new').length,4)
 await verifyReply(4);console.error('desktop PASS',frames.length)
 if(process.env.DE_IM_WORK==='1'){
   for(const m of [messages[0],messages[2]]){
     const states=progress.filter(e=>e.origin===m.id&&e.conversationId===m.conversationId).map(e=>e.state)
     assert.deepEqual(states,['running','completed'])
     await p.locator('[data-msg-id="'+m.id+'"] [data-work=completed]').waitFor()
   }
   console.error('desktop PASS paired work events and labels',progress.length)
 }
 if(notify){
   console.error('desktop request audit' ,Array.from(forbidden));assert.equal(forbidden.size,0)
   await p.getByRole('button',{name:'我的',exact:true}).click()
   await p.getByText('退出登录',{exact:true}).click()
   await p.getByRole('button',{name:'使用 WeyToken 登录'}).waitFor()
   assert.equal(await a.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().length),1)
   console.error('desktop PASS logout and no residual notification')
   if(process.env.DE_IM_RELOGIN==='1'){
     await a.evaluate(()=>{globalThis.handoff=null})
     await p.getByText('使用 WeyToken 登录').click()
     let re
     for(let i=0;i<80&&!re;i++){await p.waitForTimeout(150);re=await a.evaluate(()=>globalThis.handoff)}
     assert(re&&re!==handoff)
     const renewed=new URL(re);assert.equal(renewed.origin,url.origin)
     process.stdout.write(JSON.stringify(Object.fromEntries(renewed.searchParams))+'\n')
     await p.getByText('通讯录',{exact:true}).first().click()
     await p.getByText('查看会话').first().click()
     for(const m of [messages[0],messages[2]])await p.locator('[data-msg-id="'+m.id+'"] [data-work=completed]').waitFor()
     assert.equal(await p.locator('[data-msg-id]').count(),4)
     console.error('desktop PASS relogin with exact history and state')
   }
 }
 }finally{
   const child=a.process()
   const pid=await a.evaluate(()=>process.pid)
   console.error('desktop closing: native and launcher',pid,child.pid)
   const exit=new Promise(resolve=>child.once('exit',(code,signal)=>resolve({code,signal})))
   // Exercise Electron app.quit (same path as tray quit), not BrowserWindow.close-to-tray.
   await a.evaluate(({app})=>{setImmediate(()=>app.quit())})
   const result=await exit
   console.error('desktop exit',result.code,result.signal)
   assert.equal(result.code,0)
   assert.throws(()=>process.kill(pid,0),{code:'ESRCH'})
 }
}
main().then(()=>process.exit(0)).catch(e=>{console.error('desktop FAIL',e.message.split('\n')[0].slice(0,105));process.exit(1)})
