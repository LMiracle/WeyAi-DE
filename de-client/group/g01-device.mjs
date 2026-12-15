// Opt-in G01 synthetic seat, not a general Cumora CLI or a resident service.
// The launcher owns the read-only mounts and file isolation. The only input on
// stdin is the bootstrap frame; after EOF, turns originate in native room reads.
import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {lstatSync, readFileSync} from 'node:fs';
import {request} from 'node:http';
import {join} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {addAbortSignal} from 'node:stream';
import {pathToFileURL} from 'node:url';
import {groupDecision} from './addressing.mjs';

const SALES = 'A-sales', FINANCE = 'A-finance';
const ROOM_TAIL = 20; // Native messages default; also used by --de-snapshot.
const REQUEST_MS = 8000, POLL_MS = 750, TURN_MS = 60000, RUN_MS = 180000;
const MAX_JSON = 2 << 20;
const HEARTBEAT_MS = 25000;
const ASSIGNED = '/api/computers/me/agents?providerProfiles=1';
const TURN_ENV = {HOME:'/state',PATH:'/usr/bin:/bin',LANG:'C.UTF-8',TMPDIR:'/tmp'};
const cursorId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const id = x => typeof x === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(x);
const roomId = x => id(x) && !x.includes(':');
const ownKeys = (x, keys) => x !== null && typeof x === 'object' && !Array.isArray(x) &&
  Object.keys(x).length === keys.length && keys.every(k=>Object.hasOwn(x,k));
function need(check, code) { if (!check) throw new Error(code); }
function parse(bytes) { return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes)); }

async function readJson(stream, limit) {
  let size = 0;
  const chunks = [];
  for await (const value of stream) {
    const chunk = Buffer.from(value);
    size += chunk.length;
    need(size<=limit,'FRAME_LIMIT');
    chunks.push(chunk);
  }
  return parse(Buffer.concat(chunks,size));
}

function readSeat(path) {
  const file = lstatSync(path);
  need(file.isFile() && file.size>0 && file.size<=8192,'CONFIG_FILE');
  const c = parse(readFileSync(path));
  need(ownKeys(c,['org','employee','group','dm','human','employees','instance']) &&
    c.org==='A' && [SALES,FINANCE].includes(c.employee) && c.human==='A-backup' &&
    roomId(c.group) && id(c.instance) && (c.dm===null || (c.employee===SALES && roomId(c.dm) && c.dm!==c.group)) &&
    Array.isArray(c.employees) && c.employees.length===2 &&
    c.employees.every(e=>ownKeys(e,['id','aliases']) && [SALES,FINANCE].includes(e.id) &&
      Array.isArray(e.aliases) && e.aliases.length>=1 && e.aliases.length<=8 &&
      e.aliases.every(a=>typeof a==='string' && a.length>=1 && a.length<=48 && a===a.trim() && !/\p{C}/u.test(a))) &&
    c.employees[0].id!==c.employees[1].id,'CONFIG');
  return c;
}

function bootFrame(b) {
  need(ownKeys(b,['im','computer','token']) && typeof b.im==='string' &&
    /^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}$/.test(b.im) && Number(b.im.slice(17))<=65535 &&
    id(b.computer) && typeof b.token==='string' && /^[!-~]{1,2048}$/.test(b.token),'BOOT');
  return b;
}

// Use direct HTTP with no redirects, connection reuse, environment proxy, or URL
// supplied by an event/model. Each call site constructs a fixed native operation.
function nativeRequest(im,path,org,token,signal,json) {
  const body = json===undefined ? null : JSON.stringify(json);
  const headers = {'x-company-id':org,authorization:`Bearer ${token}`};
  if (body!==null) Object.assign(headers,{'content-type':'application/json','content-length':Buffer.byteLength(body)});
  return new Promise((resolve,reject)=>{
    const req = request(im+path,{agent:false,headers,method:body===null?'GET':'POST',signal},res=>{
      if (res.statusCode===200) resolve(res);
      else { res.destroy(); reject(new Error('IM_HTTP')); }
    });
    req.on('error',reject);
    req.end(body);
  });
}

