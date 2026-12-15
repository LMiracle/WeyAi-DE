import { readFileSync } from 'node:fs'
import { createInterface } from 'node:readline'
const lines=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]()
try{
  const input=JSON.parse((await lines.next()).value)
  const {env}=await import('./server/src/env.js')
  env.DATABASE_URL=input.database
  env.AGENT_RUNTIME_SECRET=input.runtime
  const {seedCompanyWithAgent,seedUserMembership,ensureSchemaOnce}=await import('./server/src/__integration__/_helpers.ts')
  const {pool}=await import('./server/src/db/pool.js')
  const {createSession}=await import('./server/src/auth.js')
  await ensureSchemaOnce()
  await pool.query(readFileSync('./pair.sql','utf8'))
  await seedCompanyWithAgent({companyId:input.workspace,agentId:input.employee})
  await seedCompanyWithAgent({companyId:input.workspace,agentId:'fixture-sibling'})
  for(const id of ['owner','workspace-manager','fixture-peer'])await seedUserMembership(id,input.workspace)
  await pool.query(`UPDATE companies SET owner_user_id='workspace-manager',starter_seeded_at=now(),starter_dms_seeded_at=now(),all_hands_seeded_at=now()`)
  await pool.query(`UPDATE company_members SET role=CASE user_id WHEN 'workspace-manager' THEN 'owner' ELSE 'member' END`)
  await pool.query(`UPDATE participants SET role=CASE id WHEN 'workspace-manager' THEN 'owner' ELSE 'member' END WHERE kind='human'`)
  const sessions:Record<string,string>={}
  for(const [key,who] of Object.entries({member:'owner',manager:'workspace-manager',pairMember:'owner',pairManager:'workspace-manager',peer:'fixture-peer'}))
    sessions[key]=(await createSession(who,{})).token
  await pool.end()
  process.stdout.write(JSON.stringify(sessions)+'\n',()=>process.exit(0))
}catch(e){const code=typeof e?.code==='string'&&/^[A-Z0-9_]{1,28}$/.test(e.code)?e.code:'seed';process.stdout.write(JSON.stringify({failed:code})+'\n',()=>process.exit(1))}
