"""Text-only private conversation. Embedded before the pinned worker's serve() entry."""
import fcntl, hashlib, json, os, re, socket, sqlite3, stat, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base_worker import Native,active_profile,employee,frames,need,profile,runtime_files,safe_body,STATE,ACTIVE
from types import SimpleNamespace
import weekly_engine,pilot_policy

ONLINE_RULE='仅限负责人私聊。使用在线 gpt-6.2-sol，当前正文与本场最近四组已确认问答送至 api.weytoken.com，最多四次，可能计费。可对话、写作、分析和改写；不挂载业务表、不调用工具、不运行命令或代发消息。不要输入密钥或客户资料。'

class Sales:
    def __init__(self,b,p,native,db):
        self.b,self.p,self.im,self.db=b,p,native,db
        t=b['target'];self.owner=p['owner'];self.room=b['room']
        policy=json.loads(Path('/de-deployment/seat.json').read_bytes())
        need(policy==dict(target=t,digest=b['digest'],revision=b['revision'],owner=self.owner,room=self.room,computer=b['computer']), 'SEAT_BINDING')
        need(self.owner=='A-backup' and t['employee']=='A-sales' and p['rules']==ONLINE_RULE,'ONLINE_SCOPE')
        need(not os.path.lexists('/de-data') and not Path('/de-deployment/grants.json').exists(),'UNEXPECTED_DATA')
        # Four fields are shared with tenant_retire.inspect_workspace. The signed digest is checked above.
        binding=profile.enc([t,b['computer'],self.room,self.owner]).decode()
        self.history=pilot_policy.open_progress(db,binding)
        with db:db.execute('CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY)')
        self.desk=SimpleNamespace(roles={self.room:self.owner})
        self.persona='你是销售数字员工，协助负责人完成文本任务。'+ONLINE_RULE
        self.check(self.room)

    def receive(self,room,mid):
        need(room==self.room,'OWNER_ROOM')
        text,quote=self.lookup(room,mid)
        with self.db as db:
            if not db.execute('INSERT OR IGNORE INTO claims VALUES(?)',(mid,)).rowcount:return
        self.trace(stage='receive',mid=mid,action='talk')
        t=self.b['target']
        try:
            with tempfile.TemporaryDirectory(dir='/tmp') as home:
                answer,proof=weekly_engine.answer(ACTIVE,Path(home),self.b['model_base'],self.persona,
                    t['tenant'],t['employee'],room,text,self.history[-4:],origin=mid)
            need(proof['finish']=='completed' and proof['sdk_exit']==0 and not proof['calls'] and
                 proof['model_requests']==1 and safe_body(answer),'ONLINE_RESULT')
            self.trace(stage='turn',mid=mid,**proof)
        except Exception as e:
            code=str(e) if re.fullmatch('[A-Z_]{3,60}',str(e)) else 'ONLINE_UNAVAILABLE'
            self.trace(stage='failed',mid=mid,code=code)
            need(self.lookup(room,mid)==(text,quote),'CHANGED')
            self.post(room,mid,'本次在线请求未成功（'+code+'），请查看启动窗口。未自动重试。');return
        need(self.lookup(room,mid)==(text,quote),'CHANGED')
        rid=self.post(room,mid,answer)
        pilot_policy.remember(self.db,mid,text,rid,answer)
        self.history=(self.history+[dict(user=text,assistant=answer)])[-4:]

