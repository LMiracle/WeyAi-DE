const path=require('node:path'),fs=require('node:fs'),{spawnSync}=require('node:child_process')
const root=path.resolve('dist/kb-grant-ui'),dir=path.join(root,'src/desktop')
const profile=fs.mkdtempSync(path.join(root,'chrome-'))
for(const key of ['TEMP','TMP','TMPDIR','APPDATA','LOCALAPPDATA','USERPROFILE','HOME'])process.env[key]=profile
const esbuild=require(path.join(root,'node_modules/esbuild'))
const source=fs.readFileSync(path.join(dir,'knowledge-ui.js'),'utf8')
const fixture=`
import {createRoot} from 'react-dom/client'
import {MembersDialog,installStyle} from './dialog.js'
installStyle()
const root=createRoot(document.querySelector('main')), calls=[]
let grants=[],fail=false,release
window.deIM={knowledge:async({route,input})=>{
 if(route.endsWith('/op'))return {ok:true,data:input.op==='permissions'?{owner:{user_name:'Owner'},can_manage:true,grants:[]}:[]}
 if(route!=='/weyai/knowledge/employees'||input.id!=='L')throw Error()
 calls.push(input.method)
 if(fail)return {error:'failed'}
 if(input.method==='PUT')grants=[{employee_id:input.employee_id,name:'Ada',permission:input.permission}]
 if(input.method==='DELETE')grants=[]
 if(window.hold)await new Promise(r=>release=r)
 return {ok:true,data:{employees:[{id:'E',name:'Ada'}],grants:input.method==='GET'?grants:[],can_manage:true}}
}}
const render=(actions,id='L')=>root.render(<MembersDialog key={id} library={{library_id:id,actions}} onClose={()=>{}} onChanged={()=>{}}/>)
const wait=async(fn,label)=>{for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,20))}throw Error(label)}
const button=text=>[...document.querySelectorAll('button')].find(b=>b.textContent===text&&b.offsetWidth&&!b.disabled)
const select=(name,value)=>{const node=document.querySelector('select[aria-label="'+name+'"]');node.value=value;node.dispatchEvent(new Event('change',{bubbles:true}))}
const check=(ok,label)=>{if(!ok)throw Error(label)}
;(async()=>{
 render([]);await wait(()=>document.body.innerText.includes('Owner'),'dialog')
 check(!button('数字员工')&&!calls.length,'unsupported')
 render(['manage_grants']);await wait(()=>button('数字员工'),'entry')
 check(!calls.length,'lazy');button('数字员工').click()
 await wait(()=>document.body.innerText.includes('暂未授权数字员工'),'empty')
 select('选择数字员工','E');await wait(()=>button('添加授权'),'select');button('添加授权').click()
 await wait(()=>button('移除授权'),'add');check(grants[0].permission==='viewer'&&grants[0].employee_id==='E','payload')
 select('Ada 的权限','admin');await wait(()=>calls.length===5&&button('移除授权')&&grants[0].permission==='admin','change')
 button('移除授权').click();await wait(()=>!grants.length&&document.body.innerText.includes('暂未授权数字员工'),'remove')
 check(calls.join()==='GET,PUT,GET,PUT,GET,DELETE,GET','readback')
 fail=true;button('刷新授权').click();await wait(()=>button('重试查询'),'error');fail=false;window.hold=true;button('重试查询').click()
 await wait(()=>release,'pending');render(['manage_grants'],'B');await wait(()=>button('数字员工')&&!button('刷新授权'),'switch');release()
 await new Promise(r=>setTimeout(r,100));check(!document.body.textContent.includes('Ada')&&calls.length===9,'stale')
 document.body.dataset.result='PASS'
})().catch(e=>document.body.dataset.result=e.message)
`
;(async()=>{
 await esbuild.build({stdin:{contents:fixture,resolveDir:dir,loader:'tsx'},jsx:'automatic',bundle:true,outfile:path.join(root,'test.js'),define:{'process.env.NODE_ENV':'"production"'},plugins:[{name:'fixture',setup(b){
 b.onResolve({filter:/dialog\.js$/},()=>({path:path.join(dir,'dialog.js')}))
 b.onLoad({filter:/dialog\.js$/},()=>({contents:source+';export {MembersDialog}',resolveDir:dir}))
 b.onResolve({filter:/^@\//},a=>({path:a.path,namespace:'fixture'}))
 b.onLoad({filter:/.*/,namespace:'fixture'},()=>({contents:'export const useAuth={getState:()=>({token:"fixture",activeCompanyId:"A",contextEpoch:1})},getServerOrigin=()=>{throw Error()}'}))
 }}]})
 const html=path.join(root,'test.html');fs.writeFileSync(html,'<!doctype html><meta charset=utf-8><main class="wkb"></main><script src="test.js"></script>')
 const p=spawnSync(process.env.CHROME||'C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless','--disable-gpu','--disable-background-networking','--disable-breakpad','--disable-crash-reporter','--no-first-run','--no-default-browser-check','--proxy-server=127.0.0.1:1','--user-data-dir='+profile,'--virtual-time-budget=10000','--dump-dom',require('node:url').pathToFileURL(html).href],{timeout:30000,encoding:'utf8'})
 const result=p.stdout?.match(/data-result="([^"]+)"/)?.[1]
 console.log('Chrome MembersDialog:',p.status,result||'not reached');if(p.status!==0||result!=='PASS')process.exitCode=1
})()
