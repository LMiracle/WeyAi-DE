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
  const ids=['test-owner','A-requester','A-peer','A-manager']
  for(const id of ids) await seedUserMembership(id,'A',{displayName:id,email:`${id}@test.invalid`})
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='A' AND user_id=ANY($1::text[])",[ids.slice(1)])
  await seedCompanyWithAgent({companyId:'B',agentId:'B-sales',agentEmail:'sales-b@test.invalid'});
  await seedUserMembership('B-requester','B',{displayName:'发起人',email:'req-b@test.invalid'});
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='B' AND user_id='B-requester'");
  await backfillStarterAgents()
  const sessions=await Promise.all([...ids,'B-requester'].map(id=>createSession(id,{})))
  const app=express(); app.use('/api',api); app.use('/runtime',runtimeRouter)
  startRealtimeOutboxWorker(); startScheduler()
  const server=app.listen(0,'127.0.0.1',()=>{
    const a=server.address(); if(!a || typeof a==='string') process.exit(2)
    const human=fork(new URL('./human.mjs',import.meta.url),[],{execArgv:[],env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8',HOME:process.env.HOME},stdio:['inherit','ignore','ignore',3,'ipc']})
    human.on('error',()=>process.exit(2)); human.on('exit',n=>process.exit(n??2))
    human.send({url:`http://127.0.0.1:${a.port}`,nonce:process.argv[2],sessions:sessions.map(s=>s.token)})
  })
} catch {writeSync(3,'@host_setup_failed\n');process.exit(2)}
