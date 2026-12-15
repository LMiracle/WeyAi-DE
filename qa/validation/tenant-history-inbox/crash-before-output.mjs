// Only loaded with --import in the explicitly isolated crash fixture. No hook in production.
import {writeFileSync} from 'node:fs';
const write=process.stdout.write.bind(process.stdout);
process.stdout.write=(chunk,...rest)=>{
 const r=JSON.parse(String(chunk));if(!['offered','accepted'].includes(r.state))return write(chunk,...rest);
 // Independent barrier proves production returned a committed result, not that its stdout reached the consumer.
 writeFileSync('/fault/'+r.state,JSON.stringify({at:'before_stdout',state:r.state,pid:process.pid}),{flag:'wx',mode:0o600});
 process.kill(process.pid,'SIGKILL');throw Error('SIGKILL was not delivered');
};
