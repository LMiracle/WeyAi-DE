// Windows + WSL QA. Fresh local TLS server, real browser download, real Linux reporter.
const {chromium}=require('../../../..'+'/monkey-ai/web/node_modules/playwright')
const {execFileSync}=require('node:child_process'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict')
const base=path.resolve(__dirname,'../../..'),dir=fs.mkdtempSync(path.join(base,'.de16/node-ui-')),pw=crypto.randomBytes(24).toString('hex')
function call(program,args,input){try{return execFileSync(program,args,{cwd:base,encoding:'utf8',input,stdio:['pipe','pipe','pipe'],timeout:60000,env:{...process.env,DE_INTERNAL_TOKEN:crypto.randomBytes(32).toString('hex'),DE_BOOTSTRAP_TOKEN:crypto.randomBytes(32).toString('hex')}}).trim()}catch(e){throw Error(program+' failed '+e.status+' '+(program==='wsl.exe'?e.stderr.slice(-160):''))}}
const docker=(...a)=>call('docker',a),linux=(...a)=>call('wsl.exe',['-d','Ubuntu-22.04','--',...a])
const wsl=p=>'/mnt/'+p[0].toLowerCase()+p.slice(2).replaceAll('\\','/')
let cid,browser,state
;(async()=>{
 call('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',dir+'/key.pem','-out',dir+'/ca.pem'])
 const cert=new crypto.X509Certificate(fs.readFileSync(dir+'/ca.pem'))
 const pin=crypto.createHash('sha256').update(cert.publicKey.export({type:'spki',format:'der'})).digest('base64')
 cid=docker('run','-d','--pull','never','-p','127.0.0.1::8080','-v','/data','-v',dir+':/qa:ro','-e','DE_BOOTSTRAP_TOKEN','-e','DE_INTERNAL_TOKEN','-e','DE_IM_URL=http://127.0.0.1:1','-e','DE_SLOTS=http://127.0.0.1:2','-e','DE_SERVER_TLS_CERT=/qa/ca.pem','-e','DE_SERVER_TLS_KEY=/qa/key.pem','-e','DE_SERVER_CA=/qa/ca.pem','-e','DE_PROFILE_SIGNER=/data/qa-key','-e','DE_PROFILE_ORIGINS=/data/origins',process.env.DE_PROFILE_QA_IMAGE||'weyai-de16-server:profile20')
 const url='https://'+docker('port',cid,'8080/tcp')
 call('docker',['exec','-i',cid,'python3','-B','login16.py'],pw+'\n')
 browser=await chromium.launch({channel:'chrome',args:['--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking','--disable-breakpad','--disable-crash-reporter','--disable-extensions','--disable-sync']})
 const page=await browser.newPage({acceptDownloads:true});page.setDefaultTimeout(12000)
 const btn=name=>page.getByRole('button',{name,exact:true})
 await page.goto(url);await page.fill('[name=username]','admin');await page.fill('#auth [name=password]',pw);await btn('登录').click()
 call('docker',['exec','-i',cid,'python3','-IB','-c',`import os,sys;os.umask(0o077);os.mkdir('/data/origins');open('/data/qa-key','xb').write(sys.stdin.buffer.read())`],fs.readFileSync(path.join(base,'.de16/profile-qa/key')))
 const profiles={}
 for(const [name,origin] of Object.entries(JSON.parse(fs.readFileSync(0,'utf8')))){
  assert(/^https:\/\/127\.0\.0\.1:\d+$/.test(origin));await page.fill('#createTenant input',name);await btn('添加企业').click()
  const row=page.locator('#tenants .line').filter({hasText:name});await row.getByText('当前企业').waitFor()
  const id=await page.locator('#tenantPicker').inputValue();assert(/^[a-zA-Z0-9_-]+$/.test(id))
  docker('exec',cid,'python3','-IB','-c',`open('/data/origins/${id}.origin','x').write('${origin}')`)
  const download=page.waitForEvent('download');page.once('dialog',dialog=>{assert(dialog.message().includes(origin));return dialog.accept()})
  await row.getByRole('button',{name:'下载客户端配置'}).click();const file=await download;assert.equal(file.suggestedFilename(),'WeyAi-IM-'+id+'.json')
  const raw=fs.readFileSync(await file.path(),'utf8');const info=require('../../../de-im/client/origin.cjs').verifyProfile(raw,crypto.createPublicKey(fs.readFileSync(path.join(base,'.de16/profile-qa/public.pem'))));assert.equal(info.origin,origin);assert.equal(info.name,name);profiles[name]=raw
 }
 console.log(JSON.stringify(profiles))
})().catch(e=>{console.error(e.message.slice(0,310));process.exitCode=1}).finally(async()=>{if(browser){for(const c of browser.contexts())await c.close();await browser.close()}if(cid)docker('rm','-fv',cid);fs.rmSync(dir,{recursive:true})})
