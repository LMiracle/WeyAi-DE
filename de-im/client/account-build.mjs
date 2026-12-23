import {createHash} from 'node:crypto'
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
import path from 'node:path'
import fs from 'node:fs'
const lock=JSON.parse(fs.readFileSync(new URL('./client-kit.lock.json',import.meta.url),'utf8'))
const file=process.env.WEYAI_CLIENT_KIT||fileURLToPath(new URL('../../dist/sdk-inbox/client-kit-'+lock.revision+'.json',import.meta.url))
const bytes=fs.readFileSync(file)
if(createHash('sha256').update(bytes).digest('hex')!==lock.sha256)throw Error('CLIENT_KIT_DIGEST')
const kit=JSON.parse(bytes)
if(kit.schema!==1||kit.revision!==lock.revision)throw Error('CLIENT_KIT_VERSION')
export function source(name){
 if(!Object.hasOwn(kit.files,name)||typeof kit.files[name]!=='string')throw Error('CLIENT_KIT_MISSING '+name)
 return kit.files[name]
}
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
    return {loader:'ts',contents:source(a.path)}
   })
 }}]})
}
