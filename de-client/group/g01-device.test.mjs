import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {createServer} from 'node:http';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {PassThrough} from 'node:stream';
import {setTimeout as sleep} from 'node:timers/promises';
import {test} from 'node:test';
import {fileURLToPath} from 'node:url';
import {runDevice} from './g01-device.mjs';
import {cooperation} from './cooperation.mjs';

const sales = 'A-sales', finance = 'A-finance', human = 'A-backup';
const group = 'group-a', dm = 'direct-a', other = 'group-other';
const device = 'comp-device', deviceToken = 'fixture-device-token';
const r1 = 'a1000000-0000-0000-0000-000000000001';
const r2 = 'a1000000-0000-0000-0000-000000000002';
const proof = {answer:'本周退款30元。',session:'de-fixture',calls:[{
  id:'call:1',result_sha256:'f'.repeat(64),read_files:['sales.csv','refunds.csv'],
}],model_requests:2,sdk_exit:0};
const greeting = {answer:'你好，我是销售。',session:'de-greeting',calls:[],model_requests:1,sdk_exit:0};
const quiet = {reply:null,calls:[],model_requests:0,sdk_exit:null,session:null};
const fixtureEnv = {HOME:'/state',PATH:'/usr/bin:/bin',LANG:'C.UTF-8',TMPDIR:'/tmp'};
const hermesScratch = process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA,'hermes','cache','scratch');
const scratch = process.env.G01_TEST_SCRATCH ?? (hermesScratch && existsSync(hermesScratch) ? hermesScratch : tmpdir());

async function until(predicate) {
  const end = Date.now()+4000;
  do { const result = predicate(); if (result) return result; await sleep(5); } while (Date.now()<end);
  assert.fail('expected fixture milestone was not reached');
}

