// Isolated contract test: no backend, no real credentials or saved downloads.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.DE_PLAYWRIGHT || '../../../../monkey-ai/web/node_modules/playwright');
const html = fs.readFileSync(path.resolve(__dirname, '../../../de-server/tenant/admin16.html'));
const origin = 'https://admin.test';
const marker = require('node:crypto').randomUUID();
const tenants = [{id:'a',name:'甲公司'}, {id:'b',name:'乙公司'}];
const report = {hostname:'host-a',os:'Linux',kernel:'6.8',arch:'amd64',ip:'192.0.2.7',dockerVersion:'27.1',dockerStatus:'running',version:'1.2.3',cpuCount:8,cpuPercent:12.5,memoryTotal:8*2**30,memoryAvailable:3*2**30,diskTotal:100*2**30,diskAvailable:20*2**30,uptime:90061};
const nodes = ['online','offline','expired'].map((status,i)=>({tenantId:'a',nodeId:`n${i}`,name:`机房${i}`,status,lastSeen:i===2?null:1735689600,seq:i===2?0:42,report:i===2?null:report}));
async function run(){
  const browser = await chromium.launch({channel:process.env.DE_BROWSER || 'chrome',headless:true});
  try {
    const page = await browser.newPage({serviceWorkers:'block',timezoneId:'Asia/Shanghai'});
    page.setDefaultTimeout(4000);
    let leaked=false, errors=0, downloads=0, hold, fail=false;
    const calls=[];
    page.on('pageerror',()=>errors++);
    page.on('console',m=>{if(m.text().includes(marker))leaked=true});
    page.on('download',()=>downloads++);
    await page.route('**/*',async route=>{
      const req=route.request(), url=new URL(req.url());
      if(url.origin!==origin){errors++;return route.abort()}
      if(url.pathname==='/')return route.fulfill({body:html,contentType:'text/html; charset=utf-8',headers:{'Content-Security-Policy':"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}});
      const op=url.pathname.slice(5), body=req.postDataJSON(), tenantId=body.tenantId;
      const send=json=>route.fulfill({json});
      if(op==='login')return send({session:'fixture'});
      if(op==='state')return send({actor:{role:'platform',tenant:tenantId},tenants,employees:[],departments:[],members:[],localModels:[]});
      if(op==='logout')return send({ok:true});
      if(req.method()!=='POST'||req.headers().authorization!=='Bearer fixture'||!url.pathname.startsWith('/api/'))errors++;
      if((req.url()+req.postData()+JSON.stringify(req.headers())).includes(marker))leaked=true;
      calls.push({op,body});
      if(hold?.op===op){const gate=hold;hold=null;gate.started();await gate.wait}
      if(fail)return route.fulfill({status:400,json:{error:marker}});
      if(op==='nodeList')return send({nodes:tenantId==='a'?nodes:[]});
      if(op==='nodeInvite'){
        nodes.push({tenantId,nodeId:'new',name:body.name,status:'pending',lastSeen:null,seq:0,report:null});
        return send({tenantId,nodeId:'new',token:marker,expiresAt:Math.floor(Date.now()/1000)+600});
      }
      if(op==='nodeRevoke'){nodes.find(n=>n.nodeId===body.nodeId).status='revoked';return send({ok:true})}
      errors++;return route.abort();
    });
    const button=name=>page.getByRole('button',{name,exact:true});
    const panel=page.locator('#nodePanel');
    const wait=text=>panel.getByText(text).first().waitFor();
    const clean=async()=>{
      assert(!await page.evaluate(m=>[document.documentElement.outerHTML,...Array.from(document.querySelectorAll('input'),x=>x.value),JSON.stringify(localStorage),JSON.stringify(sessionStorage),document.cookie].some(x=>x.includes(m)),marker));
      assert(!leaked);assert.equal(errors,0);
    };
    await page.clock.install();await page.goto(origin);
    await page.fill('[name=username]','fixture');await page.fill('#auth [name=password]','fixture');await button('登录').click();
    await page.locator('#tenants .line').filter({hasText:'甲公司'}).getByRole('button',{name:'部署节点'}).click();
    await wait('host-a');assert.deepEqual(calls,[{op:'nodeList',body:{tenantId:'a'}}]);
    for(const value of ['在线','离线','已过期','2025','Linux','amd64','6.8','192.0.2.7','27.1','1.2.3','12.5%','8 GiB','3 GiB','100 GiB','20 GiB','1 天','42'])assert((await panel.innerText()).includes(value),value);
    await page.setViewportSize({width:375,height:800});assert(await panel.evaluate(p=>p.scrollWidth<=p.clientWidth));
    const invite=button('生成并下载邀请文件');
    await page.getByLabel('节点名称').fill(' 新节点 ');
    const [file]=await Promise.all([page.waitForEvent('download'),invite.click()]);
    assert(file.suggestedFilename().endsWith('.json')&&!file.suggestedFilename().includes(marker));
    const data=JSON.parse(fs.readFileSync(await file.path(),'utf8'));await file.delete();
    assert(Object.keys(data).sort().join(',')==='nodeId,tenantId,token'&&data.tenantId==='a'&&data.nodeId==='new'&&data.token===marker);
    await wait('待接入');await wait('有效期');await clean();
    assert.deepEqual(calls[1],{op:'nodeInvite',body:{tenantId:'a',name:'新节点'}});
    const revoke=panel.locator('article').filter({hasText:'新节点'}).getByRole('button',{name:'撤销'});
    page.once('dialog',d=>d.dismiss());await revoke.click();assert(!calls.some(c=>c.op==='nodeRevoke'));
    page.once('dialog',d=>d.accept());await revoke.click();await wait('已撤销');
    assert.deepEqual(calls.filter(c=>c.op==='nodeRevoke'),[{op:'nodeRevoke',body:{tenantId:'a',nodeId:'new'}}]);
    report.hostname='updated';await button('刷新节点').click();await wait('updated');
    const toggle=panel.getByRole('switch');await toggle.check();report.hostname='automatic';
    await page.clock.fastForward(30000);await wait('automatic');await toggle.uncheck();
    const before=calls.length;await page.clock.fastForward(30000);assert.equal(calls.length,before);
    report.hostname='updated';
    fail=true;await page.getByLabel('节点名称').fill('失败测试');await invite.click();await wait('未能确认');await clean();fail=false;
    async function delay(op,trigger){
      let release,started;
      const ready=new Promise(r=>started=r);hold={op,started,wait:new Promise(r=>release=r)};
      const done=page.waitForEvent('requestfinished',req=>req.url().endsWith('/api/'+op));
      await trigger();await Promise.race([ready,done.then(()=>{throw Error('missing barrier')})]);
      return async()=>{release();await done;await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r()))))};
    }
    const delayed=await delay('nodeList',()=>button('刷新节点').click());
    await page.selectOption('#tenantPicker','b');await wait('暂无部署节点');await delayed();
    assert.equal(await panel.locator('article').count(),0);assert.equal(await page.getByLabel('节点名称').inputValue(),'');
    await page.getByLabel('节点名称').fill('迟到的邀请');const late=await delay('nodeInvite',()=>invite.click());
    await page.selectOption('#tenantPicker','a');await wait('updated');await late();await clean();assert.equal(downloads,1);
    await button('退出').click();await button('登录').waitFor();assert(await panel.isHidden());assert.equal(await panel.locator('article').count(),0);await clean();
  } finally {await browser.close()}
  console.log('PASS node admin mock: scoped POST, monitoring, phone, JSON download, revoke/cancel, manual/auto refresh, safe errors, stale list/invite, logout');
}
run().catch(e=>{console.error(e.stack.replaceAll(marker,'[redacted]'));process.exitCode=1});
