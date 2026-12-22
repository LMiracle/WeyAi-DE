import express from 'express'
import {decodeUpload,readAttachment} from './attachments.mjs'
import fs from 'node:fs'
import {createHmac,createHash,randomBytes,timingSafeEqual} from 'node:crypto'
import {once} from 'node:events'

const hash=s=>createHash('sha256').update(s).digest('hex')
const random=()=>randomBytes(16).toString('hex')
const secret='/state/app/runtime-secret'
if(!process.env.DE_INTERNAL_TOKEN?.trim()) throw Error('missing DE_INTERNAL_TOKEN')
const ssoKey=process.env.DE_IM_SIGNING_KEY
delete process.env.DE_IM_SIGNING_KEY
const internal=hash(process.env.DE_INTERNAL_TOKEN)
const transferKey=process.env.DE_TRANSFER_KEY
const transferDigest=transferKey?.length>=32&&hash(transferKey)!==internal?hash(transferKey):null
delete process.env.DE_TRANSFER_KEY
delete process.env.DE_INTERNAL_TOKEN
if(!fs.existsSync(secret)) fs.writeFileSync(secret,randomBytes(40).toString('hex'),{mode:0o600,flag:'wx',flush:true})
process.env.AGENT_RUNTIME_SECRET=fs.readFileSync(secret,'utf8')
if(!/^[a-f0-9]{80}$/.test(process.env.AGENT_RUNTIME_SECRET)) throw Error('invalid runtime secret')
fs.mkdirSync('/state/app/uploads',{recursive:true,mode:0o700})
const {api}=await import('./server/src/api/router.js')
const {runtimeRouter}=await import('./server/src/agents/runtime/server.js')
const {createSession,deleteSession}=await import('./server/src/auth.js')
const {pool}=await import('./server/src/db/pool.js')
const {ensureSchema}=await import('./server/src/db/migrate.js')
const {redis}=await import('./server/src/redis.js')
const query=(...args)=>pool.query(...args)
const one=async(...args)=>(await query(...args)).rows[0]
async function transaction(work){
  const client=await pool.connect()
  try {await client.query('BEGIN');await work(client.query.bind(client));await client.query('COMMIT')}
  catch(e){await client.query('ROLLBACK');throw e}finally{client.release()}
}
await ensureSchema()
if(!(await one("SELECT to_regclass('de16_people') AS ready")).ready){
  await transaction(async q=>{
    for(const name of ['group-clock','employee-targeted-pair','group-roster-clock','group-reply-roster-guard','resident-contribution']){
      const sql=fs.readFileSync('/overlay/'+name+'.sql','utf8').replaceAll('\r\n','\n')
      await q(sql.replace(/^BEGIN;$/m,'').replace(/^COMMIT;$/m,''))
    }
    await q(`CREATE TABLE de16_people(tenant text, member text, uid text UNIQUE NOT NULL, name text, department text,
      active boolean NOT NULL, credential text UNIQUE, PRIMARY KEY(tenant,member));
      CREATE TABLE de16_agents(tenant text NOT NULL, employee text PRIMARY KEY, owner text NOT NULL,
        computer text UNIQUE, device text, direct text, retired boolean DEFAULT false,
        FOREIGN KEY(tenant,owner) REFERENCES de16_people(tenant,member))`)
  })
}
await query(fs.readFileSync('/overlay/file-handoff.sql','utf8'))
await query(fs.readFileSync('/overlay/mention-clock.sql','utf8'))
await query('ALTER TABLE de_group_seats ADD COLUMN IF NOT EXISTS joined_after integer NOT NULL DEFAULT 0')
await query(`CREATE TABLE IF NOT EXISTS de23_transfers(
  tenant text NOT NULL,employee text NOT NULL,request_id text NOT NULL,fingerprint text NOT NULL,
  epoch text NOT NULL,target_node text NOT NULL,created_at timestamptz DEFAULT now(),
  PRIMARY KEY(tenant,request_id), UNIQUE(tenant,employee,epoch))`)
