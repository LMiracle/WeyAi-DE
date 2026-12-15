"""Tenant frozen config delivery to a locally registered WSL receiver. No IM or model calls."""
import json, os, re, secrets, shutil, subprocess
from pathlib import Path
from store import Problem, canon, digest, need

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SIGNER=ROOT/'de-server/release/tenant_signer.mjs'
RECEIVER='de-client/distribution/tenant_profile_receiver.py'
DISTRO='Ubuntu-22.04'

def run_json(argv, payload, error, *, timeout=22):
    env={k:os.environ[k] for k in ('SystemRoot','PATH','WINDIR','USERPROFILE','LOCALAPPDATA') if k in os.environ}
    try:r=subprocess.run(argv,input=payload,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd=ROOT,env=env,timeout=timeout,check=False)
    except (OSError,subprocess.TimeoutExpired):raise Problem(503,error) from None
    try:v=json.loads(r.stdout) if len(r.stdout)<8192 else None
    except (ValueError,UnicodeError):v=None
    if r.returncode or not isinstance(v,dict):
        code=v.get('error') if isinstance(v,dict) else None
        raise Problem(409 if code else 503,code if code in ('PAIR_BROKER_NOT_READY','PAIR_RECONCILE_REQUIRED','DEPARTURE_FENCED','STARTER_NOT_READY','ACTIVATION_BINDING','ACTIVATION_SIGNATURE','ACTIVATION_RECONCILE','TARGET_MISMATCH','NOT_APPROVED','TARGET_DRIFT','TARGET_MISSING','TARGET_NOT_ACTIVE','SIGNATURE','NONROOT_REQUIRED','ENROLLMENT_CONFLICT','PRIVATE_DIRECTORY') else error)
    return v

class WslTarget:
    def __init__(self,user,*,base=None):
        need(os.name=='nt' and type(user) is str and user!='root' and re.fullmatch('[a-z_][a-z0-9_-]{0,30}',user),400,'WSL_USER_REQUIRED')
        # Scratch override is for a local smoke only; neither endpoint nor browser can set it.
        need(base is None or re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base),400,'PRIVATE_DIRECTORY');self.user=user;self.base=base
    def call(self,op,target,revision,sha,**fields):
        argv=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d',DISTRO,'-u',self.user,'--cd',str(ROOT),'--exec','/usr/bin/python3','-IB',RECEIVER]
        if self.base:argv.append(self.base)
        return run_json(argv,canon(dict(op=op,target=target,revision=revision,digest=sha,**fields)).encode(),'WSL_RECEIVER_UNAVAILABLE',timeout=55 if op.startswith(('retire','pair')) else 22)

