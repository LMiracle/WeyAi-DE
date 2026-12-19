// Regression probe: no credentials, no callback completion, no OAuth query logging.
const {_electron}=require(process.env.DE_PLAYWRIGHT||'../../../../monkey-ai/web/node_modules/playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
const exe=path.resolve(process.env.LOCALAPPDATA,'Programs/WeyAi IM/WeyAi IM.exe')
const data=fs.mkdtempSync(path.resolve('dist/kb-cumora/handoff-'))
;(async()=>{
 // --probe: use the existing preview broker for this isolated window only.
 const a=await _electron.launch({executablePath:exe,timeout:30000,env:{...process.env,APPDATA:data,LOCALAPPDATA:data},args:['--user-data-dir='+data,'--disable-background-networking']})
 try{
 const p=await a.firstWindow();p.setDefaultTimeout(8000)
 const meta=await a.evaluate(({app})=>[app.isPackaged,app.getVersion(),app.getPath('userData'),process.pid]);console.log(meta,p.url().split('?')[0]);assert(meta[0]);assert.equal(path.resolve(meta[2]),data)
 if(process.argv.includes('--probe'))await a.evaluate(()=>{
   const send=global.fetch
   global.fetch=(url,init)=>send(typeof url==='string'&&/^http:\/\/127\.0\.0\.1:18772\/sso\/(start|poll)$/.test(url)?url.replace(':18772/',':18672/'):url,init)
 })
 await a.evaluate(({shell})=>{global.opens=[];const open=shell.openExternal.bind(shell);shell.openExternal=async url=>{const u=new URL(url);global.opens.push([u.origin,u.pathname,u.searchParams.get('client_id'),u.searchParams.has('state'),u.searchParams.has('code_challenge')]);return open(url)}})
 await p.getByRole('button',{name:'使用 WeyToken 登录'}).click();await p.waitForTimeout(2400)
 const opened=await a.evaluate(()=>global.opens);console.log(await p.getByRole('status').innerText(),opened);assert.deepEqual(opened,[['https://api.weytoken.com','/client/authorize','weyai-im-desktop',true,true]])
 }finally{await a.close()}
})().catch(e=>{console.error(e.message.slice(0,300));process.exitCode=1})