await query('CREATE TABLE IF NOT EXISTS de16_archive(tenant text,room text,readers text[] NOT NULL,entries jsonb NOT NULL,PRIMARY KEY(tenant,room))')
const native=express()
native.use('/api',api)
const local=native.listen(0,'127.0.0.1')
await once(local,'listening')
const {startRealtimeOutboxWorker}=await import('./server/src/realtime-outbox.js')
startRealtimeOutboxWorker()
function need(ok,status=400){if(!ok)throw Object.assign(Error('rejected'),{http:status})}
function id(x){need(typeof x==='string'&&/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$/.test(x));return x}
function label(x){need(typeof x==='string'&&x.trim()&&x.length<=256&&!x.includes('\0'));return x}
const nativeId=(prefix,t,m='')=>prefix+hash(JSON.stringify([t,m])).slice(0,32)
const admin=t=>nativeId('op-',t), group=t=>nativeId('g-',t)
async function request(t,token,path,data,method=data?'POST':'GET'){
  const r=await fetch(`http://127.0.0.1:${local.address().port}/api/`+path,{method,signal:AbortSignal.timeout(12000),
    headers:{Authorization:'Bearer '+token,'X-Company-Id':t,'Content-Type':'application/json'},body:JSON.stringify(data)})
  if(!r.ok){console.warn('native',path.split('/')[0],r.status);need(false,r.status)}
  return r.json()
}
async function human(t,uid,...args){
  const {token}=await createSession(uid,{ua:'enterprise16'})
  try{return await request(t,token,...args)}finally{await deleteSession(token)}
}
async function participant(q,t,uid,name,role,kind='human',active=true){
  if(kind==='human'){
    await q(`INSERT INTO users(id,email,display_name,tier) VALUES($1,$2,$3,'free') ON CONFLICT(id) DO UPDATE SET display_name=excluded.display_name`,[uid,uid+'@de.invalid',name])
    if(active)await q(`INSERT INTO company_members(company_id,user_id,role) VALUES($1,$2,$3) ON CONFLICT DO NOTHING`,[t,uid,role])
    else await q('DELETE FROM company_members WHERE company_id=$1 AND user_id=$2',[t,uid])
  }
  await q(`INSERT INTO participants(id,company_id,kind,name,role,initial,avatar_bg,status,departed_at)
    VALUES($1,$2,$3,$4,$5,left($4,1),'#136459','avail',CASE WHEN $6 THEN NULL ELSE now() END)
    ON CONFLICT(id,company_id) DO UPDATE SET name=excluded.name,initial=excluded.initial,departed_at=excluded.departed_at`,[uid,t,kind,name,role,active])
}
async function roster(q,t){
  const {rows}=await q(`SELECT uid FROM de16_people WHERE tenant=$1 AND active UNION ALL
    SELECT employee FROM de16_agents WHERE tenant=$1 AND NOT retired AND direct IS NOT NULL ORDER BY uid`,[t])
  await q(`UPDATE conversations SET members=$3::jsonb WHERE company_id=$1 AND id=$2 AND members IS DISTINCT FROM $3::jsonb`,[t,group(t),JSON.stringify(rows.map(x=>x.uid))])
}
async function sync(t,b){
  need(Array.isArray(b.members)&&new Set(b.members.map(x=>x?.id)).size===b.members.length)
  await transaction(async q=>{
    await q(`INSERT INTO companies(id,name,slug,owner_user_id,starter_seeded_at,starter_dms_seeded_at,all_hands_seeded_at)
      VALUES($1,$2,$3,$4,now(),now(),now()) ON CONFLICT(id) DO UPDATE SET name=excluded.name`,[t,label(b.name),nativeId('org-',t),admin(t)])
    await participant(q,t,admin(t),'企业同步','owner')
    await q(`INSERT INTO conversations(id,kind,title,members,pinned,company_id) VALUES($1,'group',$2,'[]',false,$3)
      ON CONFLICT(id) DO UPDATE SET title=excluded.title`,[group(t),b.name,t])
    await q('INSERT INTO conversation_counters(conversation_id,next_sequence) VALUES($1,1) ON CONFLICT DO NOTHING',[group(t)])
    const old=await q('UPDATE de16_people SET weysub=NULL,weyrev=NULL,active=false,credential=NULL WHERE tenant=$1 RETURNING member,uid,name',[t])
    const ids=new Set(b.members.map(x=>x.id))
    for(const m of old.rows)if(!ids.has(m.member))await participant(q,t,m.uid,m.name,'member','human',false)
    for(const m of b.members){
      // Org16 issues global user IDs. Keep these identical in Cumora's DM
      // author_id (the worker compares it to boot.owner). Never reuse a
      // user belonging to a different tenant, even for legacy local IDs.
      const member=id(m.id),digest=m.credentialHash||null
      const existing=old.rows.find(row=>row.member===member)
      const taken=!existing&&(await q('SELECT 1 FROM participants WHERE id=$1 LIMIT 1',[member])).rowCount
      const uid=existing?.uid??(taken||/^(op-|u-)/.test(member)?nativeId('u-',t,member):member)
      need(typeof m.active==='boolean'&&(!m.role||m.role==='member')&&(!digest||typeof digest==='string'&&/^[a-f0-9]{64}$/.test(digest)&&digest!==internal))
      need(typeof (m.department??'')==='string')
      await participant(q,t,uid,label(m.name),'member','human',m.active)
      await q(`INSERT INTO de16_people(tenant,member,uid,name,department,active,credential,weysub,weyrev) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT(tenant,member) DO UPDATE SET
        name=excluded.name,department=excluded.department,active=excluded.active,credential=excluded.credential,weysub=excluded.weysub,weyrev=excluded.weyrev`,[t,m.id,uid,m.name,m.departmentPath??m.department??'',m.active,m.active?digest:null,m.active?m.weySubject:null,m.active?m.weyRevision:null])
      await q('UPDATE de16_people SET department_id=$3 WHERE tenant=$1 AND member=$2',[t,m.id,m.department??null])
    }
    await roster(q,t)
  })
  revokeStale?.(t,b.members)
  return {ok:true,workspace:t,group:group(t)}
}
async function person(t,m){const p=await one('SELECT * FROM de16_people WHERE tenant=$1 AND member=$2 AND active',[t,id(m)]);need(p,403);return p}
// A per-assignment renewal capability, never the IM device credential itself.
function renewal(a,assignment){
  return createHmac('sha256',a.device).update(JSON.stringify(['de-renew-v1',a.tenant,a.employee,a.owner,a.computer,assignment])).digest('hex')
}
async function renew(t,b,proof){
  const k=id(b.employee)
  const a=await one(`SELECT a.*,p.runtime_assignment_id AS assignment FROM de16_agents a
    JOIN participants p ON p.id=a.employee AND p.company_id=a.tenant AND p.computer_id=a.computer
    JOIN computers d ON d.id=a.computer AND d.company_id=a.tenant
    JOIN de16_people o ON o.tenant=a.tenant AND o.member=a.owner AND o.active
    WHERE a.tenant=$1 AND a.employee=$2 AND NOT a.retired AND a.direct IS NOT NULL
    AND d.revoked_at IS NULL AND p.departed_at IS NULL`,[t,k])
  need(a?.device&&a.assignment&&a.assignment===b.assignment&&a.computer===b.computer&&a.owner===b.owner&&
    timingSafeEqual(Buffer.from(hash(proof)),Buffer.from(hash(renewal(a,a.assignment)))),403)
  const {token}=await request(t,a.device,`agents/${k}/runtime-token`,{})
  need(token,502);return {token}
}
// The control plane must quiesce the old worker before committing this fence.
// A retry can reissue the current credentials but cannot rotate twice or revive a past epoch.
async function transferRuntime(b){
  need(Object.keys(b).sort().join(',')==='assignment,computer,employee,owner,requestId,targetNode,tenant')
  const t=id(b.tenant),k=id(b.employee),owner=id(b.owner),device=id(b.computer),prior=id(b.assignment),target=id(b.targetNode)
  need(typeof b.requestId==='string'&&/^[a-f0-9]{32}$/.test(b.requestId))
  const fingerprint=hash(JSON.stringify([t,k,owner,device,prior,target]))
  let next,record
  await transaction(async q=>{
    const a=(await q(`SELECT a.*,p.runtime_assignment_id AS epoch,o.uid AS person FROM de16_agents a
      JOIN participants p ON p.company_id=a.tenant AND p.id=a.employee AND p.computer_id=a.computer
      JOIN computers d ON d.id=a.computer AND d.company_id=a.tenant AND d.revoked_at IS NULL
      JOIN de16_people o ON o.tenant=a.tenant AND o.member=a.owner AND o.active
      WHERE a.tenant=$1 AND a.employee=$2 AND a.owner=$3 AND a.computer=$4 AND NOT a.retired
        AND p.departed_at IS NULL AND p.kind='agent' FOR UPDATE OF a,p,d,o`,[t,k,owner,device])).rows[0]
    need(a?.device&&a.direct,403);record=a
    const receipt=(await q('SELECT fingerprint,epoch FROM de23_transfers WHERE tenant=$1 AND request_id=$2',[t,b.requestId])).rows[0]
    if(receipt){need(receipt.fingerprint===fingerprint&&receipt.epoch===a.epoch,409);next=a.epoch;return}
    need(a.epoch===prior,409)
    const changed=await q(`UPDATE participants SET runtime_assignment_id=gen_random_uuid()::text
      WHERE company_id=$1 AND id=$2 AND computer_id=$3 AND runtime_assignment_id=$4 RETURNING runtime_assignment_id`,[t,k,device,prior])
    need(changed.rowCount===1,409);next=changed.rows[0].runtime_assignment_id
    await q(`INSERT INTO de23_transfers(tenant,employee,request_id,fingerprint,epoch,target_node) VALUES($1,$2,$3,$4,$5,$6)`,[t,k,b.requestId,fingerprint,next,target])
  })
  // The device endpoint reads committed placement state from a separate connection.
  const {token}=await request(t,record.device,`agents/${k}/runtime-token`,{})
  const active=await one(`SELECT 1 FROM participants WHERE company_id=$1 AND id=$2 AND computer_id=$3 AND runtime_assignment_id=$4 AND departed_at IS NULL`,[t,k,device,next])
  need(active&&token,409)
  return {assignment:next,computer:device,workspace:t,direct:record.direct,group:group(t),nativeOwner:record.person,token,renewalKey:renewal(record,next)}
}
async function enroll(t,b){
  const k=id(b.employee),p=await person(t,b.owner)
  label(b.name);label(b.role)
  need(!(await one('SELECT 1 FROM de23_transfers WHERE tenant=$1 AND employee=$2',[t,k])),409)
  let a=await one('SELECT * FROM de16_agents WHERE employee=$1',[k])
  if(!a){
    await transaction(async q=>{
      need(!(await q('SELECT 1 FROM participants WHERE id=$1',[k])).rowCount,409)
      await q('INSERT INTO de16_agents(tenant,employee,owner) VALUES($1,$2,$3)',[t,k,p.member])
      await participant(q,t,k,b.name,b.role,'agent')
    })
    const pair=await human(t,admin(t),`de/employees/${k}/pair`,{request_id:random(),host:k,instance:k,owner:p.uid})
    need(pair.companyId===t&&pair.employeeId===k&&pair.ownerId===p.uid&&pair.deviceToken,502)
    a=await one('UPDATE de16_agents SET computer=$3,device=$4 WHERE tenant=$1 AND employee=$2 RETURNING *',[t,k,pair.computerId,pair.deviceToken])
  }
  need(a.tenant===t&&a.owner===p.member&&!a.retired&&a.device,409)
  if(!a.direct){
    a.direct=id((await human(t,p.uid,'conversations/direct',{otherId:k})).id)
    await transaction(async q=>{
      await q('UPDATE de16_agents SET direct=$3 WHERE tenant=$1 AND employee=$2',[t,k,a.direct]);await roster(q,t)
      await q('INSERT INTO de_group_seats(company_id,conversation_id,employee) VALUES($1,$2,$3)',[t,group(t),k])
    })
  }
  const {token}=await request(t,a.device,`agents/${k}/runtime-token`,{})
  const row=await one(`SELECT runtime_assignment_id AS assignment FROM participants WHERE company_id=$1 AND id=$2 AND computer_id=$3 AND departed_at IS NULL`,[t,k,a.computer])
  need(token&&row?.assignment,502)
  return {...(b.resident===true?{renewalKey:renewal(a,row.assignment)}:{}),computer:a.computer,assignment:row.assignment,token,direct:a.direct,group:group(t),workspace:t,nativeOwner:p.uid}
}
async function retire(t,b){
  const k=id(b.employee),a=await one(`SELECT a.*,d.revoked_at,p.departed_at FROM de16_agents a JOIN computers d ON d.id=a.computer AND d.company_id=a.tenant
    JOIN participants p ON p.id=a.employee AND p.company_id=a.tenant WHERE a.tenant=$1 AND a.employee=$2`,[t,k])
  need(a,404)
  if(!a.retired){
    if(!a.revoked_at)await human(t,admin(t),'computers/'+a.computer,undefined,'DELETE')
    if(!a.departed_at)await human(t,admin(t),'agents/'+k,undefined,'DELETE')
    await transaction(async q=>{
      await q('UPDATE de16_agents SET retired=true,device=NULL WHERE tenant=$1 AND employee=$2',[t,k])
      await q('DELETE FROM de_group_seats WHERE company_id=$1 AND employee=$2',[t,k]);await roster(q,t)
    })
    revokeStale?.(t,null,a.owner)
  }
  return {ok:true}
}
async function chat(op,p,b){
  const t=p.tenant
  if(op==='me'){
    const {rows:people}=await query(`SELECT p.id,p.name,p.role,CASE WHEN a.retired THEN 'retired' ELSE 'paired' END status FROM participants p
      JOIN de16_agents a ON p.company_id=a.tenant AND p.id=a.employee WHERE a.tenant=$1 AND a.owner=$2 AND a.direct IS NOT NULL`,[t,p.member])
    return {tenant:t,member:p.member,name:p.name,department:p.department,people}
  }
  let room=group(t)
  if(b.employee!=null&&b.employee!==''){
    const a=await one('SELECT direct,retired FROM de16_agents WHERE tenant=$1 AND employee=$2 AND owner=$3',[t,id(b.employee),p.member])
    need(a?.direct,404);need(!a.retired||op!=='send',409);need(a.retired||await one('SELECT 1 WHERE de_serves($1,$2,$3,NULL)',[t,b.employee,p.uid]),403);room=a.direct
  }
  if(b.archive===true){
    need(op==='history'||op==='download',403)
    const archive=await one(`SELECT entries FROM de16_archive a JOIN conversation_members cm
      ON cm.company_id=a.tenant AND cm.conversation_id=a.room AND cm.participant_id=$3
      WHERE a.tenant=$1 AND a.room=$2 AND $3=ANY(a.readers)`,[t,room,p.uid])
    need(archive,404)
    if(op==='download'){
      need(Number.isInteger(b.index)&&b.index>=0)
      const file=archive.entries.find(r=>r.id===b.mid)?.files[b.index];need(file,404);return file
    }
    const rows=archive.entries.map(r=>({...r,files:r.files.map(f=>f.name)}))
    need(Buffer.byteLength(JSON.stringify(rows))<=11000000,413);return {rows}
  }
  const path='conversations/'+room+'/messages'
  if(op==='send'){
    const text=b.text??'';need(typeof text==='string'&&Buffer.byteLength(text)<=4000&&(text.trim()||b.file))
    const data={body:text,clientId:'member-'+random()}
    if('share' in b){
      const s=b.share
      need(s && Object.keys(s).sort().join(',')==='index,mid,source' && !('file' in b) && text.trim() && Number.isInteger(s.index) && s.index>=0)
      need(b.employee && b.employee!==s.source,403)
      const src=await one('SELECT direct FROM de16_agents WHERE tenant=$1 AND owner=$2 AND employee=$3 AND NOT retired',[t,p.member,id(s.source)])
      need(src?.direct && src.direct!==room,404)
      // Resolve the artifact from authenticated IM history, never a supplied storage key or path.
      const rows=await human(t,p.uid,'conversations/'+src.direct+'/messages?limit=100')
      const post=rows.find(x=>x.id===s.mid && x.conversationId===src.direct && x.authorId===s.source && x.quotedMessageId)
      const f=post?.attachments?.[s.index]
      need(f && /^attachments\/[a-f0-9]{32}\.(txt|md)$/.test(f.key) && f.url==='/uploads/'+f.key &&
        !/[\\/\x00-\x1f]/.test(f.name) && /\.(txt|md)$/i.test(f.name) && f.size>0 && f.size<=65536,404)
      const bytes=await readAttachment(f)
      need(bytes.length===f.size && Buffer.from(bytes.toString('utf8')).equals(bytes),409)
      data.attachments=[await human(t,p.uid,'uploads',{name:f.name,mime:'text/plain',dataBase64:bytes.toString('base64')})]
    }else if(b.file){
      const {mime}=decodeUpload(b.file)
      data.attachments=[await human(t,p.uid,'uploads',{...b.file,mime})]
    }
    return {id:(await human(t,p.uid,path,data)).id}
  }
  need(['history','download'].includes(op),404)
  const rows=await human(t,p.uid,path+'?limit=100')
  need(rows.every(x=>x.conversationId===room),502)
  if(op==='download'){
    need(Number.isInteger(b.index)&&b.index>=0)
    const f=rows.find(x=>x.id===b.mid)?.attachments?.[b.index]
    const bytes=await readAttachment(f)
    return {name:f.name,data:bytes.toString('base64')}
  }
  const names=new Map((await query('SELECT uid,member FROM de16_people WHERE tenant=$1',[t])).rows.map(m=>[m.uid,m.member]))
  return {rows:rows.map(x=>({id:x.id,author:names.get(x.authorId)??x.authorId,body:x.body,quote:x.quotedMessageId??null,files:(x.attachments??[]).map(f=>f.name)}))}
}
const app=express()
app.disable('x-powered-by')
app.use((req,res,next)=>{res.set({'Cache-Control':'no-store','X-Frame-Options':'DENY','X-Content-Type-Options':'nosniff'});next()})
app.get('/',(_,res)=>res.sendFile('/app/index.html'))
app.get('/health',async(_,res)=>{await query('SELECT 1');need(await redis.ping()==='PONG',503);res.json({ok:true})})
await query(`CREATE TABLE IF NOT EXISTS de_work_state(tenant text NOT NULL,room text NOT NULL,
  employee text NOT NULL,origin text NOT NULL,state text NOT NULL CHECK(state IN ('running','completed','failed')),
  reply text,updated_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(tenant,room,origin))`)
