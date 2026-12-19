// Exercise one packaged desktop on two pinned temporary HTTPS member endpoints.
const {_electron}=require('../../../../monkey-ai/web/node_modules/playwright')
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),https=require('node:https'),assert=require('node:assert/strict'),{execFileSync}=require('node:child_process')
const base=path.resolve('dist/beta2'),tmp=fs.mkdtempSync(path.join(base,'origin-')),data=path.join(tmp,'profile'),sign=fs.readFileSync('.de16/profile-qa/key'),servers=[],events=[]
let app
function profile(origin,name){const body=JSON.stringify({version:1,origin,name,expires:Date.now()+60*60*1000});return JSON.stringify({body,signature:crypto.sign(null,Buffer.from(body),sign).toString('base64')})}
function certificate(id){const key=path.join(tmp,id+'.key'),cert=path.join(tmp,id+'.crt');execFileSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',key,'-out',cert],{stdio:'ignore',env:{...process.env,MSYS_NO_PATHCONV:'1'}});return {cert:fs.readFileSync(cert),key:fs.readFileSync(key)}}
async function serve(name,tls){const s=https.createServer(tls,(req,res)=>{events.push([name,req.url,!!req.headers.authorization]);res.setHeader('content-type','application/json');if(req.url==='/health')return res.end('{"ok":true}');res.statusCode=401;res.end('{"error":"DENIED"}')});servers.push(s);await new Promise(r=>s.listen(0,'127.0.0.1',r));return 'https://127.0.0.1:'+s.address().port}
async function launch(pin){app=await _electron.launch({executablePath:path.join(base,'verified/win-unpacked/WeyAi IM.exe'),args:['--user-data-dir='+data,'--ignore-certificate-errors-spki-list='+pin,'--no-proxy-server','--disable-background-networking'],env:{...process.env,APPDATA:tmp,LOCALAPPDATA:tmp},timeout:35000});const p=await app.firstWindow();p.setDefaultTimeout(10500);assert.deepEqual(await app.evaluate(({app})=>[app.isPackaged,app.getVersion(),app.getPath('userData')]),[true,'2.0.0-beta.2',data]);return p}
;(async()=>{
 const tls=certificate('one'),pin=crypto.createHash('sha256').update(new crypto.X509Certificate(tls.cert).publicKey.export({type:'spki',format:'der'})).digest('base64')
 const a=await serve('A',tls),b=await serve('B',tls),bad=await serve('bad',certificate('untrusted'))
 const issued=process.argv.includes('--admin')?JSON.parse(execFileSync(process.execPath,['qa/validation/im-client/profile-admin.cjs'],{input:JSON.stringify({Alpha:a,Beta:b}),encoding:'utf8',timeout:90000})):null
 if(issued)console.log('PASS Chrome downloaded two DE-Server profiles')
 let p=await launch(pin);const pick=async raw=>{const f=p.waitForEvent('filechooser');await p.locator('label').filter({hasText:'企业配置'}).first().click();await (await f).setFiles({name:'enterprise.json',mimeType:'application/json',buffer:Buffer.from(raw)})}
 await p.getByText('导入企业配置',{exact:true}).waitFor();assert.equal(await p.getByText('使用 WeyToken 登录').count(),0)
 await pick(profile(a,'Alpha').replace('Alpha','Other'));await p.getByText(/签名无效/).waitFor();assert.equal(events.length,0)
 await pick(profile(bad,'Bad'));await p.getByText(/证书/).waitFor();assert.equal(events.length,0)
 await pick(issued?.Alpha||profile(a,'Alpha'));await p.getByText('Alpha · '+a,{exact:true}).waitFor()
 async function verify(name,origin,other){const csp=await p.locator('meta[http-equiv=Content-Security-Policy]').getAttribute('content');assert(csp.includes(origin)&&csp.includes(origin.replace('https','wss'))&&!csp.includes(other));await p.getByRole('button',{name:'使用 WeyToken 登录'}).click();await p.getByText(/授权已拒绝/).waitFor();assert.deepEqual(events.at(-1),[name,'/sso/start',false]);console.log('PASS',name,'profile, CSP and actual broker target')}
 await verify('A',a,b);await pick(issued?.Beta||profile(b,'Beta'));await p.getByText('Beta · '+b,{exact:true}).waitFor();await verify('B',b,a);await app.close();app=null;p=await launch(pin);await p.getByText('Beta · '+b,{exact:true}).waitFor();assert(events.every(x=>!x[2]));console.log('PASS cold restart, tamper and wrong CA refusal')
})().catch(e=>{console.error(e.message.slice(0,460),events);process.exitCode=1}).finally(async()=>{if(app)await app.close();for(const s of servers){s.closeAllConnections();s.close()}fs.rmSync(tmp,{recursive:true,force:true})})
