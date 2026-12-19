// Isolated renderer contract test; no real member data or MaaS requests.
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs')
const dir=path.resolve(process.argv[2]),load=n=>require(path.join(dir,'node_modules',n))
const {chromium}=require(process.env.DE_PLAYWRIGHT||'../../../../monkey-ai/web/node_modules/playwright')
assert(!fs.readFileSync(path.join(dir,'src/desktop/Rail.tsx'),'utf8').includes('暂无已授权的知识库'))
const built=load('esbuild').buildSync({absWorkingDir:dir,bundle:true,write:false,jsx:'automatic',alias:{'@':path.join(dir,'src')},stdin:{resolveDir:dir,loader:'tsx',contents:`import {createRoot} from 'react-dom/client'; import {Knowledge} from './src/desktop/Knowledge';import {useAuth} from './src/stores/auth';useAuth.setState({token:'test-only',activeCompanyId:'t',contextEpoch:1});createRoot(document.body).render(<Knowledge/>)`}})
;(async()=>{const browser=await chromium.launch({channel:'chrome'});try{
const p=await browser.newPage({locale:'zh-CN'});p.setDefaultTimeout(4000);let ready=false,reads=0
p.on('pageerror',e=>console.error(e.message));await p.route('**/*',async r=>{
const req=r.request(),u=new URL(req.url());assert.equal(u.origin,'https://im.test');if(u.pathname==='/')return r.fulfill({contentType:'text/html',body:'<body></body>'})
assert.equal(req.headers().authorization,'Bearer test-only');assert.equal(req.headers()['x-company-id'],'t');assert(u.pathname.startsWith('/weyai/knowledge/'))
if(!ready)return r.fulfill({status:404});if(u.pathname.endsWith('/state'))return r.fulfill({json:{status:'ready',organization:'测试组织',userName:'测试用户',wiki:false}})
const {op}=req.postDataJSON();if(op==='catalog'){reads++;return r.fulfill({json:{ok:true,data:{mine:[],shared:[{library_id:'one',name:'共享工艺资料',actions:[],shared:true}]}}})}
return r.fulfill({json:{ok:false,error:'failed'}})})
await p.goto('https://im.test');await p.addScriptTag({content:built.outputFiles[0].text});await p.getByText(/未接入/).waitFor();ready=true;await p.getByRole('button',{name:'重试'}).click();await p.getByText('共享工艺资料',{exact:true}).first().waitFor();assert(reads>0);console.log('PASS unavailable → retry → scoped catalog',reads)
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1})
