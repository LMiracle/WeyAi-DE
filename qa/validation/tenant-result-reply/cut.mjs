// QA only: after native send acknowledgement, but before client SQLite settlement.
import {DatabaseSync} from 'node:sqlite';import {writeFileSync} from 'node:fs';
const prepare=DatabaseSync.prototype.prepare;
DatabaseSync.prototype.prepare=function(sql,...args){if(sql.startsWith("UPDATE result_reply SET state='sent',im_id=")){writeFileSync('/witness/reply-cut','before_local_sent',{flag:'wx',mode:0o600});process.kill(process.pid,'SIGKILL');throw Error('SIGKILL not delivered')}return prepare.call(this,sql,...args)};
