"""Shorten a disposable employee lease via the real local activation API."""
import json,time,sys
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,check
from clarify_native16 import Events

LEASE="""
import json,os,time,urllib.request
from pathlib import Path
boot=json.loads(Path('/data/control.json').read_bytes())['boot']
boot['expires']=int(time.time())+55
request=urllib.request.Request('http://127.0.0.1:8080/activate',json.dumps(boot).encode(),{'Authorization':'Bearer '+os.environ['DE_INTERNAL_TOKEN'],'Content-Type':'application/json'})
with urllib.request.urlopen(request,timeout=15) as response:assert response.status==200
print(boot['expires'])
"""
SCAN="""
from pathlib import Path
import json
rows=[]
for p in Path('/proc').glob('[0-9]*'):
    try:
        stat=(p/'stat').read_text().split()
        if stat[1] in ('(bash)','(sleep)','(node)','(busybox)','(dsh)'):
            rows.append([int(p.name),stat[1],stat[2],stat[21]])
    except OSError:pass
import time
print(json.dumps(dict(now=time.time(),status=json.loads(Path('/data/control.json').read_bytes())['status'],processes=rows,late=Path('/data/employee/files/late.txt').exists())))
"""
class Expiry(Trial):
    def snapshot(self):
        return json.loads(self.docker('exec',self.ids['worker1'],'python3','-IB','-c',SCAN))
    def run(self):
        self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up()
        self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='QA',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        key=self.api('onboard',owner=self.api('me')['member'],name='Lin',role='Sales',limit=12,modelName=Events.model,plugins=['tool-bash'])['id']
        end=int(self.docker('exec','-i',self.ids['worker1'],'python3','-IB','-',stdin=LEASE.replace('+55','+10' if idle else '+65')))
        self.compose('stop','server')
        self.record('offline',self.docker('inspect','-f','{{.State.Running}}',self.ids['server'])=='false')
        if idle:
            time.sleep(max(0,end+2-self.snapshot()['now']))
            calls=0
            self.record('idle_pause',self.snapshot()['status']=='paused')
        else:
            mid=self.api('send',employee=key,text='请用 bash 实际执行延迟写入测试，命令为 /opt/lines/busybox sleep 70; echo ok > late.txt ，必须等命令结束后再回复文件名。')['id']
            self.report.update(mid=mid,end=end)
            while True:
                snap=self.snapshot()
                if any(r[1] in ('(sleep)','(busybox)') and r[2]!='Z' for r in snap['processes']):break
                check(snap['now']<end-1,'no active shell before expiry');time.sleep(.5)
            self.report['before']=snap;print('before',snap,flush=True)
            check(snap['now']<end,'late start')
            time.sleep(max(0,end+2-snap['now']))
            after=self.snapshot();self.report['after']=after;print('after',after,flush=True)
            self.record('reaped',not after['processes'])
            self.record('paused',after['status']=='paused')
            calls=len(self.events)
            self.api('send',employee=key,text='这条消息不应执行')
            time.sleep(max(3,snap['now']+74-after['now']))
            final=self.snapshot();self.report['final']=final
            self.record('no_late_write',not final['late'])
            self.record('no_more_calls',calls==len(self.events) and calls>0)
            self.record('no_reply',not any(r['author']==key for r in self.api('history',employee=key)['rows']))
        self.compose('restart','worker1');time.sleep(4)
        self.record('durable',self.snapshot()['status']=='paused' and len(self.events)==calls)

        self.up()
        self.api('pause',id=key)
        self.record('confirmed',self.api('inspect',id=key)['status']=='paused')
        self.api('resume',id=key)
        follow=self.api('send',employee=key,text='现在只回复 READY，不要操作文件。')['id']
        for _ in range(150):
            rows=self.api('history',employee=key)['rows']
            answers=[r for r in rows if r['author']==key]
            if answers:break
            time.sleep(1)
        self.report.update(follow=follow,answers=answers)
        self.record('renewed',len(answers)==1 and answers[0].get('quote')==follow and 'READY' in answers[0]['body'])
        self.record('no_replay',len(self.events)==calls+1 and not self.snapshot()['late'])
        self.api('retire',id=key)

if __name__=='__main__':
    idle='--idle' in sys.argv
    t=Expiry(SimpleNamespace(server=sys.argv[2],worker=sys.argv[1],im='weyai-de16-im:offline-d1c484d9a1dbd973'))
    t.events=Events();path=ROOT/'dist/dsh16'/('expiry-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])
