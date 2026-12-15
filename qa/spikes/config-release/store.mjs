// Isolated feasibility probe, not a network service or production identity provider.
import {DatabaseSync} from 'node:sqlite';
import {createHash} from 'node:crypto';
const keys=['employee','group','host','owner','rules','soul'];
const fail=code=>{throw Object.assign(new Error(code),{code});};
export function openStore(file,{roles,audiences,hosts}){
 const db=new DatabaseSync(file);db.exec(`CREATE TABLE IF NOT EXISTS revisions(tenant TEXT NOT NULL,employee TEXT NOT NULL,revision INTEGER NOT NULL,editor TEXT NOT NULL,snapshot TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(tenant,employee,revision));
 CREATE TABLE IF NOT EXISTS approved(tenant TEXT NOT NULL,employee TEXT NOT NULL,revision INTEGER NOT NULL,approver TEXT NOT NULL,snapshot TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(tenant,employee,revision));`);
 const tx=f=>{db.exec('BEGIN IMMEDIATE');try{let x=f();db.exec('COMMIT');return x;}catch(e){db.exec('ROLLBACK');throw e;}};
 const identity=(actor,role)=>{if(!Object.hasOwn(roles,actor))fail('UNKNOWN_PRINCIPAL');let a=roles[actor];if(a.role!==role)fail(role==='editor'?'EDITOR_REQUIRED':'PUBLISHER_REQUIRED');return a.tenant;};
 const head=(t,e)=>db.prepare('SELECT * FROM revisions WHERE tenant=? AND employee=? ORDER BY revision DESC LIMIT 1').get(t,e);
 function check(t,c){if(!c || Object.keys(c).sort().join(',')!==keys.join(',') || keys.some(k=>typeof c[k]!=='string'||!c[k].trim()))fail('INVALID_CONFIG');
 const is=(id,kind)=>audiences.people.some(p=>p.tenant===t&&p.id===id&&p.kind===kind);
 if(!is(c.employee,'employee')||!is(c.owner,'human')||!hosts.some(h=>h.tenant===t&&h.id===c.host)||!audiences.channels.some(ch=>ch.tenant===t && ch.id===c.group && ch.id.endsWith('-group') && ch.members.includes(c.employee)))fail('INVALID_BINDING');}
 return {close:()=>db.close(),save(actor,c,seen){let t=identity(actor,'editor');return tx(()=>{check(t,c);let h=head(t,c.employee);if((h?.revision??0)!==seen)fail('STALE_DRAFT');let n=seen+1;let snapshot=JSON.stringify(Object.fromEntries(keys.map(k=>[k,c[k]])));let digest=createHash('sha256').update(JSON.stringify([1,t,c.employee,n,JSON.parse(snapshot)])).digest('hex');db.prepare('INSERT INTO revisions VALUES(?,?,?,?,?,?)').run(t,c.employee,n,actor,snapshot,digest);return {revision:n,digest};});},
 review(actor,e){let t=identity(actor,'publisher');let h=head(t,e);if(!h)fail('NOT_FOUND');let current=JSON.parse(h.snapshot);let last=db.prepare('SELECT snapshot FROM revisions WHERE tenant=? AND employee=? AND revision=?').get(t,e,h.revision-1);let prior=last?JSON.parse(last.snapshot):{};return {revision:h.revision,digest:h.digest,config:current,changes:keys.filter(k=>current[k]!==prior[k])};},
 approve(actor,e,seenDigest){let t=identity(actor,'publisher');return tx(()=>{let h=head(t,e);if(!h)fail('NOT_FOUND');if(h.digest!==seenDigest)fail('STALE_APPROVAL');check(t,JSON.parse(h.snapshot));db.prepare('INSERT INTO approved VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,employee,revision) DO NOTHING').run(t,e,h.revision,actor,h.snapshot,h.digest);return {revision:h.revision,digest:h.digest};});}};
}
