// Exercise the packaged chat via an isolated IPC login and intercepted API; never touch the installed profile.
const {_electron}=require(process.env.DE_PLAYWRIGHT||'../../../../monkey-ai/web/node_modules/playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
const dir=path.resolve(process.argv[2]),exe=path.join(dir,'kb-release/win-unpacked/WeyAi IM.exe')
const asar=require(path.join(dir,'node_modules/@electron/asar')),archive=path.join(path.dirname(exe),'resources/app.asar')
const resources=asar.listPackage(archive).map(s=>s.slice(1))
for(const f of resources.filter(f=>f.endsWith('.cjs')))assert.doesNotMatch(asar.extractFile(archive,f).toString(),/showOpenDialog|filters\s*:/)
for(const f of resources.filter(f=>f.endsWith('.js'))){const js=asar.extractFile(archive,f);assert(js.equals(fs.readFileSync(path.join(dir,f))));for(const m of js.toString().matchAll(/type:"file"[^}]{0,220}/g)){console.log(m[0]);assert(!m[0].includes('accept:'))}}
const data=fs.mkdtempSync(path.join(dir,'kb3-picker-'))
const size=27*1048576+37,name='picker.unusual',sample=path.join(data,name),uploadId='ac'.repeat(16)
fs.writeFileSync(sample,Buffer.alloc(size,72))
;(async()=>{
 const app=await _electron.launch({executablePath:exe,env:{...process.env,APPDATA:data,LOCALAPPDATA:data},args:['--user-data-dir='+data,'--disable-background-networking','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=<-loopback>']})
 try{
 const p=await app.firstWindow();p.setDefaultTimeout(20000);p.on('pageerror',console.error)
 const meta=await app.evaluate(({app,ipcMain})=>{
   ipcMain.removeHandler('de:start');ipcMain.handle('de:start',()=>({nonce:'fixture'}))
   ipcMain.removeHandler('de:poll');ipcMain.handle('de:poll',()=>({session:'fixture'}))
   return [app.isPackaged,app.getVersion(),app.getPath('userData'),process.pid]
 });console.log(meta);assert.deepEqual(meta.slice(0,3),[true,'2.0.0-alpha.2-kb.3',data])
 let offset=0,posts=0
 await p.route('**/*',r=>{const req=r.request(),u=new URL(req.url()),url=u.pathname
   if(u.origin!=='http://127.0.0.1:18772')return r.abort()
   const send=json=>r.fulfill({json,headers:{'access-control-allow-origin':'*'}})
   if(url==='/api/auth/me')return send({user:{id:'me',name:'QA'},companies:[{id:'t',name:'QA Company'}],activeCompanyId:'t',readonly:false})
   if(url==='/api/participants')return send([{id:'a',name:'PickerAgent',kind:'agent',initial:'P',avatarBg:'#156',status:'avail'}])
   if(url==='/api/conversations')return send([{id:'one',title:'PickerAgent',kind:'direct',members:['me','a'],updatedAt:'2026-12-17T12:00:00Z',unreadCount:0}])
   if(url.endsWith('/messages')){if(req.method()==='POST')posts++;return send([{id:'saved',conversationId:'one',authorId:'a',body:'history',sequence:1,createdAt:'2026-12-17T12:00:00Z',attachments:[{name:'history.bin',kind:'file',size,url:'file:0'}]}])}
   if(url.startsWith('/api/conversations/one/uploads')){
     assert.equal(req.headers().authorization,'Bearer fixture');assert.equal(req.headers()['x-company-id'],'t')
     const body=req.postDataJSON();if(url.endsWith('/uploads')){assert.deepEqual(body,{name,size});return send({uploadId})}
     assert(url.endsWith('/'+uploadId));assert.equal(body.offset,offset);const bytes=Buffer.from(body.dataBase64,'base64');assert(bytes.equals(Buffer.alloc(Math.min(size-offset,1048576),72)));offset+=bytes.length;return send({offset})
   }
   return send({})
 })
 await p.getByText('使用 WeyToken 登录').click();await p.getByText('PickerAgent',{exact:true}).first().click()
 const picker=p.locator('input[type=file]');await picker.waitFor({state:'attached'});assert.deepEqual(await picker.evaluateAll(nodes=>nodes.map(n=>[n.getAttribute('accept'),n.multiple])),[[null,false]])
 await p.getByRole('button',{name:'下载 · history.bin'}).waitFor();console.log('PASS >25MiB history')
 const editor=p.locator('.rich-input[contenteditable=true]').first()
 await editor.evaluate(el=>{const dt=new DataTransfer();dt.items.add(new File(['test'],'drop.odd'));el.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}))})
 const row=p.getByRole('listitem').filter({hasText:'drop.odd'});await row.waitFor();await row.locator('button').last().click();await row.waitFor({state:'detached'});console.log('PASS drop')
 const cdp=await p.context().newCDPSession(p);await cdp.send('Page.setInterceptFileChooserDialog',{enabled:false})
 await app.evaluate(({BrowserWindow})=>{const win=BrowserWindow.getAllWindows()[0];win.show();win.focus()});await p.bringToFront();p.on('console',m=>console.log(m.text().slice(0,100)))
 await picker.evaluate(el=>{el.addEventListener('click',()=>console.log('chooser click'));el.addEventListener('cancel',()=>console.log('chooser cancel'))})
 await p.locator('input[type=file] + button').click({noWaitAfter:true})
 console.log(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().map(w=>[w.isEnabled(),w.isFocused(),w.getNativeWindowHandle().readUInt32LE()])))
 const out=require('node:child_process').execFileSync('powershell.exe',['-NoProfile','-ExecutionPolicy','Bypass','-File',path.join(__dirname,'native-picker20.ps1'),String(meta[3]),sample],{timeout:30000});console.log(out.toString())
 await p.getByText(/上传中 \d+%/).waitFor();await p.getByText(/上传中 \d+%/).waitFor({state:'hidden',timeout:120000});await p.getByRole('listitem').filter({hasText:name}).waitFor();assert.equal(offset,size);assert.equal(posts,0);console.log('PASS native picker, bytes, no auto-send',offset)
 }finally{await app.close();fs.unlinkSync(sample)}
})().catch(e=>{console.error(e);process.exitCode=1})
