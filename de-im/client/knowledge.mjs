// Build only the pinned WeyAi 3 browser components. No Host, device key or Agent code.
import {execFileSync} from 'node:child_process'
import {createRequire} from 'node:module'
import {repo,rev,buildAccount} from './account-build.mjs'
import path from 'node:path'
import fs from 'node:fs'
export async function knowledge(root){
 await buildAccount(root)
 const build=createRequire(path.join(root,'package.json'))('esbuild').build
 const result=await build({bundle:true,write:false,format:'esm',jsx:'automatic',external:['react','react-dom'],stdin:{contents:`export {KnowledgePage} from './client/KnowledgePage.tsx';export {installStyle} from './client/style.ts'`},plugins:[{name:'locked-client',setup(b){
   b.onResolve({filter:/^\./},a=>({namespace:'kb',path:path.posix.join(path.posix.dirname(a.importer),a.path)}))
   b.onLoad({filter:/.*/,namespace:'kb'},a=>{
     if(!/^(client\/\w+\.tsx?|types\.ts)$/.test(a.path))throw Error(a.path)
     let contents=execFileSync('git',['-C',repo,'show',rev+':packages/knowledge/src/'+a.path],{encoding:'utf8'})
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
