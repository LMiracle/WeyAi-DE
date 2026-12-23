// Apply only to a fresh, locked Cumora export; no source changes in the upstream clone.
import fs from 'node:fs'
import path from 'node:path'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
const dir=path.resolve(process.argv[2]), origin=process.argv[3]||'http://127.0.0.1:18772'
if(!/^https:\/\/[A-Za-z0-9.-]+(:[0-9]+)?$/.test(origin)&&!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin))throw Error('DE_ORIGIN')
const unified=origin==='https://profile.invalid'
let profileKey
if(unified){
  const crypto=await import('node:crypto')
  const key=crypto.createPublicKey(fs.readFileSync(process.argv[4]))
  if(key.asymmetricKeyType!=='ed25519')throw Error('PROFILE_KEY_TYPE')
  profileKey=key.export({format:'pem',type:'spki'})
}
const file=p=>path.join(dir,p),read=p=>fs.readFileSync(file(p),'utf8'),write=(p,s)=>fs.writeFileSync(file(p),s)
const lock=JSON.parse(fs.readFileSync(new URL('../upstream.lock.json',import.meta.url)))
if(createHash('sha256').update(fs.readFileSync(file('package-lock.json'))).digest('hex')!==lock.packageLockSha256)throw Error('LOCK_DRIFT')
const pkg=JSON.parse(read('package.json'))
if(pkg.version!=='0.18.10'||pkg.name!=='cumora')throw Error('FRESH_SOURCE_REQUIRED')
let m=read('electron/main.cjs')
function swap(a,b){if(m.split(a).length!==2)throw Error('ANCHOR '+a);m=m.replace(a,()=>b)}
function span(a,b,replacement){const i=m.indexOf(a),j=m.indexOf(b,i+1);if(i<0||j<i)throw Error('ANCHOR '+a);m=m.slice(0,i)+replacement+'\n'+m.slice(j)}
swap("const autoUpdater = require('./autoUpdater.cjs')",`app.setName('WeyAi IM')
// Respect Electron's explicit per-launch profile; otherwise use the product's private profile.
if(!app.commandLine.hasSwitch('user-data-dir'))app.setPath('userData',path.join(app.getPath('appData'),'WeyAi-IM'))
require('./de-auth.cjs').register(require('electron'),${JSON.stringify(origin)},clearNotifications)`)
swap('const isDev = !app.isPackaged','const isDev = false')
swap("const DEEP_LINK_SCHEME = 'cumora'","const DEEP_LINK_SCHEME = 'weyai-im'")
span('if (process.defaultApp) {','/** HTML served at /auth/done','// DE uses broker-managed PKCE instead of token deep links.')
swap('function consumeDeepLink(url) {','function consumeDeepLink(url) { return;')
swap('  startAuthLoopback()','  // No second OAuth listener.')
span('  autoUpdater.registerIpc()', '  autoUpdater.initialize()', '// No upstream update channel.')
swap('  autoUpdater.initialize()','')
swap('  const u = new URL(reqUrl)',"  const u = new URL(reqUrl); if (u.host!=='weyai-im')return null")
swap('if (!resolved.startsWith(distRoot))','if (!resolved.startsWith(distRoot+path.sep))')
span('  mainWindow.webContents.setWindowOpenHandler(', '  if (isDev) {',"  mainWindow.webContents.setWindowOpenHandler(()=>({action:'deny'}))")
span("ipcMain.handle('auth:open-external'",'// NOTIFICATION window',"ipcMain.handle('auth:open-external',()=>false)")
m=m.replaceAll('app://cumora','app://weyai-im').replaceAll("'Cumora'","'WeyAi IM'")
if(m.includes('shell.openExternal(')||m.includes('autoUpdater.'))throw Error('unsafe legacy handler')
swap("  mainWindow.once('ready-to-show', () => {\n    mainWindow.show()","  let presented=false\n  const present=()=>{\n    if(presented||!mainWindow||mainWindow.isDestroyed())return\n    presented=true\n    mainWindow.show()\n  }\n  mainWindow.webContents.once('did-finish-load',present)\n  mainWindow.once('ready-to-show', () => {\n    present()")
swap('function pushNotification(payload) {',`function clearNotifications(){
  pendingPushes=[]
  notificationReady=false
  if(notificationWindow && !notificationWindow.isDestroyed()) notificationWindow.destroy()
  setDockUnreadDot(false)
}
function pushNotification(payload) {`)
swap("  mainWindow.once('ready-to-show', () => {",`  mainWindow.webContents.on('did-start-navigation',(_e,_url,inPlace,isMain)=>{
    if(isMain&&!inPlace)clearNotifications()
  })
  mainWindow.once('ready-to-show', () => {`)
