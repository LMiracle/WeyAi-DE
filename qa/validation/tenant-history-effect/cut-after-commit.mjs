// QA only. Observe the first business SQL preparation, independently of how many rows exist.
// In the designated kill process stop after the committed INSERT returns, before the tool returns.
import {DatabaseSync} from 'node:sqlite';
import {appendFileSync,existsSync,writeFileSync} from 'node:fs';
const prepare=DatabaseSync.prototype.prepare;
DatabaseSync.prototype.prepare=function(sql,...args){
 if(!/^INSERT INTO followups VALUES\(/.test(sql))return prepare.call(this,sql,...args);
 appendFileSync('/witness/entries','entered\n',{mode:0o600});const st=prepare.call(this,sql,...args);
 return {run(...values){const r=st.run(...values);if(existsSync('/cut-after-commit')){writeFileSync('/witness/cut',JSON.stringify({point:'after_business_commit',changed:r.changes}),{flag:'wx',mode:0o600});process.kill(process.pid,'SIGKILL');throw Error('kill not delivered')}return r}};
};
