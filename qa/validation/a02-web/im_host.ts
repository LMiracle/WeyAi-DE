// Bootstrap only synthetic identities. The archived overlay attaches the native
// WebSocket and hash-verified static bundle to these unchanged Cumora routers.
import express from 'express'
import {writeSync} from 'node:fs'
import {api} from './server/src/api/router.js'
import {runtimeRouter} from './server/src/agents/runtime/server.js'
import {createSession} from './server/src/auth.js'
import {pool} from './server/src/db/pool.js'
import {ensureSchemaOnce,seedCompanyWithAgent,seedUserMembership} from './server/src/__integration__/_helpers.js'
import {startScheduler} from './server/src/agents/scheduler.js'
import {startRealtimeOutboxWorker} from './server/src/realtime-outbox.js'

const fd = Number(process.argv[2])
try {
  await ensureSchemaOnce()
  await seedCompanyWithAgent({companyId:'A', agentId:'A-sales', agentEmail:'sales@test.invalid'})
  for (const id of ['test-owner', 'A-backup']) {
    await seedUserMembership(id, 'A', {displayName:id, email:`${id}@test.invalid`})
  }
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='A' AND user_id='A-backup'")
  // This synthetic tenant already has its employee. Do not request Cumora's
  // default starter team and onboarding rooms when the first device pairs.
  await pool.query(`UPDATE companies SET starter_seeded_at=now(),
    starter_dms_seeded_at=now(), all_hands_seeded_at=now() WHERE id='A'`)
  const [{token:owner}, {token:member}] = await Promise.all(
    ['test-owner', 'A-backup'].map(id => createSession(id, {})),
  )
  const app=express(); app.use('/api',api); app.use('/runtime',runtimeRouter)
  // Native scheduler and outbox dispatch to the paired employee; there is no
  // local mock reply endpoint or locally scripted employee in this fixture.
  startRealtimeOutboxWorker(); startScheduler()
  const server=app.listen(0,'127.0.0.1',()=>{
    const a=server.address()
    if (!a || typeof a === 'string') process.exit(2)
    writeSync(fd, JSON.stringify({port:a.port, owner, member}) + '\n')
  })
} catch {
  writeSync(fd, 'START_FAILED:im_host\n')
  process.exit(2)
}
