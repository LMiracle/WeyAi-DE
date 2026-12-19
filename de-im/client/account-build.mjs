import {execFileSync} from 'node:child_process'
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
import path from 'node:path'
import fs from 'node:fs'
export const repo=process.env.WEYAI_DSH_SOURCE||fileURLToPath(new URL('../../../WeyAi-Dsh',import.meta.url))
export const rev='13d59f859c7241162e82640a9699374ec190242d'
export async function buildAccount(root){
 const build=createRequire(path.join(root,'package.json'))('esbuild').build
 const dir=path.join(root,'electron')
 fs.mkdirSync(dir,{recursive:true})
 await build({entryPoints:[fileURLToPath(new URL('./account-host.mjs',import.meta.url))],platform:'node',target:'node20',bundle:true,format:'cjs',outfile:path.join(dir,'knowledge.cjs'),plugins:[{name:'weyai-account',setup(b){
   b.onResolve({filter:/^@weyai\/account$/},()=>({path:'account-client/src/index.ts',namespace:'wey'}))
   b.onResolve({filter:/^wey:/},a=>({path:a.path.slice(4),namespace:'wey'}))
   b.onResolve({filter:/^\./,namespace:'wey'},a=>({path:path.posix.join(path.posix.dirname(a.importer),a.path)+(a.path.endsWith('.ts')?'':'.ts'),namespace:'wey'}))
   b.onLoad({filter:/.*/,namespace:'wey'},a=>{
    if(!/^(account(-client)?|knowledge)\/src\/[\w/-]+\.ts$/.test(a.path))throw Error(a.path)
    return {loader:'ts',contents:execFileSync('git',['-C',repo,'show',rev+':packages/'+a.path],{encoding:'utf8'})}
   })
 }}]})
}
