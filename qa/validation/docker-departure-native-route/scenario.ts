import { spawn, spawnSync } from 'node:child_process'
import { randomBytes, createHash } from 'node:crypto'
import { chmodSync, readFileSync, writeFileSync } from 'node:fs'
import { request } from 'node:http'
import { createInterface } from 'node:readline'
import { Pool } from 'pg'
import { once } from 'node:events'

const pg='/usr/lib/postgresql/16/bin/psql', db='native_retirement_test'
const path='/work/pgsock', uid='11001', S='A', E='fixture-seat', U='fixture-owner', M='fixture-admin'
const salt=()=>randomBytes(32).toString('hex'), hash=(s:string)=>createHash('sha256').update(s).digest('base64url')
const digest=(s:unknown)=>createHash('sha256').update(JSON.stringify(s)).digest('hex')
const roles=['de_native_app','de_retire_worker','de_native_issuer'] as const
const passwords=Object.fromEntries(roles.map(x=>[x,salt()]))
const dsn=(user:string)=>`postgresql://${user}${passwords[user] ? ':'+passwords[user] : ''}@localhost/${db}?host=%2Fwork%2Fpgsock`
const children=new Set<ReturnType<typeof spawn>>()
const pgPools=new Set<Pool>()
const role=(name:string)=>{const p=new Pool({connectionString:dsn(name), max:1, connectionTimeoutMillis:3500, statement_timeout:5000}); pgPools.add(p); return p}
let current='initialize'
function stage(name:string, value='0'){process.stdout.write(`@stage ${name} ${value}\n`)}
function check(name:string, ok:unknown, observed='ok'){
  process.stdout.write(`@${ok?'pass':'fail'} ${name} ${observed}\n`)
  if (!ok) throw Error('assertion')
}
function psql(text:string){
  const p=spawnSync('setpriv',[`--reuid=${uid}`,`--regid=${uid}`,'--clear-groups','--no-new-privs',pg,'-XqAt','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose','-h',path,'-U','im','-d',db],{input:text,encoding:'utf8',timeout:30000})
  if (p.status!==0) {
    const states=(p.stderr??'').match(/ERROR:\s+([0-9A-Z]{5})/)
    const hit=(p.stderr??'').match(/syntax error at or near "([a-zA-Z_.-]+)"/)
    if (hit) stage('sql-syntax-token',hit[1]);
    const suffix=(p.stderr??'').match(/LINE (\d+):/)
    if (suffix) stage('sql-syntax-line',suffix[1]);
    stage('psql-failed',states?.[1]??'child');throw Error('psql')
  }
  return p.stdout.trim()
}
function read(name:string){return readFileSync(`/input/${name}`,'utf8')}
async function seed(){
  const code=`
   const {seedCompanyWithAgent,seedUserMembership,ensureSchemaOnce}=await import('./server/src/__integration__/_helpers.ts');
   const {pool}=await import('./server/src/db/pool.ts');
   const {createSession}=await import('./server/src/auth.ts');
   await ensureSchemaOnce();
   const {readFileSync}=await import('node:fs');
   await pool.query(readFileSync('./pair.sql','utf8'));
   await seedCompanyWithAgent({companyId:'${S}',agentId:'${E}'});
   await seedCompanyWithAgent({companyId:'${S}',agentId:'fixture-sibling'});
   await seedUserMembership('${U}','${S}'); await seedUserMembership('${M}','${S}'); await seedUserMembership('fixture-peer','${S}');
   await pool.query(\"UPDATE companies SET owner_user_id='${M}',starter_seeded_at=now(),starter_dms_seeded_at=now(),all_hands_seeded_at=now()\");
   await pool.query(\"UPDATE company_members SET role=CASE user_id WHEN '${M}' THEN 'owner' ELSE 'member' END\");
   await pool.query(\"UPDATE participants SET role=CASE id WHEN '${M}' THEN 'owner' ELSE 'member' END WHERE kind='human'\");
   const sessions={};for(const id of ['${U}','${M}','fixture-peer']) sessions[id]=(await createSession(id,{})).token;
   sessions.alt=(await createSession('${M}',{})).token;
   sessions.enroll=(await createSession('${M}',{})).token;
   await pool.end(); process.stdout.write(JSON.stringify(sessions)); process.exit(0);
 `
  writeFileSync('/work/app/seed.mts',code,{mode:0o644,flag:'wx'})
  chmodSync('/work/app/seed.mts',0o644)
  const p=spawnSync('setpriv',[`--reuid=${uid}`,`--regid=${uid}`,'--clear-groups','--no-new-privs','node','--import','tsx','seed.mts'],
    {env:{...process.env,NODE_ENV:'test',DATABASE_URL:dsn('im')},encoding:'utf8',timeout:40000})
  if(p.status!==0) {
    stage('seed-child',String(p.status??'terminated'))
    const missing=p.stderr.match(/Cannot find (?:module|package) '([a-zA-Z0-9_./@-]{1,120})'/)?.[1]
    if(missing)stage('seed-missing',missing.replaceAll('/','.').replaceAll('@',''))
    const diag=p.stderr.match(/(?:EACCES|ENOENT|Permission denied)[^\n]*?(\/work\/[A-Za-z0-9_.\/-]+|\/tmp\/[A-Za-z0-9_.\/-]+)/)?.[1]
    if(diag)stage('seed-path',diag.replaceAll('/','.').slice(0,85))
    for (const token of ['connect ', 'spawn ', 'mkdir ', ' open ', 'scandir ', 'readFile', 'esbuild', 'postgres', 'pgsock', 'seed.mts']) if (p.stderr.includes(token)) stage('seed-hint',token.trim().replaceAll('.','-'))
    for (const word of ['ERR_MODULE_NOT_FOUND','SyntaxError','Permission denied','ECONNREFUSED','MODULE_NOT_FOUND','28P01','42501','0A000','58P01','connection','EACCES','ENOENT']) {
      if (p.stderr.includes(word)) stage('seed-'+word.toLowerCase().replaceAll(' ','-'), '1')
    }
    throw Error('seed child')
  }
  const last=p.stdout.lastIndexOf('{')
  const sessions=JSON.parse(p.stdout.slice(last))
  if(Object.keys(sessions).length!==6-1 || !Object.values(sessions).every(x=>typeof x==='string' && /^[A-Za-z0-9_-]{43}$/.test(x))) throw Error('seed shape')
  return sessions as Record<string,string>
}
async function server(mode:'public'|'lane', secret:string, frame?:unknown){
  const os=mode==='lane'?'11003':'11002'
  const p=spawn('setpriv',[`--reuid=${os}`,`--regid=${os}`,'--clear-groups','--no-new-privs','node','--import','tsx','host.mts',mode],
    {env:{...process.env,AGENT_RUNTIME_SECRET:secret,DATABASE_URL:dsn('de_native_app'),DE_EMPLOYEE_TARGETED_PAIR:'1'},stdio:['pipe','pipe','ignore']})
  children.add(p)
  p.on('exit',()=>children.delete(p)); p.stdin.on('error',()=>{})
  p.stdin.end(frame?JSON.stringify(frame):undefined)
  await new Promise<void>((yes,no)=>{
    const timer=setTimeout(()=>{p.kill();no(Error('host wait'))},12000)
    const lines=createInterface({input:p.stdout!})
    p.once('exit',()=>{clearTimeout(timer);no(Error('host exit'))})
    lines.on('line',line=>{if(line==='ready'){clearTimeout(timer);yes()}else if(line==='failed'){clearTimeout(timer);no(Error('host bootstrap'))}})
  })
  return p
}
async function http(where:'public'|'lane', method:string, url:string, token?:string, payload?:unknown, more:Record<string,string>={}){
  const data=payload===undefined?undefined:JSON.stringify(payload)
  return new Promise<{status:number, body:any}>((yes,no)=>{
    const a=request({socketPath:`/work/${where==='public'?'wire':'lane'}/native.sock`,path:url,method,agent:false,
      headers:{'X-Company-Id':S,...(token?{Authorization:`Bearer ${token}`} :{}),...(data?{'Content-Type':'application/json','Content-Length':Buffer.byteLength(data)}:{}),...more}},res=>{
      let body='';res.setEncoding('utf8');res.on('data',x=>{body+=x;if(body.length>1000000)a.destroy(Error('bound'))});
      res.on('end',()=>{let value;try{value=JSON.parse(body)}catch{}yes({status:res.statusCode!,body:value})});
    })
    a.setTimeout(6500,()=>a.destroy(Error('request timeout')));a.on('error',no);a.end(data)
  })
}
const q=(s:string)=>{if(!/^[a-zA-Z0-9_.-]{1,100}$/.test(s))throw Error('fixture literal');return `'${s}'`}
async function denied(label:string,p:Pool,sql:string,state='55000',args?:string[]){
  let got='no-error'; try{await p.query(sql,args)}catch(e){got=e.code??'no-code'} check(label,got===state,got)
}
async function losePrivateHost(p:ReturnType<typeof spawn>){
  if(!p.pid || children.has(p)!==true)throw Error('unowned child')
  // Signal as the private host's own uid; do not add CAP_KILL to the fixture supervisor.
  const exited=once(p,'exit');const kill=spawnSync('setpriv',['--reuid=11003','--regid=11003','--clear-groups','--no-new-privs',process.execPath,'-e',"process.kill(Number(process.argv[1]),'SIGKILL')",String(p.pid)],{stdio:'ignore',timeout:3500})
  stage('own_uid_signal_exit',String(kill.status??'no-exit'));if(kill.status!==0)throw Error('private host signal refused')
  let timer:NodeJS.Timeout|undefined
  try{const [,sig]=await Promise.race([exited,new Promise<never>((_,no)=>{timer=setTimeout(()=>no(Error('private host teardown')),4500)})]);if(sig!=='SIGKILL')throw Error('unexpected host disposition')}finally{if(timer)clearTimeout(timer)}
}

