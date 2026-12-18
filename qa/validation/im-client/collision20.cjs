// Do not stop, redirect, or touch an existing OAuth listener.
const {_electron}=require(process.env.DE_PLAYWRIGHT||'playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
async function check(){
 const exe=path.resolve('dist/im20-remote/release/win-unpacked/WeyAi IM.exe')
 const profile=fs.mkdtempSync(path.join(path.dirname(path.dirname(exe)),'collision-'))
 const a=await _electron.launch({executablePath:exe,args:['--user-data-dir='+profile,'--disable-background-networking','--proxy-server=http://127.0.0.1:1']})
 try{
  const p=await a.firstWindow()
  const version=await a.evaluate(({app,shell})=>{
    globalThis.calls=0;globalThis.opens=0
    shell.openExternal=async()=>{globalThis.opens++}
    globalThis.fetch=async()=>{globalThis.calls++;throw Error('No outbound traffic in collision test')}
    return app.getVersion()
  })
  assert.equal(version,'2.0.0-alpha.1')
  const button=p.getByRole('button',{name:'使用 WeyToken 登录'})
  await button.click();await p.getByText(/本机授权端口 18672 已被占用/).waitFor({timeout:12000})
  assert.deepEqual(await a.evaluate(()=>[globalThis.calls,globalThis.opens]),[0,0]);assert(await button.isEnabled())
  console.log('PASS packaged 18672 collision: no outbound requests or browser launch; retry available')
 }finally{
  const done=new Promise(resolve=>a.process().once('exit',resolve));await a.evaluate(({app})=>{setImmediate(()=>app.quit())});assert.equal(await done,0)
 }
}
check().then(()=>process.exit(0)).catch(e=>{console.error(e.message.slice(0,180));process.exit(1)})
