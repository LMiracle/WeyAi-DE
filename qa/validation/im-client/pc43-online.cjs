const {_electron}=require('../../../../monkey-ai/web/node_modules/playwright');
const fs=require('fs'),path=require('path'),assert=require('assert/strict');
(async()=>{
 const base=path.resolve('dist/pc43final'),tmp=fs.mkdtempSync(path.join(base,'online-check-')),data=path.join(tmp,'user');
 const env={...process.env,APPDATA:tmp,LOCALAPPDATA:tmp};delete env.ELECTRON_RUN_AS_NODE;
 const a=await _electron.launch({executablePath:path.join(base,'payload/app/WeyAi IM.exe'),args:['--user-data-dir='+data,'--disable-background-networking'],env,timeout:30000});
 try{
  const p=await a.firstWindow();p.setDefaultTimeout(16000);
  const identity=await a.evaluate(({app,BrowserWindow})=>[app.isPackaged,app.getVersion(),app.getPath('userData'),process.pid,BrowserWindow.getAllWindows()[0].isVisible()]);
  assert.deepEqual(identity.slice(0,3),[true,'2.0.0-rc.4.3',data]);
  await p.getByText('使用 WeyToken 登录',{exact:true}).waitFor();assert(p.url().startsWith('app://'));console.log('PASS packaged',identity[1],identity[3],p.url().split('?')[0]);
  const result=await a.evaluate(async({net,shell})=>{
    globalThis.handoff=[];shell.openExternal=async raw=>{const u=new URL(raw);globalThis.handoff.push([u.origin,u.pathname,u.searchParams.get('client_id'),u.searchParams.get('redirect_uri'),u.searchParams.get('code_challenge_method')])};
    const out=[];for(const route of ['/health','/api/auth/me']){let r=await net.fetch('https://de.weytoken.com'+route,{redirect:'error'});out.push(r.status)}return out});
  console.log('server',result);assert.deepEqual(result,[200,401]);
  await p.getByText('使用 WeyToken 登录',{exact:true}).click();
  for(let i=0;i<100;i++){if(await a.evaluate(()=>globalThis.handoff.length))break;await p.waitForTimeout(220)}
  const dest=await a.evaluate(()=>globalThis.handoff);if(!dest.length)console.log((await p.locator('body').innerText()).slice(-180));
  assert.deepEqual(dest,[['https://api.weytoken.com','/client/authorize','weyai-im-desktop','http://127.0.0.1:18672/sso/desktop','S256']]);console.log('PASS live IM login click -> desktop PKCE handoff (browser suppressed)');
 }finally{await a.close()}
})().catch(e=>{console.error(e.message.slice(0,400));process.exitCode=1})