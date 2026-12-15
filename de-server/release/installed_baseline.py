"""Root-supervisor-only admission from a quiesced installed seat; never install, launch or overwrite.
The release catalog trust roots, approval DB and release ledger are separate from installed-release/.
"""
from contextlib import closing
from hashlib import file_digest
from pathlib import Path
import json,os,sqlite3,stat,sys,tempfile,time,zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
import local_trial_host as host
from ledger import canon,key,Refused,need

INTENT='format decision base binding target room profile memory slot_public revision generation uid candidate candidate_files baseline issued expires'
RECEIPT='target binding runtime_sha256 employee_sha256 runtime_manifest employee_manifest runtime_files employee_files cli_version config_approval route'.split()

def check(v):need(v,'INSTALL_BASELINE_UNCONFIRMED')
def current(proof,now):
    check(type(now) is int and type(proof['issued']) is int and type(proof['expires']) is int and proof['issued']<=now<proof['expires']<=proof['issued']+300)

def join(intent,pin,release,head,observed,now):
    try:
        i=intent;check(host.keys(i,INTENT) and i['format']=='de-installed-baseline-intent/1' and host.hex64(pin) and key(i)==pin);current(i,now)
        check(release['format']=='de-release/1' and key(release)==i['base']==head['digest'] and canon(release)==canon(head['release']) and head['deployment']=='installed_verified' and host.ident(head['approved_by']))
        t=i['target'];target={k:t[k] for k in ('tenant','employee','host','instance')}|{'im':i['room']};check(target==release['target'] and i['binding']==release['binding']);expected={k:release[k] for k in RECEIPT}|dict(release=i['base'],im_online=None);check(canon(expected)==canon(head['last_receipt'])==canon(observed));
        prev=dict(version=observed['cli_version'],sha256=observed['runtime_files'][host.EXE]);proof=dict(intent_sha256=pin,receipt_sha256=key(observed),approver_sha256=key(head['approved_by']),issued=i['issued'],expires=i['expires']);r={k:i[k] for k in 'decision base binding target room profile memory slot_public revision generation uid baseline'.split()}|dict(format='de-local-observer/2',programs={'previous':prev,'candidate':i['candidate']},executable_files={'previous':observed['runtime_files'],'candidate':i['candidate_files']},install_proof=proof);return host.registration(json.loads(canon(r)))
    except Refused:raise
    except (TypeError,ValueError,KeyError,IndexError,OSError,AttributeError):raise Refused('INSTALL_BASELINE_UNCONFIRMED') from None

def trusted_root(p):
    p=Path(p);s=host.protected(p);check(not s.st_mode&0o077)
    for ancestor in p.parents:
        st=ancestor.lstat();check(st.st_uid==0 and (not st.st_mode&0o022 or st.st_mode&stat.S_ISVTX))
    return p

def hash_leaf(p,limit):
    s=host.protected(p,True);check(0<s.st_size<=limit);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        check(os.path.samestat(s,os.fstat(fd)));value=file_digest(f,'sha256').hexdigest();st=os.fstat(fd);check((s.st_size,s.st_mtime_ns,s.st_ctime_ns)==(st.st_size,st.st_mtime_ns,st.st_ctime_ns));return value

def read_head(path,org,emp):
    host.protected(path,True)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');db.execute('BEGIN');row=db.execute('SELECT digest,body,approver,phase,facts FROM heads WHERE org=? AND employee=?',(org,emp)).fetchone();check(row and row[2] and row[3]=='installed_verified' and row[4]);body=json.loads(row[1],object_pairs_hook=host.unique);enrolled=db.execute('SELECT target,binding FROM hosts WHERE org=? AND employee=?',(org,emp)).fetchone();check(enrolled==(canon(body['target']),body['binding']));return dict(digest=row[0],release=body,approved_by=row[2],deployment=row[3],last_receipt=json.loads(row[4],object_pairs_hook=host.unique))

