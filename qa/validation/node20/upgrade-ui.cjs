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
  const [label,route]=({check:['升级预检','checkUpgrade'],pause:['暂停','pause'],snapshot:['创建升级快照','snapshotUpgrade'],apply:['确认换版','applyUpgrade'],resume:['恢复','resume']})[input.step]
  if(input.step==='check')await card.getByLabel('目标版本').selectOption('rc3')
  if(input.step==='resume')await card.getByText(/换版成功/).waitFor()
  page.on('dialog',d=>d.accept())
  const [response]=await Promise.all([page.waitForResponse(r=>r.url()===input.url+'/api/'+route),button(label).click()])
  const body=response.request().postDataJSON();assert.equal(body.id,input.id);assert.equal(body.tenantId,input.tenant)
  const result=await response.json();assert.equal(response.status(),200,result.error)
  console.log(JSON.stringify(result))
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1})