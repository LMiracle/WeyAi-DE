const { _electron }=require(process.env.DE_PLAYWRIGHT||'playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
async function main(){
 const exe=path.resolve(process.argv[2]);const data=fs.mkdtempSync(path.join(path.dirname(path.dirname(exe)),'smoke-'))
 const a=await _electron.launch({executablePath:exe,timeout:40000,env:{...process.env,APPDATA:data,LOCALAPPDATA:data},args:['--disable-background-networking','--proxy-server=http://127.0.0.1:1']})
 try{
  const page=await a.firstWindow();await page.getByRole('button',{name:'使用 WeyToken 登录'}).waitFor({state:'visible',timeout:25000})
  const facts=await a.evaluate(({app,BrowserWindow})=>({packaged:app.isPackaged,visible:BrowserWindow.getAllWindows()[0].isVisible(),version:app.getVersion()}))
  assert(facts.packaged&&facts.visible);assert.equal(page.url(),'app://weyai-im/index.html');assert(await page.evaluate(()=>typeof window.deIM?.start==='function'))
  await page.screenshot({path:path.join(path.dirname(data),'login.png')});console.log('PASS local login page, IPC and packaged window',facts)
 }finally{await a.close()}
}
main().catch(e=>{console.error(e.message.slice(0,300));process.exitCode=1})
