// Isolated Chrome contract test. All requests intercepted, no live service.
const assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path');
const {chromium}=require(process.env.DE_PLAYWRIGHT || '../../../../monkey-ai/web/node_modules/playwright');
const html=fs.readFileSync(path.resolve(__dirname,'../../../de-server/tenant/admin16.html'));
const origin='https://migrate.test';
async function run(){
 const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']});
 try{
  const page=await browser.newPage({serviceWorkers:'block'});
  page.setDefaultTimeout(4000);
  const errors=[],aborts=[],posts=[],tenants=[{id:'a',name:'甲公司'},{id:'b',name:'乙公司'}];
  const worker={id:'same',name:'甲员工',role:'客服',nodeId:'src',status:'running',runtimeStatus:'running',modelName:'qwen3:4b',modelGrant:'granted'};
  const others=[{nodeId:''},{status:'paused'},{runtimeStatus:'unknown'},{taskStage:'pending'},{modelName:'openai/gpt-6.2-sol'},{modelName:'other'}].map((fields,i)=>({...worker,...fields,id:'other'+i,name:'其他'+i}));
  const nodes=[{id:'src',name:'源机房'},{id:'dst',name:'目标机房'},{id:'third',name:'第三机房'}];
  let enabled='true',available=nodes,hold,fail=false;
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.origin===origin&&url.pathname==='/')return route.fulfill({body:html,contentType:'text/html; charset=utf-8',headers:{'Content-Security-Policy':"default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}});
   if(url.origin!==origin||req.method()!=='POST'){errors.push(req.url());return route.abort()}
   if(url.pathname==='/api/login')return route.fulfill({json:{session:'fixture'}});
   if(req.headers().authorization!=='Bearer fixture')errors.push('bad auth');
   const body=req.postDataJSON(),tenant=body.tenantId;
   if(url.pathname==='/api/state'){
    const json={actor:{role:'platform',tenant},tenants,members:[],departments:[],localModels:['qwen3:4b'],migrationEnabled:enabled,
     deploymentNodes:tenant==='a'?available:[{id:'b1',name:'乙节点'},{id:'b2',name:'乙目标'}],
     employees:tenant==='a'?[{...worker},...others]:[{...worker,name:'乙员工',nodeId:'b1',migration:null}]};
    if(hold&&tenant==='a'){const gate=hold;hold=null;gate.started();await gate.wait}
    return route.fulfill({json});
   }
   if(url.pathname==='/api/retryKnowledge'){
    assert.deepEqual(body,{id:'same',tenantId:'a',revision:worker.kbRevision,taskId:'attempt1'});
    worker.kbRetryTask=null;worker.lifecycleError=null;return route.fulfill({json:{status:'pending'}});
   }
   if(url.pathname==='/api/kbPolicy'){
    const remove=worker.kbRevision===1
    assert.deepEqual(body,{id:'same',tenantId:'a',user:remove?'':'AccountQA',revision:worker.kbRevision,libraries:remove?[]:['manual','guide']});
    worker.lifecycleOp='kbPolicy';return route.fulfill({json:{status:'pending'}});
   }
   if(['/api/replaceKey','/api/archiveEmployee'].includes(url.pathname)){
    const rotate=url.pathname==='/api/replaceKey';
    assert.deepEqual(body,{id:'same',tenantId:'a',...(rotate?{revision:0,apiKey:'isolated-qa-value'}:{})});
    worker.lifecycleOp=rotate?'replaceKey':'archiveEmployee';return route.fulfill({json:{status:'pending'}});
   }
   if(['/api/revokeModel','/api/grantModel'].includes(url.pathname)){
    assert.deepEqual(body,{tenantId:'a',id:'same'});
    worker.modelGrant=url.pathname==='/api/revokeModel'?'pending':'granted';
    return route.fulfill({json:{modelGrant:worker.modelGrant}});
   }
   if(url.pathname==='/api/nodeAbortMigration'){
    aborts.push(body);worker.migration.stage='restoring';return route.fulfill({json:{id:'same',migrationId:'m1',stage:'restoring'}});
   }
   if(url.pathname==='/api/applyUpgrade'){
    assert.deepEqual(body,{id:'same',tenantId:'a',snapshot:'snap1'});worker.upgrade={stage:'pending',snapshot:'snap1'};return route.fulfill({json:{stage:'pending'}})
   }
   if(url.pathname==='/api/snapshotUpgrade'){
    assert.deepEqual(body,{id:'same',tenantId:'a',probe:'check1'});
    worker.snapshot={taskId:'snap1',probe:'check1',status:'pending'};return route.fulfill({json:{taskId:'snap1'}})
   }
   if(url.pathname==='/api/checkUpgrade'){
    assert.deepEqual(Object.keys(body).sort(),['id','requestId','tenantId','version']);assert.equal(body.tenantId,'a');assert.equal(body.id,'same');assert.equal(body.version,'rc3');assert.match(body.requestId,/^[0-9a-f]{32}$/);
    worker.upgradeCheck={taskId:'check1',version:'rc3',status:'pending'};return route.fulfill({json:{taskId:'check1'}});
   }
   if(url.pathname==='/api/migrationPreflight'){
    assert.deepEqual(body,{id:'same',targetNode:'third',tenantId:'a'});
    return route.fulfill({json:{sourceNode:'src',targetNode:'third',imageId:'sha256:'+'a'.repeat(64)}});
   }
   if(url.pathname==='/api/nodeMigrate'){
    posts.push(body);
    if(fail)return route.fulfill({status:503,json:{error:'PRIVATE_DETAIL'}});
    worker.migration={migrationId:'m1',sourceNode:'src',targetNode:'third',stage:'pausing'};
    return route.fulfill({json:{id:'same',migrationId:'m1',stage:'pausing'}});
   }
   errors.push(url.pathname);return route.abort();
  });
  await page.clock.install();await page.goto(origin);
  await page.fill('[name=username]','fixture');await page.fill('#auth [name=password]','fixture');await page.locator('#auth button').click();
  const picker=page.locator('#tenantPicker'),card=page.locator('#employees [data-id="same"]');
  const migrate=page.getByRole('button',{name:'迁移',exact:true}),target=card.getByRole('combobox');
  const poll=async()=>{
   const reply=page.waitForResponse(r=>r.url()===origin+'/api/state');
   await page.clock.fastForward(5000);await (await reply).finished();await page.waitForFunction(()=>!checking);
  };
  await picker.selectOption('a');await card.getByText('甲员工',{exact:false}).waitFor();
  assert.equal(await migrate.count(),0);
  const button=name=>card.getByRole('button',{name,exact:true});
  Object.assign(worker,{workerImage:'sha256:'+'a'.repeat(64),upgradeVersions:['rc3'],taskStage:'running'});await poll();
  await button('升级预检').click();await card.getByText(/等待节点预检/).waitFor();assert.equal(await button('升级预检').count(),0);
  worker.upgradeCheck.status='ready';await poll();await card.getByText(/镜像预检通过，尚未升级/).waitFor();
  assert.equal(await button('创建升级快照').count(),0);
  Object.assign(worker,{status:'paused',runtimeStatus:'paused',taskStage:'paused'});await poll();
  page.once('dialog',d=>d.accept());await button('创建升级快照').click();await card.getByText(/正在创建加密冷快照/).waitFor();
  assert.equal(await button('恢复').count(),0);
  worker.snapshot.status='snapshotted';await poll();await card.getByText(/加密快照已校验/).waitFor();
  page.once('dialog',d=>d.accept());await button('确认换版').click();await card.getByText(/等待节点回执/).waitFor();assert.equal(await button('恢复').count(),0);
  worker.upgrade.stage='upgraded';worker.upgradeCheck=null;await poll();await card.getByText(/换版成功/).waitFor();
  worker.upgrade=null;console.log('PASS upgrade confirmation, pending lock and receipt');
  console.log('PASS paused snapshot confirmation, scoped request, resume lock, receipt');
  Object.assign(worker,{snapshot:null,status:'running',runtimeStatus:'running',taskStage:'running',workerImage:null,upgradeVersions:[],upgradeCheck:null});await poll();console.log('PASS scoped image check, pending lock, ready not upgraded');
  await card.getByText(/手动暂停或撤权.*不会补执行/).waitFor();
  await button('撤销模型授权').click();await button('重试撤权').waitFor();
  assert.equal(await button('暂停').count(),0);
  Object.assign(worker,{status:'paused',runtimeStatus:'paused',modelGrant:'revoked'});await poll();
  assert.equal(await button('恢复').count(),0);
  Object.assign(worker,{taskStage:'paused',modelName:'openai/gpt-6.2-sol',keyRevision:0,kbRevision:0,kbLibraries:[]});await poll();
  await card.getByLabel('员工上游用户 ID').fill('AccountQA');await card.getByLabel('授权库 ID，逗号分隔').fill('manual，guide');
  for(const [i,action] of ['保存知识库授权','撤销知识库授权'].entries()){
   page.once('dialog',d=>d.accept());await button(action).click();await card.getByText(/更新知识库授权处理中/).waitFor();
   assert.equal(await button('重新授权模型').count(),0);
   Object.assign(worker,{kbRetryTask:'attempt1',lifecycleError:'KB_DELIVERY_FAILED'});await poll();
   page.once('dialog',d=>d.accept());await button('重试知识库授权').click();await card.getByText(/更新知识库授权处理中/).waitFor();
   assert.equal(await button('重试知识库授权').count(),0);
   Object.assign(worker,{lifecycleOp:null,kbRevision:i+1,kbLibraries:i?[]:['guide','manual']});await poll();
  }
  console.log('PASS knowledge grant/revoke and pending lock');
  await card.locator('input[type=password]').fill('isolated-qa-value');await button('更换专属密钥').click();
  await card.getByText(/更换密钥处理中/).waitFor();assert.equal(await card.locator('input').count(),0);
  Object.assign(worker,{lifecycleOp:null,keyRevision:1});await poll();
  page.once('dialog',d=>d.dismiss());await button('离职归档').click();assert.equal(worker.lifecycleOp,null);
  page.once('dialog',d=>d.accept());await button('离职归档').click();await card.getByText(/离职归档处理中/).waitFor();
  Object.assign(worker,{lifecycleOp:null,status:'retired',runtimeStatus:'retired'});await poll();
  assert.match(await card.innerText(),/原节点工作区已保留/);assert.equal(await card.locator('button').count(),0);
  Object.assign(worker,{status:'paused',runtimeStatus:'paused',modelName:'qwen3:4b',taskStage:'paused'});await poll();
  console.log('PASS employee key replacement and archive confirmation');
  await button('重新授权模型').click();await button('恢复').waitFor();
  Object.assign(worker,{status:'running',runtimeStatus:'running'});await poll();
  console.log('PASS scoped revoke and regrant, no resume while revoked');
  enabled=true;available=nodes.slice(0,1);await poll();assert.equal(await migrate.count(),0);
  available=nodes;await poll();assert.equal(await migrate.count(),1);
  assert.deepEqual(await target.locator('option').evaluateAll(os=>os.map(o=>o.value).filter(Boolean)),['dst','third']);
  await target.selectOption('third');await poll();assert.equal(await target.inputValue(),'third');
  await button('迁移预检').click();await card.getByText(/控制端预检通过.*第三机房.*未暂停员工/).waitFor();
  assert.equal(posts.length,0);await target.selectOption('dst');assert.equal(await card.getByText(/控制端预检通过/).count(),0);
  await target.selectOption('third');console.log('PASS preflight tenant, no pause, changed target clears result');
  let message;
  page.once('dialog',d=>{message=d.message();return d.dismiss()});await migrate.click();
  assert.match(message,/甲员工.*源机房.*第三机房/s);assert.equal(posts.length,0);
  page.once('dialog',d=>d.accept());await migrate.click();await card.getByText(/正在暂停/).waitFor();
  assert.equal(posts.length,1);assert.match(posts[0].requestId,/^[0-9a-f]{32}$/);
  assert.deepEqual(posts[0],{id:'same',tenantId:'a',targetNode:'third',requestId:posts[0].requestId});
  for(const [stage,label] of Object.entries({pausing:'正在暂停',paused:'已暂停',copying:'正在复制',verified:'已校验',switching:'正在切换',activating:'正在激活',failed:'迁移失败',unknown:'迁移状态待确认'})){
   worker.migration={...worker.migration,stage,errorCode:stage==='failed'?'COPY_FAILED':''};await poll();
   assert((await card.innerText()).includes(label),stage);assert.equal(await card.locator('button:enabled').count(),stage==='copying'?1:0);
   if(stage==='failed')assert.match(await card.innerText(),/COPY_FAILED/);
  }
  worker.migration={...worker.migration,stage:'copying',stalled:true,errorCode:'UPLOAD_TIMEOUT',transfer:{phase:'upload',received:3,servedThrough:0,total:null}};await poll();
  assert.match(await card.innerText(),/服务端已接收 3 个分片/);
  assert.match(await card.innerText(),/源节点上传超时/);assert.equal(await card.locator('button:enabled').count(),1);
  worker.migration={...worker.migration,stalled:false,errorCode:''};await poll();
  assert.doesNotMatch(await card.innerText(),/上传超时/);
  const abort=card.getByRole('button',{name:'取消迁移'});
  page.once('dialog',d=>d.dismiss());await abort.click();assert.equal(aborts.length,0);
  page.once('dialog',d=>d.accept());await abort.click();await card.getByText(/正在恢复源节点/).waitFor();
  assert.deepEqual(aborts,[{id:'same',migrationId:'m1',tenantId:'a'}]);
  assert.equal(await card.locator('button:enabled').count(),0);
  worker.nodeId='third';worker.migration={...worker.migration,stage:'complete'};await poll();
  assert.match(await card.innerText(),/迁移完成/);assert(await card.getByRole('button',{name:'暂停'}).isEnabled());
  assert.equal(await target.locator('[value=third]').count(),0);assert.equal(posts.length,1);
  const gate={};gate.wait=new Promise(r=>gate.release=r);const started=new Promise(r=>gate.started=r);hold=gate;
  await page.clock.fastForward(5000);await started;await picker.selectOption('b');await card.getByText(/乙员工/).waitFor();
  gate.release();await page.waitForFunction(()=>!checking);assert.doesNotMatch(await card.innerText(),/甲员工|第三机房|迁移完成/);
  assert.deepEqual(await target.locator('option').evaluateAll(os=>os.map(o=>o.value).filter(Boolean)),['b2']);
  fail=true;await target.selectOption('b2');page.once('dialog',d=>d.accept());await migrate.click();await page.locator('#error').getByText(/待核实/).waitFor();
  await poll();await poll();assert.equal(posts.length,2);assert.equal(posts[1].tenantId,'b');assert.equal(posts[1].targetNode,'b2');assert.notEqual(posts[1].requestId,posts[0].requestId);
  assert.doesNotMatch(await page.locator('body').innerText(),/PRIVATE_DETAIL/);assert.deepEqual(errors,[]);
  console.log('PASS Chrome mock: gating, confirmation/cancel, payload, polling, locks, stale tenant, no replay');
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
