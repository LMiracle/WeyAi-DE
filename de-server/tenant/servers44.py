"""Global host inventory and one-attempt provisioning. Never store SSH credentials."""
import ipaddress,json,os,re,secrets,subprocess,threading,time
from nodes20 import check,now

PUBLIC=('name','ip','port','user','method','fingerprint')
ERRORS={'SSH_HOST_KEY_MISMATCH','SSH_CONNECT_FAILED','SSH_AUTH_FAILED','SSH_PROBE_FAILED','SSH_KEY_INVALID','SSH_POLICY_INVALID','SSH_SUDO_REQUIRED','HOST_ALREADY_INSTALLED','HOST_NOT_READY','INSTALL_UNCONFIRMED','BUNDLE_UNAVAILABLE','NODE_OFFLINE','NODE_EXISTS','NODE_BUSY','NODE_CALLBACK_FAILED','DOCKER_INSTALL_FAILED','SSH_DISABLED','SSH_TIMEOUT'}

def invoke(action,packet):
    exe=os.environ.get('DE_BOOTSTRAP44','/opt/de-node/de-bootstrap')
    try:
        proc=subprocess.run([exe,'managed',action],input=json.dumps(packet).encode(),capture_output=True,timeout=45 if action=='test' else 1800)
    except subprocess.TimeoutExpired:raise ValueError('SSH_TIMEOUT') from None
    except OSError:raise ValueError('SSH_DISABLED') from None
    if proc.returncode:
        code=proc.stderr.decode(errors='replace').strip()
        raise ValueError(code if code in ERRORS else 'INSTALL_UNCONFIRMED')
    try:
        report=json.loads(proc.stdout)
        check(isinstance(report,dict),'SSH_PROBE_FAILED')
        return {k:report[k] for k in ('hostname','arch','os','freeKiB','docker','compose','admin','installed','ready') if k in report}
    except (TypeError,ValueError):raise ValueError('SSH_PROBE_FAILED') from None

