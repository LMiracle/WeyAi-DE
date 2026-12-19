// Isolated Chrome contract test. Serve the actual console; intercept every request.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.DE_PLAYWRIGHT || '../../../../monkey-ai/web/node_modules/playwright');
const html = fs.readFileSync(path.resolve(__dirname,'../../../de-server/tenant/admin16.html'));
const origin = 'https://admin.test';
const tenants = [{id:'a',name:'甲公司'},{id:'b',name:'乙公司'}];
async function run(){
  const browser = await chromium.launch({channel:process.env.DE_BROWSER || 'chrome',headless:true});
  try {
    const page=await browser.newPage({serviceWorkers:'block'});
    page.setDefaultTimeout(5000);
    const writes=[],errors=[],reads=[];
    let enabled='true', jobs=[], hold, reject=false;
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.origin!==origin){errors.push(url.origin);return route.abort()}
      if(url.pathname==='/')return route.fulfill({body:html,contentType:'text/html; charset=utf-8',headers:{'Content-Security-Policy':"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}});
      const op=url.pathname.slice(5),body=req.postDataJSON(),{tenantId}=body;
      const send=json=>route.fulfill({json});
      if(op==='login')return send({session:'fixture'});
      if(req.method()!=='POST'||req.headers().authorization!=='Bearer fixture'||url.pathname!=='/api/'+op||url.search)errors.push(op);
      if(op==='state')return send({actor:{role:'platform',tenant:tenantId},tenants,employees:[],departments:[],members:[],localModels:[]});
      if(op==='nodeList')return send({nodes:[],installEnabled:tenantId==='a'?enabled:false});
      if(op==='nodeInstallList'){
        reads.push(body);
        if(hold){const gate=hold;hold=null;await gate}
        return send({jobs});
      }
      if(op==='nodeInstall'||op==='nodeInstallRetry'){
        writes.push({op,body});
        if(reject)return route.fulfill({status:403,json:{error:'private-marker'}});
        jobs=[{id:'job1',name:'机房一',target:'east-01',stage:'queued',updatedAt:1735689600,attempt:writes.length}];
        return send({id:'job1',stage:'queued'});
      }
      errors.push(op);return route.abort();
    });
    await page.clock.install();await page.goto(origin);
    await page.fill('[name=username]','fixture');await page.fill('#auth [name=password]','fixture');
    await page.getByRole('button',{name:'登录'}).click();
    await page.locator('#tenants .line').filter({hasText:'甲公司'}).getByRole('button',{name:'部署节点'}).click();
    await page.getByText('暂无部署节点').waitFor();
    const panel=page.locator('#nodeInstallPanel'), rows=page.locator('#installJobs');
    assert(!await panel.isVisible());assert.deepEqual(reads,[]);
    enabled=true;await page.click('#nodeRefresh');await panel.getByText('暂无安装任务').waitFor();
    const confirm=async(selector,accept)=>{
      const dialog=page.waitForEvent('dialog'),click=page.click(selector);
      const d=await dialog, message=d.message();await (accept?d.accept():d.dismiss());await click;
      for(const part of ['预检、上传并调用已授权的安装器','甲公司','east-01','机房一'])assert(message.includes(part));
    };
    await page.fill('#nodeInvite [name=name]',' 机房一 ');await page.fill('#sshAlias','user@host');
    await page.click('#nodeInstall');await panel.getByText(/请填写有效/).waitFor();
    await page.fill('#sshAlias',' east-01 ');await confirm('#nodeInstall',false);assert.deepEqual(writes,[]);
    await confirm('#nodeInstall',true);await rows.getByText('排队中').waitFor();
    const {requestId}=writes[0].body;assert.match(requestId,/^[a-f0-9]{32}$/);
    assert.deepEqual(writes,[{op:'nodeInstall',body:{tenantId:'a',name:'机房一',target:'east-01',requestId}}]);
    for(const [stage,label] of Object.entries({checking:'预检中',packing:'打包中',uploading:'上传中',staged:'已上传，待安装',installing:'安装中',waiting:'等待节点上线'})){
      jobs[0].stage=stage;await page.clock.fastForward(4000);await rows.getByText(label,{exact:true}).waitFor();
      assert.equal(await rows.locator('button').count(),0);
    }
    jobs=['failed','revoked','unknown'].map((stage,i)=>({...jobs[0],id:`job${i+1}`,stage,error:'private-marker'}));
    await page.clock.fastForward(4000);await rows.getByText('安装失败',{exact:true}).waitFor();
    assert.equal(await rows.locator('button').count(),1);assert.equal(writes.length,1);
    assert(!await panel.evaluate(el=>el.outerHTML.includes('private-marker')));
    await confirm('#installJobs button',false);assert.equal(writes.length,1);
    await confirm('#installJobs button',true);await rows.getByText('排队中').waitFor();
    assert.deepEqual(writes[1],{op:'nodeInstallRetry',body:{tenantId:'a',id:'job1'}});
    jobs[0].stage='online';jobs[0].nodeId='node-007';await page.clock.fastForward(4000);
    await rows.getByText(/node-007/).waitFor();assert.equal(await rows.locator('button').count(),0);
    const count=reads.length;await page.clock.fastForward(8000);assert.equal(reads.length,count);
    reject=true;await confirm('#nodeInstall',true);await panel.getByText(/未能确认/).waitFor();
    assert.notEqual(writes[2].body.requestId,requestId);assert(!await panel.evaluate(el=>el.outerHTML.includes('private-marker')));
    await page.waitForFunction(()=>!document.querySelector('#nodeInstallPanel').disabled);
    let release;hold=new Promise(resolve=>{release=resolve});
    const started=page.waitForRequest('**/api/nodeInstallList');await page.click('#installRefresh');await started;
    await page.selectOption('#tenantPicker','b');await page.getByText('部署节点 · 乙公司').waitFor();
    const finished=page.waitForEvent('requestfinished',r=>r.url().endsWith('/nodeInstallList'));release();await finished;
    await page.clock.fastForward(8000);assert(!await panel.isVisible());assert.equal(await rows.innerText(),'');
    assert.equal(await page.inputValue('#sshAlias'),'');assert.equal(await page.inputValue('#nodeInvite [name=name]'),'');
    for(const read of reads)assert.deepEqual(read,{tenantId:'a'});
    assert.equal(writes.length,3);assert.deepEqual(errors,[]);
    console.log('PASS isolated Chrome: capability, alias, confirmations, scoped payloads, polling, failed-only retry, safe errors, tenant switch');
  } finally {await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
