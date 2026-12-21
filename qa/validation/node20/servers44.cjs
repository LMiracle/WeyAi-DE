const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright');
const assert=require('node:assert/strict'),crypto=require('node:crypto'),fs=require('node:fs');
(async()=>{
 const {url,ca,token}=JSON.parse(fs.readFileSync(0,'utf8'));
 const pin=crypto.createHash('sha256').update(new crypto.X509Certificate(ca).publicKey.export({type:'spki',format:'der'})).digest('base64');
 const browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server']});
 try{
  const page=await browser.newPage();page.setDefaultTimeout(8000);
  await page.goto(url+'/');await page.evaluate(token=>sessionStorage.setItem('weyai.de.admin./',JSON.stringify({token})),token);
  await page.reload();await page.locator('#serverPage').click();await page.waitForURL(url+'/servers');
  await page.getByText('Linux-01',{exact:true}).waitFor();await page.getByRole('button',{name:'查看详情'}).click();await page.getByText(/node-host-qa/).waitFor();
  await page.getByRole('button',{name:'添加服务器'}).click();const form=page.locator('#form');
  for(const [k,v] of Object.entries({name:'QA',ip:'127.0.0.1',user:'qa',secret:'synthetic-qa',fingerprint:'SHA256:'+'a'.repeat(43)}))await form.locator('[name='+k+']').fill(v);
  await form.getByRole('button',{name:'测试连接'}).click();await page.getByText(/IP 或端口未获授权/).waitFor();assert.equal(await form.locator('[name=secret]').inputValue(),'');
  await form.locator('[name=method]').selectOption('key');await form.locator('[name=keyfile]').setInputFiles({name:'qa.key',mimeType:'text/plain',buffer:Buffer.from('synthetic-qa')});
  page.on('dialog',d=>d.accept());const settled=page.waitForResponse(r=>r.url().endsWith('/serverOverview'));const [response]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/serverDeploy')),form.getByRole('button',{name:'测试并自动部署'}).click()]);assert.equal(response.status(),400);assert.equal((await response.json()).error,'SSH_POLICY_INVALID');await (await settled).finished();
  assert.equal(await page.evaluate(()=>JSON.stringify(sessionStorage).includes('synthetic-qa')),false);console.log('PASS Chrome signed inventory, detail, password and key form, denied target, cleared secrets');
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
