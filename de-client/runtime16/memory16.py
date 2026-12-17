"""Private owner DM only. Keep the MemOS DB outside SDK homes and workspaces."""
import json,subprocess,sqlite3
from contextlib import nullcontext,closing
from memory_relay16 import memory_relay
from pathlib import Path

class OwnerMemory:
    def __init__(self,host,boot,model,reserve):
        self.host=host
        self.model=model
        self.reserve=reserve
        self.folder=host.folder/'dsh-state'/'memos'
        self.binding={k:boot[k] for k in ('tenant','employee','owner')}
        self.binding.update(room=boot['direct'])

    def invoke(self,sid,mid,question,answer=None):
        try:
            folder=self.folder
            if folder.resolve()!=folder:raise ValueError('MEMORY_PATH')
            folder.mkdir(mode=0o700,parents=True,exist_ok=True)
            data=dict(self.binding,sessionId=sid,mid=mid,question=question)
            if answer is not None:data['answer']=answer
            remote=getattr(self.model,'wey_token',False)
            with (memory_relay(self.model,self.reserve,self.host.bridge.receipt) if remote else nullcontext(dict(endpoint=self.model.target[1]))) as binding:
                data.update(binding)
                proc=subprocess.run(['/opt/dsh/node/bin/node',str(Path(__file__).with_name('memos16.mjs'))],
                    input=json.dumps(data).encode(),capture_output=True,timeout=85 if remote else 16,check=True,cwd=folder,
                    env={'HOME':str(folder),'LANG':'C.UTF-8','PATH':'/opt/dsh/node/bin'})
            result=json.loads(proc.stdout)
            import hashlib
            user=json.dumps([self.binding[k] for k in ('employee','owner','room')],ensure_ascii=False,separators=(',',':'))
            account=json.dumps(['organization',user,self.binding['tenant']],ensure_ascii=False,separators=(',',':'))
            db=folder/hashlib.sha256(account.encode()).hexdigest()[:24]/'personal-v2/data/memory.db'
            if db.resolve()!=db:raise ValueError('MEMORY_PATH')
            with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=1)) as conn:
                if answer is not None:
                    row=conn.execute('SELECT length(vec_summary) FROM traces WHERE session_id=? AND user_text=? ORDER BY ts DESC LIMIT 1',(sid,question)).fetchone()
                    if not row:raise ValueError('CAPTURE')
                    if not row[0]:result['keywordOnly']=True
            self.host.memory_status='llm_error' if result.get('llmError') else 'keyword' if result['keywordOnly'] else 'active'
            return result['notice']
        except (ValueError,OSError,KeyError,TypeError,sqlite3.Error,subprocess.SubprocessError):
            self.host.memory_status='error'
            return ''
