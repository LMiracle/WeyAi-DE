import express from 'express'
import { Pool } from 'pg'
import { chmod } from 'node:fs/promises'
import { once } from 'node:events'
import { api } from './server/src/api/router.js'
import { pool } from './server/src/db/pool.js'
import { bindNativeRequest } from './server/src/api/native-retirement.js'

try {
  const app = express()
  const [[role], mode] = [(await pool.query('select session_user as login')).rows, process.argv[2]]
  if (role.login !== 'de_native_app') throw Error('ordinary login')
  if (mode === 'lane') {
    // Dedicated Linux uid, socket directory 0700. No web listener in this process.
    // One frame from the supervisor over anonymous stdin; this source is never in a production image.
    let frame = ''
    for await (const chunk of process.stdin) {
      frame += chunk
      if (frame.length > 2048) throw Error('frame bound')
    }
    const {lane, connectionString} = JSON.parse(frame)
    const worker = new Pool({connectionString, max: 1, connectionTimeoutMillis: 3000,
      statement_timeout: 3500, idle_in_transaction_session_timeout: 5000})
    if ((await worker.query('select session_user as login')).rows[0].login !== 'de_retire_worker') throw Error('worker login')
    app.use((req,res,next) => {
      if (req.method !== 'DELETE' || (req.url !== `/api/computers/${lane.device}` && req.url !== `/api/agents/${lane.employee}`)) {
        res.sendStatus(404); return
      }
      bindNativeRequest(req, Object.freeze(lane), worker)
      next()
    })
  } else if (mode !== 'public') throw Error('mode')
  if(mode==='public'){const {runtimeRouter}=await import('./server/src/agents/runtime/server.js');app.use('/runtime',runtimeRouter)}
  app.use('/api', api)
  const path = mode === 'lane' ? '/work/lane/native.sock' : '/work/wire/native.sock'
  const srv = app.listen(path)
  await once(srv, 'listening')
  await chmod(path, mode === 'lane' ? 0o600 : 0o666)
  process.stdout.write('ready\n')
} catch {
  process.stdout.write('failed\n')
  process.exit(1)
}
