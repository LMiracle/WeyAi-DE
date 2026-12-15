import { request } from 'node:http';
import { randomBytes, randomUUID } from 'node:crypto';
import { readFile, rename, writeFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';

const socketPath = '/imwire/im.sock';
const state = '/state/app';
const employee = 'A-sales';
const humanIds = new Set(['A-backup', 'A-requester']);
function need(ok, reason) { if (!ok) throw new Error(reason); }
function json(value) { console.log(JSON.stringify(value)); }
async function readJSON(name, absent) {
  try { return JSON.parse(await readFile(`${state}/${name}`, 'utf8')); }
  catch (error) { if (absent && error.code === 'ENOENT') return null; throw new Error('private record unavailable'); }
}
async function savePair(value) {
  const path = `${state}/pair.json`;
  const tmp = `${path}.${randomBytes(8).toString('hex')}.tmp`;
  await writeFile(tmp, JSON.stringify(value), { flag: 'wx', mode: 0o600, flush: true });
  await rename(tmp, path);
}

function wire(path, token, data, allowed = [200]) {
  return new Promise((resolve, reject) => {
    const payload = data === undefined ? undefined : JSON.stringify(data);
    const headers = { Host: 'im.lab.invalid', 'X-Company-Id': 'A' };
    if (token) headers.Authorization = `Bearer ${token}`;
    if (payload !== undefined) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = Buffer.byteLength(payload);
    }
    const req = request({ socketPath, path, method: payload === undefined ? 'GET' : 'POST', headers,
      agent: false, signal: AbortSignal.timeout(8000) }, res => {
      res.setEncoding('utf8');
      let text = '';
      res.on('error', () => reject(new Error('IM response interrupted')));
      res.on('data', chunk => {
        text += chunk;
        if (text.length > 4 * 1024 * 1024) res.destroy(new Error('response too large'));
      });
      res.on('end', () => {
        if (!allowed.includes(res.statusCode)) return reject(new Error(`HTTP ${res.statusCode}`));
        try { resolve(JSON.parse(text)); } catch { reject(new Error('invalid upstream JSON')); }
      });
    });
    req.on('error', () => reject(new Error('IM socket request failed')));
    req.end(payload);
  });
}

async function identity(actor) {
  const token = (await readJSON('sessions.json'))[actor];
  need(typeof token === 'string' && token.length >= 32, 'human session missing');
  const me = await wire('/api/auth/me', token);
  need(me.user?.id === actor && me.companies?.some(c => c.id === 'A' && c.role === (actor === 'test-owner' ? 'owner' : 'member')), 'unexpected upstream identity');
  return token;
}

async function pairing() {
  // Wrapper owns a kernel flock for initial create and interrupted assignment
  // recovery. Repeated calls do not rotate credentials or touch placement.
  let pairing = await readJSON('pair.json', true);
  if (pairing === null) {
    const owner = await identity('test-owner');
    const { code } = await wire('/api/computers', owner, {}, [201]);
    need(typeof code === 'string' && code.length >= 24, 'pair code not issued');
    const result = await wire('/api/computers/pair', null, { code, hostName: 'weyai-de-lab-r1-relay', engines: ['claude'] });
    need(result.companyId === 'A' && typeof result.computerId === 'string' && typeof result.deviceToken === 'string', 'pairing response invalid');
    pairing = { computer: result.computerId, device_token: result.deviceToken, assigned: false };
    await savePair(pairing);
  }
  need(/^comp-[a-f0-9]{8}-[a-f0-9]{3}$/.test(pairing.computer) && /^[A-Za-z0-9_-]{43}$/.test(pairing.device_token) && typeof pairing.assigned === 'boolean', 'invalid pair record');
  if (!pairing.assigned) {
    const owner = await identity('test-owner');
    const out = await wire(`/api/agents/${employee}/computer`, owner, { computerId: pairing.computer, engine: 'claude' });
    need(out.ok === true, 'assignment failed');
    const agents = await wire('/api/computers/me/agents', pairing.device_token);
    need(Array.isArray(agents) && agents.length === 1 && agents[0].id === employee, 'wrong assigned employee');
    pairing.assigned = true;
    await savePair(pairing);
  }
  json({ computer: pairing.computer, device_token: pairing.device_token });
}

