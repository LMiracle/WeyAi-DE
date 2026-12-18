"""Local synthetic four-volume forward + reverse migration. Never target existing projects."""
import base64,hashlib,hmac,json,os,secrets,sys,tempfile,time,shutil
from pathlib import Path
from http.client import HTTPConnection
from contextlib import closing
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'qa/validation/v16'),str(ROOT/'deploy/enterprise16')]
from team_native16 import Team,sales_model
from cold16 import transfer,ROLES
if not __debug__:raise RuntimeError('assertions required')
run=secrets.token_hex(8);report:dict={'run':run,'phases':[],'cleanup':False}
evidence=ROOT/'dist'/('upgrade20-'+run+'.json')
def log(phase,**info):
    report['phases'].append(dict(phase=phase,**info));evidence.write_text(json.dumps(report,indent=2))
    print(phase,info,flush=True)

def digest(b):return hashlib.sha256(b).hexdigest()

class Stack(Team):
    def __init__(self,role,release,folder):
        super().__init__(None);self.project='cold20'+role+run
        self.folder=folder
        assert not self.docker('ps','-aq','--filter','label=com.docker.compose.project='+self.project)
        assert not self.docker('volume','ls','-q','--filter','name='+self.project)
        cfg=json.loads((folder/'internal.json').read_text());self.env.update(cfg,DE_MODEL_URL='http://host.docker.internal:18673')
        self.sign=hmac.new((folder/'wrap.bin').read_bytes(),b'de-im-member-v1',hashlib.sha256).hexdigest()
        tags={'im':'archive20','worker':'rc20','server':'rc20'} if release=='old' else {'im':'upgrade20','worker':'upgrade20','server':'relay20'}
        images={k:self.docker('image','inspect','-f','{{.Id}}','weyai-de16-'+k+':'+v) for k,v in tags.items()}
        services={k:dict(image=images['worker' if k.startswith('worker') else 'server' if k=='member' else k]) for k in ['im','worker1','worker2','member','server']}
        services['im'].update(environment={'DE_IM_SIGNING_KEY':self.sign},networks=['default','web'],ports=['127.0.0.1:0:8080'])
        for k in ('server','worker1','worker2'):services[k]['secrets']=['de_slot_wrap']
        self.overlay=json.dumps(dict(services=services,secrets={'de_slot_wrap':{'file':(folder/'wrap.bin').as_posix()}}))
        self.images=images
    def launch(self):
        self.up();self.port=int(self.compose('port','im','8080').split(':')[-1])
        for role,v in json.loads(self.overlay)['services'].items():
            actual=self.docker('inspect','-f','{{.Image}} {{.State.Health.Status}}',self.compose('ps','-q',role))
            assert actual==v['image']+' healthy'
        log(self.project+' ready',images=self.images)
    def stop(self):
        for roles in [('server','member'),('worker1','worker2'),('im',)]:
            self.compose('stop','-t','45',*roles)
            for role in roles:
                code=self.docker('inspect','-f','{{.State.ExitCode}} {{.State.OOMKilled}}',self.compose('ps','-a','-q',role))
                assert code=='0 false',(role,code)
        log(self.project+' stopped',clean=True)
    def login(self):
        self.admin='';self.admin=self.api('login',username='admin',password=password)['session']
    def admin_op(self,op,**kw):return self.api(op,tenantId=tenant,**kw)
    def member_op(self,op,**body):
        revision=getattr(self,'revision','init')
        msg=f'{subject}.{revision}.{int(time.time())}'
        mac=hmac.new(self.sign.encode(),(msg+'.'+op).encode(),'sha256').hexdigest()
        with closing(HTTPConnection('127.0.0.1',self.port,timeout=30)) as c:
            c.request('POST','/member/'+op,json.dumps(body),{'Content-Type':'application/json','Authorization':'Bearer '+msg+'.'+mac})
            res=c.getresponse();assert res.status==200,(op,res.status);return json.loads(res.read())
    def identify(self):
        self.revision=self.member_op('me')['revision']
        me=self.member_op('me');assert me['member']==owner and me['tenant']==tenant and {p['id'] for p in me['people']}=={employee,sibling}
    def write(self,phase):
        text='请原样重复以下字符串，不要解释或介绍自己：QA'+secrets.token_hex(3).upper()
        mid=self.member_op('send',employee=employee,text=text)['id']
        end=time.monotonic()+130
        while time.monotonic()<end:
            rows=self.member_op('history',employee=employee)['rows'];answers=[r for r in rows if r.get('quote')==mid]
            if answers:break
            time.sleep(1)
        assert len(answers)==1 and answers[0]['author']==employee and not answers[0]['body'].startswith('本次处理未完成')
        blob=secrets.token_hex(32).encode()
        file_id=self.member_op('send',employee=sibling,text='archive '+phase,file=dict(name=phase+'.txt',mime='text/plain',dataBase64=base64.b64encode(blob).decode()))['id']
        files[file_id]=digest(blob)
        log('wrote '+phase,request=mid,reply=answers[0]['id'],attachment=file_id,sha=digest(blob))
    def snapshot(self):
        state=self.admin_op('state');assert state['members'][0]['weyUser']=='42' and state['provider']['url']==endpoint
        assert {x['id'] for x in state['employees']}=={employee,sibling}
        live=self.admin_op('inspect',id=employee);paused=self.admin_op('inspect',id=sibling)
        assert live['status']=='running' and paused['status']=='paused' and paused['sealed']
        for mid,expected in files.items():
            data=self.member_op('download',employee=sibling,mid=mid,index=0)['data'];assert digest(base64.b64decode(data,validate=True))==expected
        history=[self.member_op('history',employee=k)['rows'] for k in (employee,sibling)]
        assert len(history[0])==2*len(files) and len(history[1])==len(files)
        info=json.loads(self.docker('exec',self.ids['worker1'],'python3','-IB','-c',READBACK))
        assert info['count']==len(files) and info['used']==live['used'] and info['used']==info['receipts'] and info['used']>=len(files)
        assert info['memories']>=len(files) and info['vectors']>=len(files)
        return dict(history=digest(json.dumps(history,sort_keys=True).encode()),attachments=dict(files),**info)

