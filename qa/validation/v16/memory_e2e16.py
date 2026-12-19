"""Disposable real IM, DSH, MemOS and local embedding model."""
from resident_e2e import Trial,ROOT
from types import SimpleNamespace
import json,secrets,time
class Memory(Trial):
    def run(self):
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN']
        tenant=self.api('createTenant',name='QA')['id']
        def api(op,**kw):return self.api(op,tenantId=tenant,**kw)
        dep=api('createDepartment',name='Sales')['id']
        member=api('createMember',department=dep,name='Chen');self.member=member['token']
        key=api('onboard',owner=member['id'],name='Lin',role='Sales',modelName='qwen2.5:1.5b')['id']
        marker='HT'+secrets.token_hex(3).upper()
        def turn(text,group=False):
            old=len(self.events);target={} if group else {'employee':key}
            mid=self.api('send',text=('@'+key+' ' if group else '')+text,**target)['id']
            for _ in range(130):
                rows=[r for r in self.api('history',**target)['rows'] if r['quote']==mid and r['author']==key]
                if rows:break
                time.sleep(.5)
            assert len(rows)==1 and len(self.events)>old
            print('reply',rows[0]['body'][:100],api('inspect',id=key).get('memoryStatus'))
            return rows[0]['body'],self.events[old]['messages']
        def scan():
            return json.loads(self.docker('exec',self.ids['worker1'],'python3','-IB','-c',"""import sqlite3,json,pathlib
files=list(pathlib.Path('/data/employee/dsh-state/memos').rglob('memory.db'))
print(json.dumps(sqlite3.connect(files[0].as_uri()+'?mode=ro',uri=True).execute('select session_id,length(vec_summary),user_text from traces').fetchall() if files else []))"""))
        turn('请记住：海棠项目的验收代号是'+marker+'。请回复已记录。')
        def eventually(n):
            deadline=time.monotonic()+100
            while True:
                rows=scan()
                if len(rows)>=n and all(r[1] for r in rows):return rows
                if time.monotonic()>=deadline:raise AssertionError('MemOS capture timeout')
                time.sleep(.5)
        before=eventually(1);print('stored',before);self.record('vector',len(before)==1 and before[0][1]==4096 and marker in before[0][2])
        _,group=turn('海棠项目的验收代号是什么？',True)
        self.record('group',marker not in str(group) and scan()==before)
        api('pause',id=key)
        for rev,skill in enumerate(['skill:sales-handoff@1.1.0','']):api('switchSkill',id=key,revision=rev,skill=skill)
        self.compose('down');self.up();api('resume',id=key)
        self.record('persisted',scan()==before)
        reply,msg=turn('海棠项目的验收代号是什么？请只回复代号。')
        after=eventually(2);self.record('distinct',len(after)==2 and len({x[0] for x in after})==2)
        hits=[str(m) for m in msg if marker in str(m)]
        self.record('recall',len(hits)==1 and 'memos_context' in hits[0]);self.record('answer',marker in reply)
        self.record('retired',api('retire',id=key)['status']=='retired' and not scan())
if __name__=='__main__':
    t=Memory(SimpleNamespace(worker='weyai-de16-worker:memory17',server='weyai-de16-server:memory17',im='weyai-de16-im:offline-d1c484d9a1dbd973',wait=130))
    path=ROOT/'dist/dsh16'/('memory-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,indent=2))
    assert t.report['passed']
