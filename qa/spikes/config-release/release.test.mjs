import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,mkdtempSync} from 'node:fs';
import {resolve} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {openStore} from './store.mjs';
const fixture=new URL('../../fixtures/sales-week/audiences.json',import.meta.url);
const roles={'author-A':{tenant:'A',role:'editor'},'reviewer-A':{tenant:'A',role:'publisher'},'reviewer-B':{tenant:'B',role:'publisher'}};
const config={employee:'A-sales',owner:'A-manager',host:'A-test-linux',group:'A-group',rules:'only read approved synthetic sales tables',soul:'按区域汇总，缺少口径询问负责人。'};
const refuse=(f,code)=>assert.throws(f,e=>e.code===code);
test('save → review diff → change → reject stale approval → approve exact revision → cold read',()=>{
 assert.ok(process.env.DE_SPIKE_OUTPUT,'use dedicated evidence directory');const d=mkdtempSync(resolve(process.env.DE_SPIKE_OUTPUT,'run-'));const file=resolve(d,'config.sqlite'); const a=JSON.parse(readFileSync(fixture));let s=openStore(file,{roles,audiences:a,hosts:[{tenant:'A',id:'A-test-linux'},{tenant:'A',id:'A-test-linux-2'},{tenant:'B',id:'B-test-linux'}]});
 const one=s.save('author-A',config,0);const p1=s.review('reviewer-A',config.employee);assert.equal(p1.digest,one.digest);assert.equal(p1.config.owner,'A-manager');
 for(const [bad,key] of [['B-manager','owner'],['B-group','group'],['not-enrolled','host'],['A-finance','owner']])refuse(()=>s.save('author-A',{...config,[key]:bad},1),'INVALID_BINDING');
 refuse(()=>s.review('reviewer-B',config.employee),'NOT_FOUND');refuse(()=>s.approve('author-A',config.employee,one.digest),'PUBLISHER_REQUIRED');
 const two=s.save('author-A',{...config,owner:'A-backup',host:'A-test-linux-2',rules:'summary only'},1);assert.notEqual(two.digest,one.digest);const p2=s.review('reviewer-A',config.employee);assert.deepEqual(p2.changes,['host','owner','rules']);
 refuse(()=>s.save('author-A',config,1),'STALE_DRAFT');refuse(()=>s.approve('reviewer-A',config.employee,one.digest),'STALE_APPROVAL');refuse(()=>s.approve('reviewer-B',config.employee,two.digest),'NOT_FOUND');
 const count=()=>new DatabaseSync(file,{readOnly:true});{const db=count();try{assert.equal(db.prepare('select count(*) n from approved').get().n,0);assert.equal(db.prepare('select count(*) n from revisions').get().n,2);}finally{db.close();}}
 const receipt=s.approve('reviewer-A',config.employee,two.digest);assert.equal(receipt.digest,two.digest);assert.equal(s.approve('reviewer-A',config.employee,two.digest).digest,receipt.digest);
 const three=s.save('author-A',{...config,soul:'先确认再反馈。'},2);assert.notEqual(three.digest,two.digest);s.close();
 const db=new DatabaseSync(file,{readOnly:true});try{const rows=db.prepare('select * from approved').all();assert.equal(rows.length,1);const r=rows[0];assert.deepEqual([r.tenant,r.employee,r.revision,r.approver,r.digest],['A','A-sales',2,'reviewer-A',two.digest]);assert.deepEqual(JSON.parse(r.snapshot),p2.config);assert.equal(db.prepare('select count(*) n from revisions').get().n,3);console.log(JSON.stringify({file,approved:r.revision,currentDraft:3,approvedRows:rows.length,digest:r.digest}));}finally{db.close();}
});
