import { spawn, spawnSync } from 'node:child_process'
import { createHash, generateKeyPairSync, randomBytes, sign } from 'node:crypto'
import { createServer, request } from 'node:http'
import { createInterface } from 'node:readline'
import { once } from 'node:events'
import { chmodSync, lstatSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'

const pg='/usr/lib/postgresql/16/bin/psql', db='native_retirement_test', path='/work/pgsock'
const E='fixture-seat', U='owner', M='workspace-manager', host=`host-${E}`, instance=`instance-${E}`
const body='原生回执 / member: café', replyBody='引用确认 / agent: 收到'
const roles=['de_native_app','de_native_read','de_retire_worker','de_native_issuer'] as const
const random=(n=32)=>randomBytes(n).toString('hex')
const passwords=Object.fromEntries(roles.slice(0,2).map(role=>[role,random()]))
const dsn=(role:string)=>`postgresql://${role}${passwords[role]?':'+passwords[role]:''}@localhost/${db}?host=%2Fwork%2Fpgsock`
const sha=(v:string|Buffer)=>createHash('sha256').update(v).digest('hex')
function canonical(v:any):string{
  if(Array.isArray(v))return '['+v.map(canonical).join(',')+']'
  if(v!==null&&typeof v==='object')return '{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}'
  return JSON.stringify(v)
}
const emit=(x:unknown)=>process.stdout.write(JSON.stringify(x)+'\n')
let current='init'
const stage=(name:string)=>{current=name;emit({stage:name})}
const require=(ok:unknown,why:string)=>{if(!ok)throw Error(why)}
const q=(s:string)=>{require(typeof s==='string'&&/^[A-Za-z0-9_.-]{1,96}$/.test(s),'literal');return `'${s}'`}
const childArgs=(uid:string,script:string,...rest:string[])=>[`--reuid=${uid}`,`--regid=${uid}`,'--clear-groups','--no-new-privs',process.execPath,'--import','tsx',script,...rest]
function sql(text:string):string{
  const p=spawnSync('setpriv',['--reuid=11001','--regid=11001','--clear-groups','--no-new-privs',pg,'-XqAt','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose','-h',path,'-U','im','-d',db],{input:text,encoding:'utf8',timeout:30000})
  if(p.status!==0)throw Error('sql-'+(p.stderr?.match(/ERROR:\s+([0-9A-Z]{5})/)?.[1]??'child'))
  return p.stdout.trim()
}
function parseLast(p:string){return JSON.parse(p.trim().split('\n').at(-1)!)}
const stdin=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]()
async function receive(it=stdin){const line=(await it.next()).value;require(typeof line==='string'&&line.length<=32000,'pipe');return JSON.parse(line)}
async function start(mode:string,uid:string,config:unknown){
  const p=spawn('setpriv',childArgs(uid,'native-host.mts',mode),{stdio:['pipe','pipe','ignore']})
  p.stdin.on('error',()=>{})
  const exited=once(p,'exit')
  const it=createInterface({input:p.stdout!,crlfDelay:Infinity})[Symbol.asyncIterator]()
  async function frame(){
    for(let line=await it.next();!line.done;line=await it.next()){
      if(line.value.startsWith('@qa '))return JSON.parse(line.value.slice(4))
    }
    throw Error('listener-pipe')
  }
  p.stdin.write(JSON.stringify(config)+'\n')
  const boot=await frame();require(boot.ready,`listener-${boot.failed??'ready'}`)
  return {async call(cmd:string){p.stdin.write(cmd+'\n');return await frame()},async close(){p.stdin.end('exit\n');const close=await frame();require(close.closed&&(await exited)[0]===0,'listener-close')}}
}
function http(workspace:string,method:string,url:string,token:string,payload?:unknown,read=false){
  const data=payload===undefined?undefined:JSON.stringify(payload)
  return new Promise<{status:number, body:any}>((yes,no)=>{
    const req=request({...(read?{host:'127.0.0.1',port:18443}:{socketPath:'/work/wire/native.sock'}),path:url,method,agent:false,
      headers:{'X-Company-Id':workspace,Authorization:`Bearer ${token}`,...(data?{'Content-Type':'application/json','Content-Length':Buffer.byteLength(data)}:{})}},res=>{
      let raw='';res.setEncoding('utf8');res.on('data',x=>{raw+=x;if(raw.length>1000000)req.destroy(Error('http-bound'))});
      res.on('end',()=>{let value;try{value=JSON.parse(raw)}catch{}yes({status:res.statusCode!,body:value})})
    });req.setTimeout(6500,()=>req.destroy(Error('http-timeout')));req.on('error',no);req.end(data)
  })
}
const dirs=['boot-data','pair-grant','retirement-grant','retirement-secrets','retirement-state']
function disk(){return Object.fromEntries(dirs.map(n=>{
  const path='/volatile/'+n,m=lstatSync(path);
  require(m.uid===0&&m.gid===0&&(m.mode&0o777)===0o700&&m.isDirectory(),'mount-root')
  return [n,Object.fromEntries(readdirSync(path).sort().map(k=>{
    const l=path+'/'+k,s=lstatSync(l,{bigint:true});require(s.isFile()&&s.uid===0n&&s.gid===0n&&(s.mode&0o777n)===0o600n&&s.nlink===1n,'mount-leaf');
    return [k,[sha(readFileSync(l)),String(s.size),String(s.mtimeNs),String(s.ctimeNs),String(s.ino)]]
  }))]
}))}
function scopeFiles({workspace,tenant,container,image,engine,started,run,device,room,deviceToken,sessions,pairId}:any){
  const target={tenant,workspace,employee:E,host,instance}, revision=1,digest=sha('fixture-target:'+run)
  const scope={target,revision,digest}, binding={...scope,computer:device,room}
  const key=generateKeyPairSync('ed25519'), pub=(k:typeof key)=>k.publicKey.export({format:'der',type:'spki'}).subarray(-32).toString('hex')
  const common={public:pub(key),im_base:'http://127.0.0.1:18443',model_base:'http://127.0.0.1:18444/v1'}
  const approval={...scope,...common,owner:U},boot={...binding,...common,device_token:deviceToken}
  const snap={deployment:{...target,revision,digest,computer:device,room},container_id:container,image_id:image,generation:random(16),resources_sha256:sha('isolated-read-fixture:'+run)}
  const s={manage_session:sessions.manager,member_session:sessions.member}
  const grant={format:'de-docker-im-grant/1',grant_id:random(16),owner:U,manager:M,public:common.public,
    executor_public:pub(generateKeyPairSync('ed25519')),engine_id:engine,relay_id:container,relay_started_at:started,
    snapshot_sha256:sha(canonical(snap)),sessions_sha256:sha(canonical(s))}
  const f:Record<string,Record<string,unknown>>={
    'boot-data':{'boot.json':boot},
    'pair-grant':{'approval.json':approval,'sessions.json':{manage_session:sessions.pairManager,member_session:sessions.pairMember},
      'attempt.json':{...scope,owner:U,request_id:pairId,approval_pin:sha(canonical(approval))},
      'done.json':{receipt:{...binding,format:'de-paired/1',owner:U,request_id:pairId},boot_sha256:sha(canonical(boot))}},
    'retirement-grant':{'grant.json':grant}, 'retirement-secrets':{'sessions.json':s},
    'retirement-state':{'workspace.lock':null,'workspace.json':{format:'de-docker-im-workspace/1',workspace}},
  }
  chmodSync('/volatile',0o700)
  for(const [n,leaves] of Object.entries(f)){
    mkdirSync('/volatile/'+n,{mode:0o700})
    for(const [k,value] of Object.entries(leaves))writeFileSync('/volatile/'+n+'/'+k,value===null?'':canonical(value),{mode:0o600,flag:'wx'})
  }
  return ()=>{
    const ticket={format:'de-docker-retire-inspect/1',snapshot:snap,request_id:random(16),grant_id:grant.grant_id,expires:Math.floor(Date.now()/1000)+75}
    return {ticket,signature:sign(null,Buffer.from(canonical(ticket)),key.privateKey).toString('hex')}
  }
}
function persisted(workspace:string,room:string,device:string){
  // SQL hashes include every stored test relation's row version + physical tuple,
  // not just the rows selected by native handlers. Private data never leaves PG/scene.
  const dbRows=sql(`BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
    SELECT format('SELECT %L||'' ''||count(*)||'' ''||encode(sha256(convert_to(COALESCE(string_agg(v,'''' ORDER BY v COLLATE "C"),''''),''UTF8'')),''hex'') FROM (SELECT jsonb_build_array(xmin::text,ctid::text,to_jsonb(t))::text AS v FROM %I.%I t) AS rows;',schemaname||'.'||tablename,schemaname,tablename)
      FROM pg_tables WHERE schemaname IN ('public','de_guard','de_native','qa_inspection') ORDER BY schemaname,tablename
    \\gexec
    SELECT coalesce(jsonb_agg(jsonb_build_array(schemaname,sequencename,last_value) ORDER BY schemaname,sequencename),'[]') FROM pg_sequences WHERE schemaname IN ('public','de_guard','de_native','qa_inspection');
    COMMIT;`)
  const rows=JSON.parse(sql(`SELECT coalesce(json_agg(json_build_array(m.id,m.sequence,m.author_id,m.kind,encode(sha256(convert_to(m.body,'UTF8')),'hex'),
      CASE WHEN x.id IS NOT NULL THEN json_build_array(x.id,x.sequence,x.author_id,x.kind,encode(sha256(convert_to(x.body,'UTF8')),'hex')) END)
      ORDER BY m.sequence),'[]') FROM messages m LEFT JOIN messages x ON x.id=m.quoted_message_id AND x.conversation_id=m.conversation_id
      WHERE m.conversation_id=${q(room)};`))
  const binding=JSON.parse(sql(`SELECT jsonb_build_object(
    'assignment',p.runtime_assignment_id,'employee',p.id,'device',d.id,'last_seen_at',d.last_seen_at,
    'physical_device',d.xmin::text||':'||d.ctid::text,'physical_assignment',p.xmin::text||':'||p.ctid::text,
    'device_live',p.departed_at IS NULL AND d.revoked_at IS NULL AND d.credential_hash IS NOT NULL AND d.kind='local' AND d.status='online'
       AND d.last_seen_at BETWEEN now()-interval '90 seconds' AND now()+interval '5 seconds' AND d.daemon_version='qa-native-read',
    'no_busy',NOT EXISTS (SELECT FROM participants WHERE company_id=p.company_id AND kind='agent' AND departed_at IS NULL AND status IN ('thinking','working','waiting')),
    'ops',(SELECT count(*) FROM de_native.operation),'leases',(SELECT count(*) FROM de_native.lease),
    'models',(SELECT count(*) FROM llm_calls),'agent_runs',(SELECT count(*) FROM agent_runs),
    'private_dm',(SELECT kind='direct' AND members @> jsonb_build_array(${q(E)},${q(U)}) AND jsonb_array_length(members)=2 FROM conversations WHERE id=${q(room)}),
    'members',(SELECT jsonb_agg(participant_id ORDER BY participant_id) FROM conversation_members WHERE conversation_id=${q(room)}),
    'manager_and_member',(SELECT count(*)=2 AND bool_and(NOT u.is_admin AND u.suspended_at IS NULL AND u.deleted_at IS NULL AND
       (m.user_id='owner' AND m.role='member' OR m.user_id='workspace-manager' AND m.role='owner')) FROM company_members m JOIN users u ON u.id=m.user_id WHERE m.company_id=p.company_id AND m.user_id IN ('owner','workspace-manager')),
    'pair',(SELECT count(*)=1 AND bool_and(owner_id='owner' AND actor_id='workspace-manager' AND instance=${q(instance)} AND host=${q(host)}) FROM de_employee_targeted_pair WHERE company_id=p.company_id AND employee_id=p.id AND computer_id=d.id))
    FROM participants p JOIN computers d ON (d.company_id,d.id)=(p.company_id,p.computer_id)
    WHERE p.company_id=${q(workspace)} AND p.id=${q(E)} AND d.id=${q(device)};`))
  const lines=dbRows.split('\n'), tables=Object.fromEntries(lines.slice(0,-1).map(line=>{const [name,n,hash]=line.split(' ');return [name,[Number(n),hash]]}))
  return {binding,rows,history_sha256:sha(canonical(rows)), database_sha256:sha(dbRows),tables,sequences:JSON.parse(lines.at(-1)!)}
}

