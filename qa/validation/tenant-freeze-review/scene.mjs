try{
 const t=await c('Target.createTarget',{url:'about:blank'});session=(await c('Target.attachToTarget',{targetId:t.targetId,flatten:true})).sessionId;
 for(const n of ['Page','Runtime','Fetch']) await c(n+'.enable',n==='Fetch'?{patterns:[{urlPattern:'*'}]}:{});
 await c('Page.navigate',{url:f.origin+'/#'+f.grant});delete f.grant;
 stage='open';await wait(`${el(ro)}?.textContent.includes('emp')`);await click(ro);await wait(`${el('#version')}.textContent.includes('修订 1')`);
 stage='first_frozen';await wait(`${el('#reviewSummary')}?.textContent.includes('首次冻结')`);
 stage='edit';await pick('#owner','second');await wait(`${el('#reviewSummary')}.textContent.includes('保存草稿后')`);assert.equal(await js(`${el('#reviewList')}.childElementCount`),0);
 await click('#form details summary');await type('#rules','<测试> 新红线：禁止外发');await click('#form button[type=submit]');
 stage='saved_diff';await wait(`${el('#reviewSummary')}.textContent.includes('修订 1 → 修订 2')`);const visible=await js(`${el('#reviewList')}.innerText`);for(const k of ['负责人','owner','second','操作红线','<测试> 新红线：禁止外发'])assert(visible.includes(k),k);assert.equal(await js(`${el('#reviewList')}.children.length`),2);assert(!posts.some(p=>p.endsWith('/freeze')));
 stage='freeze';await click('#freeze');await wait(`${el('#version')}.textContent.includes('已冻结')`);await c('Page.reload',{ignoreCache:true});await wait(`${el(ro)}?.textContent.includes('emp')`);await click(ro);await wait(`${el('#reviewSummary')}.textContent.includes('修订 1 → 修订 2')`);assert.equal(await js(`${el('#reviewList')}.innerText`),visible);
 stage='switch';await pick('#org','beta');await wait(`${el('#scope')}.textContent.includes('other-ws')`);assert(!await js(`${el('#reviewList')}.textContent`));assert.deepEqual(posts,['/api/session','/api/tenants/alpha/employees/emp','/api/tenants/alpha/employees/emp/freeze']);assert.equal(denied.length,0);
 result={status:'PASS',saved_fields:2,read_after_reload:true,scope_cleared:true,posts,nonlocal_requests:denied.length};
}catch(e){result={status:'FAIL',stage,code:e.code==='ERR_ASSERTION'?'ASSERT':String(e.message).slice(0,40)};process.exitCode=2}
finally{try{await c('Browser.close',{},null)}catch{};await Promise.race([exit,sleep(2500)]);if(browser.exitCode===null&&browser.signalCode===null){browser.kill();await exit}await fs.rm(home,{recursive:true,force:true,maxRetries:5,retryDelay:120});console.log(JSON.stringify(result))}
