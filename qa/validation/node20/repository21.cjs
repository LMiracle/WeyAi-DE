const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright')
const fs=require('node:fs'),crypto=require('node:crypto'),assert=require('node:assert/strict')
const input=JSON.parse(fs.readFileSync(0,'utf8'))
const cert=new crypto.X509Certificate(input.ca)
const pin=crypto.createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64')
;(async()=>{
 const browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking']})
 try{
 const page=await browser.newPage();page.setDefaultTimeout(15000)
 await page.goto(input.url);await page.fill('[name=username]','admin');await page.fill('#auth [name=password]',input.password)
 await page.locator('#auth button').click();await page.locator('#tenantPicker').selectOption(input.tenant)
 assert(await page.locator('#repoPicker').isHidden())
 await page.click('#repoConnect');await page.locator('#repoHealth').getByText(/授权有效/).waitFor()
 await page.click('#repoCheck');await page.locator('#repoHealth').getByText(/授权有效/).waitFor()
 await page.locator('#repoPicker summary').click();await page.selectOption('#repoKind','skill');await page.click('#repoSearch')
 await page.locator('#repoList > div').filter({hasText:'weekly-report'}).getByRole('button').click();await page.locator('#repoChosen').getByText(/weekly-report/).waitFor()
 await page.locator('#tenantPicker').selectOption(input.other);await page.waitForFunction(()=>document.querySelector('#title').textContent==='Other QA')
 assert.equal(await page.locator('#repoChosen').innerText(),'');await page.locator('#repoPicker summary').click();await page.click('#repoSearch');await page.locator('#repoStatus').getByText('共 0 项').waitFor()
 await page.locator('#tenantPicker').selectOption(input.tenant)
 const form=page.locator('#onboard');await form.locator('[name=name]').fill('RepoQA');await form.locator('[name=role]').fill('QA')
 await form.locator('[name=owner]').selectOption(input.owner);await form.locator('[name=modelName]').selectOption('qwen2.5:1.5b')
 await form.locator('#repoPicker summary').click()
 const choices=input.composite?[['plugin','office-kit'],['skill','weekly-report'],['skill','daily-review']]:[['plugin','acme-editor'],['skill','weekly-report'],['plugin','acme-present'],['skill','daily-review']]
 for(const [kind,name] of choices){
  await page.selectOption('#repoKind',kind)
  const [res]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/repositoryCatalog')),page.click('#repoSearch')]);const result=await res.json();assert.equal(res.status(),200,result.error)
  const [check]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/repositoryPreview')),page.locator('#repoList > div').filter({hasText:name}).getByRole('button').click()]);assert.equal(check.status(),200,(await check.json()).error)
  await page.locator('#repoChosen').getByText(new RegExp(name)).waitFor()
  if(name==='office-kit'){
   await page.locator('#repoStatus').getByText('包含工具：tool-str-replace-editor、tool-present').waitFor()
   for(const [other,code] of [['acme-present','REPO_CONFLICT'],['shell-kit','REPO_FORMAT'],['script-kit','REPO_FORMAT']]){
    const [rejected]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/repositoryPreview')),page.locator('#repoList > div').filter({hasText:other}).getByRole('button').click()])
    assert.equal((await rejected.json()).error,code);assert.equal(await page.locator('#repoChosen > div').count(),1)
   }
  }
 }
 page.on('dialog',d=>d.accept())
 const [r]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/onboard')),form.getByRole('button',{name:'确认入职'}).click()])
 const result=await r.json();assert.equal(r.status(),200,result.error);assert.equal(r.request().postDataJSON().repository.length,choices.length)
 console.log(JSON.stringify(result))
 } finally {await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,260));process.exitCode=1})
