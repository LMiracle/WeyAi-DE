// Independent Electron processes, one disposable profile, same shared group.
const {_electron}=require(process.env.DE_PLAYWRIGHT||'playwright')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
const exe=path.resolve('dist/im20-lf/release-profile/win-unpacked/WeyAi IM.exe')
const data=fs.mkdtempSync(path.join(path.dirname(path.dirname(exe)),'restart-'))
const marks=['草稿甲-'+crypto.randomUUID(),'草稿乙-'+crypto.randomUUID()]
let profile
async function cycle(i){
 const a=await _electron.launch({executablePath:exe,timeout:45000,env:{...process.env,APPDATA:data,LOCALAPPDATA:data},args:['--user-data-dir='+data,'--disable-background-networking','--proxy-server=http://127.0.0.1:1','--proxy-bypass-list=127.0.0.1']})
 try{
  const p=await a.firstWindow();p.setDefaultTimeout(25000)
  const info=await a.evaluate(({app,shell})=>{shell.openExternal=async url=>{globalThis.handoff=url};return [app.getPath('userData'),app.getVersion(),process.pid]})
  if(!profile)profile=info[0]
  assert.equal(info[0],profile);assert.equal(info[1],'1.11.0-alpha.2');assert.equal(path.resolve(profile),data)
  const login=p.getByRole('button',{name:'使用 WeyToken 登录'});await login.waitFor();const loginText=await p.locator('body').innerText();assert(!marks.some(x=>loginText.includes(x)))
  await login.click();let href
  for(let j=0;j<90&&!href;j++){await p.waitForTimeout(120);href=await a.evaluate(()=>globalThis.handoff)}
  const url=new URL(href);assert.equal(url.searchParams.get('client_id'),'weyai-im-desktop')
  const ready=p.waitForResponse(r=>r.url().endsWith('/api/auth/me'))
  process.stdout.write(JSON.stringify(Object.fromEntries(url.searchParams))+'\n')
  const identity=await (await ready).json();assert.equal(identity.user.name,i===1?'Second':'QA')
  const group=p.locator('aside').getByText('IM QA',{exact:true}).first();await group.click()
  const input=p.locator('.rich-input[contenteditable=true]').first();await input.waitFor()
  const text=(await input.innerText()).trim();assert.equal(text,i===2?marks[0]:'')
  assert(!(await p.locator('body').innerText()).includes(marks[i===1?0:1]))
  if(i<2){await input.fill(marks[i]);await p.waitForFunction(x=>Object.values(localStorage).some(s=>s.includes(x)),marks[i])}
  console.error('restart PASS',i,info[2],text.length,'same profile')
  if(i===1){await p.getByText('我的',{exact:true}).first().click();await p.getByText('退出登录').click();await login.waitFor()}
 }finally{
  const child=a.process(),closed=new Promise(resolve=>child.once('exit',resolve))
  await a.evaluate(({app})=>{setImmediate(()=>app.quit())});assert.equal(await closed,0)
 }
}
async function main(){for(let i=0;i<3;i++)await cycle(i)}
main().then(()=>process.exit(0)).catch(e=>{console.error('restart FAIL',e.name,e.message.split('\n')[0].slice(0,110),e.stack.split('\n').find(x=>x.includes('restart20.cjs')));process.exit(1)})
