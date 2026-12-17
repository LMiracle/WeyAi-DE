"""Partition only the management service in a disposable Compose project."""
import json,time,secrets,argparse
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,check,sales_model

class Partition(Trial):
    def run(self):
        self.up()
        self.admin=self.env['DE_BOOTSTRAP_TOKEN']
        self.admin=self.api('createTenant',name='QA',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Sales')['id']
        self.member=self.api('createMember',department=dep,name='Chen')['token']
        owner=self.api('me')['member']
        owner_case=self.args.owner
        key=self.api('onboard',owner=owner,name='Lin',role='Sales',limit=12,modelName=sales_model.MODEL)['id']
        server=self.ids['server'];net=self.project+'_default'
        def state():
            row=self.api('state')['employees'][0];check(row['id']==key,'binding')
            return row['modelGrant'],row['status']
        def networks():return json.loads(self.docker('inspect','-f','{{json .NetworkSettings.Networks}}',server))
        def ask():
            nonce='OK'+secrets.token_hex(3).upper()
            mid=self.api('send',employee=key,text='请原样重复以下字符串，不要解释或介绍自己：'+nonce)['id']
            for _ in range(100):
                rows=self.api('history',employee=key)['rows']
                posts=[r for r in rows if r.get('quote')==mid and r['author']==key]
                if posts:break
                time.sleep(1)
            self.report.setdefault('turns',[]).append(dict(mid=mid,quoted=len(posts),calls=len(self.events)))
            check(len(posts)==1 and nonce in posts[0]['body'],'quoted reply')
            return rows
        check(state()==('granted','running'),'initial')
        check(self.docker('network','inspect','-f','{{index .Labels "com.docker.compose.project"}}',net)==self.project and net in networks(),'scope')
        self.docker('network','disconnect',net,server)
        self.record('partition',net not in networks())
        if owner_case:
            self.record('disable_pending',self.api('setMember',id=owner,active=False)['sync']=='pending')
        else:self.api('revokeModel',id=key,status=400)
        def pending():
            if not owner_case:return state()==('pending','running')
            view=self.api('state')
            return view['sync']=='pending' and any(r['id']==owner and not r['active'] for r in view['members']) and state()==('granted','running')
        self.record('pending',pending())
        self.api('resume',id=key,status=400 if owner_case else 403)
        self.record('resume_denied',True)
        ask()
        self.record('unconfirmed_still_operational',len(self.events)==1 and pending())
        self.compose('restart','server')
        for _ in range(35):
            try:
                addr=self.compose('port','server','8080')
                if addr=='invalid IP:0':time.sleep(.5);continue
                check(addr.startswith('127.0.0.1:') and 0<int(addr.split(':')[1])<=65535,'port')
                self.ports['server']=int(addr.split(':')[1])
                persisted=pending();break
            except (OSError,ValueError):time.sleep(1)
        else:raise RuntimeError('restart')
        self.record('durable',net not in networks() and persisted)
        start=time.monotonic();self.docker('network','connect','--alias','server',net,server)
        expected=('granted' if owner_case else 'revoked','paused')
        for _ in range(50):
            if state()==expected:break
            time.sleep(1)
        self.report['seconds']=round(time.monotonic()-start,2)
        self.record('automatic',state()==expected and self.api('inspect',id=key)['status']=='paused')
        if owner_case:
            self.api('me',status=401);self.api('resume',id=key,status=404)
            self.record('identity_revoked',self.api('state')['sync']=='synced')
            check(self.api('setMember',id=owner,active=True)['sync']=='synced','enable')
        else:self.api('resume',id=key,status=403)
        held=self.api('send',employee=key,text='此消息不应执行')['id']
        if not owner_case:self.api('grantModel',id=key)
        time.sleep(3)
        self.record('explicit_resume',state()==('granted','paused') and len(self.events)==1)
        self.api('resume',id=key);rows=ask()
        self.record('no_replay',not any(r.get('quote')==held for r in rows) and len(self.events)==2)
        live=self.api('inspect',id=key)
        self.record('usage',live['used']==len(self.events) and live['tokens']['missing']==0)
        self.api('retire',id=key)
        self.record('retired',state()[1]=='retired')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--owner',action='store_true');args=parser.parse_args()
    t=Partition(SimpleNamespace(owner=args.owner,server='weyai-de16-server:offline-0e9e203f09cad784',worker='weyai-de16-worker:offline-0e6ddd0ecef671da',im='weyai-de16-im:offline-d1c484d9a1dbd973'))
    t.report['mode']='owner' if args.owner else 'model'
    path=ROOT/'dist/dsh16'/('partition-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,indent=2),encoding='utf8')
    raise SystemExit(not t.report['passed'])
