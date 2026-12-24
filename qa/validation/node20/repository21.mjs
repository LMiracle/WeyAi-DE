import {startServer,adminSession,submit,pluginTgz,asUser} from './apps/server/tests/helpers.ts'
import {writeTarGz} from './apps/server/src/archive/tar.ts'
import {readFileSync} from 'node:fs'
import https from 'node:https'
import http from 'node:http'
import assert from 'node:assert/strict'
const server=await startServer();const seed=crypto.randomUUID();server.app.repo.createAdmin(null,'root',seed,'super')
const admin=await adminSession(server.base,'root',seed)
const pack=files=>writeTarGz(Object.entries(files).map(([path,value])=>({path,data:Buffer.from(value)})))
const skill=pack({'weekly-report/SKILL.md':'---\nname: weekly-report\ndescription: Weekly report format\nversion: 1.0.0\n---\nWhen asked about the weekly review, include the phrase REPO-SKILL-LOADED.'})
const plugin=pack({'package/package.json':JSON.stringify({name:'acme-editor',version:'1.0.0',description:'Edit workspace files',dsh:{bundle:{patch:'./cordis.patch.yml'}}}),'package/cordis.patch.yml':"- insert:\n    - id: tool-str-replace-editor\n      name: '@deepseek-ai/dsh-tool-str-replace-editor'\n"})
const secondSkill=pack({'daily-review/SKILL.md':'---\nname: daily-review\ndescription: Weekly report format\nversion: 1.0.0\n---\nWhen asked about the weekly review, include the phrase DAILY-LOADED.'})
const secondPlugin=pack({'package/package.json':JSON.stringify({name:'acme-present',version:'1.0.0',description:'Present files',dsh:{bundle:{patch:'./cordis.patch.yml'}}}),'package/cordis.patch.yml':"- insert:\n    - id: tool-present\n      name: '@deepseek-ai/dsh-tool-present'\n"})
const preset=(name,tools,extra={})=>pack({'package/package.json':JSON.stringify({name,version:'1.0.0',description:'Headless preset',dsh:{bundle:{patch:'./cordis.patch.yml'}}}),'package/cordis.patch.yml':'- insert:\n'+tools.map(id=>`    - id: ${id}\n      name: '@deepseek-ai/dsh-${id}'\n`).join(''),...extra})
const bundles=process.env.COMPOSITE_QA==='1'?[
 ['plugin',preset('office-kit',['tool-str-replace-editor','tool-present'])],
 ['plugin',preset('shell-kit',['tool-bash'])],
 ['plugin',preset('script-kit',['tool-present'],{'package/run.js':'throw Error("not allowed")'})]
]:[]
for (const [kind,payload] of [...bundles,['skill',secondSkill],['plugin',secondPlugin],['plugin',plugin],['skill',skill],['plugin',pluginTgz()]]){
 const r=await submit(server.base,'alice',kind,payload,'&visibility=organization');assert.equal(r.status,200,JSON.stringify(r.body))
 const q=await admin.call('GET','/admin/api/versions?status=pending');const id=q.body.items[0].id
 const result=await admin.call('POST',`/admin/api/versions/${id}/review`,{action:'publish',visibility:'organizations',orgIds:[7],note:'QA'})
 assert.equal(result.body.status,'published',JSON.stringify(result.body))
}
assert.equal((await asUser(server.base,'bob','/api/v1/catalog')).body.total,0)
const proxy=https.createServer({key:readFileSync('/cert/key'),cert:readFileSync('/cert/ca')},(req,res)=>{
 if(!req.url.startsWith('/repository/api/v1/'))return res.writeHead(404).end()
 const u=new URL(server.base+req.url.slice('/repository'.length))
 const headers={Authorization:req.headers.authorization}
 http.get(u,{headers},up=>{res.writeHead(up.statusCode,up.headers);up.pipe(res)})
});proxy.listen(443,'0.0.0.0',()=>console.log('PASS Repository published, enterprise 8 empty'))
process.on('SIGTERM',async()=>{await server.close();process.exit()})
setTimeout(async()=>{await server.close();process.exit()},3600000).unref()
