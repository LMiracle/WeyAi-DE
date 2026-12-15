// Private fault instrument only; production has no fault switch. Never emits parameters.
import {DatabaseSync} from 'node:sqlite';
import {appendFileSync,existsSync,writeFileSync} from 'node:fs';
const orig=DatabaseSync.prototype.prepare;
DatabaseSync.prototype.prepare=function(sql,...args){
 if(sql.startsWith('SELECT recordId,ticket,attempt,binding,messageId,due,action,status FROM followups'))appendFileSync('/witness/lookups','read\n',{mode:0o600});
 if(!sql.startsWith('INSERT INTO followups VALUES('))return orig.call(this,sql,...args);
 appendFileSync('/witness/entries','entered\n',{mode:0o600});
 const cut=(mark,point)=>{if(existsSync('/'+mark)){writeFileSync('/witness/'+mark,JSON.stringify({point}),{flag:'wx',mode:0o600});process.kill(process.pid,'SIGKILL');throw Error('kill not delivered')}};
 cut('before-insert','before_business_insert');const st=orig.call(this,sql,...args);
 return {run(...v){const result=st.run(...v);cut('after-commit','after_business_commit');return result}};
};
