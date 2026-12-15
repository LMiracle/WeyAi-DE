// Same unmodified endpoints and upstream integration bootstrap as the T02 mount.
import express from 'express'
import {fork} from 'node:child_process'
import {writeSync} from 'node:fs'
import {api} from './server/src/api/router.js'
import {runtimeRouter} from './server/src/agents/runtime/server.js'
import {createSession} from './server/src/auth.js'
import {pool} from './server/src/db/pool.js'
import {backfillStarterAgents} from './server/src/onboardCompany.js'
import {ensureSchemaOnce,seedCompanyWithAgent,seedUserMembership} from './server/src/__integration__/_helpers.js'
import {startScheduler} from './server/src/agents/scheduler.js'
import {startRealtimeOutboxWorker} from './server/src/realtime-outbox.js'
try {
  await ensureSchemaOnce()
  await seedCompanyWithAgent({companyId:'A',agentId:'A-sales',agentEmail:'sales@test.invalid'})
  await seedCompanyWithAgent({companyId:'A',agentId:'A-finance',agentEmail:'finance@test.invalid'})
  const ids=['test-owner','A-requester','A-manager']
  for(const id of ids) await seedUserMembership(id,'A',{displayName:id,email:`${id}@test.invalid`})
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='A' AND user_id=ANY($1::text[])",[ids.slice(1)])
  await backfillStarterAgents()
  const sessions=await Promise.all(ids.map(id=>createSession(id,{})))
  const app=express(); app.use('/api',api)
  // IM-side observation only. The slot tag labels a test connection; native auth is unchanged.
  const connections: {slot:string,event:string,at:number}[]=[]
  app.use('/runtime/wake-stream',(req,res,next)=>{
    const slot=req.header('x-handoff-witness')
    if(slot && ['old','next','last','peer'].includes(slot)){
      const mark=(event:string)=>connections.push({slot,event,at:Date.now()})
      mark('open'); res.once('close',()=>mark('close'))
    }
    next()
  })
  app.use('/runtime',runtimeRouter)
  startRealtimeOutboxWorker(); startScheduler()
  const server=app.listen(0,'127.0.0.1',()=>{
    const a=server.address(); if(!a || typeof a==='string') process.exit(2)
    const human=fork(new URL('./human.mjs',import.meta.url),[],{execArgv:[],env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8',HOME:process.env.HOME},stdio:['inherit','ignore','ignore',3,'ipc']})
    human.on('error',()=>process.exit(2)); human.on('exit',async n=>{
      if(n!==0) process.exit(n??2)
      const until=performance.now()+3000
      while(connections.filter(x=>x.event==='close').length<4 && performance.now()<until) await new Promise(r=>setTimeout(r,20))
      writeSync(3,JSON.stringify({event:'transport',connections})+'\n');process.exit(0)
    })
    human.send({url:`http://127.0.0.1:${a.port}`,nonce:process.argv[2],sessions:sessions.map(s=>s.token)})
  })
} catch {writeSync(3,'@host_setup_failed\n');process.exit(2)}
