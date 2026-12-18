// A synthetic notification checks the real packaged IPC lifecycle; no user or server is involved.
const {_electron}=require(process.env.DE_PLAYWRIGHT||'playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
async function test(){
 const exe=path.resolve('dist/im20-lf/'+process.argv[2]+'/win-unpacked/WeyAi IM.exe')
 const profile=fs.mkdtempSync(path.join(path.dirname(path.dirname(exe)),'logout-'))
 const a=await _electron.launch({executablePath:exe,args:['--user-data-dir='+profile,'--disable-background-networking','--proxy-server=http://127.0.0.1:1']})
 try{
  const p=await a.firstWindow();await p.getByRole('button',{name:'使用 WeyToken 登录'}).waitFor()
  const pending=a.waitForEvent('window',{timeout:12000})
  await p.evaluate(()=>window.cumora.notify.push({id:'test1',messageId:'test-message',conversationId:'test-room',authorId:'test-user',authorName:'QA',authorInitial:'Q',conversationTitle:'test',body:'QA-logout',at:Date.now()}))
  const toast=await pending;await toast.getByText('QA-logout').waitFor({timeout:8000})
  await p.evaluate(()=>window.deIM.logout('a'.repeat(43)).catch(()=>{}))
  const active=await a.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows().filter(w=>w.webContents.getURL().includes('#notifications')).length)
  assert.equal(active,0,'logout left previous notification visible');console.log('PASS notification cleared even on rejected session')
 }finally{
  const closed=new Promise(resolve=>a.process().once('exit',resolve));await a.evaluate(({app})=>{setImmediate(()=>app.quit())});assert.equal(await closed,0)
 }
}
test().then(()=>process.exit(0)).catch(e=>{console.error(e.message.slice(0,160));process.exit(1)})
