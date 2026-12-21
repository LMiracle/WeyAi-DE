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
  await page.locator('#auth button').click();await page.locator('#workspace').waitFor();assert.equal(await page.getByRole('button',{name:'部署节点',exact:true}).count(),0)
  if(!input.prepared&&!input.check){
   await page.getByRole('button',{name:'添加服务器',exact:true}).click();await page.locator('#nodeRows').getByText('Docker Linux',{exact:true}).waitFor()
   await page.getByLabel('节点名称').fill('全局备用机');const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/nodeInvite')),page.locator('#nodeInvite button').click()]);assert.equal(r.status(),200);assert.deepEqual(r.request().postDataJSON(),{name:'全局备用机'});await page.locator('#nodeRows').getByText('全局备用机',{exact:true}).waitFor()
  }
  await page.locator('#tenantPicker').selectOption(input.tenant)
  const {owner,name,role,modelName,nodeId}=input.args
  const card=page.locator('#employees article').filter({hasText:name})
  if(input.check){
    await card.getByText('运行中',{exact:true}).waitFor();assert.equal(await card.count(),1);assert((await card.innerText()).includes('Docker Linux'))
    console.log(JSON.stringify({ok:true}));return
  }
  if(!input.prepared){
  await page.locator('#placement option').filter({hasText:'尚未分配服务器'}).waitFor({state:'attached'})
  assert.equal(await page.locator('#placement option').filter({hasText:'原有固定席位'}).count(),0)
  page.on('dialog',d=>d.accept())
  const [access]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/nodeAccess')),page.getByRole('button',{name:'授权：企业乙',exact:true}).click()]);assert.equal(access.status(),200)
  if(input.prepare){assert.equal((await access.json()).stage,'pending');await page.getByText(/正在初始化隔离环境/).waitFor();console.log(JSON.stringify({pending:true}));return}
  }else page.on('dialog',d=>d.accept())
  await page.locator('#placement option').filter({hasText:'Docker Linux'}).waitFor({state:'attached'})
  assert.equal(await page.locator('#placement').inputValue(),'')
  for(const [key,val] of Object.entries({name,role}))await page.locator('#onboard [name='+key+']').fill(val)
  for(const [key,val] of Object.entries({owner,modelName}))await page.locator('#onboard [name='+key+']').selectOption(val)
  await page.locator('#onboard [name=apiKey]').fill(input.args.apiKey)
  await page.locator('#onboard [name=dshWorkspace]').check()
  const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/onboard')),page.getByRole('button',{name:'确认入职'}).click()])
  const result=await r.json();assert.equal(r.status(),200,result.error)
  const body=r.request().postDataJSON();assert.equal(body.nodeId,nodeId);assert(body.apiKey===input.args.apiKey);assert(body.requestId)
  await card.getByText('节点正在处理，请等待回执').waitFor();console.log(JSON.stringify({id:result.id}))
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1})