"""Operator-owned Docker host catalog and exact-seat lifecycle state.
Only public engine/image/resource identifiers belong here. No Docker endpoint,
exec arguments, paths or credentials are accepted over the employee HTTP API.
"""
import json,re
from store import Problem,canon,digest,ident,need

CID=re.compile(r'[0-9a-f]{64}')
IMAGE=re.compile(r'sha256:[0-9a-f]{64}')
ENGINE=re.compile(r'(?:[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|[a-f0-9]{64})')
VOLUME=re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}')

def matches(pattern,s):return type(s) is str and pattern.fullmatch(s) is not None

def make_target(binding):
    from docker_target import DockerTarget
    return DockerTarget(binding)

class DockerControl:
    def __init__(self,d):self.d=d;self.s=d.store

    def register(self,actor,org,host,context,engine_id):
        with self.s.tx(True) as db:
            self.s.scope(db,actor,org,True);ident(host)
            need(context=='desktop-linux' and matches(ENGINE,engine_id),400,'DOCKER_ENGINE_INVALID')
            need(db.execute("SELECT 1 FROM directory WHERE org=? AND kind='host' AND id=? AND enabled=1",(org,host)).fetchone(),409,'DOCKER_HOST_REQUIRED')
            prior=db.execute('SELECT context,engine_id FROM docker_hosts WHERE org=? AND host=?',(org,host)).fetchone()
            if prior:
                need(tuple(prior)==(context,engine_id),409,'DOCKER_HOST_REBIND');return
            # A WSL seat cannot silently become a Docker host by updating inventory.
            for row in db.execute('SELECT target FROM profile_targets WHERE org=?',(org,)):
                need(json.loads(row[0])['host']!=host,409,'DOCKER_HOST_IN_USE')
            db.execute('INSERT INTO docker_hosts VALUES(?,?,?,?)',(org,host,context,engine_id))

    def seat_info(self,actor,org,emp,pin):
        # The operator needs this public identity BEFORE provisioning the root-only
        # boot volume. No Docker calls. Enrollment may initialize the local signer.
        with self.s.tx() as db:
            cfg=self.d._candidate(db,actor,org,emp,pin)
            need(db.execute('SELECT 1 FROM docker_hosts WHERE org=? AND host=?',(org,cfg['profile']['host'])).fetchone(),409,'DOCKER_HOST_REQUIRED')
            pub=self.d._sign(org,'enroll')['public'];need(matches(CID,pub),503,'SIGNER_UNAVAILABLE')
            return dict(target=self.d.target_identity(org,emp,cfg),revision=cfg['revision'],digest=pin,public=pub)

    def authorize(self,actor,org,emp,pin,image,relay,boot,*,pair_volume=None):
        with self.s.tx(True) as db:
            cfg=self.d._candidate(db,actor,org,emp,pin);rev=cfg['revision'];host=cfg['profile']['host']
            h=db.execute('SELECT context,engine_id FROM docker_hosts WHERE org=? AND host=?',(org,host)).fetchone();need(h,409,'DOCKER_HOST_REQUIRED')
            need(matches(IMAGE,image) and matches(CID,relay) and matches(VOLUME,boot),400,'DOCKER_SPEC_INVALID')
            t=self.d.target_identity(org,emp,cfg);user='docker:'+t['instance']
            binding=dict(t,revision=rev,digest=pin,context=h['context'],engine_id=h['engine_id'],image_id=image,relay_id=relay,boot_volume=boot)
            if pair_volume is not None:
                need(matches(VOLUME,pair_volume) and pair_volume!=boot,400,'DOCKER_PAIR_VOLUME_INVALID')
                binding.update(pair_volume=pair_volume,pair_owner=cfg['profile']['owner'])
            previous=db.execute('SELECT binding FROM docker_seats WHERE org=? AND employee=?',(org,emp)).fetchone()
            need(not previous or previous[0]==canon(binding),409,'DOCKER_SEAT_REBIND')
            native=db.execute('SELECT username,target FROM profile_targets WHERE org=? AND employee=?',(org,emp)).fetchone();need(not native or tuple(native)==(user,canon(t)),409,'TARGET_REBIND_REQUIRED')
            if not previous:
                need(not db.execute('SELECT 1 FROM docker_seats WHERE engine_id=? AND (relay_id=? OR boot_volume=?)',(h['engine_id'],relay,boot)).fetchone(),409,'DOCKER_RESOURCE_IN_USE')
                # Reserve grant and boot *across* both roles in the same transaction;
                # a grant must never later become a worker's mounted boot volume.
                used=db.execute('SELECT 1 FROM docker_pair_grants WHERE engine_id=? AND (volume=? OR volume=?)',(h['engine_id'],boot,pair_volume)).fetchone()
                need(not used,409,'DOCKER_RESOURCE_IN_USE')
                if pair_volume is not None:
                    need(not db.execute('SELECT 1 FROM docker_seats WHERE engine_id=? AND boot_volume=?',(h['engine_id'],pair_volume)).fetchone(),409,'DOCKER_RESOURCE_IN_USE')
                db.execute('INSERT INTO docker_seats VALUES(?,?,?,?,?,?)',(org,emp,h['engine_id'],relay,boot,canon(binding)))
                if pair_volume is not None:db.execute('INSERT INTO docker_pair_grants VALUES(?,?,?,?)',(org,emp,h['engine_id'],pair_volume))
        # The binding is reserved before touching the daemon. Do not reinterpret
        # an ambiguous authorization as permission to use a different image/volume.
        return self.d._authorize(actor,org,emp,pin,make_target(binding),docker=True)

    def targeted(self,db,org,emp,pin):
        row=db.execute('SELECT s.binding,g.volume FROM docker_seats s LEFT JOIN docker_pair_grants g USING(org,employee) WHERE s.org=? AND s.employee=?',(org,emp)).fetchone()
        if not row:return False
        binding=json.loads(row['binding']);grant=binding.get('pair_volume')
        need(grant==row['volume'] and (grant is None or binding['digest']==pin),409,'DOCKER_BINDING_CHANGED')
        return grant is not None

    def resolve(self,db,t,pin,user):
        row=db.execute('SELECT s.binding,h.context,h.engine_id FROM docker_seats s JOIN docker_hosts h ON (s.org,h.host)=(h.org,?) WHERE s.org=? AND s.employee=?',(t['host'],t['tenant'],t['employee'])).fetchone()
        need(row and user=='docker:'+t['instance'],409,'DOCKER_BINDING_CHANGED');b=json.loads(row['binding'])
        need(all(b.get(k)==v for k,v in t.items()) and b['digest']==pin and (b['context'],b['engine_id'])==(row['context'],row['engine_id']),409,'DOCKER_BINDING_CHANGED')
        self.targeted(db,t['tenant'],t['employee'],pin)
        return make_target(b)

    def _current(self,db,actor,org,emp,pin,*,write=False):
        self.s.scope(db,actor,org,write);self.s.active_employee(db,org,emp);row=self.s.row(db,org,emp);p=json.loads(row['profile']);self.s.validate(db,org,p)
        r=db.execute('''SELECT j.state,t.target,t.username,s.binding FROM profile_jobs j JOIN profile_targets t USING(org,employee)
          JOIN docker_seats s USING(org,employee) WHERE j.org=? AND j.employee=? AND j.sha=? AND j.rev=?''',(org,emp,pin,row['rev'])).fetchone()
        if not r:return None
        b=json.loads(r['binding']);t=json.loads(r['target']);need(t['host']==p['host'] and t['tenant']==org and t['employee']==emp and b['revision']==row['rev'],409,'DOCKER_BINDING_CHANGED')
        return self.resolve(db,t,pin,r['username']),t,b,r['state']

    def describe(self,actor,org,emp,pin):
        with self.s.tx() as db:
            self.s.scope(db,actor,org)
            if not pin or self.s.fenced(db,org,emp) or not db.execute('SELECT 1 FROM docker_seats WHERE org=? AND employee=?',(org,emp)).fetchone():return None
            v=self._current(db,actor,org,emp,pin)
            if not v:return None
            peer,t,b,state=v
            pending=self.s.docker_pending(db,org,emp)
        public=dict(mode='docker',image_id=b['image_id'],container_id=None,state_volume=None,replacement_state='pending_reconcile' if pending else 'idle')
        # The console needs only the operator's pairing mode, never the grant volume name.
        if 'pair_volume' in b:public['pairing_mode']='targeted'
        if state!='config_installed':return public
        try:status=peer.describe(t,b['revision'],pin)
        except Problem:return public|{'runtime_state':'unknown'}
        cid=status.get('container_id');volume=status.get('state_volume');need(status.get('image_id')==b['image_id'] and (cid is None or matches(CID,cid)) and matches(VOLUME,volume),409,'DOCKER_STATUS_UNVERIFIED')
        with self.s.tx() as db:
            fresh=self._current(db,actor,org,emp,pin);need(fresh and fresh[1:]==v[1:],409,'DOCKER_BINDING_CHANGED')
            public['replacement_state']='pending_reconcile' if self.s.docker_pending(db,org,emp) else 'idle'
        return public|dict(container_id=cid,state_volume=volume)

    def replace(self,actor,org,emp,pin,expected):
        # No retries after ambiguous stop/create. The old ID is a precondition,
        # not a user-supplied target to remove: the adapter verifies it independently.
        with self.s.tx() as db:
            self.s.scope(db,actor,org,True);need(matches(CID,pin) and matches(CID,expected),400,'DOCKER_REPLACE_INPUT')
        info=self.describe(actor,org,emp,pin);need(info and info['replacement_state']=='idle' and info['container_id']==expected,409,'DOCKER_REPLACE_PRECONDITION')
        with self.s.tx(True) as db:
            v=self._current(db,actor,org,emp,pin,write=True);need(v and v[3]=='config_installed',409,'INSTALL_REQUIRED');peer,t,b,_=v
            need(db.execute("SELECT 1 FROM runtime_starts WHERE org=? AND employee=? AND digest=? AND state='start_requested'",(org,emp,pin)).fetchone(),409,'DOCKER_START_REQUIRED')
            need(not self.s.docker_pending(db,org,emp) and not db.execute('SELECT 1 FROM docker_replacements WHERE org=? AND employee=? AND old_id=?',(org,emp,expected)).fetchone(),409,'DOCKER_REPLACE_PRECONDITION')
            db.execute("INSERT INTO docker_replacements VALUES(?,?,?,?,?,'pending_reconcile',NULL)",(org,emp,pin,expected,actor))
        try:
            ack=peer.replace(t,b['revision'],pin,expected);new=ack.get('container_id') if type(ack) is dict else None
            need(matches(CID,new) and new!=expected and ack==dict(old_id=expected,container_id=new,state='start_requested',digest=pin),409,'DOCKER_REPLACE_RECEIPT')
            actual=peer.describe(t,b['revision'],pin);need(actual.get('container_id')==new and actual.get('image_id')==b['image_id'] and actual.get('state_volume')==info['state_volume'],409,'DOCKER_REPLACE_RECEIPT')
        except (Problem,OSError,ValueError,TypeError,AttributeError):raise Problem(409,'DOCKER_REPLACE_RECONCILE') from None
        with self.s.tx(True) as db:
            fresh=self._current(db,actor,org,emp,pin,write=True);need(fresh and fresh[1:]==v[1:],409,'DOCKER_BINDING_CHANGED')
            db.execute("UPDATE docker_replacements SET state='replaced',new_id=? WHERE org=? AND employee=? AND digest=? AND old_id=? AND state='pending_reconcile'",(new,org,emp,pin,expected))
        return ack
