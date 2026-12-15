// Integration mount only: no auth stubs, engine adapter, OAuth or cloud workers.
import {fork} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import express from 'express'
import {api} from './server/src/api/router.js'
import {runtimeRouter} from './server/src/agents/runtime/server.js'
import {createSession} from './server/src/auth.js'
import {pool} from './server/src/db/pool.js'
import {backfillStarterAgents} from './server/src/onboardCompany.js'
import {ensureSchemaOnce,seedCompanyWithAgent,seedUserMembership} from './server/src/__integration__/_helpers.js'
import {startScheduler} from './server/src/agents/scheduler.js'
import {startRealtimeOutboxWorker} from './server/src/realtime-outbox.js'
const row=(label:string,data:object={})=>console.log('T02 '+JSON.stringify({label,...data}));
try {
 await ensureSchemaOnce(); const company='A', admin='test-owner', requester='A-requester', manager='A-manager', sales='A-sales';
 await seedCompanyWithAgent({companyId:company, agentId:sales,agentEmail:'sales@test.invalid'});
 // Upstream fixture mirrors IAM onboarding; two ordinary members, distinct from provisioning owner.
 for(const [id,name] of [[admin,'测试配置员'],[requester,'发起人'],[manager,'负责人']]) await seedUserMembership(id,company,{displayName:name,email:`${id}@test.invalid`});
 await pool.query("UPDATE company_members SET role='member' WHERE company_id=$1 AND user_id=ANY($2::text[])",[company,[requester,manager]]);
 await pool.query("UPDATE participants SET name='销售助理',role='销售助理' WHERE id=$1 AND company_id=$2",[sales,company]);
 await backfillStarterAgents(); // official boot migration: don't generate another starter team for existing employee.
 const sessions=await Promise.all([admin,requester,manager].map(id=>createSession(id,{})));
 const app=express();app.use('/api',api);app.use('/runtime',runtimeRouter); startRealtimeOutboxWorker();startScheduler();
 const server=app.listen(0,'127.0.0.1',()=>{const a=server.address();if(!a||typeof a==='string')throw Error('no listener');
 row('upstream.integration.mount',{bind:a.address,humanBootstrap:'upstream test membership + createSession; no OAuth',employeeBootstrap:'upstream seedCompanyWithAgent',humanAuth:'unmodified authMiddleware'});
 const child=fork(fileURLToPath(new URL('./t02-http.mjs',import.meta.url)),[],{execArgv:[],env:{PATH:'/usr/bin:/bin',HOME:process.env.HOME,LANG:'C.UTF-8'},stdio:['ignore','inherit','inherit','ipc']});
 child.send({url:`http://127.0.0.1:${a.port}`,sessions:sessions.map(x=>x.token)});child.on('exit',(n)=>process.exit(n??1));});
} catch(e){row('host.error',{type:(e as Error).name,code:(e as any).code||null});process.exit(2)}