class Delivery:
    def __init__(self,store,target=None):
        from docker_control import DockerControl
        self.store=store;self.target=target;self.docker=DockerControl(self)
        with store.tx(True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS profile_targets(org TEXT,employee TEXT,target TEXT NOT NULL,public TEXT NOT NULL,username TEXT NOT NULL,PRIMARY KEY(org,employee))')
            db.execute('CREATE TABLE IF NOT EXISTS profile_jobs(org TEXT,employee TEXT,rev INTEGER,sha TEXT NOT NULL,state TEXT NOT NULL,observed TEXT,PRIMARY KEY(org,employee,rev))')
            db.execute('CREATE TABLE IF NOT EXISTS profile_check_anchors(org TEXT,employee TEXT,rev INTEGER,sha TEXT NOT NULL,binding_sha TEXT NOT NULL,PRIMARY KEY(org,employee,rev))')
    def _sign(self,org,op,raw=b''):
        node=shutil.which('node');need(node,503,'NODE_REQUIRED');d=self.store.path.resolve().parent/'profile-signers'/digest(canon([self.store.path.name,org]).encode());return run_json([node,str(SIGNER),op,str(d)],raw,'SIGNER_UNAVAILABLE')
    def _candidate(self,db,actor,org,emp,seen):
        self.store.scope(db,actor,org,True);self.store.active_employee(db,org,emp);need(not self.store.docker_pending(db,org,emp),409,'DOCKER_REPLACE_RECONCILE');r=self.store.row(db,org,emp);need(type(seen) is str and re.fullmatch('[0-9a-f]{64}',seen),400,'INVALID_DIGEST')
        c=db.execute('SELECT sha,body FROM candidates WHERE org=? AND id=? AND rev=?',(org,emp,r['rev'])).fetchone();need(c and c['sha']==seen==digest(c['body'].encode()),409,'FROZEN_VERSION_CHANGED');cfg=json.loads(c['body']);self.store.validate(db,org,cfg['profile']);return cfg
    def register_docker_host(self,actor,org,host,context,engine_id):return self.docker.register(actor,org,host,context,engine_id)
    def authorize_docker(self,actor,org,emp,seen,image_id,relay_id,boot_volume,*,pair_volume=None):return self.docker.authorize(actor,org,emp,seen,image_id,relay_id,boot_volume,pair_volume=pair_volume)

    def target_identity(self,org,emp,cfg):
        instance='inst-'+digest(canon([org,emp,self.store.path.resolve().as_uri()]).encode())[:32]
        return dict(tenant=org,workspace=cfg['workspace'],employee=emp,host=cfg['profile']['host'],instance=instance)

    def resolve_peer(self,db,t,pin,user):
        catalog=db.execute('SELECT 1 FROM docker_hosts WHERE org=? AND host=?',(t['tenant'],t['host'])).fetchone()
        if catalog or user.startswith('docker:'):
            need(catalog and user.startswith('docker:'),409,'DOCKER_BINDING_CHANGED')
            return self.docker.resolve(db,t,pin,user)
        return self.target or WslTarget(user)

    def authorize(self,actor,org,emp,seen):
        return self._authorize(actor,org,emp,seen,self.target,docker=False)

    def _authorize(self,actor,org,emp,seen,adapter,*,docker):
        """Trusted CLI only: local target trust is never enrolled by a web request."""
        need(adapter,400,'WSL_USER_REQUIRED')
        with self.store.tx(True) as db:
            cfg=self._candidate(db,actor,org,emp,seen);rev=cfg['revision'];row=db.execute('SELECT target,public,username FROM profile_targets WHERE org=? AND employee=?',(org,emp)).fetchone()
            # Stable local instance identity even on a lost registration acknowledgement.
            mode=db.execute('SELECT 1 FROM docker_hosts WHERE org=? AND host=?',(org,cfg['profile']['host'])).fetchone()
            need(bool(mode)==docker,409,'HOST_MODE_MISMATCH');t=self.target_identity(org,emp,cfg);pub=self._sign(org,'enroll')['public'];need(re.fullmatch('[a-f0-9]{64}',pub),503,'SIGNER_UNAVAILABLE');expected=(canon(t),pub,adapter.user)
            need(not row or tuple(row)==expected,409,'TARGET_REBIND_REQUIRED');receipt=adapter.call('authorize',t,rev,seen,public=pub);need(receipt==dict(authorized=seen,target=t,revision=rev,public=pub),409,'TARGET_AUTH_RECEIPT');db.execute('INSERT OR IGNORE INTO profile_targets VALUES(?,?,?,?,?)',(org,emp,*expected));db.execute("INSERT OR IGNORE INTO profile_jobs VALUES(?,?,?,?,'authorized',NULL)",(org,emp,rev,seen));return receipt
    @staticmethod
    def _install_facts(cfg,target):
        pin=digest(canon(cfg).encode());profile=cfg['profile']
        files={'onboarding-config.json':pin,'resources.json':digest(canon({k:profile[k] for k in ('owner','host','groups','skills','plugins')}).encode())}
        files.update({name:digest(profile[field].encode()) for name,field in [('SOUL.md','soul'),('AGENT.md','agent'),('MEMORY.md','memory'),('rules.md','rules')]})
        release=dict(format='de-signed-onboarding/1',target=target,config=cfg,config_sha256=pin)
        return dict(target=target,revision=cfg['revision'],config_sha256=pin,release_sha256=digest(canon(release).encode()),files=files,im_online=None)

    @staticmethod
    def _binding_pin(db,org,emp,revision,pin,reg):
        """Hash private dispatch-time registration, including Docker routing when enrolled."""
        target=json.loads(reg['target']);host=target['host']
        engine=db.execute('SELECT context,engine_id FROM docker_hosts WHERE org=? AND host=?',(org,host)).fetchone()
        seat=db.execute('SELECT binding,engine_id,boot_volume,relay_id FROM docker_seats WHERE org=? AND employee=?',(org,emp)).fetchone()
        grant=db.execute('SELECT engine_id,volume FROM docker_pair_grants WHERE org=? AND employee=?',(org,emp)).fetchone()
        data=[org,emp,revision,pin,reg['target'],reg['public'],reg['username'],*[tuple(r) if r else None for r in (engine,seat,grant)]]
        return digest(canon(data).encode())

    def _historical_check(self,db,actor,org,emp,revision,pin):
        store=self.store;tenant=store.scope(db,actor,org,True);store.active_employee(db,org,emp)
        need(type(revision) is int and 0<revision<2**53 and type(pin) is str and re.fullmatch('[a-f0-9]{64}',pin),400,'INVALID_BODY')
        draft=store.row(db,org,emp)['rev'];need(revision<draft and not store.docker_pending(db,org,emp),409,'INSTALL_CHECK_CHANGED')
        row=db.execute("""SELECT j.rev,j.sha,j.state,j.observed,c.body,c.sha AS candidate_sha,a.binding_sha,a.sha AS anchor_sha
            FROM profile_jobs j LEFT JOIN candidates c ON (c.org,c.id,c.rev)=(j.org,j.employee,j.rev)
            LEFT JOIN profile_check_anchors a ON (a.org,a.employee,a.rev)=(j.org,j.employee,j.rev)
            WHERE j.org=? AND j.employee=? AND j.state IN ('pending_reconcile','config_installed') ORDER BY j.rev DESC LIMIT 1""",(org,emp)).fetchone()
        need(row and row['rev']==revision and row['sha']==row['candidate_sha']==row['anchor_sha']==pin and row['body'] is not None and digest(row['body'].encode())==pin,409,'INSTALL_CHECK_CHANGED')
        cfg=json.loads(row['body']);need(cfg['tenant']==org and cfg['employee']==emp and cfg['workspace']==tenant['workspace'] and type(cfg['revision']) is int and cfg['revision']==revision and cfg['format']=='de-onboarding-config/1',409,'INSTALL_CHECK_CHANGED')
        store.validate(db,org,cfg['profile']);target=self.target_identity(org,emp,cfg)
        reg=db.execute('SELECT target,public,username FROM profile_targets WHERE org=? AND employee=?',(org,emp)).fetchone()
        need(reg and reg['target']==canon(target) and self._binding_pin(db,org,emp,revision,pin,reg)==row['binding_sha'],409,'INSTALL_CHECK_CHANGED')
        expected=self._install_facts(cfg,target)
        if row['state']=='config_installed':need(row['observed']==canon(expected),409,'INSTALL_CHECK_CHANGED')
        else:need(row['observed'] is None,409,'INSTALL_CHECK_CHANGED')
        return row['state'],draft,row['binding_sha'],target,reg['username'],expected

    def reconcile_install(self,actor,org,emp,revision,pin):
        receipt=dict(revision=revision,digest=pin,state='config_installed')
        with self.store.tx() as db:
            state,*saved=self._historical_check(db,actor,org,emp,revision,pin)
            if state=='config_installed':return receipt
            _,_,target,user,expected=saved
            peer=self.resolve_peer(db,target,pin,user);need(peer.user==user,409,'INSTALL_CHECK_CHANGED')
        try:facts=peer.call('inspect',target,revision,pin)
        except (OSError,TimeoutError):raise Problem(503,'INSTALL_CHECK_UNAVAILABLE') from None
        need(canon(facts)==canon(expected),409,'TARGET_RECEIPT')
        with self.store.tx(True) as db:
            state,*again=self._historical_check(db,actor,org,emp,revision,pin)
            need(again==saved,409,'INSTALL_CHECK_CHANGED')
            if state=='pending_reconcile':
                need(db.execute("UPDATE profile_jobs SET state='config_installed',observed=? WHERE org=? AND employee=? AND rev=? AND sha=? AND state='pending_reconcile' AND observed IS NULL",(canon(expected),org,emp,revision,pin)).rowcount==1,409,'INSTALL_CHECK_CHANGED')
        return receipt

    def status(self,actor,org,emp):
        # Read the editable revision, all later uncertainties and last confirmed receipt in one SQLite snapshot.
        # No live target probes, enrollment, signatures, or fallback to another employee's records here.
        with self.store.tx() as db:
            tenant=self.store.scope(db,actor,org);rev=self.store.row(db,org,emp)['rev'];key=(org,emp)
            current=db.execute('SELECT state FROM profile_jobs WHERE org=? AND employee=? AND rev=?',(*key,rev)).fetchone()
            row=db.execute("""SELECT j.rev,j.sha,j.observed,c.body,c.sha AS candidate_sha FROM profile_jobs j
                LEFT JOIN candidates c ON (c.org,c.id,c.rev)=(j.org,j.employee,j.rev)
                WHERE j.org=? AND j.employee=? AND j.state='config_installed' ORDER BY j.rev DESC LIMIT 1""",key).fetchone()
            pending=db.execute("SELECT rev,sha FROM profile_jobs WHERE org=? AND employee=? AND state='pending_reconcile' ORDER BY rev DESC LIMIT 1",key).fetchone()
            out=dict(state=current['state'] if current else 'not_authorized',observed=None,last_confirmed=None,
                     pending_check=None,pending_revision=pending['rev'] if pending and (row is None or pending['rev']>row['rev']) else None,record_state='none')
            if tenant['role']=='admin' and out['pending_revision'] is not None and pending['rev']<rev:
                try:
                    self._historical_check(db,actor,org,emp,pending['rev'],pending['sha'])
                    out['pending_check']=dict(revision=pending['rev'],digest=pending['sha'])
                except (Problem,ValueError,KeyError,TypeError):pass
            if row is None:return out
            try:
                cfg=json.loads(row['body']);facts=json.loads(row['observed']);target=self.target_identity(org,emp,cfg)
                if not (row['candidate_sha']==row['sha']==digest(row['body'].encode()) and type(cfg['revision']) is int
                        and 0<row['rev']==cfg['revision']<=rev and cfg['tenant']==org and cfg['employee']==emp
                        and cfg['workspace']==tenant['workspace'] and cfg['format']=='de-onboarding-config/1'
                        and canon(self._install_facts(cfg,target))==canon(facts)):
                    raise ValueError('mismatched receipt')
            except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
                out['record_state']='invalid'
                out['pending_check']=None
                if row['rev']==rev:out['state']='receipt_invalid'
                return out
            out['record_state']='confirmed'
            out['last_confirmed']=dict(revision=row['rev'],digest=row['sha'],host=target['host'],instance=target['instance'])
            if row['rev']==rev:out['observed']=facts
            return out
    def deploy(self,actor,org,emp,seen,*,require_fresh=False):
        with self.store.tx(True) as db:
            cfg=self._candidate(db,actor,org,emp,seen);rev=cfg['revision'];args=(org,emp,rev,seen)
            j=db.execute('SELECT state FROM profile_jobs WHERE org=? AND employee=? AND rev=? AND sha=?',args).fetchone();need(j,409,'TARGET_AUTH_REQUIRED');reg=db.execute('SELECT target,public,username FROM profile_targets WHERE org=? AND employee=?',(org,emp)).fetchone();need(reg,409,'TARGET_AUTH_REQUIRED');t=json.loads(reg['target']);need((t['tenant'],t['employee'],t['host'],t['workspace'])==(org,emp,cfg['profile']['host'],cfg['workspace']),409,'TARGET_MISMATCH');peer=self.resolve_peer(db,t,seen,reg['username']);need(peer.user==reg['username'],409,'TARGET_MISMATCH');first=j['state']=='authorized';body=dict(format='de-signed-onboarding/1',target=t,config=cfg,config_sha256=seen);raw=canon(body).encode()
            pending=db.execute('SELECT state,digest FROM pair_intents WHERE org=? AND employee=?',(org,emp)).fetchone()
            need(not pending or pending['state']=='verified' or (pending['state']=='allowed' and pending['digest']!=seen),409,'PAIR_CONTROLLED')
            if self.docker.targeted(db,org,emp,seen):need(pending and tuple(pending)==('verified',seen),409,'DOCKER_PAIR_REQUIRED')
            if require_fresh:need(first,409,'INSTALL_RECONCILE_REQUIRED')
            if first:
                signature=self._sign(org,'sign',raw);need(signature.get('public')==reg['public'],409,'SIGNER_CHANGED')
                bp=self._binding_pin(db,org,emp,rev,seen,reg)
                db.execute('INSERT INTO profile_check_anchors VALUES(?,?,?,?,?)',(*args,bp))
                db.execute("UPDATE profile_jobs SET state='pending_reconcile' WHERE org=? AND employee=? AND rev=? AND sha=?",args)
        if first:peer.call('apply',t,rev,seen,body=body,signature=signature['signature'])
        # Always read the active pointer and each installed file in a fresh receiver process.
        facts=peer.call('inspect',t,rev,seen);need(canon(facts)==canon(self._install_facts(cfg,t)),409,'TARGET_RECEIPT')
        with self.store.tx(True) as db:
            self._candidate(db,actor,org,emp,seen);db.execute("UPDATE profile_jobs SET state='config_installed',observed=? WHERE org=? AND employee=? AND rev=? AND sha=?",(canon(facts),*args))
        return facts
