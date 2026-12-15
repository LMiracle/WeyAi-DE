"""Tenant handoff surface; runtime configuration is inherited from the local operator, never the browser."""
import json,os,re,sqlite3,stat,sys,time,uuid
from contextlib import closing
from pathlib import Path
from store import Problem,need,canon
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lifecycle'))
import handoff as H,lifecycle as L
from handoff_im import HandoffIM

class Console:
    def __init__(self,store,registry,keys,workspace,source,destination,peer):
        L.target(source);L.target(destination);L.match(workspace,H.ID);L.require(all(source[k]==destination[k] for k in ('tenant','employee','im')) and all(source[k]!=destination[k] for k in ('host','instance')),'TARGET_MISMATCH');self.s=store;self.reg=Path(registry);self.keys=Path(keys);self.ws=workspace;self.src=dict(source);self.dst=dict(destination);self.peer=peer;self.lane=L.sha(L.json_bytes([source,destination,workspace,str(self.reg.resolve()),str(self.keys.resolve())]));
        with store.tx(True) as db:db.execute("CREATE TABLE IF NOT EXISTS console_moves(id TEXT PRIMARY KEY,org TEXT NOT NULL,emp TEXT NOT NULL,actor TEXT NOT NULL,lane TEXT NOT NULL,rev INTEGER NOT NULL,approval TEXT NOT NULL,state TEXT NOT NULL,assignment TEXT)")
    def enabled(self,org,emp):return (org,emp)==(self.src['tenant'],self.src['employee'])
    def _scope(self,db,actor,org,emp):
        t=self.s.scope(db,actor,org,True);need(self.enabled(org,emp) and t['workspace']==self.ws,404,'NOT_FOUND');return self.s.row(db,org,emp)
    def _ready(self,db,actor,org,emp):
        row=self._scope(db,actor,org,emp);self.s.active_employee(db,org,emp);need(not self.s.docker_pending(db,org,emp),409,'HANDOFF_CHANGED');need(json.loads(row['profile'])['host']==self.src['host'],409,'HANDOFF_CHANGED');hosts={r[0] for r in db.execute("SELECT id FROM directory WHERE org=? AND kind='host' AND enabled=1",(org,))};need({self.src['host'],self.dst['host']}<=hosts,409,'HANDOFF_TARGET');return row
    def _lease(self):
        try:
            with closing(sqlite3.connect((self.reg/'anchor.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:r=db.execute('SELECT target,gen,expiry FROM authority WHERE tenant=? AND employee=?',(self.src['tenant'],self.src['employee'])).fetchone()
        except sqlite3.Error:raise Problem(503,'HANDOFF_UNAVAILABLE') from None
        need(r and r[0]==L.json_bytes(self.src),409,'HANDOFF_CHANGED');return r[1],r[2]
    def _placement(self):
        try:p=self.peer.placement(self.src['im'])
        except Exception:p=None
        need(isinstance(p,dict) and set(p)=={'device','assignment'} and isinstance(p['assignment'],str) and re.fullmatch(H.UUID,p['assignment']),503,'HANDOFF_UNAVAILABLE');need(p['device']==self.src['instance'],409,'HANDOFF_CHANGED');return p['assignment']
    def _row(self,db,org,emp,id):
        need(type(id) is str and re.fullmatch(H.UUID,id),400,'INVALID_BODY');r=db.execute('SELECT * FROM console_moves WHERE org=? AND emp=? AND lane=? AND id=?',(org,emp,self.lane,id)).fetchone();need(r,404,'NOT_FOUND');return r
    def _dto(self,r):
        g=json.loads(r['approval']);return dict(id=r['id'],tenant=r['org'],employee=r['emp'],workspace=self.ws,actor=r['actor'],state=r['state'],source=self.src['host'],destination=self.dst['host'],from_device=self.src['instance'],to_device=self.dst['instance'],revision=r['rev'],old_generation=g['old_generation'],old_assignment=g['source_assignment'],new_assignment=r['assignment'],expires_ms=g['expires_ms'])
    def overview(self,actor,org,emp):
        with self.s.tx() as db:
            self._scope(db,actor,org,emp);rows=db.execute("SELECT * FROM console_moves WHERE org=? AND emp=? AND lane=? AND state NOT IN ('preview','cancelled') ORDER BY rowid DESC LIMIT 20",(org,emp,self.lane));return dict(tenant=org,employee=emp,workspace=self.ws,target=self.dst['host'],history=[self._dto(r) for r in rows])
    def preview(self,actor,org,emp,body):
        need(set(body)=={'host'},400,'INVALID_BODY')
        with self.s.tx(True) as db:
            r=self._ready(db,actor,org,emp);need(body['host']==self.dst['host'],409,'HANDOFF_TARGET');need(not db.execute("SELECT 1 FROM console_moves WHERE org=? AND emp=? AND state IN ('claiming','unknown','prepared')",(org,emp)).fetchone(),409,'HANDOFF_PENDING');gen,expiry=self._lease();now=time.time_ns()//1000000;need(now>=expiry,409,'LEASE_OUTSTANDING');assignment=self._placement();id=str(uuid.uuid4());g=dict(format='de-handoff-approval/1',id=id,workspace=self.ws,source=self.src,destination=self.dst,old_generation=gen,source_assignment=assignment,expires_ms=now+90000)
            db.execute("UPDATE console_moves SET state='cancelled' WHERE org=? AND emp=? AND actor=? AND lane=? AND state='preview'",(org,emp,actor,self.lane));db.execute("INSERT INTO console_moves VALUES(?,?,?,?,?,?,?,'preview',NULL)",(id,org,emp,actor,self.lane,r['rev'],canon(g)));return self._dto(self._row(db,org,emp,id))
    def cancel(self,actor,org,emp,body):
        need(set(body)=={'id'},400,'INVALID_BODY')
        with self.s.tx(True) as db:
            self._scope(db,actor,org,emp);r=self._row(db,org,emp,body['id']);need(r['actor']==actor,403,'FORBIDDEN');need(r['state'] in ('preview','cancelled'),409,'HANDOFF_CHANGED');db.execute("UPDATE console_moves SET state='cancelled' WHERE id=?",(r['id'],));return self._dto(self._row(db,org,emp,r['id']))
    def confirm(self,actor,org,emp,body):
        need(set(body)=={'id'},400,'INVALID_BODY');id=body['id']
        with self.s.tx(True) as db:
            self._scope(db,actor,org,emp);r=self._row(db,org,emp,id);need(r['actor']==actor,403,'FORBIDDEN');need(r['state']!='cancelled',409,'HANDOFF_CHANGED');
            if r['state']!='preview':return self._dto(r)
            g=json.loads(r['approval']);current=self._ready(db,actor,org,emp);need(g['expires_ms']>time.time_ns()//1000000,409,'HANDOFF_EXPIRED');need(r['rev']==current['rev'] and self._lease()[0]==g['old_generation'] and self._placement()==g['source_assignment'],409,'HANDOFF_CHANGED');need(not db.execute("SELECT 1 FROM console_moves WHERE org=? AND emp=? AND state IN ('claiming','prepared','unknown')",(org,emp)).fetchone(),409,'HANDOFF_PENDING')
            try:H.bind_claim(self.reg,g)
            except L.Denied as e:raise Problem(409,e.result['error']) from None
            db.execute("UPDATE console_moves SET state='claiming' WHERE id=?",(id,))
        # Claim survives even a process loss before the signer or HTTP transport. A repeated POST is not a retry.
        with self.s.tx(True) as db:
            rr=self._ready(db,actor,org,emp);r=self._row(db,org,emp,id);need(rr['rev']==r['rev'],409,'HANDOFF_CHANGED')
            try:H.prepare(self.reg,self.keys,g);out=H.dispatch(self.reg,org,self.ws,id,self.peer.submit)
            except L.Denied as exc:raise Problem(409,exc.result['error']) from None
            db.execute('UPDATE console_moves SET state=?,assignment=? WHERE id=?',(out['state'],out['new_assignment'],id));return self._dto(self._row(db,org,emp,id))
    def check(self,actor,org,emp,body):
        need(set(body)=={'id'},400,'INVALID_BODY');id=body['id']
        with self.s.tx(True) as db:
            self._scope(db,actor,org,emp);r=self._row(db,org,emp,id);need(r['state'] not in ('preview','cancelled'),409,'HANDOFF_NOT_CONFIRMED');
            if r['state'] in ('claiming','prepared'):
                g=json.loads(r['approval']);phase='observation_unavailable'
                if g.get('id')==id and g.get('workspace')==self.ws and g.get('source')==self.src and g.get('destination')==self.dst:
                    try:phase=H.inspect_claim(self.reg,g)
                    except (sqlite3.Error,L.Denied,ValueError,TypeError,KeyError,OSError):pass
                if phase!='has_dispatch_claim':
                    if phase=='before_dispatch' and r['state']=='claiming':
                        db.execute("UPDATE console_moves SET state='prepared' WHERE id=? AND state='claiming'",(id,));r=self._row(db,org,emp,id)
                    if phase=='before_issue' and r['state']!='claiming':phase='observation_unavailable'
                    return self._dto(r)|{'observation':phase}
            try:out=H.verify(self.reg,org,self.ws,id,self.peer.observe)
            except (sqlite3.Error,L.Denied):out={'state':'observation_unavailable'}
            if out['state'] in ('confirmed','superseded','unknown','prepared'):
                db.execute('UPDATE console_moves SET state=?,assignment=? WHERE id=?',(out['state'],out['new_assignment'],id));r=self._row(db,org,emp,id)
            return self._dto(r)|{'observation':out['state']}

def from_pipe(store,fd):
    need(sys.platform=='linux' and os.geteuid()!=0 and fd>=3 and stat.S_ISFIFO(os.fstat(fd).st_mode),400,'HANDOFF_CONFIG');
    with os.fdopen(fd,'rb') as pipe:raw=pipe.read(8193)
    need(0<len(raw)<=8192,400,'HANDOFF_CONFIG');f=json.loads(raw,object_pairs_hook=L.unique);L.exact(f,'registry keys workspace source destination im_port owner_session');return Console(store,Path(f['registry']),Path(f['keys']),f['workspace'],f['source'],f['destination'],HandoffIM(f['im_port'],f['workspace'],f['owner_session']))
