// Two Chrome contexts with real IM and gateways; local PKCE provider and desktop bridge.
const {chromium}=require('../../../../monkey-ai/web/node_modules/playwright')
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),https=require('node:https'),http=require('node:http'),net=require('node:net'),{execFileSync}=require('node:child_process')
const base=path.resolve('dist/people25c'),tag='deprofile-'+crypto.randomBytes(6).toString('hex')
const secret=()=>crypto.randomBytes(32).toString('hex'),env={...process.env,DE_INTERNAL_TOKEN:secret(),DE_IM_SIGNING_KEY:secret(),QA_KEY:secret()}
const endpoints=[],ids=[],sockets=new Set(),seen=new Map(),leaks=[]
function docker(...args){return execFileSync('docker',args,{encoding:'utf8',env,timeout:60000}).trim()}
function start(...args){const id=docker('run','--pull','never','-d','--label','qa.scope='+tag,...args);ids.push(id);return id}
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function until(check,label){for(let i=0;i<100;i++){if(await check())return;await sleep(150)}throw Error('timeout: '+label)}
const web=path.join(base,'dist'),tenant=secret().slice(0,32)
let browser
async function client(name,peer){
 const srv=http.createServer((req,res)=>{
  const file=path.resolve(web,'.'+(req.url==='/'?'/index.html':req.url.split('?')[0]));
  if(!file.startsWith(web+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile())return res.writeHead(404).end()
  res.setHeader('content-type',({'.html':'text/html','.js':'application/javascript','.css':'text/css'})[path.extname(file)]||'application/octet-stream');fs.createReadStream(file).pipe(res)
 });endpoints.push(srv);await new Promise(r=>srv.listen(0,'127.0.0.1',r));const origin='http://127.0.0.1:'+srv.address().port
 const cid=start('--network',tag+'-edge','-p','127.0.0.1::8080','-e','DE_IM_SIGNING_KEY','-e','QA_KEY','-e','QA_TENANT='+name,'-e','QA_PEOPLE=1','-e','DE_IM_NATIVE_ORIGIN='+origin,'-e','DE_IM_CALLBACK_MODE=remote','-v',path.resolve(__dirname,'isolated-exchange.py')+':/fixture.py:ro','--entrypoint','python3','weyai-de16-member:large20','-IB','/fixture.py')
 docker('network','connect',tag,cid);const api='http://'+docker('port',cid,'8080/tcp')
 async function post(op,body){const r=await fetch(api+'/sso/'+op,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});if(!r.ok)throw Error(op+' '+r.status);return r.json()}
 const c=await browser.newContext({acceptDownloads:true});const page=await c.newPage();page.setDefaultTimeout(18000)
 const events=[],errors=[];let hello=0
 page.on('pageerror',e=>errors.push(e.message));page.on('websocket',ws=>ws.on('framereceived',({payload})=>{const x=JSON.parse(payload);if(x.type==='hello')hello++;if(x.type==='message.new')events.push(x.message.id)}))
 await page.exposeFunction('qaStart',async()=>{
  const {url,nonce}=await post('start',{client:'desktop',delivery:'loopback'});const params=new URL(url).searchParams
  const code=crypto.createHmac('sha256',env.QA_KEY).update(name+params.get('code_challenge')).digest('hex')
  await post('complete',{nonce,query:new URLSearchParams({state:params.get('state'),code}).toString()});return {nonce}
 });await page.exposeFunction('qaPoll',nonce=>post('poll',{nonce}))
 await page.addInitScript(api=>{window.deIM={profile:{origin:api,name:'QA'},importProfile:async()=>'',start:()=>window.qaStart(),poll:n=>window.qaPoll(n)}},api)
 await page.goto(origin);const me=page.waitForResponse(r=>r.url()===api+'/api/auth/me'&&r.request().method()==='GET');await page.getByText('使用 WeyToken 登录',{exact:true}).click()
 const identity=await me;assert.equal((await identity.json()).user.id,name);const token=await identity.request().headerValue('authorization');assert(token)
 await until(()=>hello>0,'WS hello')
 async function open(){await page.getByRole('button',{name:'通讯录',exact:true}).click();await page.getByLabel('搜索同事或部门').fill(peer);await page.getByRole('button',{name:/^(发起私聊|查看会话)$/}).click();await page.locator('.rich-input[contenteditable=true]').first().waitFor()}
 async function send(text){const input=page.locator('.rich-input[contenteditable=true]').first();await input.fill(text);const req=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/messages'));await input.press('Enter');const r=await req;assert(r.ok(),'send '+r.status());return (await r.json()).id}
 async function read(route){const r=await fetch(api+'/api/'+route,{headers:{authorization:token,'X-Company-Id':tenant}});assert(r.ok,'history '+r.status);return r.json()}
 return {c,page,events,open,send,read,errors,hello:()=>hello}
}
async function main(){
 assert.equal(docker('context','show'),'desktop-linux');docker('network','create','--internal',tag);docker('network','create',tag+'-edge')
 const im=start('--network',tag,'--network-alias','im','--tmpfs','/state:rw,size=512m','--tmpfs','/run:rw','-e','DE_INTERNAL_TOKEN','-e','DE_IM_SIGNING_KEY','weyai-de16-im:people25')
 await until(()=>docker('inspect','-f','{{.State.Health.Status}}',im)==='healthy','IM')
 const imCall=(route,body)=>JSON.parse(execFileSync('docker',['exec','-i',im,'node','-e',`const packet=JSON.parse(require('fs').readFileSync(0));fetch('http://127.0.0.1:8080/'+packet.route,{method:'POST',headers:{Authorization:'Bearer '+process.env.DE_INTERNAL_TOKEN,'Content-Type':'application/json'},body:JSON.stringify(packet.body)}).then(async r=>{if(!r.ok)throw Error('IM '+r.status);console.log(JSON.stringify(await r.json()))})`],{input:JSON.stringify({route,body}),encoding:'utf8'}))
 imCall('sync',{tenant,name:'PeopleQA',members:['Alpha','Beta'].map((id,i)=>({id,name:id,active:true,department:i?'销售部':'研发部',weySubject:crypto.createHash('sha256').update('wey:PeopleQA:'+id).digest('hex'),weyRevision:'v1'}))})
 browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-background-networking','--disable-extensions','--disable-sync','--no-proxy-server']})
 const [a,b]=await Promise.all([client('Alpha','Beta'),client('Beta','Alpha')]);console.log('PASS isolated PKCE, distinct sessions, WS hello')
 await Promise.all([a.open(),b.open()]);const rooms=async x=>(await x.read('conversations')).filter(r=>r.kind==='direct').map(r=>r.id)
 const direct=await rooms(a);assert.equal(direct.length,1);assert.deepEqual(await rooms(b),direct)
 const first=await a.send('hello-'+tag);await until(()=>b.events.includes(first),'A to B');const second=await b.send('reply-'+tag);await until(()=>a.events.includes(second),'B to A');console.log('PASS concurrent contact click, one DM, both directions on WS')
 const buf=crypto.randomBytes(800000),name='report-'+tag+'.bin',p=a.page
 const chooser=p.waitForEvent('filechooser');await p.locator('input[type=file] + button').first().click();await (await chooser).setFiles({name,buffer:buf,mimeType:'application/octet-stream'})
 await p.getByRole('listitem').filter({hasText:name}).waitFor();const fileId=await a.send('attachment-'+tag);await until(()=>b.events.includes(fileId),'file WS')
 const download=b.page.waitForEvent('download');await b.page.getByRole('button',{name:'下载 · '+name}).first().click();const saved=await download;assert.equal(saved.suggestedFilename(),name);assert(fs.readFileSync(await saved.path()).equals(buf));console.log('PASS binary download exact bytes',buf.length)
 const prev=b.hello();await b.c.setOffline(true);await sleep(1200);const offline=await a.send('offline-'+tag);assert(!b.events.includes(offline));await b.c.setOffline(false);await until(()=>b.hello()>prev,'reconnected WS');await b.page.getByText('offline-'+tag,{exact:true}).first().waitFor()
 const back=await b.send('online-'+tag);await until(()=>a.events.includes(back),'reverse message after reconnect')
 for(const who of [a,b]){const rows=await who.read('conversations/'+direct[0]+'/messages');for(const id of [first,second,fileId,offline,back])assert.equal(rows.filter(x=>x.id===id).length,1);assert.deepEqual(who.errors,[])}
 console.log('PASS offline gap recovered, unique history on both clients')
}
main().catch(e=>{console.error(e.stack.split('\n').slice(0,6).join('\n').replace(/\?[^\s]+/g,'?[redacted]'));process.exitCode=1}).finally(async()=>{if(browser){for(const c of browser.contexts())await c.close();await browser.close()}for(const s of endpoints){s.closeAllConnections();s.close()}for(const id of ids.reverse())docker('rm','-fv',id);for(const n of [tag,tag+'-edge'])docker('network','rm',n)})