swap("ipcMain.on('notification:push', (_event, payload) => {",`ipcMain.on('notification:push', (_event, payload) => {
  if(!mainWindow || mainWindow.isDestroyed() || _event.sender !== mainWindow.webContents)return`)
m=m.replaceAll('Open Cumora','打开微元').replaceAll('Hide Window','隐藏窗口').replaceAll('Quit Cumora','退出微元').replaceAll('Cumora v','微元 v').replaceAll('退出 Cumora','退出微元').replaceAll('关于 Cumora','关于微元')
if(unified){
  fs.copyFileSync(new URL('./origin.cjs',import.meta.url),file('electron/origin.cjs'))
  swap(`require('./de-auth.cjs').register(require('electron'),${JSON.stringify(origin)},clearNotifications)`, `const deProfiles=require('./origin.cjs').setup(require('electron'),require('node:crypto').createPublicKey(${JSON.stringify(profileKey)}),clearNotifications)
require('./de-auth.cjs').register(require('electron'),deProfiles.origin,clearNotifications)`)
  swap('return await net.fetch(pathToFileURL(file).toString())',`const response=await net.fetch(pathToFileURL(file).toString());return path.basename(file)==='index.html'?deProfiles.document(response):response`)
}
write('electron/main.cjs',m)
write('electron/preload.cjs',read('electron/preload.cjs')+`
contextBridge.exposeInMainWorld('deIM',{
 ${unified?`profile:ipcRenderer.sendSync('de:profile'),importProfile:raw=>ipcRenderer.invoke('de:profile-import',raw),`:''}
 knowledge:args=>ipcRenderer.invoke('de:knowledge',args),
 cancel:()=>ipcRenderer.invoke('de:cancel'),start:()=>ipcRenderer.invoke('de:start'),poll:nonce=>ipcRenderer.invoke('de:poll',nonce),logout:token=>ipcRenderer.invoke('de:logout',token)
})\n`)
fs.copyFileSync(new URL('./auth.cjs',import.meta.url),file('electron/de-auth.cjs'))
fs.copyFileSync(new URL('./loopback.cjs',import.meta.url),file('electron/loopback.cjs'))
for(const p of ['main','de-auth','preload','loopback'])execFileSync(process.execPath,['--check',file('electron/'+p+'.cjs')])
const ws=origin.replace(/^http/,'ws')
const csp=`default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: ${origin}; connect-src 'self' ${origin} ${ws}; font-src 'self' data:; media-src 'self' blob: data: ${origin}; worker-src 'self' blob:; object-src 'none'; base-uri 'none'`
write('index.html',read('index.html').replace(/<link[^>]+https:\/\/fonts\.[^>]+>/g,'').replace('<head>',`<head><meta http-equiv="Content-Security-Policy" content="${csp}">`).replace(/<title>.*?<\/title>/,'<title>微元 · 数字员工</title>').replaceAll('Cumora','WeyAi IM').replace('lang="en"','lang="zh-CN"'))
const candidate=process.argv[5]
const online=origin==='https://de.weytoken.com'&&['2.0.0-rc.4.1','2.0.0-rc.4.2','2.0.0-rc.4.3','2.0.0-rc.5.4','2.0.0'].includes(candidate)
if(candidate!==undefined&&!online&&(!unified||!['2.0.0-rc.1','2.0.0-rc.7'].includes(candidate)))throw Error('INVALID_PROFILE_BUILD')
Object.assign(pkg,{name:'weyai-im',version:candidate??'2.0.0-alpha.1',author:'WeyAi',description:'微元 · 数字员工',homepage:origin})
delete pkg.repository;delete pkg.bin
Object.assign(pkg.build,{appId:'com.weyai.de.im',productName:'WeyAi IM',publish:null,protocols:[],npmRebuild:false,files:['dist/**/*','electron/**/*','!electron/autoUpdater.cjs','build/icon.png','build/tray-template*.png','LICENSE','package.json'],nsis:{artifactName:'WeyAi-IM-Setup-${version}.${ext}',oneClick:false,perMachine:false,allowToChangeInstallationDirectory:true}})
// Isolated packaging directory; no server, npm runtime or cli shipped.
const stage=file('de-package');fs.mkdirSync(stage,{recursive:true})
const {name,version,author,main,description,license}=pkg
fs.writeFileSync(path.join(stage,'package.json'),JSON.stringify({name,version,author,main,description,license},null,2))
pkg.build.directories.app='de-package'
write('package.json',JSON.stringify(pkg,null,2)+'\n')
console.log('DE desktop overlay',version,origin)