const [command, actor, arg, ...extra] = process.argv.slice(2);
try {
  switch (command) {
    case 'health': {
      need(actor === undefined, 'unexpected arguments');
      need((await wire('/api/health')).ok === true, 'PostgreSQL not ready');
      const redis = spawnSync('/usr/bin/redis-cli', ['-s', '/run/im/redis.sock', 'ping'], { encoding: 'utf8', timeout: 1200 });
      need(redis.status === 0 && redis.stdout.trim() === 'PONG', 'Redis not ready');
      json({ ok: true, postgres: true, redis: true });
      break;
    }
    case 'public-probe': {
      need(actor === undefined, 'unexpected arguments');
      need((await wire('/api/health')).ok === true, 'PostgreSQL not ready');
      need(!!(await wire('/api/auth/me', null, undefined, [401])).error, 'anonymous human rejection not observed');
      need(!!(await wire('/api/computers/me/agents', null, undefined, [401])).error, 'anonymous device rejection not observed');
      need(!!(await wire('/runtime/context', null, { conversationIds: [] }, [401])).error, 'anonymous runtime rejection not observed');
      json({ ok: true, human: 401, device: 401, runtime: 401 });
      break;
    }
    case 'identities': {
      need(actor === undefined, 'unexpected arguments');
      for (const id of humanIds) await identity(id);
      json([...humanIds]);
      break;
    }
    case 'pair':
      need(actor === undefined && !process.stdout.isTTY, 'pair requires a private stdout pipe');
      await pairing();
      break;
    case 'verify-device': {
      need(actor === undefined, 'unexpected arguments');
      const paired = await readJSON('pair.json');
      need(paired.assigned === true, 'pair not assigned');
      const agents = await wire('/api/computers/me/agents', paired.device_token);
      need(Array.isArray(agents) && agents.length === 1 && agents[0].id === employee, 'wrong assigned employee');
      const auth = await wire(`/api/agents/${employee}/runtime-token`, paired.device_token, {});
      need(typeof auth.token === 'string' && auth.token !== paired.device_token, 'runtime token not issued');
      const who = await wire('/runtime/cli', auth.token, { argv: ['whoami', '--json'] });
      need(who.exitCode === 0 && JSON.parse(who.text).id === employee, 'runtime identity mismatch');
      json({ computer: paired.computer, employee, runtime: true });
      break;
    }
    case 'dm': {
      need(humanIds.has(actor) && typeof arg === 'string' && arg.trim() && extra.length === 0, 'usage: dm <A-backup|A-requester> <text>');
      const token = await identity(actor);
      const conversation = await wire('/api/conversations/direct', token, { otherId: employee }, [200, 201]);
      need(typeof conversation.id === 'string' && !!conversation.id, 'missing conversation id');
      const message = await wire(`/api/conversations/${encodeURIComponent(conversation.id)}/messages`, token, { body: arg, clientId: `lab-${randomUUID()}` }, [202]);
      need(typeof message.id === 'string' && !!message.id, 'missing message id');
      json({ room: conversation.id, id: message.id });
      break;
    }
    case 'history': {
      need(humanIds.has(actor) && typeof arg === 'string' && arg && extra.length === 0, 'usage: history <A-backup|A-requester> <room>');
      const token = await identity(actor);
      const messages = await wire(`/api/conversations/${encodeURIComponent(arg)}/messages`, token);
      need(Array.isArray(messages) && messages.every(m => m.conversationId === arg), 'invalid history response');
      json(messages.map(m => ({ id: m.id, room: m.conversationId, author: m.authorId, body: m.body, quote: m.quotedMessageId ?? null })));
      break;
    }
    default: throw new Error('usage: /lab/im-client pair|dm|history|audit');
  }
} catch (error) {
  // Never stringify response bodies, request options, state files or args.
  console.error(`im-client: ${error instanceof Error && !error.code ? error.message : 'local operation failed'}`);
  process.exitCode = 1;
}
