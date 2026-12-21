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
  let policy={rules:null,revision:0,groups:[{id:'g',name:'项目组'}]};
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
   if(url.pathname==='/api/serviceScope'){
    assert.equal(tenant,'a');assert.equal(body.id,'same');if(body.rules){assert.equal(body.revision,policy.revision);policy={...policy,rules:body.rules,revision:policy.revision+1}}
    return route.fulfill({json:policy})
   }
   if(url.pathname==='/api/state'){
    const json={actor:{role:'platform',tenant},tenants,members:[{id:'u',name:'同事乙',active:true,department:'d'}],departments:[{id:'d',name:'产品研发部',active:true}],localModels:['qwen3:4b'],migrationEnabled:enabled,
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
  await picker.selectOption('a');await card.getByText('甲员工',{exact:false}).waitFor();
  const btn=card.getByRole('button',{name:'服务对象',exact:true});await btn.click();const dialog=page.locator('#scopeDialog');await dialog.waitFor();
  assert(await dialog.getByRole('checkbox',{name:'指定岗位'}).isDisabled());
  for(const [k,v] of [['指定部门','产品研发部'],['指定成员','同事乙'],['指定群组','项目组']]){
   await dialog.getByRole('checkbox',{name:k,exact:true}).check();await dialog.getByRole('button',{name:'选择'+k}).click();await dialog.getByRole('checkbox',{name:v,exact:true}).check();
  }
  await dialog.getByRole('button',{name:'保存服务对象'}).click();await dialog.waitFor({state:'hidden'});
  assert.deepEqual(policy.rules,{all:false,departments:['d'],members:['u'],groups:['g']});await btn.click();await dialog.getByRole('button',{name:'移除产品研发部'}).waitFor();
  await dialog.getByRole('checkbox',{name:'全员',exact:true}).check();await dialog.getByRole('button',{name:'保存服务对象'}).click();await dialog.waitFor({state:'hidden'});
  assert.deepEqual(policy.rules,{all:true,departments:[],members:[],groups:[]});assert.deepEqual(errors,[]);console.log('PASS Chrome union, tags, save/reopen, disabled positions and all');
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
