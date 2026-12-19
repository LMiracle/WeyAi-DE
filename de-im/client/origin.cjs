// Trusted IM endpoints. The renderer cannot sign, edit or directly set an origin.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto')
function check(v){if(!v)throw Error('PROFILE_INVALID')}
function verifyProfile(raw,key){
  check(typeof raw==='string'&&Buffer.byteLength(raw)<=8192)
  const {body,signature}=JSON.parse(raw)
  check(typeof body==='string'&&typeof signature==='string'&&key.asymmetricKeyType==='ed25519')
  const bytes=Buffer.from(signature,'base64')
  check(bytes.length===64&&bytes.toString('base64')===signature&&crypto.verify(null,Buffer.from(body),key,bytes))
  const data=JSON.parse(body),{origin,name,expires,version}=data
  check(Object.keys(data).sort().join(',')==='expires,name,origin,version'&&version===1)
  check(typeof name==='string'&&name.trim()===name&&name.length>0&&name.length<=80&&!/\p{C}/u.test(name))
  check(Number.isSafeInteger(expires)&&expires>Date.now())
  check(typeof origin==='string'&&/^https:\/\/[a-z0-9.-]+(?::[1-9][0-9]{0,4})?$/.test(origin))
  const u=new URL(origin)
  check(u.origin===origin&&u.hostname.split('.').every(label=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))&&!/(^|\.)cumora\.ai$/.test(u.hostname))
  return Object.freeze(data)
}
const locationOf=dir=>path.join(dir,'enterprise.signed.json')
function load(dir,key){try{return verifyProfile(fs.readFileSync(locationOf(dir),'utf8'),key)}catch{return null}}
function save(dir,raw,key){
  const profile=verifyProfile(raw,key),dest=locationOf(dir),tmp=dest+'.'+crypto.randomUUID()
  fs.mkdirSync(dir,{recursive:true})
  try{fs.writeFileSync(tmp,raw,{mode:0o600,flag:'wx',flush:true});fs.renameSync(tmp,dest)}finally{fs.rmSync(tmp,{force:true})}
  check(load(dir,key)?.origin===profile.origin);return profile
}
async function probe(origin,send=fetch){
  const r=await send(origin+'/health',{signal:AbortSignal.timeout(8000),credentials:'omit',redirect:'error',cache:'no-store'})
  check(r.status===200&&r.headers.get('content-type')?.startsWith('application/json'))
  let size=0,parts=[]
  for await(const part of r.body){size+=part.length;check(size<=4096);parts.push(Buffer.from(part))}
  check(JSON.parse(Buffer.concat(parts).toString()).ok===true)
}
function setup({app,ipcMain,net},key,clearNotifications){
  const dir=app.getPath('userData');let current=load(dir,key),changing=false
  const trusted=e=>e.senderFrame===e.sender.mainFrame&&e.senderFrame.url==='app://weyai-im/index.html'
  const active=()=>current&&current.expires>Date.now()?current:null
  const origin=()=>{const v=active();if(!v||changing)throw Error('PROFILE_REQUIRED');return v.origin}
  ipcMain.on('de:profile',e=>{e.returnValue=trusted(e)?active():null})
  ipcMain.handle('de:profile-import',async(e,raw)=>{
    if(!trusted(e)||changing||!origin.canChange?.())throw Error('PROFILE_BUSY')
    changing=true
    try{
      const info=verifyProfile(raw,key)
      try{await probe(info.origin,(url,options)=>net.fetch(url,options))}catch{return 'unavailable'}
      if(!trusted(e)||!origin.canChange?.())return 'invalid'
      current=save(dir,raw,key);clearNotifications()
      e.sender.reloadIgnoringCache();return 'saved'
    }catch{return 'invalid'}finally{changing=false}
  })
  return {origin,
    async document(response){
      const base=active()?.origin||'https://unconfigured.invalid'
      const html=(await response.text()).replaceAll('https://profile.invalid',base).replaceAll('wss://profile.invalid',base.replace(/^https:/,'wss:'))
      return new Response(html,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}})
    }}
}
module.exports={verifyProfile,save,load,probe,setup}
