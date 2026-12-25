// Build only the pinned WeyAi 3 browser components. No Host, device key or Agent code.
import {createRequire} from 'node:module'
import {source,buildAccount} from './account-build.mjs'
import path from 'node:path'
import fs from 'node:fs'
export async function knowledge(root){
 await buildAccount(root)
 const build=createRequire(path.join(root,'package.json'))('esbuild').build
 const result=await build({bundle:true,write:false,format:'esm',jsx:'automatic',external:['react','react-dom'],stdin:{contents:`export {KnowledgePage} from './client/KnowledgePage.tsx';export {installStyle} from './client/style.ts'`},plugins:[{name:'locked-client',setup(b){
   b.onResolve({filter:/^\./},a=>({namespace:'kb',path:path.posix.join(path.posix.dirname(a.importer),a.path)}))
   b.onLoad({filter:/.*/,namespace:'kb'},a=>{
     if(!/^(client\/\w+\.tsx?|types\.ts)$/.test(a.path))throw Error(a.path)
     if(a.path==='client/EmployeeGrants.tsx')return {contents:fs.readFileSync(new URL('./EmployeeGrants.tsx',import.meta.url),'utf8'),loader:'tsx'}
     let contents=source('knowledge/src/'+a.path)
     if(a.path==='client/dialogs.tsx'){
       const anchor='<p style={{ margin: 0 }}>{fill(t.owner,'
       if(contents.split(anchor).length!==2)throw Error('MembersDialog drift')
       contents=`import {EmployeeGrants} from './EmployeeGrants.tsx'\n`+contents.replace(anchor,
         `{canManage && typeof window.deIM?.knowledge === 'function' && <EmployeeGrants key={id} id={id} />}\n          `+anchor)
     }
     if(a.path==='client/api.ts')contents=contents.replaceAll('await fetch(','await scopedFetch(')
     if(a.path==='client/Documents.tsx')contents=contents.replace('const eligible = canReferenceDocument(row)','const eligible = false')
     return {contents,loader:a.path.endsWith('tsx')?'tsx':'ts'}
   })
 }}]})
 const js=result.outputFiles[0].text
 if(!js.includes('scopedFetch(')||js.includes('await fetch('))throw Error('KB transport drift')
 const out=path.join(root,'src/desktop')
 fs.writeFileSync(path.join(out,'knowledge-ui.js'),`import {scopedFetch} from './knowledge-session'\n`+js)
 for(const name of ['knowledge-ui.d.ts','knowledge-session.ts','Knowledge.tsx'])fs.copyFileSync(new URL(name,import.meta.url),path.join(out,name))
}
