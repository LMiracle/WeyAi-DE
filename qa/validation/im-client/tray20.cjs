const {_electron}=require(process.env.DE_PLAYWRIGHT||'playwright')
const fs=require('fs'),path=require('path'),assert=require('assert/strict'),cp=require('child_process')
const exe=path.resolve('dist/im20-lf/'+(process.argv[2]||'release-layout')+'/win-unpacked/WeyAi IM.exe')
const data=fs.mkdtempSync(path.join(path.dirname(path.dirname(exe)),'tray-'))
async function main(){
 const a=await _electron.launch({executablePath:exe,args:['--user-data-dir='+data,'--disable-background-networking','--proxy-server=http://127.0.0.1:1']})
 try{
 const p=await a.firstWindow(); await p.getByRole('button',{name:'使用 WeyToken 登录'}).waitFor({timeout:25000})
 const native=await a.evaluate(({BrowserWindow,app})=>{const w=BrowserWindow.getAllWindows()[0];if(!w.isVisible())throw Error('hidden at launch');w.close();return [process.pid,w.id,app.getVersion()]})
 await p.waitForTimeout(900);assert(await a.evaluate(({BrowserWindow},id)=>BrowserWindow.fromId(id)?.isVisible()===false,native[1]))
 console.log('close hides',native)
 cp.execFileSync('powershell.exe',['-NoProfile','-File',path.join(__dirname,'tray20.ps1'),String(native[0])],{stdio:'inherit',timeout:18000})
 assert(await a.evaluate(({BrowserWindow},id)=>BrowserWindow.fromId(id)?.isVisible(),native[1]))
 }finally{
 const exit=new Promise(resolve=>a.process().once('exit',resolve));await a.evaluate(({app})=>{setImmediate(()=>app.quit())});assert.equal(await exit,0)
 }
}
main().then(()=>process.exit(0)).catch(e=>{console.error(e.message.slice(0,220));process.exit(1)})