function rows(value) {
  need(Array.isArray(value) && value.length<=ROOM_TAIL,'HISTORY');
  const ids = new Set();
  let last = 0;
  for (const row of value) {
    need(id(row?.id) && !ids.has(row.id) && id(row.author_id) && typeof row.kind==='string' &&
      Number.isSafeInteger(row.sequence) && row.sequence>last,'HISTORY');
    ids.add(row.id); last = row.sequence;
  }
  return value;
}

const plain = r => r?.kind==='text' && typeof r.body==='string' && r.body.trim() && r.body.length<=4000 &&
  r.attachment==null && (r.attachments==null || (Array.isArray(r.attachments) && !r.attachments.length)) && r.poll==null;
const sameOrigin = (a,b) => plain(a) && plain(b) && a.id===b.id && a.author_id===b.author_id &&
  a.sequence===b.sequence && a.body===b.body && a.created_at===b.created_at &&
  (a.quoted_message_id??null)===(b.quoted_message_id??null);
const rosterKey = members=>JSON.stringify(members.map(m=>[m.id,m.kind]).sort());

function openProgress(dir,scope) {
  const key = createHash('sha256').update(JSON.stringify(scope)).digest('hex');
  const path = join(dir,`g01-${key}.sqlite`);
  const file = lstatSync(path,{throwIfNoEntry:false});
  need(!file || file.isFile(),'STATE_FILE');
  const db = new DatabaseSync(path);
  try {
    db.exec(`PRAGMA busy_timeout=1500; PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS room_progress (
        room TEXT PRIMARY KEY, seen INTEGER NOT NULL CHECK(seen>=0), claimed_origin TEXT, claimed_seq INTEGER
      ) STRICT;`);
    const init = db.prepare('INSERT OR IGNORE INTO room_progress(room,seen) VALUES(?,?)');
    const read = db.prepare('SELECT seen FROM room_progress WHERE room=?');
    const advance = db.prepare('UPDATE room_progress SET seen=? WHERE room=? AND seen=?');
    // One atomic, durable write BEFORE starting the child. The high-water mark
    // subsumes earlier claims, including an uncertain send or interrupted turn.
    const claim = db.prepare('UPDATE room_progress SET seen=?,claimed_origin=?,claimed_seq=? WHERE room=? AND seen=?');
    return {
      init: (room,seq)=>init.run(room,seq),
      seen: room=>read.get(room).seen,
      advance: (room,from,to)=>advance.run(to,room,from).changes===1,
      claim: (room,from,row)=>claim.run(row.sequence,row.id,row.sequence,room,from).changes===1,
      close: ()=>db.close(),
    };
  } catch (error) { db.close(); throw error; }
}

// SSE ids/body/steer content are never origin evidence. A message.new wake only
// selects one already-authorized room for a history scan; source labels the
// scan trigger, not a claimed message-to-SSE correlation.
async function receiveWake(stream,onReady,onWake) {
  const dec = new TextDecoder('utf-8',{fatal:true});
  let rest = '', name = '', data = [];
  for await (const chunk of stream) {
    rest += dec.decode(chunk,{stream:true});
    need(rest.length<=65536,'WAKE_FRAME');
    let offset;
    while ((offset=rest.indexOf('\n'))!==-1) {
      const line = rest.slice(0,offset).replace(/\r$/,'');
      rest = rest.slice(offset+1);
      if (line.startsWith('event:')) name=line.slice(6).trim();
      else if (line.startsWith('data:')) {
        need(data.length<8,'WAKE_FRAME'); data.push(line.slice(5).trimStart());
      } else if (line==='') {
        if (data.length && (name==='ready' || name==='wake')) {
          const frame = JSON.parse(data.join('\n'));
          if (name==='ready') onReady(frame);
          else if (frame?.kind==='wake' && frame.reason==='message.new') onWake(frame.conversationId);
        }
        name=''; data=[];
      }
    }
  }
  throw new Error('WAKE_CLOSED');
}

