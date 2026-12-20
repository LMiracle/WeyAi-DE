// Built renderer interaction with isolated identity and intercepted API. No external requests.
const {chromium}=require(process.env.DE_PLAYWRIGHT||'../../../../monkey-ai/web/node_modules/playwright')
const assert=require('node:assert/strict'),path=require('node:path')
const dir=path.resolve(process.argv[2]||'dist/people25b/dist'),origin='http://127.0.0.1:18772'
async function main(){
 const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking','--disable-extensions','--disable-sync','--no-proxy-server']})
 try{
 const page=await browser.newPage();page.setDefaultTimeout(10000)
 const opens=[],errors=[];let loaded=false
 page.on('pageerror',e=>errors.push(e.message))
 await page.addInitScript(()=>{window.deIM={profile:{name:'QA',origin:location.origin},importProfile:async()=>'',start:async()=>({nonce:'testnonce'}),poll:async()=>({session:'qa-session'}),logout:async()=>{}}})
 await page.route('**/*',async r=>{
  const req=r.request(),u=new URL(req.url()),p=u.pathname
  if(u.origin!==origin)return r.abort()
  if(!p.startsWith('/api/'))return r.fulfill({path:path.join(dir,p==='/'?'index.html':p)})
  if(p==='/api/auth/me')return r.fulfill({json:{user:{id:'me',name:'QA'},companies:[{id:'one',name:'QA Company'}],activeCompanyId:'one',readonly:false}})
  if(p==='/api/participants')return r.fulfill({json:['Lin','Zhao'].map((name,i)=>({name,id:'p'+i,kind:'human',initial:name[0],avatarBg:'#156',status:'avail',department:i?'销售部':'技术中心 / 研发部'}))})
  if(p==='/api/conversations/direct'){opens.push(req.postDataJSON());return r.fulfill({json:{id:'d-1'}})}
  if(p==='/api/conversations')return r.fulfill({json:opens.length?[{id:'d-1',title:'Lin',kind:'direct',members:['me','p0'],updatedAt:new Date().toISOString(),unreadCount:0}]:[]})
  if(p==='/api/conversations/d-1/messages')loaded=true
  return r.fulfill({json:p.endsWith('/messages')?[]:{}})
 })
 const click=name=>page.getByRole('button',{name,exact:true}).first().click()
 try{
  await page.goto(origin);await click('使用 WeyToken 登录');await click('通讯录')
  await page.getByText('技术中心 / 研发部',{exact:true}).waitFor()
  await page.getByLabel('搜索同事或部门').fill('研发部');assert.equal(await page.getByText('Zhao',{exact:true}).count(),0)
  await click('发起私聊');await page.locator('button[aria-label="消息"][aria-current="page"]').waitFor();await click('通讯录');await click('查看会话')
  await page.waitForTimeout(400);assert.deepEqual(opens,[{otherId:'p0'}]);assert(loaded);assert.deepEqual(errors,[])
  console.log('PASS Chrome renderer: department filter, first DM, history, reopen without duplicate')
 }catch(e){console.error((await page.locator('body').innerText()).slice(0,320),errors);throw e}
 }finally{for(const c of browser.contexts())await c.close();await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
