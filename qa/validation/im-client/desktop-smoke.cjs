// Isolated desktop smoke; runs a private, unsigned, local build only.
const fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process');
const src=path.resolve(process.argv[2]);const tmp=fs.mkdtempSync(path.join(src,'de-smoke-'));
const app=path.join(tmp,'app');fs.cpSync(path.join(src,'de-package'),app,{recursive:true});
const file=path.join(app,'electron/main.cjs');
const log=path.join(tmp,'result.log');
fs.writeFileSync(file,`const log=(...s)=>require('fs').appendFileSync(${JSON.stringify(log)},s.join(' ')+'\\n');log('start');console.log=log;console.error=log;
process.on('uncaughtException',e=>{log('fatal',e.message,e.stack?.split('\\n')[1]);process.exit(6)});
`+fs.readFileSync(file,'utf8').replace('  createWindow()','  log("creating");createWindow();log("created")'));
fs.appendFileSync(file,`
process.on('unhandledRejection',e=>console.error('ERR',e.name,String(e.message).slice(0,100),e.stack?.split('\\n')[1]));
app.on('web-contents-created',(_,wc)=>{
 wc.on('did-fail-load',(_,code)=>console.log('FAIL_LOAD',code))
 wc.on('did-finish-load',()=>console.log('LOAD',wc.getURL().split('?')[0]))
 wc.on('render-process-gone',(_,d)=>console.log('GONE',d.reason))
 wc.on('console-message',(_,level,msg)=>{if(level>=3)console.log('console',msg.slice(0,85))})
});
setTimeout(async()=>{
 const win=BrowserWindow.getAllWindows()[0];console.log('visible',win?.isVisible());
 if(win){const res=await win.webContents.executeJavaScript('({title:document.title,len:document.body.innerText.length,bridge:!!window.deIM})');console.log('DOM',JSON.stringify(res));app.exit(win.isVisible()&&res.len>0&&res.bridge?0:1)}else app.exit(2)
},15000)
`);
require('node:child_process').execFileSync(process.execPath,['--check',file]);
const c=spawn(path.resolve(src,'../electron-33/electron.exe'),[app,'--disable-background-networking','--proxy-server=http://127.0.0.1:1'],{env:{...process.env,APPDATA:tmp,LOCALAPPDATA:tmp,ELECTRON_ENABLE_LOGGING:'1'},stdio:['ignore','pipe','pipe']});
for(const out of [c.stdout,c.stderr])out.on('data',d=>{for(const l of d.toString().split('\n'))if(/^(ERR|LOAD|DOM|visible|console|GONE|FAIL_LOAD)|UnhandledPromiseRejectionWarning/.test(l))console.log(l.slice(0,180))});
let timeout=setTimeout(()=>c.kill(),30000);c.on('exit',code=>{clearTimeout(timeout);console.log(fs.existsSync(log)?fs.readFileSync(log,"utf8").slice(-850):"not started");process.exitCode=code??9});
