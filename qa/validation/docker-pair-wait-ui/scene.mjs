// Scenario body assembled with the project's existing Windows Chrome CDP transport.
const visible = id => js(`(()=>{const e=document.getElementById(${JSON.stringify(id)});return !!e&&!e.closest('[hidden]')&&e.getClientRects().length>0})()`);
const evidence={views:[]};
async function openEmployee(id){
  const buttons=await js("[...document.querySelectorAll('#roster button')].map(b=>b.textContent)");
  const index=buttons.findIndex(title=>title.includes(' · '+id+'（'));assert(index>=0,'ROSTER');
  await click(`#roster button:nth-child(${index+1})`);
  await wait(`${el('#emp')}.value===${JSON.stringify(id)} && !${el('#delivery')}.hidden`);
}
async function verifyView(phase,id,expected){
  const state=await js(`${el('#deliveryState')}.textContent`);const observed={phase,employee:id,state,install:await visible('deploy'),onboard:await visible('onboard'),can_onboard:!await js(`${el('#onboard')}.disabled`),chat:await visible('imChat')};
  evidence.views.push(observed);
  assert.equal(observed.install,expected.install,'INSTALL_VISIBILITY');assert.equal(observed.onboard,expected.onboard,'ONBOARD_VISIBILITY');assert.equal(observed.can_onboard,expected.onboard,'ONBOARD_ENABLED');assert(!observed.chat,'PREMATURE_CHAT');assert(state.includes(expected.text),'GUIDANCE');
}
try{
 const target=await c('Target.createTarget',{url:'about:blank'});session=(await c('Target.attachToTarget',{targetId:target.targetId,flatten:true})).sessionId;
 evidence.chrome=(await c('Browser.getVersion',{},null)).product;evidence.node=process.version;
 for(const name of ['Page','Runtime','Fetch'])await c(name+'.enable',name==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
 await c('Page.navigate',{url:f.origin+'/#'+f.grant});delete f.grant;await wait("document.querySelectorAll('#roster button').length===2");
 stage='waiting_initial';await openEmployee('waiting');const waitForApproval={install:false,onboard:false,text:'等待运维批准定向配对'};await verifyView(stage,'waiting',waitForApproval);
 stage='prepaired_contrast';await openEmployee('prepaired');await verifyView(stage,'prepaired',{install:true,onboard:false,text:'已授权'});
 stage='waiting_reload';await c('Page.reload',{ignoreCache:true});await wait("document.querySelectorAll('#roster button').length===2");await openEmployee('waiting');await verifyView(stage,'waiting',waitForApproval);
 // Operator permits this frozen revision in the real control store; no target receives a ticket.
 await fs.writeFile(path.join(f.temp,'operator-ready'),'ready',{flag:'wx'});await until(async()=>{try{return (await fs.readFile(path.join(f.temp,'operator-done'),'utf8'))==='allowed'}catch{return false}});
 stage='approved_refresh';await click('#reloadDelivery');await wait(`!${el('#onboard')}.hidden && !${el('#onboard')}.disabled`);
 await verifyView(stage,'waiting',{install:false,onboard:true,text:'本版已授权定向配对'});
 assert.deepEqual(posts,['/api/session']);assert.equal(dialogs,0);assert.equal(denied.length,0);result={status:'PASS'};
}catch(e){result={status:'FAIL',stage,code:e.code==='ERR_ASSERTION'?'ASSERT':String(e.message).slice(0,24)};process.exitCode=2}
finally{
 try{await c('Browser.close',{},null)}catch{}await Promise.race([exit,sleep(2500)]);if(browser.exitCode===null&&browser.signalCode===null){browser.kill();await exit}
 await fs.rm(home,{recursive:true,force:true,maxRetries:5,retryDelay:180});console.log(JSON.stringify({...result,...evidence,business_posts:posts.filter(p=>p!=='/api/session').length,dialogs,foreign:denied.length}));
}