function turnProof(value, secrets) {
  need(ownKeys(value,['answer','session','calls','model_requests','sdk_exit']) &&
    typeof value.answer==='string' && value.answer.trim() && Buffer.byteLength(value.answer)<=32768 &&
    id(value.session) && Array.isArray(value.calls) && value.calls.length<=32 &&
    Number.isSafeInteger(value.model_requests) && value.model_requests>=0 && value.sdk_exit===0,'TURN_PROOF');
  const answer = value.answer.trim();
  // Upstream strips --as even after --, and strips tool-call markup from reply bodies.
  need(!/^--as(?:=|$)/u.test(answer) && !/<\/?(?:tool_call|function_call)>/iu.test(answer),'TURN_ANSWER');
  const calls = value.calls.map(call=>{
    need(ownKeys(call,['id','result_sha256','read_files']) && id(call.id) &&
      typeof call.result_sha256==='string' && /^[a-f0-9]{64}$/.test(call.result_sha256) &&
      Array.isArray(call.read_files) && call.read_files.length<=16 && call.read_files.every(roomId),'TURN_PROOF');
    return {id:call.id,result_sha256:call.result_sha256,read_files:call.read_files};
  });
  need(!secrets.some(s=>answer.includes(s) || value.session.includes(s) ||
    calls.some(c=>c.id.includes(s) || c.read_files.some(f=>f.includes(s)))),'TURN_SECRET');
  return {answer,calls,model_requests:value.model_requests,sdk_exit:value.sdk_exit,session:value.session};
}

async function runTurn(spawnTurn, input, signal, secrets) {
  const deadline = AbortSignal.any([signal,AbortSignal.timeout(TURN_MS)]);
  deadline.throwIfAborted();
  const child = spawnTurn('/usr/bin/python3',['-IB','/app/turn.py'],{
    cwd:'/state',env:{...TURN_ENV},shell:false,stdio:['pipe','pipe','ignore'],
  });
  const kill = ()=>child.kill('SIGKILL');
  const exit = new Promise((resolve,reject)=>{
    child.once('error',reject);
    child.once('close',(code,sig)=>code===0 && !sig ? resolve() : reject(new Error('TURN_EXIT')));
    child.stdin.on('error',reject);
  });
  deadline.addEventListener('abort',kill,{once:true});
  try {
    child.stdin.write(JSON.stringify(input)); child.stdin.end();
    const [value] = await Promise.all([readJson(child.stdout,128 << 10),exit]);
    deadline.throwIfAborted();
    return turnProof(value,secrets);
  } catch (error) { kill(); throw error; }
  finally { deadline.removeEventListener('abort',kill); }
}