try{
  stage('input')
  const initial=await receive(), {run,container,image,engine,started}=initial
  require(/^[a-f0-9]{24}$/.test(run)&&/^[a-f0-9]{64}$/.test(container)&&/^sha256:[a-f0-9]{64}$/.test(image)&&/^[A-Za-z0-9:_.-]{8,128}$/.test(engine)&&typeof started==='string','input')
  const workspace='native-'+run, tenant='test-'+run
  let modelRequests=0
  const noModel=createServer((_req,res)=>{++modelRequests;res.writeHead(503);res.end()})
  noModel.listen(18444,'127.0.0.1');await once(noModel,'listening')
  const runtime=random()
  stage('native_schema_seed')
  const seed=spawnSync('setpriv',childArgs('11001','native-seed.mts'),{input:JSON.stringify({workspace,employee:E,database:dsn('im'),runtime})+'\n',encoding:'utf8',timeout:45000})
  const sessions=parseLast(seed.stdout??'{}')
  require(seed.status===0,`seed-${sessions.failed??'exit'}`)
  require(Object.keys(sessions).length===5&&new Set(Object.values(sessions)).size===5&&Object.values(sessions).every(x=>typeof x==='string'&&/^[A-Za-z0-9_-]{43}$/.test(x)),'session-shape')
  stage('native_rotation_schema_and_principals')
  sql(`REVOKE ALL ON DATABASE ${db} FROM PUBLIC; REVOKE CREATE ON SCHEMA public FROM PUBLIC;\n`+
    roles.map(r=>`CREATE ROLE ${r} ${passwords[r]?`LOGIN PASSWORD '${passwords[r]}'`:'NOLOGIN'} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; ${passwords[r]?`GRANT CONNECT ON DATABASE ${db} TO ${r};`:''}`).join('\n')+`
    GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO de_native_app;
    GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO de_native_app;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO de_native_read;
    GRANT UPDATE(last_used_at) ON sessions TO de_native_read;
    GRANT UPDATE(status,status_updated_at) ON participants TO de_native_read;`)
  sql(readFileSync('/input/guard.sql','utf8'));sql(`INSERT INTO de_guard.seats(workspace) VALUES(${q(workspace)})`);sql(readFileSync('/input/isolation.sql','utf8'))
  // Cumora's GET routes attempt a session activity UPDATE and run expired-busy
  // renewal. Keep the original handlers/queries; SQL must physically write zero
  // rows, including session metadata, when called via the read listener's login.
  sql(`CREATE SCHEMA qa_inspection; REVOKE ALL ON SCHEMA qa_inspection FROM PUBLIC;
    CREATE FUNCTION qa_inspection.no_read_write() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
    BEGIN
      IF session_user <> 'de_native_read' THEN RETURN NEW; END IF;
      IF TG_TABLE_NAME='sessions' AND (to_jsonb(NEW)-'last_used_at')=(to_jsonb(OLD)-'last_used_at') THEN RETURN NULL; END IF;
      RAISE EXCEPTION USING ERRCODE='25006',MESSAGE='inspection fixture forbids row writes';
    END $$;
    REVOKE EXECUTE ON FUNCTION qa_inspection.no_read_write() FROM PUBLIC;
    CREATE TRIGGER aaa_qa_no_write BEFORE UPDATE ON sessions FOR EACH ROW EXECUTE FUNCTION qa_inspection.no_read_write();
    CREATE TRIGGER aaa_qa_no_write BEFORE UPDATE ON participants FOR EACH ROW EXECUTE FUNCTION qa_inspection.no_read_write();`)
  stage('targeted_pair_and_valid_heartbeat')
  const setup=await start('setup','11002',{database:dsn('de_native_app'),runtime})
  const call=(m:string,p:string,t:string,b?:unknown)=>http(workspace,m,'/api'+p,t,b)
  const pairId=random(16)
  const paired=await call('POST',`/de/employees/${E}/pair`,sessions.pairManager,{request_id:pairId,host,instance,owner:U})
  require(paired.status===201,`pair-${paired.status}`)
  const {computerId:device,deviceToken}=paired.body
  require(paired.body.companyId===workspace&&paired.body.ownerId===U&&paired.body.employeeId===E&&paired.body.request_id===pairId&&/^[A-Za-z0-9_-]{43}$/.test(deviceToken),'pair-binding')
  require(sql(`SELECT status='offline' AND revoked_at IS NULL FROM computers WHERE id=${q(device)}`)==='t','pre-heartbeat-offline')
  const rt=await call('POST',`/agents/${E}/runtime-token`,deviceToken,{})
  require(rt.status===200&&typeof rt.body?.token==='string',`runtime-${rt.status}`)
  stage('private_dm_and_original_agent_quote')
  const dm=await call('POST','/conversations/direct',sessions.pairMember,{otherId:E}),room=dm.body?.id
  require([200,201].includes(dm.status)&&typeof room==='string',`dm-${dm.status}`)
  const h=`/conversations/${room}/messages`
  const post=await call('POST',h,sessions.pairMember,{body});const original=post.body?.id
  require(post.status===202&&typeof original==='string',`message-${post.status}`)
  const quote=await http(workspace,'POST','/runtime/cli',rt.body.token,{argv:['reply',room,'--quote',original,'--',replyBody]});const quoted=quote.body?.sideEffects?.[0]?.messageId
  require(quote.status===200&&quote.body?.ok===true&&typeof quoted==='string'&&quoted!==original,`quote-${quote.status}`)
  const hidden=await call('GET',h,sessions.peer)
  require(hidden.status===404,`peer-history-${hidden.status}`)
  const beat=await call('POST','/computers/heartbeat',deviceToken,{version:'qa-native-read'})
  require(beat.status===200&&beat.body?.ok===true,`heartbeat-${beat.status}`)
  await setup.close()
  stage('get_only_listener_and_private_fixture')
  const reader=await start('read','11003',{database:dsn('de_native_read'),runtime,workspace,room,manager:sessions.manager,member:sessions.member})
  const denied=(await http(workspace,'POST','/api/computers/heartbeat',sessions.manager,{},true)).status
  const off=(await http(workspace,'GET','/api/not-in-allowlist',sessions.member,undefined,true)).status
  const wrong=(await http(workspace,'GET','/api/computers',sessions.member,undefined,true)).status
  require(denied===405&&off===405&&wrong===405,'listener-controls')
  const controls=(await reader.call('wire')).wire
  require(controls.length===3&&controls.every((x:any)=>!x.allowed&&x.status===405),'listener-controls-audit')
  const issue=scopeFiles({workspace,tenant,container,image,engine,started,run,device,room,deviceToken,sessions,pairId})
  stage('before_readback')
  const before=persisted(workspace,room,device), beforeDisk=disk()
  const facts=before.binding
  require(facts?.device_live&&facts.no_busy&&facts.ops===0&&facts.leases===0&&facts.models===0&&facts.agent_runs===0&&facts.private_dm&&facts.pair&&facts.manager_and_member&&facts.assignment&&facts.members.length===2&&facts.members.includes(E)&&facts.members.includes(U),'physical-fixture')
  const expect=[[original,1,U,'text',sha(body),null],[quoted,2,E,'text',sha(replyBody),[original,1,U,'text',sha(body)]]]
  require(canonical(before.rows)===canonical(expect),'original-history-sql')
  require(modelRequests===0,'model-requests-before')
  const signed=issue()
  emit({ready:true,frame:signed,before,scope_manifest_sha256:sha(canonical(beforeDisk)),journal_leaves:Object.keys(beforeDisk['retirement-state']),controls,history_source:{room,original,quoted,peer_status:hidden.status,heartbeat_status:beat.status}})
  // No more fixture writes after publishing ready. The host never resends this ticket.
  const readback=await receive();require(readback.op==='readback','readback-command')
  stage('after_readback')
  const wire=(await reader.call('wire')).wire
  await reader.close() // Drains authentication activity (suppressed by the QA trigger).
  const after=persisted(workspace,room,device), afterDisk=disk()
  emit({after,wire,model_requests:modelRequests,scope_manifest_sha256:sha(canonical(afterDisk)),journal_leaves:Object.keys(afterDisk['retirement-state']),database_unchanged:canonical(before)===canonical(after),mounts_unchanged:canonical(beforeDisk)===canonical(afterDisk)})
  const end=await receive();require(end.op==='close','cleanup-command')
  noModel.close();emit({closed:true});process.exit(0)
}catch(e){const reason=e instanceof Error&&/^[A-Za-z0-9_-]{1,60}$/.test(e.message)?e.message:'exception';emit({failure:current,reason});process.exit(1)}
