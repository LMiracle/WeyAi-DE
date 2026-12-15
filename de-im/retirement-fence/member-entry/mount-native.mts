// Stage at the reviewed Cumora application root with listener.mjs. Not an upstream bootstrap.
import express from 'express'
import {readFile} from 'node:fs/promises'
import {createHash} from 'node:crypto'
import {join} from 'node:path'
import {openMemberSocket} from './listener.mjs'
const pinned={
  'server/src/api/router.ts':'3061385d5af85a71cca4f97a61dc3e45dcbff39be4f5863b70221c540d0051f6',
  'server/src/auth.ts':'8d0250b97c622e29ac0ed9e6dec8784ed8cb6bec483c6148276b40c9cf106dd6',
  'server/src/db/pool.ts':'6fc77b9f64d057366de7c6fb8303ef30d1edbca332cfbba2a7e2b73bc0cdff38'}
export async function mountNativeMember(directory:string,enrollment:object){
  for(const [file,sha] of Object.entries(pinned)){
    if(createHash('sha256').update(await readFile(join(import.meta.dirname,file))).digest('hex')!==sha)throw Error('NATIVE_PIN_DRIFT')
  }
  // Native auth, room membership checks and history handlers remain authoritative.
  // The caller provides the isolated read-only DB and egress boundary; do not call
  // this in the normal app process, or use a token pin as a substitute for authorization.
  const {api}=await import('./server/src/api/router.js')
  const app=express();app.disable('x-powered-by');app.use('/api',api)
  return openMemberSocket({directory,enrollment,nativeHandler:app})
}
