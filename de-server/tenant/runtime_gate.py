"""Operator provisioned Cumora member entry. No credentials, user URLs or IM messages."""
import json,re
from datetime import datetime,timezone
from pairing_control import Pairing
from urllib.parse import urlsplit
from store import ident,need,Problem,canon,digest


def member_origin(url):
    # This is a navigation to an ordinary login, never a credential-bearing
    # bootstrap link. Only an operator can register the exact origin.
    need(type(url) is str and url.isascii() and len(url)<=255 and re.fullmatch(r'(?:https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?|http://127\.0\.0\.1:[0-9]{1,5})/?',url),400,'MEMBER_ORIGIN');u=urlsplit(url)
    try:port=u.port
    except ValueError:raise Problem(400,'MEMBER_ORIGIN') from None
    need(u.hostname and port!=0,400,'MEMBER_ORIGIN');return url.rstrip('/')+'/'

class RuntimeGate:
    def __init__(self,delivery):
        self.d=delivery;self.s=delivery.store;self.pairing=Pairing(delivery)
        with self.s.tx(True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS runtime_entries(org TEXT NOT NULL,employee TEXT NOT NULL,digest TEXT NOT NULL,computer TEXT NOT NULL,room TEXT NOT NULL,origin TEXT NOT NULL,PRIMARY KEY(org,employee,digest))')
            db.execute('''CREATE TABLE IF NOT EXISTS runtime_health_checks(
                org TEXT NOT NULL,employee TEXT NOT NULL,digest TEXT NOT NULL,binding_sha TEXT NOT NULL,
                checked_at TEXT NOT NULL,PRIMARY KEY(org,employee,digest))''')
            db.execute('CREATE TABLE IF NOT EXISTS runtime_starts(org TEXT NOT NULL,employee TEXT NOT NULL,digest TEXT NOT NULL,actor TEXT NOT NULL,request_id TEXT NOT NULL,state TEXT NOT NULL,PRIMARY KEY(org,employee,digest))')

    def register(self,actor,org,emp,seen,computer,room,url):
        return self._register(actor,org,emp,seen,computer,room,url,installed=True)

    def prepare(self,actor,org,emp,seen,computer,room,url):
        """Trusted operator action, not a web endpoint. Does not pair or start a device."""
        return self._register(actor,org,emp,seen,computer,room,url,installed=False)

    def _register(self,actor,org,emp,seen,computer,room,url,*,installed):
        ident(computer);ident(room);url=member_origin(url)
        with self.s.tx(True) as db:
            cfg=self.d._candidate(db,actor,org,emp,seen)
            row=db.execute('SELECT j.state,t.target FROM profile_jobs j JOIN profile_targets t USING(org,employee) WHERE j.org=? AND j.employee=? AND j.rev=? AND j.sha=?',(org,emp,cfg['revision'],seen)).fetchone()
            if installed:need(row and row['state']=='config_installed',409,'INSTALL_REQUIRED')
            else:need(row and row['state'] in ('authorized','config_installed'),409,'TARGET_AUTH_REQUIRED')
            need(not self.d.docker.targeted(db,org,emp,seen),409,'DOCKER_PAIR_REQUIRED')
            policy=db.execute('SELECT state,digest FROM pair_intents WHERE org=? AND employee=?',(org,emp)).fetchone()
            need(not policy or policy['state']=='verified' or (policy['state']=='allowed' and policy['digest']!=seen),409,'PAIR_CONTROLLED')
            dest=json.loads(row['target']);need((dest['tenant'],dest['employee'],dest['workspace'],dest['host'])==(org,emp,cfg['workspace'],cfg['profile']['host']),409,'TARGET_MISMATCH')
            db.execute('INSERT OR IGNORE INTO runtime_entries VALUES(?,?,?,?,?,?)',(org,emp,seen,computer,room,url))
            saved=db.execute('SELECT computer,room,origin FROM runtime_entries WHERE org=? AND employee=? AND digest=?',(org,emp,seen)).fetchone()
            need(tuple(saved)==(computer,room,url),409,'RUNTIME_REBIND_REQUIRED')

    def change_member_origin(self,actor,org,emp,seen,computer,room,previous,url):
        """Trusted operator only. Change a browser destination, never an employee endpoint."""
        with self.s.tx(True) as db:
            self.d._candidate(db,actor,org,emp,seen)  # checks current role, revision and retirement fence
            ident(computer);ident(room);previous=member_origin(previous);url=member_origin(url)
            key=(org,emp,seen)
            row=db.execute('SELECT computer,room,origin FROM runtime_entries WHERE org=? AND employee=? AND digest=?',key).fetchone()
            need(row and (row['computer'],row['room'])==(computer,room),409,'MEMBER_BINDING_CHANGED')
            need(row['origin']==previous,409,'MEMBER_ORIGIN_CHANGED')
            db.execute('UPDATE runtime_entries SET origin=? WHERE org=? AND employee=? AND digest=?',(url,*key))
            return url

    def _binding(self,db,actor,org,emp):
        t=self.s.scope(db,actor,org)
        if self.s.fenced(db,org,emp) or self.s.docker_pending(db,org,emp):return None
        r=self.s.row(db,org,emp);p=json.loads(r['profile']);self.s.validate(db,org,p)
        j=db.execute('SELECT c.sha,e.computer,e.room,e.origin,t.username,t.target FROM candidates c JOIN profile_jobs j ON (c.org,c.id,c.rev,c.sha)=(j.org,j.employee,j.rev,j.sha) JOIN profile_targets t ON (t.org,t.employee)=(c.org,c.id) JOIN runtime_entries e ON (e.org,e.employee,e.digest)=(c.org,c.id,c.sha) WHERE c.org=? AND c.id=? AND c.rev=? AND j.state=\'config_installed\'',(org,emp,r['rev'])).fetchone()
        if not j:return None
        target=json.loads(j['target']);need((target['workspace'],target['employee'],target['tenant'],target['host'])==(t['workspace'],emp,org,p['host']),409,'TARGET_MISMATCH');return (target,r['rev'],j['sha'],j['computer'],j['room'],member_origin(j['origin']),j['username'])

    def last_health(self,actor,org,emp,seen):
        """Read a historical observation for this exact current registration, never call the target."""
        with self.s.tx() as db:
            self.s.scope(db,actor,org)
            if not seen:return None
            # Skip binding validation for a draft or a seat never observed. Disabled resources
            # can still be opened for repair; callers must not use history as authorization.
            row=db.execute('SELECT binding_sha,checked_at FROM runtime_health_checks WHERE org=? AND employee=? AND digest=?',(org,emp,seen)).fetchone()
            if row is None:return None
            try:binding=self._binding(db,actor,org,emp)
            except Problem as exc:
                if exc.status==409:return None
                raise
            if binding and binding[2]==seen and digest(canon(binding).encode())==row['binding_sha']:
                return row['checked_at']
            return None

    def activation_state(self,actor,org,emp,seen):
        with self.s.tx() as db:
            self.s.scope(db,actor,org)
            if self.s.fenced(db,org,emp):return 'departure_fenced'
            r=self.s.row(db,org,emp);args=(org,emp,seen)
            installed=db.execute('SELECT j.state FROM runtime_entries e JOIN profile_jobs j ON (e.org,e.employee,e.digest)=(j.org,j.employee,j.sha) WHERE e.org=? AND e.employee=? AND e.digest=? AND j.rev=?',(*args,r['rev'])).fetchone()
            if not installed:
                ps=self.pairing.state(db,org,emp,seen)
                if ps in ('allowed','pending'):return 'pair_available' if ps=='allowed' else 'pair_pending'
            if installed and installed[0]=='authorized':return 'prepared'
            if not installed or installed[0]!='config_installed':return 'unregistered'
            row=db.execute('SELECT state FROM runtime_starts WHERE org=? AND employee=? AND digest=?',args).fetchone();return row[0] if row else 'available'

    def require_supported(self,cfg,seen):
        p=cfg['profile']
        if not any(p[k] for k in ('groups','skills','plugins')):return
        # Only an explicitly provisioned target can opt into a single signed group.
        support=getattr(getattr(self.d,'target',None),'supports_group_profile',None)
        need(not p['skills'] and not p['plugins'] and len(p['groups'])==1 and
             callable(support) and support(cfg,seen) is True,409,'TEXT_ONLY_PROFILE_REQUIRED')

    def onboard(self,actor,org,emp,*,seen):
        # Do not stage bytes until both independent operator prerequisites exist.
        # Each mutating phase below checks the role, version and retirement fence again.
        with self.s.tx() as db:
            cfg=self.d._candidate(db,actor,org,emp,seen)
            self.require_supported(cfg,seen)
            job=db.execute('SELECT state FROM profile_jobs WHERE org=? AND employee=? AND rev=? AND sha=?',(org,emp,cfg['revision'],seen)).fetchone()
            need(job,409,'TARGET_AUTH_REQUIRED')
            need(job[0] in ('authorized','config_installed'),409,'INSTALL_RECONCILE_REQUIRED')
            bound=db.execute('SELECT 1 FROM runtime_entries WHERE org=? AND employee=? AND digest=?',(org,emp,seen)).fetchone()
            pairing=self.pairing.state(db,org,emp,seen)
            need(bound or pairing in ('allowed','pending'),409,'STARTER_REGISTRATION_REQUIRED')
        if not bound:self.pairing.run(actor,org,emp,seen)
        if job[0]=='authorized':self.d.deploy(actor,org,emp,seen,require_fresh=True)
        # An already installed version uses the target receiver's signed readback in activate.
        return self.activate(actor,org,emp,seen=seen)

    def activate(self,actor,org,emp,*,seen):
        import secrets,time
        from store import canon
        from tenant_delivery import WslTarget
        args=(org,emp,seen)
        with self.s.tx(True) as db:
            cfg=self.d._candidate(db,actor,org,emp,seen);rev=cfg['revision'];self.require_supported(cfg,seen)
            reg=db.execute('SELECT e.computer,e.room,t.username,t.target,t.public FROM runtime_entries e JOIN profile_targets t USING(org,employee) JOIN profile_jobs j ON (j.org,j.employee,j.sha)=(e.org,e.employee,e.digest) WHERE e.org=? AND e.employee=? AND e.digest=? AND j.rev=? AND j.state=\'config_installed\'',(*args,rev)).fetchone();need(reg,409,'STARTER_REGISTRATION_REQUIRED');t=json.loads(reg['target']);need((t['tenant'],t['employee'],t['workspace'],t['host'])==(org,emp,cfg['workspace'],cfg['profile']['host']),409,'TARGET_MISMATCH');peer=self.d.resolve_peer(db,t,seen,reg['username']);need(peer.user==reg['username'],409,'TARGET_MISMATCH')
            existing=db.execute('SELECT state FROM runtime_starts WHERE org=? AND employee=? AND digest=?',args).fetchone()
            if existing:return dict(state=existing[0],digest=seen)
            rid=secrets.token_hex(16);ticket=dict(format='de-activate/1',target=t,revision=rev,digest=seen,computer=reg['computer'],room=reg['room'],request_id=rid,expires=int(time.time())+60)
            sig=self.d._sign(org,'sign',canon(ticket).encode());need(sig['public']==reg['public'],409,'SIGNER_CHANGED');db.execute("INSERT INTO runtime_starts VALUES(?,?,?,?,?,'pending_reconcile')",(*args,actor,rid))
        # Persist the intent before the only start; never replay an ambiguous handoff.
        try:ack=peer.call('activate',t,rev,seen,ticket=ticket,signature=sig['signature'])
        except Problem as exc:
            if exc.code=='STARTER_NOT_READY':  # receiver could not connect, no ticket was sent
                with self.s.tx(True) as db:db.execute('DELETE FROM runtime_starts WHERE org=? AND employee=? AND digest=? AND request_id=?',(*args,rid))
            raise
        need(ack==dict(state='start_requested',digest=seen),409,'ACTIVATION_RECONCILE')
        with self.s.tx(True) as db:
            db.execute("UPDATE runtime_starts SET state='start_requested' WHERE org=? AND employee=? AND digest=? AND request_id=?",(*args,rid));self.s.scope(db,actor,org,True)
        return ack

    def observe(self,actor,org,emp,*,seen,navigation=False):
        unknown={'im_online':None,'chat_available':False}
        with self.s.tx() as db:
            before=self._binding(db,actor,org,emp)
            if not before or before[2]!=seen:return unknown
            target,rev,sha,computer,room,url,user=before
            peer=self.d.resolve_peer(db,target,sha,user);need(peer.user==user,409,'TARGET_MISMATCH')
        try:f=peer.call('presence',target,rev,sha)
        except Problem:return unknown
        expected=dict(im_online=True,heartbeat=True,tenant=org,workspace=target['workspace'],employee=emp,room=room,computer=computer,revision=rev,digest=sha)
        if type(f) is not dict or f!=expected or f['heartbeat'] is not True or f['im_online'] is not True or type(f['revision']) is not int:return unknown
        checked=datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')
        with self.s.tx(True) as db:
            if self._binding(db,actor,org,emp)!=before:return unknown
            marker=digest(canon(before).encode())
            db.execute('''INSERT INTO runtime_health_checks(org,employee,digest,binding_sha,checked_at) VALUES(?,?,?,?,?)
                ON CONFLICT(org,employee,digest) DO UPDATE SET binding_sha=excluded.binding_sha,checked_at=excluded.checked_at
                WHERE excluded.binding_sha<>runtime_health_checks.binding_sha OR excluded.checked_at>runtime_health_checks.checked_at''',(org,emp,sha,marker,checked))
            saved=db.execute('SELECT checked_at FROM runtime_health_checks WHERE org=? AND employee=? AND digest=?',(org,emp,sha)).fetchone()[0]
        return dict(im_online=True,chat_available=True,revision=rev,computer=computer,last_heartbeat_check_at=saved,**({'url':url} if navigation else {}))