async function fixture(t, {employee=finance, config={}, computer=device, assignment='placement-1', assigned,
                           cwd, onSnapshot, onReply, onTurn, pollMs=100, groupPolicy=null}={}) {
  const cfg = {org:'A',employee,group,dm:employee===sales?dm:null,human,employees:[
    {id:sales,aliases:['销售']},{id:finance,aliases:['财务']},
  ],instance:'fixture-'+employee,...config};
  const work = cwd ?? mkdtempSync(join(scratch,'g01-device-'));
  const configPath = join(work, 'seat-'+employee+'.json');
  writeFileSync(configPath, JSON.stringify(cfg));
  const claims = {sub:employee,companyId:'A',computerId:computer,assignmentId:assignment,scope:'agent-runner'};
  const jwt = `header.${Buffer.from(JSON.stringify(claims)).toString('base64url')}.signature`;
  const history = {[group]:[],[dm]:[],[other]:[]};
  const agent = id=>({id,kind:'agent'}), person = id=>({id,kind:'human'});
  const members = {[group]:[agent(sales),agent(finance),person(human),person('A-peer')],
                   [dm]:[agent(sales),person(human)]};
  const active = [agent(sales),agent(finance),person(human),person('A-peer')];
  const rights = {[group]:'group',[dm]:'direct',[other]:'group'};
  const streams = new Set(), requests = [], logs = [], attempts = [], turns = [], events = [], errors = [];
  let assign = assigned ?? [{id:employee}], revision = r1, snapshotCount = 0;
  const add = (room,id,body,author_id=human,extra={})=>{
    const row = {id,author_id,body,kind:'text',sequence:(history[room].at(-1)?.sequence??0)+1,
      quoted_message_id:null,created_at:'2026-12-01T00:00:00Z',attachment:null,attachments:[],...extra};
    history[room].push(row);
    return row;
  };
  const sendFrame = (name,data)=>{
    for (const stream of streams) stream.write(`event: ${name}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`);
  };
  const wake = (room=group, extra={})=>sendFrame('wake',{kind:'wake',reason:'message.new',conversationId:room,...extra});
  const server = createServer(async (req,res)=>{
    try {
      assert.equal(req.headers['x-company-id'],'A');
      requests.push(req.url);
      const write = data=>{ res.setHeader('content-type','application/json');res.end(JSON.stringify(data)); };
      const ok = x=>write({ok:true,exitCode:0,text:JSON.stringify(x),sideEffects:[]});
      const no = text=>write({ok:false,exitCode:2,text,sideEffects:[]});
      let raw='';for await (const part of req) raw+=part;
      const body = raw?JSON.parse(raw):undefined;
      assert.equal(req.headers.authorization,'Bearer '+(req.url.startsWith('/api/')?deviceToken:jwt));
      if (req.url==='/api/computers/me/agents?providerProfiles=1') {assert.equal(req.method,'GET');return write(assign);}
      if (req.url===`/api/agents/${employee}/runtime-token`) {assert.deepEqual(body,{});return write({token:jwt});}
      if (req.url==='/api/computers/heartbeat') return write({ok:true});
      if (req.url==='/runtime/wake-stream') {
        streams.add(res);res.on('close',()=>streams.delete(res));
        res.setHeader('content-type','text/event-stream');
        res.write('event: rea');res.write(`dy\r\ndata: {"agentId":"${employee}"}\r\n\r\n`);
        return;
      }
      assert.equal(req.url,'/runtime/cli');assert.deepEqual(Object.keys(body),['argv']);
      const [cmd,room,...args] = body.argv;
      logs.push(body.argv);
      if (cmd==='whoami') return ok(agent(employee));
      if (cmd==='conversations') return ok(Object.entries(rights).map(([id,kind])=>({id,kind})));
      if (cmd==='participants') return ok(active);
      assert.ok(room===cfg.group || room===cfg.dm, 'only fixed rooms can be read/written');
      if (cmd==='members') return ok(members[room]);
      if (cmd==='messages') {
        if (args.includes('--de-snapshot')) {
          if (!history[room].length) return no('DE_GROUP_SNAPSHOT_UNAVAILABLE');
          snapshotCount++;
          if (onSnapshot?.({snapshotCount,history,revision:x=>revision=x})===false) return no('DE_GROUP_SNAPSHOT_UNAVAILABLE');
          return ok({cursor:revision,messages:history[room].slice(-20)});
        }
        return ok(history[room].slice(-20));
      }
      assert.equal(cmd,'reply');
      attempts.push(body.argv);
      if (onReply?.({attempt:body.argv,history,revision,res,no})) return;
      const quote = args[1], answer = args.at(-1);
      const sent = add(room,`reply-${attempts.length}`,answer,employee,{quoted_message_id:quote});
      return write({ok:true,exitCode:0,sideEffects:[{event:'message.posted',messageId:sent.id,
        companyId:'A',authorId:employee,conversationId:room,quotedMessageId:quote}]});
    } catch (err) {errors.push(err);res.destroy();}
  });
  server.listen(0,'127.0.0.1');await once(server,'listening');
  const stops = [];
  t.after(async ()=>{
    await Promise.all(stops.map(stop=>stop()));
    server.closeAllConnections();await new Promise(resolve=>server.close(resolve));
    if (!cwd) rmSync(work,{recursive:true,force:true});
    assert.deepEqual(errors,[]);
  });
  const boot = {im:`http://127.0.0.1:${server.address().port}`,computer,token:deviceToken};
  function start({input=boot,end=true}={}) {
    const stdin = new PassThrough();const abort = new AbortController();
    const finished = runDevice({stdin,configPath,stateDir:work,signal:abort.signal,groupPolicy,
      emit:event=>events.push(event),pollMs, spawnTurn(command,args,options) {
        assert.equal(command,'/usr/bin/python3');assert.deepEqual(args,['-IB','/app/turn.py']);
        assert.deepEqual(options.env,fixtureEnv);assert.equal(options.shell,false);
        assert.deepEqual(options.stdio,['pipe','pipe','ignore']);
        const out = onTurn?.({members,active,history,assign:x=>assign=x,revision:x=>revision=x}) ?? (employee===sales ? greeting : proof);
        const child = spawn(process.execPath,['-e',`let b='';process.stdin.on('data',x=>b+=x);process.stdin.on('end',()=>{JSON.parse(b);process.stdout.write(${JSON.stringify(JSON.stringify(out))});});`],
          {stdio:options.stdio,env:options.env,shell:false,windowsHide:true});
        const write = child.stdin.write.bind(child.stdin);
        child.stdin.write = (chunk,...rest)=>{ turns.push(JSON.parse(chunk));return write(chunk,...rest); };
        return child;
      },
    });
    finished.catch(()=>{});
    stdin.write(JSON.stringify(input));if(end)stdin.end();
    const stop = async()=>{abort.abort();stdin.destroy();await finished.catch(()=>{});};
    stops.push(stop);
    return {stdin,finished,stop,ready:()=>until(()=>events.find(e=>e.event==='ready'))};
  }
  const observed = origin=>until(()=>events.find(e=>e.event==='observed' && e.origin===origin));
  return {boot,start,work,add,wake,sendFrame,history,rights,members,active,requests,logs,attempts,turns,events,observed};
}

