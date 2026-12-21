// Isolated Chrome contract test. All requests intercepted, no live service.
const assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path');
const {chromium}=require(process.env.DE_PLAYWRIGHT || '../../../../monkey-ai/web/node_modules/playwright');
const html=fs.readFileSync(path.resolve(__dirname,'../../../de-server/tenant/admin16.html'));
const origin='https://session.test';
async function run(){
 const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']});
 try{
  const page=await browser.newPage({serviceWorkers:'block'});
  page.setDefaultTimeout(4000);
  let expired=false,logins=0,loads=0;
  const base=origin+'/admin/';
  await page.route('**/*',async route=>{
   const r=route.request();if(r.url()===base){loads++;return route.fulfill({body:html,contentType:'text/html; charset=utf-8'})}
   if(!r.url().startsWith(base+'api/'))return route.abort();
   const op=r.url().split('/').pop();
   if(op==='login'){logins++;expired=false;return route.fulfill({json:{session:'session-fixture'}})}
   if(expired||r.headers().authorization!=='Bearer session-fixture')return route.fulfill({status:403,json:{error:'SESSION_EXPIRED'}});
   const tenant=r.postDataJSON().tenantId;
   if(op==='state')return route.fulfill({json:{actor:{role:'platform',tenant},tenants:[{id:'a',name:'甲企业'}],members:[],departments:[],employees:[],localModels:['qwen3:4b'],deploymentNodes:[]}});
   return route.fulfill({json:{ok:true}})
  });
  const login=async()=>{await page.fill('[name=username]','admin');await page.fill('#auth [name=password]','private-fixture');await page.locator('#auth button').click();await page.locator('#workspace').waitFor()};
  const cleared=async()=>{await page.locator('#login').waitFor();assert.equal(await page.evaluate(()=>JSON.stringify(sessionStorage).includes('session-fixture')),false)};
  await page.goto(base);await login();await page.selectOption('#tenantPicker','a');await page.waitForFunction(()=>!document.querySelector('#tenantPicker').disabled);
  await page.reload();await page.locator('#workspace').waitFor();assert.equal(await page.inputValue('#tenantPicker'),'a');assert.equal(logins,1);
  assert(await page.evaluate(()=>!JSON.stringify(sessionStorage).includes('private-fixture')&&!JSON.stringify(localStorage).includes('session-fixture')));
  console.log('PASS refresh without login, tenant restored, no password stored');
  await page.click('#out');await cleared();await page.reload();await cleared();await login();
  await page.click('#change');await page.fill('[name=current]','private-fixture');await page.fill('#passwordForm [name=password]','new-password-test');await page.fill('#repeat','new-password-test');await page.click('#passwordForm button[type=submit]');await cleared();
  await login();expired=true;const before=loads;await page.reload();await page.waitForTimeout(800);await cleared();assert(loads<=before+2);console.log('PASS logout, password change and expiration without reload loop');
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e.message);process.exitCode=1})
