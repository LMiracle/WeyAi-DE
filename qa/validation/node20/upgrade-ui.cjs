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
  const {owner,name,role,modelName,nodeId}=input.args
  const card=page.locator('#employees article').filter({hasText:name})
  const button=label=>card.getByRole('button',{name:label,exact:true})
  if(['retention','preview'].includes(input.step)){
   const save=input.step==='retention',panel=card.locator('details').filter({has:page.locator('summary').filter({hasText:/^备份保留/})})
   await panel.locator('summary').click()
   if(save){await panel.getByLabel(/保留天数/).fill('7');await panel.getByLabel('最少保留份数').fill('2')}
   else assert.equal(await panel.getByLabel(/保留天数/).inputValue(),'7')
   const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/'+(save?'retentionSave':'retentionPreview'))),button(save?'保存保留策略':'清理预览').click()]);assert.equal(res.status(),200)
   if(save)await panel.locator('summary').filter({hasText:'7 天'}).waitFor();else await panel.getByText(/共 2 份，符合清理条件 0 份，未删除/).waitFor()
   console.log(JSON.stringify(await res.json()));return
  }
  if(['schedule','disable'].includes(input.step)){
   const enable=input.step==='schedule',plan=card.locator('details').filter({has:page.locator('summary').filter({hasText:/^定时备份 ·/})})
   await plan.locator('summary').click();const cb=plan.getByLabel('启用计划');assert.equal(await cb.isChecked(),!enable)
   if(!enable){await card.locator('small').filter({hasText:/^定时备份 · 已备份/}).waitFor()}
   await cb.setChecked(enable);await plan.getByLabel('备份周期').selectOption('-1')
   if(enable){const time=new Date(Date.now()+8*3600000+85000).toISOString().slice(11,16);await plan.getByLabel('备份时间').fill(time)}
   page.on('dialog',d=>d.accept())
   const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/backupSchedule')),button('保存备份计划').click()])
   const body=r.request().postDataJSON();assert.equal(body.tenantId,input.tenant);assert.equal(body.id,input.id)
   const saved=await r.json();assert.equal(r.status(),200,saved.error);assert.equal(saved.enabled,enable)
   await plan.locator('summary').filter({hasText:enable?'下次':'未开启'}).waitFor();console.log(JSON.stringify(saved));return
  }
  if(['protect','audit','history53'].includes(input.step)){
   await card.locator('summary').filter({hasText:'备份与快照'}).click()
   if(input.step==='history53'){
    await card.getByText(/校验失败：数据损坏/).waitFor();console.log('{}');return
   }
  }
  if(input.step==='revoked53'){await card.getByText(/IM 执行身份已失效/).waitFor();console.log('{}');return}
  if(input.step==='merged'){await card.getByText(/合并卷已核验，未启动/).waitFor();console.log('{}');return}
  if(input.step==='blocked53'){await card.getByText(/禁止接管：当前卷在保护点后已变化/).waitFor();console.log('{}');return}
  if(input.step==='staged'){await card.getByText(/历史卷已核验 · 候选未启动/).waitFor();console.log('{}');return}
  const [label,route]=({inspect53:['核实接管状态','restoreInspect'],rollbackResume:['恢复','resume'],switch:['切换至合并卷','restoreSwitch'],switchResume:['恢复','resume'],merge:['生成合并卷','restoreMerge'],compare:['接管前比对','restoreAudit'],stage:['创建隔离恢复卷','restoreStage'],protect:['恢复预检','restoreProtect'],backup:['立即备份','manualBackup'],audit:['只读校验','snapshotVerify'],verify:['核对原实例','verifySource'],auto:['一键升级','autoUpgrade'],check:['升级预检','checkUpgrade'],pause:['暂停','pause'],snapshot:['创建升级快照','snapshotUpgrade'],apply:['确认换版','applyUpgrade'],resume:['恢复','resume']})[input.step]
  if(['auto','check'].includes(input.step))await card.getByLabel('目标版本').selectOption('rc3')
  if(input.step==='rollbackResume')await card.getByText(/原实例已恢复并保持暂停/).waitFor()
  if(input.step==='switchResume')await card.getByText(/已切换至合并卷/).waitFor()
  if(input.step==='resume')await card.getByText(/换版成功/).waitFor()
  page.on('dialog',d=>d.accept())
  const [response]=await Promise.all([page.waitForResponse(r=>r.url()===input.url+'/api/'+route),(['audit','protect'].includes(input.step)?button(label).first():button(label)).click()])
  const body=response.request().postDataJSON();assert.equal(body.id,input.id);assert.equal(body.tenantId,input.tenant)
  const result=await response.json();assert.equal(response.status(),200,result.error)
  console.log(JSON.stringify(result))
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1})