test('stdin EOF gates boot; wrong device and wrong assignment never touch room history or state', async t=>{
  const f=await fixture(t);
  const p=f.start({input:{...f.boot,computer:'comp-other'},end:false});
  await sleep(45);assert.deepEqual(f.requests,[]);p.stdin.end();
  await assert.rejects(p.finished,/IDENTITY/);
  assert.ok(!f.logs.some(a=>a[0]!=='whoami'));
  assert.deepEqual(readdirSync(f.work),['seat-A-finance.json']);
  const extra=f.start({input:{...f.boot,origin:'fake',text:'fake'}});
  await assert.rejects(extra.finished,/BOOT/);
  assert.equal(f.requests.filter(p=>p.includes('runtime-token')).length,1);
  const wrong=await fixture(t,{assigned:[{id:sales}]});
  await assert.rejects(wrong.start().finished,/ASSIGNMENT/);
  assert.deepEqual(wrong.requests,['/api/computers/me/agents?providerProfiles=1']);
});

test('actual CLI rejects non-loopback boot and only reports a safe error code',async ()=>{
  const entry=fileURLToPath(new URL('./g01-device.mjs',import.meta.url));
  const p=spawn(process.execPath,[entry],{stdio:['pipe','pipe','ignore'],windowsHide:true});
  const exit=once(p,'close');
  p.stdin.end(JSON.stringify({im:'http://192.0.2.1:42',computer:device,token:deviceToken}));
  let text='';for await(const part of p.stdout) text+=part;
  assert.deepEqual(await exit,[2,null]);
  assert.deepEqual(JSON.parse(text),{event:'stopped',code:'BOOT'});
});