def inventory(seat,release):
    root=seat/'current';host.protected(seat);host.protected(root);check({p.name for p in root.iterdir()}=={'active','app','release.json'});check(host.read_leaf(root/'release.json',16384)==canon(release).encode());host.protected(root/'release.json',True);out={k:release[k] for k in RECEIPT};
    for k,sub in [('runtime','active'),('employee','app')]:
        base=root/sub;host.protected(base);fs=release[k+'_files'];allowed=({host.EXE},{host.EXE,host.NATIVE,host.SYSTEM}) if k=='runtime' else ({'engine.py','employee.py'},);check(type(fs) is dict and set(fs) in allowed and all(host.hex64(h) for h in fs.values()));names=set(fs)|{'manifest.json','manifest.sig'};dirs={str(x.as_posix()) for n in names for x in Path(n).parents if str(x)!='.'};actual={p.relative_to(base).as_posix() for p in base.rglob('*')};check(actual==names|dirs)
        for n in dirs:host.protected(base/n)
        for n in ('manifest.json','manifest.sig'):host.protected(base/n,True)
        pkg=seat/(k+'.zip');out[k+'_sha256']=hash_leaf(pkg,268435456 if k=='runtime' else 5242880);check(out[k+'_sha256']==release[k+'_sha256']);
        with zipfile.ZipFile(pkg) as z:
            check(set(z.namelist())==names and len(z.namelist())==len(names));
            for n,lim in [('manifest.json',16384),('manifest.sig',64)]:check(z.getinfo(n).file_size<=lim and z.read(n)==host.read_leaf(base/n,lim))
        out[k+'_manifest']=hash_leaf(base/'manifest.json',16384);out[k+'_files']={n:hash_leaf(base/n,268435456 if k=='runtime' else 2097152) for n in fs};check(out[k+'_files']==fs and out[k+'_manifest']==release[k+'_manifest']);
    # CLI version was observed by the independent installer via --version. Bind that observation
    # to the exact ELF verified above. Do not execute any package code while enrolling.
    return out|dict(release=key(release),im_online=None)

def derive(root,intent_pin,clock=None):
    import catalog
    root=trusted_root(root);intent=host.admin_json(root/'baseline-intent.json');check(key(intent)==intent_pin);now=clock or (lambda:int(time.time()));current(intent,now());seat=root/'installed-release';trust=root/'catalog-trust';host.protected(seat);host.protected(trust);enroll=host.admin_json(trust/'enrollment.json');
    for p in (trust/'runtime.der',trust/'employee.der',trust/'configuration.sqlite',seat/'runtime.zip',seat/'employee.zip'):host.protected(p,True)
    files=catalog.Inputs(seat/'runtime.zip',seat/'employee.zip',trust/'runtime.der',trust/'employee.der',trust/'configuration.sqlite');release=catalog.candidate(files,enroll);t=intent['target'];head=read_head(root/'install-ledger.sqlite',t['tenant'],t['employee']);obs=inventory(seat,release);r=join(intent,intent_pin,release,head,obs,now());check(canon(read_head(root/'install-ledger.sqlite',t['tenant'],t['employee']))==canon(head) and key(host.admin_json(root/'baseline-intent.json'))==intent_pin);return r

def generate(root,intent_pin):
    root=trusted_root(root);dest=root/'registration.json';need(not os.path.lexists(dest),'REGISTRATION_EXISTS');r=derive(root,intent_pin);fd,path=tempfile.mkstemp(prefix='.baseline-',dir=root)
    try:
        with os.fdopen(fd,'wb') as f:f.write(canon(r).encode());f.flush();os.fchmod(f.fileno(),0o400);os.fsync(f.fileno())
        current(r['install_proof'],int(time.time()));os.link(path,dest);dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:os.unlink(path)
    check(key(host.admin_json(dest))==key(r));return dict(format=r['format'],base=r['base'],decision=r['decision'],registration_sha256=key(r),receipt_sha256=r['install_proof']['receipt_sha256'],activation_allowed=False)

if __name__=='__main__':
    try:check(sys.platform=='linux' and os.geteuid()==0 and len(sys.argv)==3 and host.hex64(sys.argv[2]));print(canon(generate(Path(sys.argv[1]),sys.argv[2])))
    except Exception:print('{"error":"BASELINE_NOT_ISSUED"}');sys.exit(2)
