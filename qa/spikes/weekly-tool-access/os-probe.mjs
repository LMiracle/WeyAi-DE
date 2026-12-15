// Separate trusted control lane (QA only). Production gets identity from its DSH adapter.
import {readWeeklySales} from './core.mjs';
import {open} from 'node:fs/promises';
import {join} from 'node:path';
import {createInterface} from 'node:readline';
const [root,tenant] = process.argv.slice(2);
for await (const line of createInterface({input:process.stdin})) {
  const {n,args,session} = JSON.parse(line), events=[];
  const base=join(root,tenant);
  const mark=async edge=>(await open(join(root,'markers',edge+n),'r')).close();
  await mark('begin-');const context={sessionId:session,callId:'os-call-'+n};
  let result;try { result={ok:true,value:await readWeeklySales(context,args,{deploymentRoot:join(base,'cfg'),dataRoot:join(base,'tables'),audit:e=>events.push(e)})}; }
  catch(e) {result={ok:false,code:e.code};}
  await mark('end-');console.log(JSON.stringify({n,pid:process.pid,uid:process.getuid(),events,...result}));
}
