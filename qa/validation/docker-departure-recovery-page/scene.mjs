// Real management page over private loopback; no provider, Docker or IM sends.
const checks=()=>js("[...document.querySelectorAll('#departureChecks li')].map(x=>x.textContent)");
async function openSales(){await wait("document.querySelector('#roster button')?.textContent.includes('sales')");await click('#roster button');await wait("!document.querySelector('#departure').hidden && document.querySelector('#emp').value==='sales'")}
const evidence={views:[]};
try{
 const t=await c('Target.createTarget',{url:'about:blank'});session=(await c('Target.attachToTarget',{targetId:t.targetId,flatten:true})).sessionId;
 evidence.chrome=(await c('Browser.getVersion',{},null)).product;for(const k of ['Page','Runtime','Fetch'])await c(k+'.enable',k==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
 await c('Page.navigate',{url:f.origin+'/#'+f.grant});delete f.grant;await openSales();
 stage='reopen_pending';await c('Page.reload',{ignoreCache:true});await openSales();
 assert(await js("document.querySelector('#retire').hidden && !document.querySelector('#retireCheck').hidden && document.querySelector('#imChat').hidden"));
 evidence.views.push({state:'pending',checks:await checks()});assert(evidence.views[0].checks.every(s=>s.endsWith('未核实')));
 stage='explicit_readback';await click('#retireCheck');await wait("!document.querySelector('#new').disabled && (document.querySelector('#status').classList.contains('error') || document.querySelector('#retireCheck').hidden)");
 evidence.observed_notice=await js("document.querySelector('#status').textContent");assert(await js("document.querySelector('#retireCheck').hidden && document.querySelector('#departureState').textContent.includes('已离职')"));
 stage='refresh_terminal';await c('Page.reload',{ignoreCache:true});await openSales();const final=await checks();assert.equal(final.length,6);assert(final.every(s=>s.endsWith('已核实')));assert(await js("document.querySelector('#retire').hidden && document.querySelector('#retireCheck').hidden && document.querySelector('#imChat').hidden && document.querySelector('#roster button').textContent.includes('已离职')"));evidence.views.push({state:'departed',checks:final});
 assert.deepEqual(posts,['/api/session','/api/tenants/alpha/employees/sales/retire-check']);assert.equal(dialogs,0);assert.equal(denied.length,0);result={status:'PASS'};
}catch(e){result={status:'FAIL',stage,code:e.code==='ERR_ASSERTION'?'ASSERT':String(e.message).slice(0,30)};process.exitCode=2}
finally{try{await c('Browser.close',{},null)}catch{}await Promise.race([exit,sleep(2500)]);if(browser.exitCode===null&&browser.signalCode===null){browser.kill();await exit}await fs.rm(home,{recursive:true,force:true,maxRetries:5,retryDelay:180});console.log(JSON.stringify({...result,...evidence,posts,dialogs,foreign:denied.length}))}
