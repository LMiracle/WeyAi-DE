// Called by deploy.py only, offline QA credentials arrive on stdin.
const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright')
const fs=require('node:fs'),crypto=require('node:crypto'),assert=require('node:assert/strict')
const input=JSON.parse(fs.readFileSync(0,'utf8'))
const cert=new crypto.X509Certificate(input.ca)
const pin=crypto.createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking','--disable-extensions','--disable-sync','--disable-breakpad','--disable-crash-reporter']})
 try{
  const page=await browser.newPage();page.setDefaultTimeout(10000)
  await page.goto(input.url);await page.fill('[name=username]','admin');await page.fill('#auth [name=password]',input.password)
  await page.locator('#auth button').click();await page.locator('#tenantPicker').selectOption(input.tenant)
  const box=page.locator('#batch52');await box.waitFor()
  if(input.step==='history'){
   await box.locator('summary').click();await box.getByText(/重试自/).waitFor()
   const results=box.locator('[data-batch-id]:visible')
   assert.equal(await results.count(),2)
   await box.getByLabel('历史批次状态').selectOption('failed');assert.equal(await results.count(),1);assert.match(await results.innerText(),/失败 1\/3/)
   await box.getByLabel('搜索批次').fill('没有这个员工');assert.equal(await results.count(),0)
   await box.getByLabel('搜索批次').fill('同事丙');await box.getByLabel('历史批次状态').selectOption('done')
   assert.equal(await results.count(),1);assert.match(await results.innerText(),/成功 2\/2/)
   console.log('PASS history filters, employee, state, no matches');return
  }
  if(['done','cancelled'].includes(input.step)){
   await box.locator(':scope > b').filter({hasText:input.step==='done'?/已完成.*3\/3/:/已取消.*1\/3/}).waitFor()
   console.log('PASS fresh browser readback',input.step);return
  }
  const start=input.step==='start'
  if(start){
   await box.getByLabel('批量目标版本').selectOption('rc3')
   await box.getByLabel('部署节点',{exact:true}).selectOption({index:1})
   await box.getByLabel('当前版本',{exact:true}).selectOption({index:1})
   assert.equal(await box.locator('input[type=checkbox]').count(),input.ids.length)
   for(const id of input.ids)await box.locator(`input[value="${id}"]`).check()
  }
  page.on('dialog',d=>d.accept())
  const route=input.step==='retry'?'batchRetry':start?'batchUpgrade':'batchControl',label={retry:'重试未完成员工',cancel:'取消批次',start:'启动批次',pause:'暂停批次',resume:'继续批次'}[input.step]
  const [response]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/'+route)),box.getByRole('button',{name:label,exact:true}).click()])
  const body=response.request().postDataJSON();assert.equal(body.tenantId,input.tenant)
  if(start)assert.deepEqual(body.ids,input.ids);else if(input.step==='retry')assert.ok(body.parent);else assert.equal(body.action,input.step)
  assert.equal(response.status(),200,(await response.json()).error)
  await box.locator(':scope > b').filter({hasText:{retry:/执行中.*0\/2/,cancel:/取消中/,start:/执行中.*0\/3/,pause:/已暂停派发/,resume:/已停止.*1\/3/}[input.step]}).waitFor()
  if(input.step==='resume'){
   await page.reload();await box.getByText(/已停止.*1\/3/).waitFor()
   await box.getByText(/同事丙.*未执行/).waitFor()
  }
  console.log('PASS Chrome',label)
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1})