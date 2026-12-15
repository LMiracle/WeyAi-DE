import {test} from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {DecisionDesk} from '../../../de-client/conversation/decision-desk.mjs';
const cfg={orgId:'A',employeeId:'emp',ownerId:'boss',managerDm:'office',requesters:{r:'u',s:'v'}};
function setup(){let active=true,reads=0,revokeOn=0;const src=new Map(),posts=[];
 const put=(dm,id,author,body,q=null)=>{const m={id,author,body,quote:q};src.set(dm+':'+id,m);return m};
 const io={get:async(d,id)=>src.get(d+':'+id),authorized:async(d,u)=>{if(d==='office'&&revokeOn&&++reads>=revokeOn)active=false;return d==='office'?u==='boss'&&active:cfg.requesters[d]===u},post:async(d,b,q)=>{let m=put(d,'m'+(posts.length+1),'emp',b,q);posts.push({dm:d,...m});return m.id}};
 const desk=new DecisionDesk(cfg,io,new DatabaseSync(':memory:'));return {desk,posts,put,rev:()=>{revokeOn=2;reads=0}}}
test('only a quoted current decision reaches the corresponding source; no echo or duplicate',async()=>{let {desk,posts,put}=setup();await desk.receive('r',put('r','x','u','本周销售总计，退款怎么处理？').id);await desk.receive('s',put('s','y','v','本周销售分区域，退款怎么处理？').id);assert.equal(posts.length,2);await desk.receive('office',put('office','z','boss','扣除').id);assert.equal(posts.length,3);assert.equal(posts[2].dm,'office');await desk.receive('s',put('s','fake','v','扣除').id);assert.equal(posts.length,3);await desk.receive('office',put('office','yes','boss','扣除',posts[1].id).id);assert.deepEqual(posts.filter(x=>x.dm!=='office').map(x=>[x.dm,x.quote]),[['s','y']]);let n=posts.length;await desk.receive('office','yes');assert.equal(posts.length,n);assert.equal(desk.pending(),1)});
test('revocation after selection but before delivery suppresses all outbound messages',async()=>{let {desk,posts,put,rev}=setup();await desk.receive('r',put('r','x','u','本周销售总计，退款怎么处理？').id);rev();await desk.receive('office',put('office','yes','boss','扣除',posts[0].id).id);assert.equal(posts.length,1)});
