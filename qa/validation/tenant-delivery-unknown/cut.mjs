// QA only, mounted in one throwaway worker. No production switch. Do not emit arguments.
import {DatabaseSync} from 'node:sqlite';
import {existsSync,writeFileSync} from 'node:fs';
const before=existsSync('/cut-before-post');
const original=DatabaseSync.prototype.prepare;
function stop(name){writeFileSync('/witness/'+name, name,{flag:'wx',mode:0o600});process.kill(process.pid,'SIGKILL');throw Error('cut failed')}
DatabaseSync.prototype.prepare=function(sql,...args){
  if(!before && sql.startsWith("UPDATE result_reply SET state='sent',im_id="))stop('before-local-sent');
  const statement=original.call(this,sql,...args);
  if(before && sql.startsWith("UPDATE result_reply SET state='delivery_unknown' WHERE"))return {run(...values){const r=statement.run(...values);if(r.changes!==1)throw Error('not claimed');stop('after-claim-before-post')}};
  return statement;
};
