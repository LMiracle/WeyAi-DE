// Owner clarification for an explicitly enrolled set of private discussions. No model, data grant or group sender.
import {createHash} from 'node:crypto';
import {ReplyContext} from './reply-context.mjs';
export const BASIS='本条讨论的退款口径已确认：按退款日扣除退款。';
export const ACK='已将确认的退款口径回复给对应的发起人。';
const hex=s=>createHash('sha256').update(s).digest('hex');
const id=x=>typeof x==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(x);
function requireOk(v,tag){if(!v)throw Error(tag)}
// Deliberately narrow: plain-language refund-basis requests, never arbitrary quoted instructions.
function question(text){if(typeof text!=='string'||text.length>2000||!text.includes('退款')||!/(口径|怎么处理|是否扣除)/u.test(text))return null;
 return /区域|分区/u.test(text)?'按区域统计本周销售时，是否按退款日扣除退款？':'统计本周销售总计时，是否按退款日扣除退款？'}
export class DecisionDesk {
 constructor(cfg,io,db){requireOk([cfg.orgId,cfg.employeeId,cfg.ownerId,cfg.managerDm].every(id)&&cfg.employeeId!==cfg.ownerId,'CONFIG');
 const pairs=Object.entries(cfg.requesters??{});requireOk(pairs.length>0&&pairs.length<=32&&pairs.every(([r,u])=>id(r)&&id(u)&&r!==cfg.managerDm&&u!==cfg.ownerId&&u!==cfg.employeeId)&&new Set(pairs.map(x=>x[1])).size===pairs.length,'REQUESTERS');
 this.c=cfg;this.io=io;this.db=db;db.exec(`PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS desk_scope(k TEXT PRIMARY KEY);CREATE TABLE IF NOT EXISTS seen(dm TEXT,id TEXT,PRIMARY KEY(dm,id));CREATE TABLE IF NOT EXISTS discussion(dm TEXT,origin TEXT,requester TEXT,promptHash TEXT,question TEXT UNIQUE,status TEXT NOT NULL,decision TEXT,reply TEXT,PRIMARY KEY(dm,origin));`);
 const sig=hex(JSON.stringify([cfg.orgId,cfg.employeeId,cfg.ownerId,cfg.managerDm,cfg.device??null,cfg.assignment??null,pairs.sort()]));const old=db.prepare('SELECT k FROM desk_scope').all();requireOk(!old.length||(old.length===1&&old[0].k===sig),'SCOPE_CHANGED');db.prepare('INSERT OR IGNORE INTO desk_scope VALUES(?)').run(sig);
 }
 pending(){return this.db.prepare("SELECT count(*) n FROM discussion WHERE status='pending'").get().n}
 async receive(dm,mid){const {c,db,io}=this;const manager=dm===c.managerDm;const human=manager?c.ownerId:Object.hasOwn(c.requesters,dm)?c.requesters[dm]:null;
 if(!human||!id(mid))return 'ignore';const m=await io.get(dm,mid);if(!m||m.id!==mid||m.author!==human)return 'ignore';
 if(!db.prepare('INSERT OR IGNORE INTO seen VALUES(?,?)').run(dm,mid).changes)return 'duplicate';
 if(!await io.authorized(dm,human))return 'inactive';
 if(!manager){const q=question(m.body);if(!q||m.quote)return 'ignore';if(this.pending()>=128)return 'limit';
 if(!await io.authorized(c.managerDm,c.ownerId)||!await io.authorized(dm,human))return 'inactive';
 // Reserve before POST. Unknown outcomes are never automatically retried.
 db.prepare("INSERT INTO discussion VALUES(?,?,?,?,NULL,'asking',NULL,NULL)").run(dm,mid,human,hex(m.body));
 const qid=await io.post(c.managerDm,q+'〔'+hex(dm+':'+mid).slice(0,8)+'〕',null);requireOk(id(qid),'QUESTION_RECEIPT');db.prepare("UPDATE discussion SET question=?,status='pending' WHERE dm=? AND origin=?").run(qid,dm,mid);return 'asked';}
 const rows=db.prepare("SELECT * FROM discussion WHERE status='pending' LIMIT 129").all();if(!rows.length)return 'ignore';
 if(m.quote&&db.prepare("SELECT 1 FROM discussion WHERE question=? AND status!='pending'").get(m.quote))return 'duplicate';
 const ctx=new ReplyContext(c);for(const row of rows)ctx.remember({...c,questionId:row.question,originId:row.origin,originDm:row.dm,requesterId:row.requester});
 const decision=ctx.resolve({orgId:c.orgId,employeeId:c.employeeId,authorId:m.author,dm,messageId:mid,quoteId:m.quote,text:m.body},{currentOwnerId:c.ownerId,ownerIsMember:true,employeeActive:true});
 if(decision.action==='clarify'){if(!await io.authorized(dm,human))return 'inactive';await io.post(dm,decision.text,mid);return 'clarify'}
 if(decision.action!=='resume')return 'ignore';const row=rows.find(r=>r.question===m.quote);const origin=await io.get(row.dm,row.origin),quoted=await io.get(dm,row.question),fresh=await io.get(dm,mid);
 if(!origin||origin.author!==row.requester||hex(origin.body)!==row.promptHash||!quoted||quoted.author!==c.employeeId||!fresh||fresh.author!==human||fresh.quote!==row.question||fresh.body!==m.body)return 'changed';
 if(!await io.authorized(row.dm,row.requester)||!await io.authorized(dm,human))return 'inactive';
 if(!db.prepare("UPDATE discussion SET status='delivering',decision=? WHERE question=? AND status='pending'").run(mid,row.question).changes)return 'duplicate';
 const reply=await io.post(row.dm,BASIS,row.origin);requireOk(id(reply),'DECISION_RECEIPT');db.prepare("UPDATE discussion SET status='sent',reply=? WHERE question=?").run(reply,row.question);
 if(await io.authorized(dm,human))await io.post(dm,ACK,mid);return 'delivered';}
}
