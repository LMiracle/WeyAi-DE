import { constants as flags } from 'node:fs';
import { open, lstat } from 'node:fs/promises';
import { join, isAbsolute } from 'node:path';
import { aggregate, monday } from './aggregate.mjs';

const DATASET = 'weekly-sales';
const files = Object.freeze(['sales.csv', 'refunds.csv']);
const ident = x => typeof x === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(x);
const exact = (obj, ks) => obj && typeof obj === 'object' && !Array.isArray(obj) &&
  Object.keys(obj).length === ks.length && ks.every(k => Object.hasOwn(obj,k));
const err = code => Object.assign(new Error(code), {code});
const check = (ok,code) => { if (!ok) throw err(code); };

// Each root is a trusted deployment-mounted directory, not an argument from the model.
// On Linux O_NOFOLLOW rejects final-component symlinks atomically; sizes are bounded on the fd.
async function bounded(root, fixedName, max) {
  check(isAbsolute(root), 'INVALID_ROOT');
  const p = join(root,fixedName);
  if (!flags.O_NOFOLLOW) check(!(await lstat(p)).isSymbolicLink(), 'INVALID_FILE');
  const h = await open(p, flags.O_RDONLY | (flags.O_NOFOLLOW || 0) | (flags.O_NONBLOCK || 0));
  try {
    const st = await h.stat(); check(st.isFile() && st.size <= max,'INVALID_FILE');
    const buf = Buffer.alloc(st.size + 1);
    let n = 0;
    while (n < buf.length) {
      const {bytesRead} = await h.read(buf,n,buf.length-n,n); if (!bytesRead) break; n += bytesRead;
    }
    check(n === st.size && (await h.stat()).size === n,'UNSTABLE_FILE');
    return new TextDecoder('utf-8',{fatal:true}).decode(buf.subarray(0,n));
  } finally { await h.close(); }
}

// A missing, malformed or stale binding is indistinguishable from a missing grant to the caller.
async function snapshot(root, sessionId, dataset) {
  try {
    const [b,g] = await Promise.all(['binding.json','grants.json'].map(async name => JSON.parse(await bounded(root,name,8192))));
    const owners = ['org_id','employee_id','instance_id'];
    check(exact(b,[...owners,'session_id']) && exact(g,[...owners,'revision','enabled','datasets','week_start','utc_offset']), 'ACCESS_DENIED');
    check(owners.every(k=>ident(b[k]) && b[k] === g[k]) && b.session_id === sessionId && ident(sessionId), 'ACCESS_DENIED');
    check(Number.isSafeInteger(g.revision) && g.revision > 0 && g.enabled === true && Array.isArray(g.datasets) &&
      g.datasets.length<=64 && g.datasets.every(ident) && dataset === DATASET && g.datasets.includes(dataset), 'ACCESS_DENIED');
    check(monday(g.week_start) && g.utc_offset === '+08:00','ACCESS_DENIED');
    return {org_id:b.org_id, employee_id:b.employee_id, instance_id:b.instance_id,revision:g.revision, week_start:g.week_start};
  } catch { throw err('ACCESS_DENIED'); }
}

export async function readWeeklySales(ctx,args,{deploymentRoot='/de-deployment',dataRoot='/de-data',audit=()=>{}}={}) {
  check(ident(ctx?.sessionId) && ident(ctx?.callId),'ACCESS_DENIED');
  const note = async (type,fields={}) => { try { await audit({type,sessionId:ctx.sessionId,callId:ctx.callId,...fields}); } catch { throw err('AUDIT_UNAVAILABLE'); } };
  if (!exact(args,['dataset','view']) || !ident(args.dataset) || !['total','region'].includes(args.view)) {
    await note('decision',{allow:false,code:'BAD_ARGUMENT'}); throw err('BAD_ARGUMENT');
  }
  const {dataset,view} = args; let first;
  async function current() {
    try {
      const s = await snapshot(deploymentRoot,ctx.sessionId,dataset);
      if (first && Object.keys(first).some(k => first[k] !== s[k])) throw err('ACCESS_DENIED');
      return s;
    } catch { await note('decision',{allow:false,code:'ACCESS_DENIED'}); throw err('ACCESS_DENIED'); }
  }
  first = await current();
  const meta = {org_id:first.org_id,employee_id:first.employee_id,instance_id:first.instance_id,revision:first.revision};
  await note('decision',{...meta,allow:true,dataset,view});
  const inputs=[];
  for (const file of files) {
    await current(); await note('data-open',{...meta,file}); await current();
    try { inputs.push(await bounded(dataRoot,file,1024*1024)); } catch { throw err('DATA_UNAVAILABLE'); }
    await note('data-read',{...meta,file});
  }
  let result;
  try { result = aggregate(...inputs, first.week_start,view); } catch { throw err('DATA_INVALID'); }
  await current(); await note('complete',{...meta,dataset,view}); await current(); return result;
}
