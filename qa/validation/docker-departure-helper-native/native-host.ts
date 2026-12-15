import express from 'express'
import { chmod, unlink } from 'node:fs/promises'
import { once } from 'node:events'
import { createInterface } from 'node:readline'

// Stdin is a private process pipe, not Docker config, environment or argv.
const lines = createInterface({input:process.stdin, crlfDelay:Infinity})[Symbol.asyncIterator]()
const emit=(data:unknown)=>process.stdout.write('@qa '+JSON.stringify(data)+'\n')
try {
  const config=JSON.parse((await lines.next()).value)
  const mode=process.argv[2]
  if(mode!=='setup' && mode!=='read')throw Error('mode')
  const {env}=await import('./server/src/env.js')
  env.DATABASE_URL=config.database
  env.AGENT_RUNTIME_SECRET=config.runtime
  if(mode==='setup')process.env.DE_EMPLOYEE_TARGETED_PAIR='1'
  const {pool}=await import('./server/src/db/pool.js')
  const {api}=await import('./server/src/api/router.js')
  const {rows:[login]}=await pool.query(`SELECT session_user AS role,
    has_table_privilege(session_user,'participants','delete') AS destructive,
    has_table_privilege(session_user,'sessions','delete') AS session_delete,
    has_table_privilege(session_user,'public.computers','update') AS computer_write,
    has_table_privilege(session_user,(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='de_native' AND c.relname='operation'),'insert') AS operation_write`)
  const app=express()
  app.disable('x-powered-by')
  const wire:{route:string,role:string,status:number,allowed:boolean}[]=[]
  if(mode==='read'){
    if(login.role!=='de_native_read' || login.destructive || login.session_delete || login.computer_write || login.operation_write)throw Error('read login')
    const grants=new Map<string,string>([['/api/computers','manager'],['/api/participants','member'],['/api/conversations','member'],[`/api/conversations/${config.room}/messages?limit=100`,'member']])
    app.use((req,res,next)=>{
      const auth=req.headers.authorization
      const role=auth===`Bearer ${config.manager}`?'manager':auth===`Bearer ${config.member}`?'member':'other'
      const route=req.url==='/api/auth/me'?'principal':grants.has(req.url)?req.url:'outside'
      const granted=(route==='principal' && role!=='other')||grants.get(req.url)===role
      const once=(name:string)=>req.rawHeaders.filter((_,i)=>i%2===0).filter(x=>x.toLowerCase()===name).length===1
      const allowed=req.method==='GET' && granted && req.headers['x-company-id']===config.workspace
        && once('authorization') && once('x-company-id') && !req.headers['content-length'] && !req.headers['transfer-encoding']
        && !req.headers['upgrade'] && !req.headers['expect']
      const label=route==='outside'||route==='principal'?route:route.endsWith('?limit=100')?'history':route.slice(5)
      res.once('finish',()=>wire.push({route:label,role,status:res.statusCode,allowed}))
      if(!allowed){res.sendStatus(405);return}
      next()
    })
  }else{
    if(login.role!=='de_native_app')throw Error('setup login')
    const {runtimeRouter}=await import('./server/src/agents/runtime/server.js');app.use('/runtime',runtimeRouter)
  }
  app.use('/api',api)
  const socket='/work/wire/native.sock'
  const server=mode==='read'?app.listen(18443,'127.0.0.1'):app.listen(socket)
  server.on('upgrade',(_r,s)=>s.destroy());server.on('connect',(_r,s)=>s.destroy())
  server.on('checkContinue',(_r,s)=>{s.writeHead(405);s.end()})
  await once(server,'listening')
  if(mode==='setup')await chmod(socket,0o666)
  emit({ready:true})
  for(let value=await lines.next();!value.done;value=await lines.next()){
    if(value.value==='exit')break
    if(mode!=='read'||value.value!=='wire')throw Error('protocol')
    emit({wire:wire.splice(0)})
  }
  await new Promise<void>((yes,no)=>server.close(err=>err?no(err):yes()))
  if(mode==='setup')await unlink(socket).catch(e=>{if(e.code!=='ENOENT')throw e})
  await pool.end()
  emit({closed:true})
  process.exit(0)
}catch(e){emit({failed:typeof e?.code==='string'&&/^[A-Z0-9_]{1,28}$/.test(e.code)?e.code:'bootstrap'});process.exit(1)}
