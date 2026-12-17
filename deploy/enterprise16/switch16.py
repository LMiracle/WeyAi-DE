"""Maintenance-window switch for two cold, isolated Compose stacks. No live writes allowed."""
import hashlib, json, subprocess
from pathlib import Path


def switch(old,new,gate):
    if old.name==new.name:raise ValueError('SAME_PROJECT')
    if vars(old).get('issuer') != vars(new).get('issuer'):
        raise ValueError('ISSUER_MISMATCH')
    old.stopped();new.stopped()
    try:
        new.start()
        gate()  # raise to reject before admitting users
    except Exception:
        new.stop()
        new.stopped()  # never resume a second copy unless the first is fenced
        old.start()
        raise


class Stack:
    roles=('im','server','member','worker1','worker2')
    def __init__(self,name,config,env,*,dsh=False):
        self.name=name;self.config=Path(config).resolve(strict=True);self.env=env
        self.files=['-f',str(self.config)]
        if dsh:self.files.extend(['-f',str(self.config.with_name('dsh16.yaml').resolve(strict=True))])
        self.issuer=None
        if dsh and env.get('DE_SKILL_PUBLIC_KEY'):
            key=Path(env['DE_SKILL_PUBLIC_KEY'])
            if not key.is_absolute() or not key.is_file() or key.stat().st_size>2048:
                raise ValueError('INVALID_ISSUER')
            data=key.read_bytes()
            if not data.startswith(b'-----BEGIN PUBLIC KEY-----'):
                raise ValueError('INVALID_ISSUER')
            self.issuer=hashlib.sha256(data).hexdigest()
            self.files.extend(['-f',str(self.config.with_name('skills16.yaml').resolve(strict=True))])
        if self.run('context','show')!='desktop-linux':raise ValueError('LOCAL_ONLY')
        self.pins=self.inventory()

    def run(self,*args):
        return subprocess.check_output(['docker',*args],env=self.env,text=True,timeout=175).strip()

    def compose(self,*args):return self.run('compose','-p',self.name,*self.files,*args)

    def inventory(self):
        ids=self.run('ps','-aq','--no-trunc','--filter','label=com.docker.compose.project='+self.name).split()
        if len(ids)!=len(self.roles):raise ValueError('INCOMPLETE_STACK')
        fmt='{{index .Config.Labels "com.docker.compose.service"}} {{.Id}} {{.Image}} {{json .Mounts}}'
        pins={}
        for line in self.run('inspect','-f',fmt,*ids).splitlines():
            role,cid,image,mounts=line.split(' ',3)
            if role not in self.roles or role in pins:raise ValueError('SERVICE_SCOPE')
            if role!='member':
                target='/state' if role=='im' else '/data'
                if not any(m.get('Name')==self.name+'_'+role and m['Destination']==target and m['RW'] for m in json.loads(mounts)):
                    raise ValueError('VOLUME_SCOPE')
            if role in ('server','worker1','worker2'):
                keys=[m for m in json.loads(mounts) if m['Destination']=='/run/secrets/skill_issuer.pem']
                if self.issuer:
                    if len(keys)!=1 or keys[0]['RW'] or keys[0]['Type']!='bind':
                        raise ValueError('ISSUER_MOUNT')
                    key=Path(self.env['DE_SKILL_PUBLIC_KEY'])
                    if hashlib.sha256(key.read_bytes()).hexdigest()!=self.issuer:
                        raise ValueError('ISSUER_DRIFT')
                elif keys:raise ValueError('UNEXPECTED_ISSUER')
            pins[role]=(cid,image)
        return pins

    def verify(self,running):
        if self.inventory()!=self.pins:raise ValueError('STACK_DRIFT')
        states=self.run('inspect','-f','{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}',*[v[0] for v in self.pins.values()]).splitlines()
        # Docker retains the last health result even after a clean stop.
        if not running:
            print('cold states',self.name,[s.strip() for s in states],flush=True)
        valid=lambda s: s.strip() in ('running','running healthy') if running else s.partition(' ')[0] in ('created','exited')
        if len(states)!=len(self.roles) or not all(map(valid,states)):
            raise ValueError('STACK_STATE')
        if running and self.issuer:
            for role in ('server','worker1','worker2'):
                actual=self.run('exec',self.pins[role][0],'python3','-IB','-c',
                    "import hashlib,pathlib;print(hashlib.sha256(pathlib.Path('/run/secrets/skill_issuer.pem').read_bytes()).hexdigest())")
                if actual!=self.issuer:raise ValueError('ISSUER_CONTENT')
        if not running:
            for role in self.roles:
                if role!='member' and self.run('ps','-q','--filter','volume='+self.name+'_'+role):raise ValueError('ACTIVE_VOLUME')

    def stopped(self):self.verify(False)
    def stop(self):
        if self.inventory()!=self.pins:raise ValueError('STACK_DRIFT')
        self.compose('stop')
    def start(self):
        self.stopped();self.compose('start','--wait','--wait-timeout','120');self.verify(True)