test('native wake is only a hint; allowlisted history, one group turn, conditional write then readback', async t=>{
  const f=await fixture(t,{pollMs:1000});
  const p=f.start();
  assert.deepEqual(await p.ready(),{event:'ready',employee:finance,computer:device});
  assert.equal(f.logs.filter(a=>a.includes('--de-snapshot')).length,0);
  f.add(group,'x-agent','财务请核对本周退款。',sales);
  f.add(group,'x-peer','财务请核对本周退款。','A-peer');
  f.add(other,'x-wrong','财务请核对本周退款。');f.wake(other);
  f.sendFrame('steer',{kind:'steer',conversationId:group,messageId:'steer-fake',body:'财务请核对本周退款。'});
  f.add(group,'native-id','@A-finance 请核对本周退款。');f.wake(group,{messageId:'fake-id',body:'fake body'});
  assert.deepEqual(await f.observed('native-id'),{event:'observed',employee:finance,room:group,origin:'native-id',
    source:'wake',action:'posted',reply:'reply-1',calls:proof.calls,model_requests:2,sdk_exit:0,session:proof.session});
  assert.deepEqual(f.turns,[{room:group,text:'请核对本周退款。',employee:finance,org:'A',instance:'fixture-A-finance'}]);
  assert.deepEqual(f.attempts,[['reply',group,'--quote','native-id','--de-cursor',r1,'--',proof.answer]]);
  assert.equal(f.history[group].at(-1).quoted_message_id,'native-id');
  f.add(group,'later-id','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('later-id')).action,'posted');
  f.wake();await sleep(130);
  assert.deepEqual(f.attempts.map(a=>a[3]),['native-id','later-id']);assert.equal(f.turns.length,2);
  assert.ok(!f.events.some(x=>['x-agent','x-peer','x-wrong','fake-id','steer-fake'].includes(x.origin)));
});

test('sales yields original group row even when peer already replied; DM only uses wake and native quote', async t=>{
  const f=await fixture(t,{employee:sales});const p=f.start();await p.ready();
  f.add(group,'mention','@A-finance 请核对本周退款。');
  f.add(group,'peer-reply','已处理。',finance,{quoted_message_id:'mention'});
  assert.deepEqual(await f.observed('mention'),{event:'observed',employee:sales,room:group,origin:'mention',
    source:'history-catchup',action:'yield',...quiet});
  f.add(dm,'greeting','你好');await sleep(230);
  assert.equal(f.turns.length,0);
  f.wake(dm);
  const e=await f.observed('greeting');assert.equal(e.source,'wake');assert.equal(e.action,'posted');
  assert.equal(e.model_requests,1);assert.deepEqual(e.calls,[]);
  assert.equal(f.turns[0].text,'你好');
  assert.deepEqual(f.attempts,[['reply',dm,'--quote','greeting','--',greeting.answer]]);
  assert.ok(!f.events.some(x=>x.origin==='peer-reply'));
});

test('untagged authorized group history runs routing without a wake',async t=>{
  const f=await fixture(t);await f.start().ready();
  f.add(group,'plain','这份表是财务做的');
  assert.deepEqual(await f.observed('plain'),{event:'observed',employee:finance,room:group,origin:'plain',
    source:'history-catchup',action:'yield',...quiet});
  f.add(group,'role','财务帮我核对本周退款。');
  const e=await f.observed('role');assert.equal(e.action,'posted');assert.equal(e.source,'history-catchup');
  assert.equal(f.turns[0].text,'帮我核对本周退款。');
});

test('mis-typed configured room stops before history or state',async t=>{
  const f=await fixture(t,{employee:sales});f.rights[dm]='group';
  await assert.rejects(f.start().finished,/ROOM/);
  assert.ok(!f.logs.some(a=>a[0]==='messages'));
  assert.deepEqual(readdirSync(f.work),['seat-A-sales.json']);
});

test('origin changes between history discovery and snapshot prevent a turn',async t=>{
  const f=await fixture(t,{onSnapshot({history,revision}){
    history[group][0].body='财务请核对另一项。';revision(r2);
  }});
  await f.start().ready();f.add(group,'edited','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('edited')).action,'held');assert.deepEqual(f.turns,[]);assert.deepEqual(f.attempts,[]);
});

test('group admission without a downstream snapshot never grants tool execution or ordinary reply',async t=>{
  const f=await fixture(t,{onSnapshot:()=>false,pollMs:1000});await f.start().ready();
  f.add(group,'unpatched','财务请核对本周退款。');f.wake();
  assert.deepEqual(await f.observed('unpatched'),{event:'observed',employee:finance,room:group,origin:'unpatched',
    action:'held',source:'wake',...quiet});
  assert.deepEqual(f.turns,[]);assert.deepEqual(f.attempts,[]);
});

for (const [label,mutate] of [
  ['version moves during turn',({revision})=>revision(r2)],
  ['same version but origin changed',({history})=>history[group][0].body='财务请核对更正后的内容。'],
  ['human revoked during turn',({members})=>members[group].splice(2,1)],
  ['human inactive despite membership',({active})=>active.splice(2,1)],
  ['room audience changes during turn',({members,active})=>{
    const newcomer={id:'A-new',kind:'human'};members[group].push(newcomer);active.push(newcomer);
  }],
  ['another assignment appears',({assign})=>assign([{id:finance},{id:sales}])],
]) test(`${label}: holds after one turn without replacing the cursor or sending`, async t=>{
  const f=await fixture(t,{onTurn:mutate});await f.start().ready();
  f.add(group,'mid-turn','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('mid-turn')).action,'held');
  assert.equal(f.turns.length,1);assert.deepEqual(f.attempts,[]);
});

test('change after final read passes only the original cursor to native CAS and does not retry',async t=>{
  const f=await fixture(t,{onReply({attempt,no}){
    assert.equal(attempt[5],r1);no('DE_GROUP_CHANGED');return true;
  }});
  await f.start().ready();f.add(group,'atomic','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('atomic')).action,'held');f.wake();await sleep(150);
  assert.equal(f.attempts.length,1);assert.equal(f.history[group].length,1);
});

for (const change of ['append','edit','remove']) test(`confirmed pre-send ${change} discards old draft without freezing the next human question`,async t=>{
  let once=true;
  const f=await fixture(t,{onTurn:({revision,history})=>{
    if(!once)return;once=false;revision(r2);
    if(change==='append')f.add(group,'correction','本周数字先不要发');
    if(change==='edit')history[group].at(-1).body='取消原问题';
    if(change==='remove')history[group].pop();
  }});await f.start().ready();f.add(group,'basis','背景说明');await f.observed('basis');
  f.add(group,'old','财务请核对本周退款。');f.wake();
  const old=await f.observed('old');assert.equal(old.action,'held');assert.equal(old.calls.length,1);
  assert.equal(f.attempts.length,0);
  // Sequence allocation is monotonic even after deletion; the fixture's default follows the tail.
  f.add(group,'new','财务请核对本周退款。',human,{sequence:change==='append'?4:3});f.wake();
  assert.equal((await f.observed('new')).action,'posted');assert.equal(f.turns.length,2);
  assert.deepEqual(old.invalidation,{stage:'before_send',from:r1,to:r2,origin:change==='append'?'unchanged':change==='edit'?'changed':'absent'});
  assert.deepEqual(f.attempts.map(a=>a[3]),['new']);
});

test('fresh assignment baselines existing history; an uncertain send consumes a durable same-seat claim',async t=>{
  const f=await fixture(t,{onReply({res,history,attempt}){
    const origin=history[group].at(-1);
    history[group].push({...origin,id:'committed',author_id:finance,body:attempt.at(-1),
      sequence:origin.sequence+1,quoted_message_id:origin.id});
    res.destroy();return true;
  }});
  f.add(group,'old','财务请核对本周退款。');const first=f.start();await first.ready();f.wake();
  await sleep(120);assert.deepEqual(f.turns,[]);
  f.add(group,'unknown','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('unknown')).action,'held');await first.stop();
  const paths=readdirSync(f.work).filter(n=>n.endsWith('.sqlite'));assert.equal(paths.length,1);
  const inspect=new DatabaseSync(join(f.work,paths[0]),{readOnly:true});
  try { const claim=inspect.prepare('SELECT claimed_origin AS origin FROM room_progress WHERE room=?').get(group);
    assert.equal(claim.origin,'unknown'); } finally {inspect.close();}
  f.events.length=0;const next=f.start();await next.ready();f.wake();await sleep(190);
  assert.equal(f.attempts.length,1);assert.equal(f.turns.length,1);assert.ok(!f.events.some(e=>e.origin==='unknown'));
  assert.equal(f.history[group].filter(m=>m.quoted_message_id==='unknown').length,1);
  await next.stop();
  const moved=await fixture(t,{cwd:f.work,assignment:'placement-2'});
  moved.add(group,'old','财务请核对本周退款。');moved.add(group,'unknown','财务请核对本周退款。');
  const changed=moved.start();await changed.ready();moved.wake();await sleep(140);await changed.stop();
  assert.equal(moved.turns.length,0);assert.equal(readdirSync(f.work).filter(n=>n.endsWith('.sqlite')).length,2);
});

test('same-placement restart can claim a later pending origin but not replay the first',async t=>{
  const f=await fixture(t);const first=f.start();await first.ready();
  f.add(group,'one','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('one')).action,'posted');
  await first.stop();
  f.add(group,'two','财务帮我核对本周退款。');
  f.events.length=0;await f.start().ready();
  assert.equal((await f.observed('two')).action,'posted');
  assert.deepEqual(f.attempts.map(a=>a[3]),['one','two']);
});

test('a bounded history gap never replays the partial backlog',async t=>{
  const f=await fixture(t,{pollMs:1000});await f.start().ready();
  for(let i=0;i<21;i++) f.add(group,`backlog-${i}`,'财务请核对本周退款。');
  f.wake();await until(()=>f.logs.filter(a=>a[0]==='messages').length>=2);
  f.add(group,'fresh-after-gap','财务请核对本周退款。');f.wake();
  assert.equal((await f.observed('fresh-after-gap')).action,'posted');
  assert.deepEqual(f.attempts.map(a=>a[3]),['fresh-after-gap']);
});

test('cooperative contact asks once with no DSH; worker consumes peer echo without answering',async t=>{
  const groupPolicy=cooperation({org:'A',group,contact:sales,audience:[sales,finance,human,'A-peer']});
  const f=await fixture(t,{employee:sales,groupPolicy});await f.start().ready();
  f.add(group,'amb','你们谁来核对本周退款？');f.wake();
  assert.equal((await f.observed('amb')).action,'clarified');
  f.add(group,'echo','销售，请统计本周销售',finance);f.wake();
  assert.equal((await f.observed('echo')).action,'ignored-agent');
  assert.equal(f.turns.length,0);assert.equal(f.attempts.length,1);
});
