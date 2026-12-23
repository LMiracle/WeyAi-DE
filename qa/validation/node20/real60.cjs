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
  const card=page.locator('#employees article[data-id="'+input.id+'"]');await card.waitFor()
  if(['completed','recovered','rejected','copying'].includes(input.action)){
   const text={completed:/迁移完成/,recovered:/目标授权验证失败.*已恢复源员工/,rejected:/未暂停源员工/,copying:/正在复制/}[input.action]
   await card.getByText(text).waitFor()
   assert((await card.innerText()).includes(input.target))
   console.log('{}');return
  }
  if(input.action==='external'){
   const button=name=>card.getByRole('button',{name,exact:true})
   const select=card.locator('select[aria-label$="迁移目标节点"]')
   await select.selectOption(input.target)
   assert.equal(await button('迁移').count(),0)
   let writes=0;page.on('request',r=>{if(r.url().endsWith('/api/nodeMigrate'))writes++})
   const [pre]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/migrationPreflight')),button('迁移预检').click()])
   const checked=await pre.json();assert.equal(checked.canMove,true);assert.equal(checked.resealed,true);assert.equal(checked.targetNode,input.target)
   await card.getByText(/停源前将验证目标授权/).waitFor()
   let prompt='';page.once('dialog',async dialog=>{prompt=dialog.message();await dialog.dismiss()})
   await button('迁移').click();assert(prompt.includes(input.target)&&prompt.includes(checked.sourceNode)&&prompt.includes('暂停'));assert.equal(writes,0)
   page.once('dialog',dialog=>dialog.accept())
   const [resp]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/nodeMigrate')),button('迁移').click()])
   const body=resp.request().postDataJSON(),result=await resp.json()
   assert.equal(writes,1);assert.equal(body.tenantId,input.tenant);assert.equal(body.targetNode,input.target);assert.equal(body.id,input.id)
   assert.equal(result.stage,'preparing');await card.getByText(/目标节点正在准备/).waitFor()
   console.log(JSON.stringify({...result,requestId:body.requestId}));return
  }
  if(['up','down'].includes(input.action)){
   await card.getByText(input.action==='up'?/服务端已接收 3 个分片/:/服务端已发送至第 3 \/ [0-9]+ 个分片/).waitFor()
   await card.getByText(input.action==='up'?/源节点上传超时/:/目标节点下载或验卷超时/).waitFor()
   console.log('{}');return
  }
  const [label,op]={grant:['迁移预检','migrationPreflight'],preflight:['迁移预检','migrationPreflight'],move:['迁移','nodeMigrate'],abort:['取消迁移','nodeAbortMigration']}[input.action]
  if(input.action!=='abort')await card.locator('select[aria-label$="迁移目标节点"]').selectOption(input.target)
  page.on('dialog',d=>d.accept())
  const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/'+op)),card.getByRole('button',{name:label,exact:true}).click()])
  const body=res.request().postDataJSON(),result=await res.json();assert.equal(res.status(),200,result.error)
  assert.equal(body.tenantId,input.tenant);assert.equal(body.id,input.id)
  if(input.action==='grant'){await card.getByText(/授权重封装预检通过/).waitFor();assert.equal(await card.getByRole('button',{name:'迁移',exact:true}).count(),0)}
  if(input.action==='preflight')await card.getByText(/控制端预检通过/).waitFor()
  if(input.action==='move')result.requestId=body.requestId
  console.log(JSON.stringify(result))
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1})