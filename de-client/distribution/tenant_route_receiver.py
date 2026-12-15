"""Install/verify a signed routing attachment, separate from the immutable base release.
Supervisor supplies an independently approved non-secret frame, never from IM or the envelope.
Install uses the seat owner's private base; the reader requires a read-only /profile-slot.
"""
from contextlib import closing
import json,os,re,sqlite3,stat,sys,tempfile,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import tenant_profile_receiver as profile
from tenant_profile_receiver import enc,sha,need,hex64,valid_id,InvalidSignature,Ed25519PublicKey

def same(x,y):return enc(x)==enc(y)
def positive(i):return type(i) is int and 0<i<2**53

def verify(envelope,reg,b,a,groups,now):
    need(type(b) is dict and set(b)=={'target','revision','digest','public','computer','assignment'} and positive(b['revision']) and hex64(b['digest']) and hex64(b['public']) and all(valid_id(b[k]) for k in ('computer','assignment')),'PLACEMENT');t=b['target'];need(type(t) is dict and set(t)=={'tenant','workspace','employee','host','instance'} and all(valid_id(x) for x in t.values()) and same(reg,{k:b[k] for k in ('target','revision','digest','public')}),'REGISTRATION')
    need(type(a) is dict and set(a)=={'group','route_revision','route_digest','expires'} and valid_id(a['group']) and positive(a['route_revision']) and hex64(a['route_digest']) and positive(a['expires']) and a['group'] in groups,'ROUTE_SCOPE')
    need(type(envelope) is dict and set(envelope)=={'body','signature'},'FORMAT');v=envelope['body'];sig=envelope['signature'];need(type(v) is dict and set(v)=={'format','binding','approval','issued','route'} and v['format']=='de-employee-group-route/1' and same(v['binding'],b) and same(v['approval'],a),'ROUTE_BINDING');need(positive(v['issued']) and v['issued']<=now<a['expires']<=v['issued']+3600,'ROUTE_TIME');need(type(v['route']) is str and len(enc(v))<=180000 and type(sig) is str and re.fullmatch('[a-f0-9]{128}',sig),'FORMAT')
    try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(reg['public'])).verify(bytes.fromhex(sig),enc(v))
    except InvalidSignature:raise ValueError('SIGNATURE') from None
    raw=v['route'].encode();need(sha(raw)==a['route_digest'],'ROUTE_PIN');r=json.loads(raw);need(enc(r)==raw and type(r) is dict and set(r)=={'format','tenant','revision','mode','config'} and r['format']=='de-group-routing/1' and r['tenant']==t['tenant'] and positive(r['revision']) and r['revision']==a['route_revision'] and r['mode'] in ('mentions_only','mentions_and_aliases'),'ROUTE_POLICY');c=r['config'];need(type(c) is dict and set(c)=={'orgId','groupId','employees','contactId'} and (c['orgId'],c['groupId'])==(t['workspace'],a['group']) and type(c['employees']) is list and 0<len(c['employees'])<=64,'ROUTE_POLICY');ids=[e['id'] for e in c['employees']];need(t['employee'] in ids and len(set(ids))==len(ids) and all(valid_id(i) for i in ids) and (c['contactId'] is None or c['contactId'] in ids),'ROUTE_EMPLOYEE');return sha(enc(envelope))

def private_dir(p):
    s=p.lstat();need(p.resolve(strict=True)==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and not s.st_mode&0o077,'PRIVATE_DIRECTORY')
def leaf(p):
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1 and not s.st_mode&0o222 and s.st_size<=192000,'ROUTE_LEAF');raw=f.read(192001);need(len(raw)==s.st_size,'ROUTE_LEAF');return raw

