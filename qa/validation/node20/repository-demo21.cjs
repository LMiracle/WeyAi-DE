const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright')
const fs=require('node:fs'),crypto=require('node:crypto'),assert=require('node:assert/strict')
const input=JSON.parse(fs.readFileSync(0,'utf8'))
const cert=new crypto.X509Certificate(input.ca)
const pin=crypto.createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:false,args:['--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking']})
 try{
 const page=await browser.newPage();page.setDefaultTimeout(15000)
 await page.goto(input.url);await page.fill('[name=username]','admin');await page.fill('#auth [name=password]',input.password)
 await page.locator('#auth button').click();await page.locator('#tenantPicker').selectOption(input.tenant)
 const row=page.locator('article[data-id="'+input.employee+'"]')
 await row.getByRole('button',{name:'暂停',exact:true}).waitFor({timeout:45000})
 await row.scrollIntoViewIfNeeded();await page.bringToFront()
 console.log('READY',page.url(),await row.locator('small').filter({hasText:'仓库能力 · 版本'}).innerText())
 await Promise.race([page.waitForEvent('close',{timeout:0}),new Promise(resolve=>setTimeout(resolve,2700000).unref())])
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,150));process.exitCode=1})
