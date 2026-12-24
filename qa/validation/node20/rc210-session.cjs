const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright')
const fs=require('node:fs'),crypto=require('node:crypto'),assert=require('node:assert/strict')
const reader=require('node:readline').createInterface({input:process.stdin})
const lines=reader[Symbol.asyncIterator]()
;(async()=>{
 const input=JSON.parse((await lines.next()).value)
const cert=new crypto.X509Certificate(input.ca)
const pin=crypto.createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64')

 const browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking']})
 const context=await browser.newContext()
 try{
 const page=await context.newPage();page.setDefaultTimeout(15000)
 await page.goto(input.url);await page.fill('[name=username]','admin');await page.fill('#auth [name=password]',input.password)
 await page.locator('#auth button').click();await page.locator('#tenantPicker').selectOption(input.tenant)
 const row=page.locator(`article[data-id="${input.employee}"]`)
 const output=row.locator('[data-repo-runtime]');await output.waitFor()
 const seen=new Set()
 for(const expected of ['loaded','active','loaded','active']){
  const cmd=await lines.next();assert(!cmd.done);assert.equal(cmd.value,expected)
  await page.reload();await output.waitFor();assert.equal(await output.getAttribute('data-repo-runtime'),'unknown')
  const match=r=>r.url().endsWith('/repositoryProbe')&&r.request().method()==='POST'&&r.request().postDataJSON().id===input.employee
  const [start,end]=await Promise.all([
   page.waitForResponse(r=>match(r)&&!r.request().postDataJSON().taskId),
   page.waitForResponse(async r=>match(r)&&!!r.request().postDataJSON().taskId&&(await r.json()).status!=='pending',{timeout:42000}),
   row.getByRole('button',{name:'核对运行状态',exact:true}).click()
  ])
  const first=await start.json(),last=await end.json();assert.equal(first.status,'pending');assert(!seen.has(first.taskId));seen.add(first.taskId)
  assert.equal(last.taskId,first.taskId);assert.equal(last.status,expected)
  await row.locator(`[data-repo-runtime="${expected}"]`).waitFor();console.log(expected,first.taskId,await output.innerText())
 }
 }finally{
  reader.close();process.stdin.destroy()
  try{await context.close()}finally{await browser.close()}
  console.error('Chrome observer closed')
 }
})().catch(e=>{console.error(e.name,e.message.split('\n')[0].slice(0,100));process.exitCode=1})