const {serviceScopes}=await import('./service-scope.mjs')
const scopes=await serviceScopes({query,one,need,group,transaction})
await query(`CREATE TABLE IF NOT EXISTS de_employee_presence(tenant text,employee text,state text NOT NULL,seen timestamptz NOT NULL,PRIMARY KEY(tenant,employee))`)
app.use('/runtime',scopes.guard,runtimeRouter)
let queue=Promise.resolve()
await query(`ALTER TABLE de16_people ADD COLUMN IF NOT EXISTS weysub text, ADD COLUMN IF NOT EXISTS weyrev text;
  CREATE UNIQUE INDEX IF NOT EXISTS im_wey_subject ON de16_people(weysub)`)
function serialize(work){
  const result=queue.then(work)
  queue=result.catch(()=>{})
  return result
}
let revokeStale
if(ssoKey?.trim().length>=32){
  const {startMemberApi}=await import('./member-api.mjs')
  revokeStale=await startMemberApi({runtime:app,scopes,ssoKey,query,one,human,group,serialize,need,readonly:fs.existsSync('/app/member-readonly')})
}
app.post(['/send','/member/send'],express.json({limit:'7mb',inflate:false}))
app.post(['/:op','/member/:op'],express.json({limit:'3mb',inflate:false}),async(req,res,next)=>{
  async function handle(){
    const b=req.body,op=req.params.op,token=req.headers.authorization?.match(/^Bearer (\S+)$/)?.[1]
    need(token,401);need(b&&typeof b==='object'&&!Array.isArray(b))
    if(req.path.startsWith('/member/')){
      let p
      if(ssoKey){
        const parts=token.split('.')
        need(parts.length===4&&/^[0-9a-f]{64}$/.test(parts[0])&&/^[0-9a-f]{64}$/.test(parts[3])&&Math.abs(Date.now()/1000-Number(parts[2]))<30,401)
        const sig=createHmac('sha256',ssoKey).update(parts.slice(0,3).join('.')+'.'+op).digest('hex')
        need(timingSafeEqual(Buffer.from(sig),Buffer.from(parts[3])),401)
        p=await one('SELECT * FROM de16_people WHERE weysub=$1 AND active',[parts[0]])
        need(p?.weyrev,403)
        if(parts[1]==='init'&&op==='me')return {revision:p.weyrev}
        need(parts[1]===p.weyrev,401)
      }else p=await one('SELECT * FROM de16_people WHERE credential=$1 AND active',[hash(token)])
      need(p,401);need((!('tenant'in b)||b.tenant===p.tenant)&&(!('member'in b)||b.member===p.member),403)
      return chat(op,p,b)
    }
    if(op==='transfer-runtime'){
      need(req.path==='/transfer-runtime'&&transferDigest&&timingSafeEqual(Buffer.from(hash(token)),Buffer.from(transferDigest)),401)
      return transferRuntime(b)
    }
    if(op==='runtime-renew')return renew(id(b.tenant),b,token)
    need(timingSafeEqual(Buffer.from(hash(token)),Buffer.from(internal)),401)
    const t=id(b.tenant)
    if(op==='restoreIdentity'){
      need(req.path==='/restoreIdentity'&&Object.keys(b).sort().join(',')==='assignment,computer,employee,owner,tenant',403)
      const active=await one(`SELECT 1 AS live FROM de16_agents a
        JOIN participants p ON p.id=a.employee AND p.company_id=a.tenant AND p.computer_id=a.computer
        JOIN computers d ON d.id=a.computer AND d.company_id=a.tenant AND d.revoked_at IS NULL
        JOIN de16_people o ON o.tenant=a.tenant AND o.member=a.owner AND o.active
        WHERE a.tenant=$1 AND a.employee=$2 AND a.owner=$3 AND a.computer=$4 AND p.runtime_assignment_id=$5
        AND NOT a.retired AND a.direct IS NOT NULL AND a.device IS NOT NULL AND p.kind='agent' AND p.departed_at IS NULL`,
        [t,id(b.employee),id(b.owner),id(b.computer),id(b.assignment)])
      need(active?.live===1,403);return {ok:true,active:true}
    }
    if(op==='employeePresence'){
      need(Array.isArray(b.items)&&b.items.length<=1000&&b.items.every(x=>typeof x.id==='string'&&['running','paused','pending','offline','unknown'].includes(x.state)))
      await query(`INSERT INTO de_employee_presence(tenant,employee,state,seen)
        SELECT a.tenant,a.employee,p.state,now() FROM jsonb_to_recordset($2::jsonb) AS p(id text,state text)
        JOIN de16_agents a ON a.tenant=$1 AND a.employee=p.id AND NOT a.retired
        ON CONFLICT(tenant,employee) DO UPDATE SET state=excluded.state,seen=excluded.seen`,[t,JSON.stringify(b.items)])
      return {ok:true}
    }
    if(op==='serviceScope'){const saved=await scopes.admin(t,b);if(b.rules)revokeStale?.(t,null,null,true);return saved}
    if(op==='sync')return sync(t,b)
    if(op==='enroll')return enroll(t,b)
    if(op==='retire')return retire(t,b)
    return chat(op,await person(t,b.member),b)
  }
  // Single writer: accepted sync is a barrier for subsequent member calls.
  try{res.json(await serialize(handle))}catch(e){next(e)}
})
app.use((e,req,res,next)=>{
  const status=e.http??(e.code==='23505'?409:e.status===413?413:e.status===400?400:503)
  if(status>=500)console.error('enterprise16',e.code??e.name,e.stack?.split('\n').find(s=>s.includes('main.mjs'))?.trim())
  res.status(status).json({error:status===401?'UNAUTHORIZED':status===403?'FORBIDDEN':status===404?'NOT_FOUND':status===409?'CONFLICT':status>=500?'UNAVAILABLE':'INVALID_REQUEST'})
})
app.listen(8080,'0.0.0.0',()=>console.log('enterprise16 ready'))
