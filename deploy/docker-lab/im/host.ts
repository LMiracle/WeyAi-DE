import express from 'express'
import { randomBytes } from 'node:crypto'
import { chmod, lstat, readFile, rename, unlink, writeFile } from 'node:fs/promises'
import { once } from 'node:events'

const dir = '/state/app'
const socket = '/imwire/im.sock'
const humans = ['test-owner', 'A-backup', 'A-requester']
let stage = 'secrets'

async function getFile(path: string): Promise<string | null> {
  try { return await readFile(path, 'utf8') }
  catch (e) { if ((e as NodeJS.ErrnoException).code === 'ENOENT') return null; throw e }
}
async function replace(path: string, value: string) {
  const tmp = `${path}.${randomBytes(8).toString('hex')}.tmp`
  await writeFile(tmp, value, { mode: 0o600, flag: 'wx', flush: true })
  await rename(tmp, path)
}

try {
  // Before importing upstream modules: load the persistent lab-only JWT key.
  const secretPath = `${dir}/runtime-secret`
  let secret = await getFile(secretPath)
  if (secret === null) {
    secret = randomBytes(40).toString('hex')
    await replace(secretPath, secret)
  }
  if (!/^[0-9a-f]{80}$/.test(secret)) throw Error('invalid runtime key')
  process.env.AGENT_RUNTIME_SECRET = secret
  stage = 'upstream-import'
  const { api } = await import('./server/src/api/router.js')
  const { runtimeRouter } = await import('./server/src/agents/runtime/server.js')
  const { createSession, resolveSession } = await import('./server/src/auth.js')
  const { pool } = await import('./server/src/db/pool.js')
  const { startScheduler } = await import('./server/src/agents/scheduler.js')
  const { startRealtimeOutboxWorker } = await import('./server/src/realtime-outbox.js')
  const { redis } = await import('./server/src/redis.js')
  const { ensureSchemaOnce, seedCompanyWithAgent, seedUserMembership } = await import('./server/src/__integration__/_helpers.js')
  stage = 'schema'
  await ensureSchemaOnce()
  stage = 'fixture'
  await seedCompanyWithAgent({ companyId: 'A', agentId: 'A-sales', agentEmail: 'sales@test.invalid' })
  for (const id of humans) await seedUserMembership(id, 'A', { displayName: id, email: `${id.toLowerCase()}@test.invalid` })
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='A' AND user_id=ANY($1::text[]) AND role<>'member'", [humans.slice(1)])
  await pool.query("UPDATE participants SET role='member' WHERE company_id='A' AND id=ANY($1::text[]) AND kind='human' AND role<>'member'", [humans.slice(1)])
  // This dedicated fixture has exactly one employee; don't auto-create an
  // unrelated starter team, their owner DMs or the all-hands conversation.
  await pool.query(`UPDATE companies SET starter_seeded_at=coalesce(starter_seeded_at,now()),
    starter_dms_seeded_at=coalesce(starter_dms_seeded_at,now()),
    all_hands_seeded_at=coalesce(all_hands_seeded_at,now()) WHERE id='A'`)
  stage = 'sessions'
  const sessionPath = `${dir}/sessions.json`
  const rawSessions = await getFile(sessionPath)
  const sessions = rawSessions === null ? {} : JSON.parse(rawSessions)
  let changed = false
  for (const id of humans) {
    if (typeof sessions[id] === 'string' && (await resolveSession(sessions[id]))?.userId === id) continue
    sessions[id] = (await createSession(id, { ua: 'weyai-de-lab-r1' })).token
    changed = true
  }
  if (changed) await replace(sessionPath, JSON.stringify(sessions))
  stage = 'redis'
  if (redis.status !== 'ready') await once(redis, 'ready', { signal: AbortSignal.timeout(8000) })
  if ((await redis.ping()) !== 'PONG') throw Error('Redis not ready')
  stage = 'socket'
  const stat = await lstat(socket).catch(e => { if (e.code === 'ENOENT') return null; throw e })
  if (stat) {
    if (!stat.isSocket()) throw Error('expected an owned socket')
    await unlink(socket)
  }
  const app = express()
  app.disable('x-powered-by')
  app.use('/api', api)
  app.use('/runtime', runtimeRouter)
  // Dispatches upstream wakes; does not start a second employee/runtime.
  startRealtimeOutboxWorker()
  startScheduler()
  const server = app.listen(socket)
  await once(server, 'listening')
  await chmod(socket, 0o666)
  console.log('IM ready on /imwire/im.sock')
  function stopping() {
    server.close()
    server.closeAllConnections()
    void unlink(socket).finally(() => process.exit(0))
  }
  process.once('SIGTERM', stopping)
  process.once('SIGINT', stopping)
} catch (e) {
  const code = (e as NodeJS.ErrnoException).code
  console.error(`IM bootstrap failed: ${stage}${typeof code === 'string' && /^[A-Z0-9_]+$/.test(code) ? ' '+code : ''}`)
  process.exit(1)
}
