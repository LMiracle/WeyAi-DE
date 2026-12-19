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
  if(input.check){
    await card.getByText('运行中',{exact:true}).waitFor();assert.equal(await card.count(),1);assert((await card.innerText()).includes('Docker Linux'))
    console.log(JSON.stringify({ok:true}));return
  }
  await page.locator('#placement').selectOption(nodeId)
  for(const [key,val] of Object.entries({name,role}))await page.locator('#onboard [name='+key+']').fill(val)
  for(const [key,val] of Object.entries({owner,modelName}))await page.locator('#onboard [name='+key+']').selectOption(val)
  const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/onboard')),page.getByRole('button',{name:'确认入职'}).click()])
  const result=await r.json();assert.equal(r.status(),200,result.error)
  const body=r.request().postDataJSON();assert.equal(body.nodeId,nodeId);assert(!body.apiKey)
  await card.getByText('节点正在处理，请等待回执').waitFor();console.log(JSON.stringify({result,body}))
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1})