READBACK="""import sqlite3,json,hashlib
from pathlib import Path
root=Path('/data/employee')
(db,)=list((root/'dsh-state/memos').rglob('memory.db'))
def open_db(p):return sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
d=open_db(root/'requests.sqlite');mem=open_db(db)
rows=mem.execute('select session_id,user_text,hex(vec_summary) from traces order by rowid').fetchall()
usage=d.execute('select mid,incoming,outgoing from receipts16 order by mid').fetchall()
print(json.dumps(dict(count=d.execute('select count(*) from direct_inbox').fetchone()[0],used=d.execute('select count(*) from claims').fetchone()[0],receipts=len(usage),memories=len(rows),vectors=sum(bool(x[2]) for x in rows),ledger=hashlib.sha256(repr(usage).encode()).hexdigest(),memory=hashlib.sha256(repr(rows).encode()).hexdigest())))"""

def migrate(source,role,release):
    source.stop();backup='de16backup-'+run+role;backups[backup]=source.project
    stash=private/('snapshot-'+role);shutil.copytree(source.folder,stash)
    transfer('pack',source.project,backup)
    restored=private/role;shutil.copytree(stash,restored)
    for f in ('wrap.bin','internal.json'):assert (restored/f).read_bytes()==(source.folder/f).read_bytes()
    dest=Stack(role,release,restored);stacks.append(dest);dest.compose('create','--no-build','--pull','never')
    transfer('restore',dest.project,backup);dest.launch();dest.login();dest.identify();return dest

if __name__=='__main__':
    print(evidence,flush=True);stacks=[];backups={};files={}
    endpoint='https://qa.invalid/v1';password=secrets.token_hex(20);subject=digest(b'wey:200:42')
    with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp:
        private=Path(tmp);src=private/'base';src.mkdir()
        (src/'internal.json').write_text(json.dumps({k:secrets.token_hex(32) for k in ('DE_INTERNAL_TOKEN','DE_BOOTSTRAP_TOKEN')}))
        (src/'wrap.bin').write_bytes(secrets.token_bytes(32))
        try:
            old=Stack('base','old',src);stacks.append(old);old.launch()
            old.docker('exec','-i',old.ids['server'],'python3','-B','/enterprise/login16.py',stdin=password)
            old.login();tenant=old.api('createTenant',name='Upgrade')['id'];dep=old.admin_op('createDepartment',name='QA')['id']
            owner=old.admin_op('createMember',name='Owner',department=dep)['id'];assert old.admin_op('bindWey',id=owner,orgId='200',userId='42')['sync']=='synced'
            old.api('setBaseUrl',url=endpoint)
            employee=old.admin_op('onboard',name='Lin',role='QA',modelName=sales_model.MODEL,owner=owner,plugins=[])['id']
            sibling=old.admin_op('onboard',name='Xia',role='QA',modelName='openai/gpt-6.2-sol',owner=owner,plugins=[],apiKey=secrets.token_hex(24),expectedBaseUrl=endpoint)['id']
            old.admin_op('pause',id=sibling);old.identify();old.write('before');before=old.snapshot();log('baseline',**before)
            new=migrate(old,'forward','new');assert new.snapshot()==before;log('upgrade verified')
            new.write('after');after=new.snapshot();log('after write',**after)
            back=migrate(new,'reverse','old');assert back.snapshot()==after;log('rollback retained new writes')
            back.write('rollback');last=back.snapshot();log('rollback writable',**last)
        finally:
            for t in reversed(stacks):
                t.compose('down','-v','--timeout','45')
                assert not t.docker('ps','-aq','--filter','label=com.docker.compose.project='+t.project)
                assert not t.docker('volume','ls','-q','--filter','label=com.docker.compose.project='+t.project)
            for vol,source in backups.items():
                if vol in old.docker('volume','ls','-q','--filter','label=de16.source='+source).splitlines():old.docker('volume','rm',vol)
                assert vol not in old.docker('volume','ls','-q').splitlines()
            report['cleanup']=True;log('cleanup verified')