def apply_or_read(req,slot,write):
    need(sys.platform=='linux' and os.geteuid()!=0 and type(req) is dict and set(req)==({'binding','approval','envelope'} if write else {'binding','approval'}),'REQUEST');private_dir(slot);b=req['binding'];a=req['approval'];pin=b['digest'];need(hex64(pin) and valid_id(a['group']) and valid_id(b['computer']) and valid_id(b['assignment']),'ROUTE_SCOPE');dbp=slot/'registration.sqlite';need(dbp.resolve(strict=True)==dbp and dbp.is_file(),'REGISTRATION');
    if not write:need(os.statvfs(slot).f_flag&os.ST_RDONLY,'READ_ONLY_SEAT_REQUIRED')
    scope=sha(enc([pin,b['computer'],b['assignment'],a['group']]));routes=slot/'route-attachments'
    with closing(sqlite3.connect(dbp.as_uri()+'?mode='+('rw' if write else 'ro'),uri=True,isolation_level=None)) as db:
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN');row=db.execute('SELECT reg,active FROM seat WHERE id=1').fetchone();need(row and row[1]==pin,'INACTIVE');reg=json.loads(row[0]);need(same(reg,{k:b[k] for k in ('target','public','revision','digest')}),'REGISTRATION');profile.readback(slot,reg);groups=json.loads(leaf(slot/pin/'onboarding-config.json'))['profile']['groups']
        if write:
            key=sha(enc([reg['target']['tenant'],reg['target']['employee']]));marker=Path('/run/weyai-de/activate')/(key+'-retired')
            try:marker.lstat()
            except FileNotFoundError:pass
            else:raise ValueError('DEPARTURE_FENCED')
            envelope=req['envelope'];dig=verify(envelope,reg,b,a,groups,int(time.time()));db.execute('CREATE TABLE IF NOT EXISTS installed_routes(scope TEXT PRIMARY KEY,rev INTEGER NOT NULL,route_pin TEXT NOT NULL,issued INTEGER NOT NULL,leaf TEXT NOT NULL)');prev=db.execute('SELECT rev,route_pin,issued,leaf FROM installed_routes WHERE scope=?',(scope,)).fetchone();rv=a['route_revision'];issued=envelope['body']['issued'];rp=a['route_digest'];need(not prev or prev[0]<rv or (prev[0]==rv and prev[1]==rp and (prev[2]<issued or (issued==prev[2] and dig==prev[3]))),'ROUTE_ROLLBACK');routes.mkdir(mode=0o700,exist_ok=True);private_dir(routes);dest=routes/dig
            if not dest.exists():
                with tempfile.TemporaryDirectory(dir=routes) as tmp:
                    src=Path(tmp)/'signed';
                    with src.open('xb') as f:f.write(enc(envelope));f.flush();os.fchmod(f.fileno(),0o400);os.fsync(f.fileno())
                    src.rename(dest);profile.syncdir(routes)
            need(leaf(dest)==enc(envelope),'ROUTE_DRIFT');db.execute('INSERT OR REPLACE INTO installed_routes VALUES(?,?,?,?,?)',(scope,rv,rp,issued,dig));db.commit();return dict(group=a['group'],route_revision=rv,route_digest=rp,envelope_sha256=dig)
        private_dir(routes);ptr=db.execute('SELECT rev,route_pin,issued,leaf FROM installed_routes WHERE scope=?',(scope,)).fetchone();need(ptr and (ptr[0],ptr[1])==(a['route_revision'],a['route_digest']) and hex64(ptr[3]),'ROUTE_INACTIVE');raw=leaf(routes/ptr[3]);e=json.loads(raw);need(enc(e)==raw and verify(e,reg,b,a,groups,int(time.time()))==ptr[3] and e['body']['issued']==ptr[2],'ROUTE_DRIFT');return {'route':e['body']['route'],'issued':ptr[2],'expires':a['expires'],'envelope_sha256':ptr[3]}

if __name__=='__main__':
    try:
        os.umask(0o077);raw=sys.stdin.buffer.read(196609);need(0<len(raw)<=196608,'FRAME');req=json.loads(raw);op=sys.argv[1];need(op in ('install','read') and len(sys.argv)==2,'OP');b=req['binding'];t=b['target'];slot=Path.home()/'.weyai-de-profiles'/sha(enc([t['tenant'],t['employee']])) if op=='install' else Path('/profile-slot');print(json.dumps(apply_or_read(req,slot,op=='install'),ensure_ascii=True))
    except Exception:print('{"error":"ROUTING_UNCONFIRMED"}');sys.exit(2)
