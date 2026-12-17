"""Local team supervisor: control plane only. A child owns its native IM connection."""
import hashlib,json,re,select,subprocess,sys,threading,time
from pathlib import Path
from directory_store import revision_digest,require
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'de-client/resident'))
from resident_capability import validate

ENTRY=Path(__file__).resolve().parents[2]/'de-client/resident/group_process.py'

class Fleet:
    def __init__(self,root,company,profiles,*,entry=ENTRY,contact=None,snapshot=None,checkpoint=None):
        self.root=Path(root).resolve(strict=True)
        self.company=company
        if hasattr(company,'member'):company.member.fleet=self
        self.entry=entry.resolve(strict=True)
        self.lock=threading.Lock()
        self.records:dict[str,dict]={}
        for k,p in profiles.items():
            require(re.fullmatch('A-[A-Za-z0-9_-]+',k) and p['model']=='local','FLEET_SCOPE')
            self.records[k]=dict(profile=validate(p),revision=1,status='draft',used=0)
        require(1<=len(profiles)<=64,'FLEET_ROSTER')
        self.contact=contact or next(iter(profiles))
        require(self.contact in profiles,'FLEET_CONTACT')
        self.checkpoint=checkpoint
        self.children={};self.bindings={};self.expiry={}

        if snapshot:
            require(set(snapshot['records'])==set(profiles),'RESTORE_ROSTER')
            self.records=snapshot['records'];self.expiry=snapshot['expiry'];self.bindings=snapshot['bindings']
            self.contact=snapshot['contact']
            require(self.contact in profiles and snapshot['group']==company.group,'RESTORE_ROOM')
            for k,r in self.records.items():
                require(r['status'] in ('draft','running','paused','retired'),'RECOVERY_REQUIRED')
                validate(r['profile'])
                if r['status']=='retired':require(not (self.root/k/'employee').exists() and k not in self.bindings,'RETIRE_UNKNOWN')

    def persist(self):
        if self.checkpoint:
            self.checkpoint(dict(group=self.company.group,records=self.records,bindings=self.bindings,expiry=self.expiry,contact=self.contact))

    def __enter__(self):
        try:
            for k,r in self.records.items():
                if r['status'] in ('running','paused'):
                    self.company.verify(k,self.bindings[k]);r.update(self.launch(k,False))
            self.persist();return self
        except BaseException:
            self.__exit__();raise

    def __exit__(self,*args):
        for proc in self.children.values():
            if proc.stdin:proc.stdin.close()
            try:proc.wait(timeout=30)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if proc.stdout:proc.stdout.close()

    def route(self):
        employees=[]
        for k,r in self.records.items():
            if r['status'] in ('draft','retired'):continue
            p=r['profile'];aliases=list(dict.fromkeys([p['name'],p['role']]))
            import unicodedata
            require(all(0<len(a)<=48 and a.strip()==a==unicodedata.normalize('NFKC',a)
                        and not any(ch in '@;,，；:：、"`“”「」『』' or unicodedata.category(ch).startswith('C') for ch in a)
                        for a in aliases),'INVALID_ALIAS')
            employees.append(dict(id=k,aliases=aliases))
        config=dict(orgId=self.company.workspace,groupId=self.company.group,contactId=self.contact if any(x['id']==self.contact for x in employees) else (employees[0]['id'] if employees else None),employees=employees)
        return json.dumps(dict(format='de-group-routing/1',revision=1,tenant=self.company.tenant,
                               mode='mentions_and_aliases',config=config),ensure_ascii=False)

    def reload_routes(self):
        route=self.route()
        for k in self.children:
            scope=dict(employee=k,workspace=self.company.workspace,tenant=self.company.tenant,group=self.company.group,
                       revision=1,digest=hashlib.sha256(route.encode()).hexdigest())
            info=self.exchange(k,'route:'+json.dumps(dict(route=route,scope=scope)))
            require(info['status']==self.records[k]['status'],'ROUTE_REFRESH')

    def exchange(self,k,command):
        proc=self.children[k]
        if proc.poll() is not None:raise ValueError('CHILD_EXIT')
        assert proc.stdin and proc.stdout
        proc.stdin.write((command+'\n').encode());proc.stdin.flush()
        require(select.select([proc.stdout],[],[],190)[0],'CHILD_TIMEOUT')
        raw=proc.stdout.readline(4096);require(raw,'CHILD_EXIT')
        data=json.loads(raw)
        if command in ('stop','retire'):
            require(proc.wait(timeout=10)==0,'STOP_UNKNOWN')
            proc.stdin.close();proc.stdout.close();del self.children[k]
        return data

    def launch(self,k,first):
        r=self.records[k];profile=r['profile'];binding=self.bindings[k]
        folder=self.root/k
        if first:
            folder.mkdir(mode=0o700);(folder/'employee').mkdir(mode=0o700)
        require(folder.resolve()==folder and (folder/'employee').resolve()==folder/'employee','FLEET_PATH')
        record=dict(digest=revision_digest(profile))
        if first:record['profile']=profile
        route=self.route()
        scope=dict(employee=k,workspace=self.company.workspace,tenant=self.company.tenant,group=self.company.group,
                   revision=1,digest=hashlib.sha256(route.encode()).hexdigest())
        boot=dict({key:v for key,v in binding.items() if key!='device_key'},paused=r['status']=='paused' or self.expiry[k]<=time.time(),record=record,port=self.company.port,route=route,scope=scope,expiry=self.expiry[k])
        self.children[k]=subprocess.Popen([sys.executable,'-IB',str(self.entry)],cwd=folder,
                                           stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        info=self.exchange(k,json.dumps(boot));require(info['status']==('paused' if boot['paused'] else 'running'),'ACTIVATION_UNKNOWN')
        return info

    def view(self):
        result={}
        for k,r in self.records.items():
            if k in self.children and r['status'] in ('running','paused'):
                r.update(self.exchange(k,'state'))
            result[k]=dict(r,expires=self.expiry.get(k),contact=k==self.contact,pid=self.children[k].pid if k in self.children else None,
                           computer=self.bindings.get(k,{}).get('computer'))
        return result

    def dispatch(self,op,body):
        with self.lock:
            if op=='state':return self.view()
            if op=='add':
                from directory_store import DEFAULT
                require(len(self.records)<3,'TEAM_FULL')
                k='A-member'+str(len(self.records)+1);require(k not in self.records,'DUPLICATE_EMPLOYEE')
                self.records[k]=dict(profile=dict(DEFAULT,model='local',name='员工'+str(len(self.records)+1),limit=100),revision=1,status='draft',used=0)
                self.persist();return self.view()
            k=body.get('employee');require(k in self.records,'EMPLOYEE')
            r=self.records[k];status=r['status']
            require(type(body.get('revision')) is int and body['revision']==r['revision'],'STALE_REVISION')
            if op=='save':
                require(status=='draft','ROUTE_FROZEN')
                p=validate(body['profile']);require(p['model']=='local','FLEET_SCOPE')
                if body.get('contact') is True:self.contact=k
                r.update(profile=p,revision=r['revision']+1);self.persist();return self.view()
            if op=='renew':
                require(status=='paused' and self.expiry[k]<=time.time(),'NOT_EXPIRED')
                require(body.get('confirm') is True,'CONFIRM_REQUIRED')
                self.company.verify(k,self.bindings[k])
                before=self.exchange(k,'state');require(before['status']=='paused','PAUSE_UNKNOWN')
                r.update(status='unknown',revision=r['revision']+1);self.persist()
                require(self.exchange(k,'stop')['status']=='stopped','STOP_UNKNOWN')
                self.expiry[k]=time.time()+1500
                info=self.launch(k,False)
                require(info['status']=='running' and info['used']==before['used'],'RENEW_UNKNOWN')
                r.update(info);self.persist();return self.view()
            allowed={'onboard':('draft',),'pause':('running',),'resume':('paused',),
                     'restart':('running',),'retire':('running','paused','fault')}
            require(status in allowed.get(op,()),'TRANSITION')
            if op=='retire':require(body.get('confirm') is True,'CONFIRM_REQUIRED')
            if op in ('restart','resume'):require(self.expiry[k]>time.time(),'EXPIRED')
            if op=='onboard':
                r['status']='validating'
                try:self.route()
                finally:r['status']=status
            r.update(status='unknown',revision=r['revision']+1)
            self.persist()
            if op=='onboard':
                binding=self.company.enroll(k)
                require(all(x['computer']!=binding['computer'] for x in self.bindings.values()),'DEVICE_COLLISION')
                if 'direct' in binding:r['direct']=binding['direct']
                self.bindings[k]=binding;self.company.authorize(k,True)
                self.expiry[k]=time.time()+1500
                info=self.launch(k,True)
            elif op=='restart':
                require(self.exchange(k,'stop')['status']=='stopped','STOP_UNKNOWN')
                info=self.launch(k,False)
            elif op=='retire':
                if status=='running':require(self.exchange(k,'pause')['status']=='paused','PAUSE_UNKNOWN')
                self.company.authorize(k,False)
                self.company.depart(k,self.bindings[k])
                info=self.exchange(k,'retire')
                require(info['status']=='retired' and not (self.root/k/'employee').exists(),'RETIRE_UNKNOWN')
                del self.bindings[k]
            else:info=self.exchange(k,op)
            r.update(info);self.persist()
            if op in ('onboard','retire'):self.reload_routes()
            return self.view()