class Servers:
    def __init__(self,org,nodes,fleet,placement):
        self.org,self.nodes,self.fleet,self.placement=org,nodes,fleet,placement
        self.lock=threading.Lock();self.active=set();self.slots=threading.BoundedSemaphore(3)
        with org._tx(True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS server_jobs44(id TEXT PRIMARY KEY,address TEXT,config TEXT,stage TEXT,error TEXT,updated INTEGER,node TEXT,probe TEXT)''')
            db.execute("UPDATE server_jobs44 SET stage='unknown',error='INTERRUPTED' WHERE stage IN ('testing','deploying')")

    def update(self,job,stage,error='',node=None,report=None):
        with self.org._tx(True) as db:
            db.execute('UPDATE server_jobs44 SET stage=?,error=?,updated=?,node=coalesce(?,node),probe=coalesce(?,probe) WHERE id=?',
                       (stage,error,now(),node,json.dumps(report) if report else None,job))

    def admitted(self,node,*,prepare=False):
        with self.org._tx() as db:
            job=db.execute('SELECT stage FROM server_jobs44 WHERE node=? ORDER BY rowid DESC LIMIT 1',(node,)).fetchone()
            if not job:return True
            row=db.execute('SELECT seq,seen,report,revoked FROM nodes20 WHERE id=?',(node,)).fetchone()
            if not row or row['revoked'] or not row['seen'] or not 0<=now()-row['seen']<45 or row['seq']<2:return False
            report=json.loads(row['report'] or '{}')
            if report.get('dockerStatus')!='running':return False
            if prepare and job['stage']=='ready' and report.get('migrationImage') is True and report.get('imageMissing') is True:return True
            return job['stage'] in ('waiting','ready','unknown') and report.get('ready') is True

    def overview(self,token):
        check(self.org.auth(token)['role']=='platform','FORBIDDEN')
        nodes=self.nodes.admin(token,'nodeList',{})['nodes'];indexed={n['nodeId']:n for n in nodes}
        for n in nodes:
            n['employees']=[];n['tenants']=[];n['report']={k:v for k,v in (n['report'] or {}).items() if k not in ('preparation','preparedTenants')}
        grants={r['nodeId']:set(r['grants']) for r in self.nodes.pool(token)}
        with self.org._tx() as db:
            tenants=db.execute('SELECT org,name FROM tenants WHERE enabled=1 ORDER BY name').fetchall()
            records=db.execute('SELECT * FROM server_jobs44 ORDER BY rowid DESC').fetchall()
        for t in tenants:
            for nid,n in indexed.items():
                if t['org'] in grants.get(nid,()):n['tenants'].append(t['name'])
            for e in self.fleet.list(t['org']):
                n=indexed.get(e.get('nodeId'))
                if not n or e['status']=='retired':continue
                p=(self.placement.state(t['org'],e['id']) if self.placement else None) or {}
                actual=next((x for x in n['report'].get('instances',[]) if x['id']==p.get('container') and x['employee']==e['id'] and x['tenant']==t['org']),None)
                n['employees'].append(dict(id=e['id'],tenant=t['name'],name=e['name'],role=e['role'],model=e['modelName'],status=e['status'],stage=p.get('stage'),container=(p.get('container') or '')[:12],instance=actual if n['status']=='online' else None))
        jobs=[]
        for row in records:
            n=indexed.get(row['node']);config=json.loads(row['config']);stage=row['stage'];error=row['error']
            if n:
                n.setdefault('connection',config)
                if stage in ('waiting','unknown') and self.admitted(n['nodeId']):
                    self.update(row['id'],'ready');stage='ready';error=''
                elif stage=='waiting' and now()-row['updated']>180:
                    self.update(row['id'],'unknown','NODE_CALLBACK_FAILED');stage='unknown';error='NODE_CALLBACK_FAILED'
            if len(jobs)<100:jobs.append(dict(id=row['id'],config=config,stage=stage,error=error,updated=row['updated'],nodeId=row['node'],probe=json.loads(row['probe'] or '{}')))
        return dict(nodes=nodes,jobs=jobs,enabled=bool(os.getenv('DE_SSH_ALLOW')),time=now())

    def request(self,token,op,b):
        check(self.org.auth(token)['role']=='platform','FORBIDDEN')
        check(op in ('serverTest','serverDeploy') and set(b)==set(PUBLIC)|{'secret'}|({'passphrase'} if b.get('method')=='key' else set()))
        check(all(type(v) is str for k,v in b.items() if k!='port') and type(b['port']) is int and 1<=b['port']<=65535)
        check(0<len(b['name'])<=80 and b['name']==b['name'].strip() and b['name'].isprintable() and re.fullmatch('[a-zA-Z_][a-zA-Z0-9_-]{0,31}',b['user']))
        check(b['method'] in ('key','password') and 0<len(b['secret'])<=48000 and len(b.get('passphrase',''))<=1024)
        check(re.fullmatch('SHA256:[a-zA-Z0-9+/]{43}',b['fingerprint']),'SSH_POLICY_INVALID')
        try:ip=ipaddress.IPv4Address(b['ip'])
        except ValueError:raise ValueError('SSH_POLICY_INVALID') from None
        addr=str(ip)+':'+str(b['port'])
        check(addr in os.environ.get('DE_SSH_ALLOW','').split(',') and not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved) and str(ip)!=os.getenv('CONTROL_IP'),'SSH_POLICY_INVALID')
        deploy=op=='serverDeploy'
        if deploy:
            check(self.placement is not None and os.getenv('DE_DEPLOY44')=='1','INSTALL_DISABLED')
            from pathlib import Path
            try:manifest=json.loads(Path('/opt/de-node/release44/release.json').read_bytes())
            except (OSError,ValueError):raise ValueError('BUNDLE_UNAVAILABLE') from None
            check(manifest.get('worker')==self.placement.image and manifest.get('control')==os.getenv('CONTROL_IP'),'BUNDLE_UNAVAILABLE')
        with self.lock:
            check(addr not in self.active and self.slots.acquire(False),'NODE_BUSY');self.active.add(addr)
        job=secrets.token_hex(16)
        try:
            with self.org._tx(True) as db:
                if deploy:check(not db.execute("SELECT 1 FROM server_jobs44 WHERE address=? AND stage IN ('ready','waiting','deploying','unknown')",(addr,)).fetchone(),'NODE_BUSY')
                db.execute('INSERT INTO server_jobs44 VALUES(?,?,?,?,?,?,NULL,NULL)',(job,addr,json.dumps({k:b[k] for k in PUBLIC}),'testing','',now()))
        except Exception:
            self.release(addr);raise
        packet=dict(address=addr,user=b['user'],method=b['method'],fingerprint=b['fingerprint'],secret=b['secret'],passphrase=b.get('passphrase',''))
        if not deploy:return self.execute(token,addr,job,b['name'],packet,False)
        threading.Thread(target=self.execute,args=(token,addr,job,b['name'],packet,True),daemon=True).start()
        return dict(jobId=job,stage='testing')

    def release(self,addr):
        with self.lock:self.active.discard(addr);self.slots.release()

    def execute(self,token,addr,job,name,packet,deploy):
        modifying=False
        try:
            result=invoke('test',packet)
            self.update(job,'tested' if not deploy else 'testing',report=result)
            if not deploy:return dict(jobId=job,stage='tested',probe=result)
            check(not result.get('installed'),'HOST_ALREADY_INSTALLED')
            check(result.get('admin'),'SSH_SUDO_REQUIRED')
            check(result.get('arch')=='x86_64' and result.get('freeKiB',0)>=8388608,'HOST_NOT_READY')
            self.update(job,'deploying');modifying=True
            # Prepare dependencies before issuing the short-lived enrollment.
            invoke('prepare',packet)
            invite=self.nodes.admin(token,'nodeInvite',dict(name=name))
            packet['invite']={k:invite[k] for k in ('tenantId','nodeId','token')}
            self.update(job,'deploying',node=invite['nodeId'])
            invoke('activate',packet);self.update(job,'waiting')
        except Exception as exc:
            code=str(exc) if str(exc) in ERRORS else 'INSTALL_UNCONFIRMED'
            self.update(job,'unknown' if modifying else 'failed',code)
            if not deploy:raise ValueError(code) from None
        finally:
            packet.clear();self.release(addr)