// Dependency injection is for local module tests only. The CLI entry has no
// args/env overrides and always uses the fixed config/state paths and child.
export async function runDevice({stdin=process.stdin,configPath='/cfg/seat.json',stateDir='/state',
  signal: stopSignal=new AbortController().signal,emit=x=>console.log(JSON.stringify(x)),
  pollMs=POLL_MS,spawnTurn=spawn,groupPolicy=null}={}) {
  const lifetime = new AbortController();
  const signal = AbortSignal.any([stopSignal,lifetime.signal,AbortSignal.timeout(RUN_MS)]);
  const b = bootFrame(await readJson(addAbortSignal(signal,stdin),8192));
  const c = readSeat(configPath);
  const roomKinds = new Map([[c.group,'group'],...(c.dm===null?[]:[[c.dm,'direct']])]);
  const json = async (path,token,body)=>readJson(await nativeRequest(b.im,path,c.org,token,
    AbortSignal.any([signal,AbortSignal.timeout(REQUEST_MS)]),body),MAX_JSON);
  async function checkAssignment() {
    const assigned = await json(ASSIGNED,b.token);
    need(Array.isArray(assigned) && assigned.length===1 && assigned[0]?.id===c.employee,'ASSIGNMENT');
  }
  await checkAssignment();
  const {token:jwt} = await json(`/api/agents/${c.employee}/runtime-token`,b.token,{});
  need(typeof jwt==='string' && jwt.length<=8192 && /^[\w-]+\.[\w-]+\.[\w-]+$/.test(jwt) && jwt!==b.token,'IDENTITY');
  const native = argv=>json('/runtime/cli',jwt,{argv});
  async function nativeRead(argv) {
    const result = await native(argv);
    need(result?.ok===true && result.exitCode===0 && typeof result.text==='string','IM_READ');
    return JSON.parse(result.text);
  }
  const who = await nativeRead(['whoami','--json']); // The server authenticates this exact JWT.
  const claims = parse(Buffer.from(jwt.split('.')[1],'base64url'));
  need(who?.kind==='agent' && who.id===c.employee && claims?.sub===c.employee && claims.scope==='agent-runner' &&
    claims.companyId===c.org && claims.computerId===b.computer && id(claims.assignmentId),'IDENTITY');
  const list = await nativeRead(['conversations','--json']); // metadata only; no histories outside roomKinds
  need(Array.isArray(list) && [...roomKinds].every(([room,kind])=>{
    const found = list.filter(r=>r?.id===room); return found.length===1 && found[0].kind===kind;
  }),'ROOM_TYPE');

  async function authority(room) {
    const [members,active] = await Promise.all([
      nativeRead(['members',room,'--json']), nativeRead(['participants','--json']),
    ]);
    need(Array.isArray(members) && Array.isArray(active),'ROOM_AUTHORITY');
    const current = new Map(active.map(m=>[m?.id,m?.kind]));
    const byId = new Map(members.map(m=>[m?.id,m?.kind]));
    need(current.size===active.length && byId.size===members.length &&
      current.get(c.employee)==='agent' && byId.get(c.employee)==='agent' &&
      current.get(c.human)==='human' && byId.get(c.human)==='human' &&
      (room!==c.dm || members.length===2),'ROOM_AUTHORITY');
    return members.filter(m=>id(m?.id) && current.get(m.id)===m.kind)
      .map(({id,kind})=>({id,kind}));
  }
  const history = async room=>rows(await nativeRead(['messages',room,'--json']));
  async function groupSnapshot(room) {
    const snap = await nativeRead(['messages',room,'--json','--de-snapshot']);
    need(typeof snap?.cursor==='string' && cursorId.test(snap.cursor),'SNAPSHOT');
    return {cursor:snap.cursor,messages:rows(snap.messages)};
  }
  async function snapshot(room,root,full=false) {
    const snap=await groupSnapshot(room);
    need(sameOrigin(root,snap.messages.find(m=>m.id===root.id)),'ORIGIN_CHANGED');
    return full?snap:snap.cursor;
  }
  function decision(room, origin, members) {
    if(groupPolicy) return room===c.group?groupPolicy.route(c,origin,members):{action:'yield'};
    if (room===c.dm) return {action:'work',text:origin.body};
    return groupDecision({employeeId:c.employee,config:{orgId:c.org,groupId:room,employees:c.employees},
      room:{id:room,orgId:c.org,members},event:{orgId:c.org,groupId:room,kind:origin.kind,text:origin.body,authorId:origin.author_id}});
  }
  async function send(room,origin,answer,cursor) {
    const result = await native(['reply',room,'--quote',origin.id,...(cursor===null?[]:['--de-cursor',cursor]),'--',answer]);
    const effect = result?.sideEffects?.[0];
    need(result?.ok===true && result.exitCode===0 && Array.isArray(result.sideEffects) && result.sideEffects.length===1 &&
      effect?.event==='message.posted' && id(effect.messageId) && effect.messageId!==origin.id &&
      effect.companyId===c.org && effect.conversationId===room && effect.authorId===c.employee &&
      effect.quotedMessageId===origin.id,'REPLY_UNVERIFIED');
    const sent = (await history(room)).find(x=>x.id===effect.messageId);
    need(sent?.author_id===c.employee && sent.kind==='text' && sent.quoted_message_id===origin.id && sent.body===answer,'REPLY_UNVERIFIED');
    return sent.id;
  }
  const heartbeat = async()=>need((await json('/api/computers/heartbeat',b.token,{version:'weyai-de-g01/1'}))?.ok===true,'HEARTBEAT');

  const pending = new Set(), uncertainRooms = new Set();
  let progress, reader, stream, streamError, ready = false, notify = ()=>{};
  const streamBoot = Promise.withResolvers();
  streamBoot.promise.catch(()=>{});
  try {
    // No room history/state, and certainly no turn, is opened on bad binding.
    for (const room of roomKinds.keys()) await authority(room);
    await heartbeat();
    const startup = setTimeout(()=>{streamBoot.reject(new Error('WAKE_TIMEOUT')); lifetime.abort();},REQUEST_MS);
    try {
      stream = await nativeRequest(b.im,'/runtime/wake-stream',c.org,jwt,signal);
      need(/^text\/event-stream(?:\s*;|$)/i.test(stream.headers['content-type']??''),'WAKE_TYPE');
      reader = receiveWake(stream,frame=>{
        need(!ready && frame?.agentId===c.employee,'WAKE_IDENTITY');
        ready=true; streamBoot.resolve();
      },room=>{
        if (ready && roomKinds.has(room)) {pending.add(room);notify();}
      }).catch(error=>{streamError=error;streamBoot.reject(error);notify();});
      await streamBoot.promise;
    } finally {clearTimeout(startup);}
    progress = openProgress(stateDir,[c.org,c.employee,b.computer,claims.assignmentId,c.group,c.dm,c.human]);
    for (const room of roomKinds.keys()) {
      // Fresh placement starts NOW, not at the start of the old room history.
      // Ordinary messages are needed for an empty group (no snapshot cursor yet).
      const seen = (await history(room)).at(-1)?.sequence??0;
      progress.init(room,seen);
    }
    signal.throwIfAborted();
    if (streamError) throw streamError;
    emit({event:'ready',employee:c.employee,computer:b.computer});

    function observed(room,origin,source,action,reply=null,proof=null,invalidation=null) {
      emit({event:'observed',employee:c.employee,room,origin:origin.id,source,action,reply,
        calls:proof?.calls??[],model_requests:proof?.model_requests??0,sdk_exit:proof?.sdk_exit??null,session:proof?.session??null,
        ...(invalidation?{invalidation}:{})});
    }
    async function scan(room,source) {
      if (uncertainRooms.has(room)) return;
      const messages = await history(room);
      let seen = progress.seen(room);
      for (const origin of messages) {
        if (origin.sequence<=seen) continue;
        // A truncated/deleted interval cannot be replayed reliably in this pilot.
        if (origin.sequence!==seen+1) { progress.advance(room,seen,messages.at(-1).sequence); return; }
        const step = ()=>progress.advance(room,seen,origin.sequence);
        if (origin.author_id!==c.human || !plain(origin)) {
          if (!step()) return;
          if(groupPolicy && room===c.group && c.employees.some(e=>e.id===origin.author_id)) observed(room,origin,source,'ignored-agent');
        } else {
          let members, route, cursor = null;
          try {
            if (room===c.group) cursor=await snapshot(room,origin);
            members=await authority(room);
            route=decision(room,origin,members);
            if (route.action==='work' || route.action==='clarify') {
              await checkAssignment();
              if(groupPolicy){
                // Wait BEFORE tool use or drafting. Never refresh a completed draft's cursor.
                const until=Date.now()+12000;let previous=null;
                while(true){
                  signal.throwIfAborted();const snap=await snapshot(room,origin,true);
                  const stage=groupPolicy.stage(origin,snap.messages,route.after);
                  need(stage!=='hold' && !(stage==='wait' && previous && previous!==snap.cursor),'ROOT_SUPERSEDED');
                  if(stage==='ready' || Date.now()>=until){cursor=snap.cursor;break;}
                  previous=snap.cursor;await new Promise(resolve=>setTimeout(resolve,180));
                }
                need(rosterKey(await authority(room))===rosterKey(members),'ROSTER_CHANGED');await checkAssignment();
              }
            }
          } catch {
            if (step()) observed(room,origin,source,'held');
            return;
          }
          if (route.action!=='work' && !(groupPolicy && route.action==='clarify')) {
            if (!step()) return;
            observed(room,origin,source,'yield');
          } else {
            signal.throwIfAborted();
            if (!progress.claim(room,seen,origin)) return;
            let proof, reply;
            try {
              const clarification=groupPolicy && route.action==='clarify';
              if(!clarification) proof = await runTurn(spawnTurn,{room,text:route.text,employee:c.employee,org:c.org,instance:c.instance},signal,[b.token,jwt]);
              await checkAssignment();
              // Only an equality check uses the second read. The send always has
              // the first cursor; the server atomically rejects a later race.
              if (room===c.group) {
                const now=await groupSnapshot(room), row=now.messages.find(m=>m.id===origin.id);
                if(now.cursor!==cursor){
                  // A valid newer snapshot BEFORE issuing any send is not ambiguous delivery.
                  // Retire only this already-claimed origin. Start fresh on the next scan.
                  observed(room,origin,source,'held',null,proof,{stage:'before_send',from:cursor,to:now.cursor,
                    origin:!row?'absent':sameOrigin(origin,row)?'unchanged':'changed'});
                  return;
                }
                need(sameOrigin(origin,row),'ORIGIN_CHANGED');
              }
              else need(sameOrigin(origin,(await history(room)).find(r=>r.id===origin.id)),'ORIGIN_CHANGED');
              const current = await authority(room);
              const again = decision(room,origin,current);
              need(rosterKey(members)===rosterKey(current) && again.action===route.action && again.text===route.text && again.after===route.after,'ROUTE_CHANGED');
              reply = await send(room,origin,clarification?groupPolicy.question:proof.answer,cursor);
            } catch { uncertainRooms.add(room); /* No retry/fallback after an uncertain send. */ }
            observed(room,origin,source,reply?(route.action==='clarify'?'clarified':'posted'):'held',reply??null,proof);
            if (!reply) return;
          }
        }
        seen=origin.sequence;
      }
    }
    let pollAt = Date.now()+pollMs, heartbeatAt = Date.now()+HEARTBEAT_MS;
    while (!signal.aborted && !streamError) {
      const wakes = [...pending]; pending.clear();
      for (const room of wakes) await scan(room,'wake');
      if (Date.now()>=pollAt) {
        if (!wakes.includes(c.group)) await scan(c.group,'history-catchup');
        pollAt=Date.now()+pollMs;
      }
      if (Date.now()>=heartbeatAt) {await heartbeat();heartbeatAt=Date.now()+HEARTBEAT_MS;}
      if (pending.size || signal.aborted || streamError) continue;
      await new Promise(resolve=>{
        const wake = ()=>{ clearTimeout(timer); signal.removeEventListener('abort',wake); notify=()=>{};resolve(); };
        const timer = setTimeout(wake,Math.max(0,Math.min(pollAt,heartbeatAt)-Date.now()));
        notify=wake;signal.addEventListener('abort',wake,{once:true});
      });
    }
    if (!signal.aborted && streamError) throw streamError;
  } finally {
    lifetime.abort(); stream?.destroy(); await reader;
    progress?.close();
  }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href===import.meta.url) {
  runDevice().catch(error=>{
    const code = /^[A-Z_]{3,32}$/.test(error?.message??'') ? error.message : 'WORKER_ERROR';
    console.log(JSON.stringify({event:'stopped',code}));
    process.exitCode=2;
  });
}