try {
  const sessions=await seed(), runtime=salt()
  stage('native-migrations-and-principals')
  psql(`REVOKE ALL ON DATABASE ${db} FROM PUBLIC; REVOKE CREATE ON SCHEMA public FROM PUBLIC;\n`+
    roles.map(x=>`CREATE ROLE ${x} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '${passwords[x]}'; GRANT CONNECT ON DATABASE ${db} TO ${x};`).join('\n'))
  psql(`GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO de_native_app;
    GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO de_native_app;`)
  const app=role('de_native_app'), worker=role('de_retire_worker'), issuer=role('de_native_issuer')
  const facts=psql(`SELECT count(*)=3 AND bool_and(NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb AND NOT rolbypassrls AND NOT rolreplication
     AND NOT pg_has_role(rolname,'im','MEMBER') AND oid<>(SELECT datdba FROM pg_database WHERE datname=current_database()))
     FROM pg_roles WHERE rolname IN ('${roles.join("','")}');`)
  check('separate_nonowner_nonsuperuser_logins',facts==='t')
  current='public_listener'
  await server('public',runtime)
  const send=(m:string,p:string,t=sessions[M],body?:unknown,headers?:Record<string,string>)=>http('public',m,`/api${p}`,t,body,headers)
  const pair=(e:string)=>send('POST',`/de/employees/${e}/pair`,sessions.enroll,{request_id:`pair-${e}`,host:`host-${e}`,instance:`instance-${e}`,owner:U})
  current='targeted_provision'
  const paired=await pair(E), sibling=await pair('fixture-sibling')
  check('native_targeted_pair_fixture',paired.status===201&&sibling.status===201,`${paired.status},${sibling.status}`)
  const device=paired.body.computerId, sp= sibling.body.computerId
  const tokenFor=async(id:string,deviceToken:string)=>{const r=await send('POST',`/agents/${id}/runtime-token`,deviceToken,{});check(`runtime_token_issued_${id}`,r.status===200&&typeof r.body?.token==='string',String(r.status));return r.body.token}
  const oldJwt=await tokenFor(E,paired.body.deviceToken), siblingJwt=await tokenFor('fixture-sibling',sibling.body.deviceToken)
  const cli=(jwt:string,argv:string[])=>http('public','POST','/runtime/cli',jwt,{argv})
  const who=async(jwt:string,id:string)=>{const r=await cli(jwt,['whoami','--json']);return r.status===200&&r.body?.ok===true&&JSON.parse(r.body.text).id===id}
  check('target_runtime_valid_before_arm',await who(oldJwt,E));check('sibling_runtime_valid_before_arm',await who(siblingJwt,'fixture-sibling'))
  const dm=await send('POST','/conversations/direct',sessions[U],{otherId:E})
  check('native_dm_create',dm.status===200||dm.status===201,String(dm.status))
  const room=dm.body.id, historyPath=`/conversations/${room}/messages`
  const histor=await send('POST',historyPath,sessions[U],{body:'isolated history entry'})
  check('native_history_seed',histor.status===202&&typeof histor.body?.id==='string',String(histor.status))
  const quote=await cli(oldJwt,['reply',room,'--quote',histor.body.id,'--','isolated quoted reply']);const reply=quote.body?.sideEffects?.[0]?.messageId
  check('employee_quoted_original',quote.status===200&&quote.body.ok===true&&typeof reply==='string'&&reply!==histor.body.id,String(quote.status))
  const hist=await send('GET',historyPath,sessions[U]);check('native_history_pre',hist.status===200&&hist.body.some((m:any)=>m.id===reply&&m.quotedMessageId===histor.body.id&&m.authorId===E))
  check('native_history_author_bound',(await send('GET',historyPath,sessions['fixture-peer'])).status===404)
  const baseline=digest(hist.body)
  const readCore=()=>psql(`SELECT jsonb_build_object('dm',(SELECT to_jsonb(c) FROM conversations c WHERE id=${q(room)}),'members',(SELECT jsonb_agg(to_jsonb(m) ORDER BY participant_id) FROM conversation_members m WHERE conversation_id=${q(room)}),'history',(SELECT jsonb_agg(to_jsonb(x) ORDER BY id) FROM messages x WHERE conversation_id=${q(room)}),'pair',(SELECT to_jsonb(x) FROM de_employee_targeted_pair x WHERE employee_id=${q(E)}));`)
  const sqlBaseline=digest(readCore())
  process.stdout.write(`@hash history-before ${baseline}\n@hash native-core-before ${sqlBaseline}\n`)
  const assignment=psql(`SELECT runtime_assignment_id FROM participants WHERE id=${q(E)};`)
  const lastSeen=()=>psql(`SELECT coalesce(last_seen_at::text,'none') FROM computers WHERE id=${q(device)};`)
  const last=lastSeen()
  current='install_fence'
  psql(read('guard.sql'));psql(`INSERT INTO de_guard.seats(workspace) VALUES('${S}')`);psql(read('isolation.sql'))
  const rid=salt().slice(0,32), gid=salt().slice(0,32), proof=salt()
  const arm=[S,E,device,room,rid,gid,M,U,`instance-${E}`,`pair-${E}`,assignment,hash(sessions[M]),hash(sessions[U]),proof]
  const armSQL=`SELECT de_native.arm(${arm.map((_,i)=>'$'+(i+1)).join(',')}) AS armed`
  await denied('issuer_wrong_targeted_pair_pin',issuer,armSQL,'55000',arm.map((x,i)=>i===9?'wrong-pair':x))
  check('failed_arm_rolled_back',psql('SELECT armed_at IS NULL FROM de_guard.seats;')==='t')
  current='arm'
  check('durable_arm_exact_binding',(await issuer.query(armSQL,arm)).rows[0]?.armed)
  const lane={workspace:S,employee:E,device,actor:M,request:rid,grant:gid,proof}
  const ch=await server('lane',runtime,{lane,connectionString:dsn('de_retire_worker')})
  const privateSend=(p:string,t=sessions[M])=>http('lane','DELETE',`/api${p}`,t)
  const protectedDevice=`/computers/${device}`, protectedAgent=`/agents/${E}`
  if(process.env.DE_QA_FENCE_LOSS_ONLY==='1'){
    current='independent_process_loss';await losePrivateHost(ch)
    const lost=await http('lane','GET','/api/auth/me',sessions[M]).then(()=>false,e=>['ECONNREFUSED','ENOENT'].includes(e.code));check('private_listener_gone',lost)
    await denied('lease_survives_loss_of_private_process',app,`UPDATE participants SET departed_at=now() WHERE id=${q(E)}`)
    check('persistent_state_still_armed',psql(`SELECT armed_at IS NOT NULL AND request_id=${q(rid)} AND grant_id=${q(gid)} FROM de_guard.seats;`)==='t')
    check('no_native_retirement_attempt',psql('SELECT count(*) FROM de_native.operation;')==='0' && psql(`SELECT revoked_at IS NULL FROM computers WHERE id=${q(device)}`)==='t' && digest(readCore())===sqlBaseline)
    check('sibling_still_authorized_after_private_process_loss',await who(siblingJwt,'fixture-sibling'));stage('complete')
  }else{
  // Previous matrix is preserved; this run verifies only new generation, auth and history semantics.
  await denied('writer_cannot_set_assignment',worker,`UPDATE participants SET runtime_assignment_id=runtime_assignment_id WHERE id=${q(E)}`,'42501')
  const peerBaseline=psql(`SELECT encode(sha256(convert_to(to_jsonb(p)::text,'UTF8')),'hex') FROM participants p WHERE id='fixture-sibling'`)
  let r
  current='native_revoke'
  stage('device_mutation_armed');r=await privateSend(protectedDevice);check('private_native_device_delete',r.status===200&&r.body?.ok===true,String(r.status))
  check('revocation_db_exact_and_only_stage',psql(`SELECT (SELECT revoked_at IS NOT NULL AND credential_hash IS NULL AND status='offline' FROM computers WHERE id=${q(device)}) AND (SELECT count(*)=1 AND bool_and(did_write AND did_event AND op='device') FROM de_native.operation);`)==='t')
  const list=await send('GET','/computers');check('native_roster_hides_revoked_device',list.status===200 && Array.isArray(list.body) && !list.body.some(x=>x.id===device),String(list.status))
  r=await send('GET','/computers/me/agents',paired.body.deviceToken);check('native_device_token_invalidated',r.status===401,String(r.status))
  current='native_depart'
  stage('agent_mutation_armed');r=await privateSend(protectedAgent);if(r.status!==200){stage('agent-failure-status',String(r.status));stage('committed-agent-ops',psql("SELECT count(*) FROM de_native.operation WHERE op='agent' AND did_write AND did_event"));stage('tombstones-after-failure',psql(`SELECT count(*) FROM participants WHERE id=${q(E)} AND departed_at IS NOT NULL`))};check('private_native_agent_delete',r.status===200&&r.body?.ok===true&&typeof r.body?.departedAt==='string',String(r.status))
  check('tombstone_outbox_and_assignment_readback',psql(`SELECT (SELECT departed_at IS NOT NULL AND computer_id=${q(device)} AND status='resting' AND runtime_assignment_id<>${q(assignment)} FROM participants WHERE id=${q(E)}) AND (SELECT count(*)=2 AND bool_and(did_write AND did_event) FROM de_native.operation) AND (SELECT count(*)=2 FROM realtime_outbox WHERE (payload->>'computerId'=${q(device)} AND payload->>'type'='computers.status' AND payload->>'status'='offline') OR (payload->>'participantId'=${q(E)} AND payload->>'kind'='departed'));`)==='t')
  check('native_trigger_exact_successor_and_final_row',psql(`SELECT count(*)=1 AND bool_and(o.assignment_before=${q(assignment)} AND o.assignment_after=p.runtime_assignment_id AND o.assignment_after<>o.assignment_before AND o.final_row_sha256=encode(sha256(convert_to(to_jsonb(p)::text,'UTF8')),'hex')) FROM de_native.operation o JOIN participants p ON p.company_id=o.workspace WHERE o.op='agent' AND p.id=${q(E)}`)==='t')
  const oldAuth=await cli(oldJwt,['whoami','--json']);check('old_target_jwt_rejected',oldAuth.status===403,String(oldAuth.status))
  check('sibling_runtime_still_works',await who(siblingJwt,'fixture-sibling') && psql(`SELECT encode(sha256(convert_to(to_jsonb(p)::text,'UTF8')),'hex') FROM participants p WHERE id='fixture-sibling'`)===peerBaseline)
  await denied('original_generation_cannot_be_restored',app,`UPDATE participants SET runtime_assignment_id=${q(assignment)} WHERE id=${q(E)}`)
  const after=await send('GET',historyPath,sessions[U]);check('original_history_native_and_sql_unchanged',after.status===200&&baseline===digest(after.body)&&sqlBaseline===digest(readCore()),String(after.status))
  process.stdout.write(`@hash history-after ${digest(after.body)}\n@hash native-core-after ${digest(readCore())}\n`)
  const dmIndex=await send('GET','/conversations');const ownerIndex=await send('GET','/conversations',sessions[U]);
  check('departed_dm_hidden_from_owner_index',ownerIndex.status===200&&Array.isArray(ownerIndex.body)&&!ownerIndex.body.some(x=>x.id===room),String(ownerIndex.status))
  r=await send('POST',`${protectedAgent}/rehire`);check('public_rehire_fenced',r.status===500,String(r.status))
  current='post_commit_process_loss';await losePrivateHost(ch)
  await denied('lease_survives_loss_of_private_process',app,`UPDATE participants SET departed_at=NULL WHERE id=${q(E)}`)
  check('persistent_state_still_armed',psql('SELECT armed_at IS NOT NULL FROM de_guard.seats;')==='t')
  stage('complete')
  }
} catch(e){
  stage(current+'-failed',typeof e.code==='string' && /^[0-9A-Z]{5}$/.test(e.code)?e.code:'assertion-or-stage');process.exitCode=1
} finally {
  // PID 1 exits next; never attempt cross-uid signals in final cleanup.
  // Other children are confined to this run's PID namespace.
  for(const p of pgPools)await p.end()
}
// The fixture PID 1 exits now, stopping its private PG/Redis processes.
process.exit(process.exitCode??0)
