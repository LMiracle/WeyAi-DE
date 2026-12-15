"""Receiver for this pinned Linux pilot, invoked only by a trusted local supervisor. No network, archive-provided script, URL or host path. Requires pre-provisioned control code and trust roots."""
import hashlib,json,os,re,socket,subprocess as sp,sys,tempfile,zipfile
from pathlib import Path
S=Path('/seat'); TRUST=Path('/trusted'); FILES={'runtime':'runtime.zip','employee':'employee.zip'}
def check(ok,code):
    if not ok:raise ValueError(code)
def h(b):return hashlib.sha256(b).hexdigest()
def digest(p):
    with p.open('rb') as f:
        v=hashlib.sha256()
        for block in iter(lambda:f.read(1024*1024),b''):v.update(block)
        return v.hexdigest()
def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def jsonfile(p):return json.loads(p.read_bytes())
def call(argv):
    p=sp.run(argv,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,env={'PATH':'/usr/bin:/bin','HOME':'/tmp','TMPDIR':'/tmp','DSH_TELEMETRY_DISABLED':'1'},timeout=90)
    if p.returncode:
        tag='VERSION' if argv[-1]=='--version' else ('COMPANION' if argv[3].endswith('employee_release.py') else 'RUNTIME_'+argv[4].upper())
        try:reason=json.loads(p.stdout)['error']
        except (KeyError,ValueError,TypeError):reason='PROCESS'
        if reason not in ('PAYLOAD','ACTIVE_PAYLOAD','SIGNATURE','BINDING','CONFIG_APPROVAL','INVALID_INPUT','SIZE','RUNTIME_PIN','ACTIVE_MEMBERS','HOST'):reason='PROCESS'
        raise ValueError(tag+'_'+reason)
    return p.stdout

def upload(kind,want):
    check(kind in FILES and not (S/'current').exists(),'ALREADY_ACTIVE');dest=S/FILES[kind];total=0;v=hashlib.sha256();limit=256*1024*1024 if kind=='runtime' else 5*1024*1024
    with tempfile.NamedTemporaryFile(dir=S,delete=False) as f:
        tmp=Path(f.name)
        try:
            for b in iter(lambda:sys.stdin.buffer.read(1024*1024),b''):
                total+=len(b);check(total<=limit,'UPLOAD_SIZE');v.update(b);f.write(b)
            check(total>0 and v.hexdigest()==want,'UPLOAD_DIGEST');f.flush();os.fsync(f.fileno());f.close();os.link(tmp,dest)
        finally:tmp.unlink(missing_ok=True)
    return {'bytes':total,'sha256':want}

def verify(base,b,want):
    check(h(canon(b))==want and b['target']==jsonfile(TRUST/'registration.json') and b['target']['host']==socket.gethostname(),'TARGET');check(digest(TRUST/'runtime.der')==b['runtime_root'] and digest(TRUST/'employee.der')==b['employee_root'],'ROOT')
    facts={'target':jsonfile(TRUST/'registration.json'),'release':want,'im_online':None}
    for kind in FILES:
        p=S/FILES[kind];facts[kind+'_sha256']=digest(p);check(facts[kind+'_sha256']==b[kind+'_sha256'],'SOURCE_DRIFT')
        loc=base/('active' if kind=='runtime' else 'app');m=jsonfile(loc/'manifest.json');facts[kind+'_manifest']=digest(loc/'manifest.json');check(facts[kind+'_manifest']==b[kind+'_manifest'] and m['target']==facts['target'],'INSTALLED_MANIFEST')
        with zipfile.ZipFile(p) as z:
            for name in ('manifest.json','manifest.sig'):check(z.read(name)==(loc/name).read_bytes(),'INSTALLED_SIGNATURE')
        check(set(m['files'])==set(b[kind+'_files']),'MEMBERS');observed={}
        for name in m['files']:
            f=loc/name;check(f.resolve()==f and loc in f.parents and f.is_file(),'INSTALLED_FILE');observed[name]=digest(f)
        check(observed==b[kind+'_files']==m['files'],'INSTALLED_PAYLOAD');facts[kind+'_files']=observed
        if kind=='employee':
            check({f.name for f in loc.iterdir()}==set(observed)|{'manifest.json','manifest.sig'} and m['modelRef']==b['route'],'APP_CONTENT');facts['route']=m['modelRef']
    v=json.loads(call([sys.executable,'-I','-B',str(TRUST/'install.py'),'verify',str(TRUST/'runtime.der'),str(TRUST/'registration.json'),str(base)]));facts['config_approval']=v['config_approval'];check(v['target']==facts['target'] and facts['config_approval']==b['config_approval'],'CONFIG')
    facts['cli_version']=call([str(base/'active/deepseek-harness-sdk-runtime-linux-x64'),'--version']).decode().strip();check(facts['cli_version']==b['cli_version'],'VERSION');return facts

def op(action,want):
    check(re.fullmatch('[a-f0-9]{64}',want),'DIGEST');current=S/'current'
    if action.startswith('upload-'):return upload(action[7:],want)
    if action=='inspect':
        check(current.is_dir(),'NOT_INSTALLED');return verify(current,jsonfile(current/'release.json'),want)
    check(action=='apply' and not current.exists(),'ALREADY_ACTIVE');data=sys.stdin.buffer.read(16385);check(len(data)<=16384,'SIZE');b=json.loads(data);check(h(canon(b))==want and b['target']==jsonfile(TRUST/'registration.json') and b['runtime_root']==digest(TRUST/'runtime.der') and b['employee_root']==digest(TRUST/'employee.der'),'BINDING')
    for k,n in FILES.items():check(digest(S/n)==b[k+'_sha256'],'SOURCE_DRIFT')
    with tempfile.TemporaryDirectory(dir=S) as td:
        base=Path(td)/'slot';base.mkdir();cmd=[sys.executable,'-I','-B'];call(cmd+[str(TRUST/'install.py'),'install',str(S/'runtime.zip'),str(TRUST/'runtime.der'),str(TRUST/'registration.json'),str(base)]);call(cmd+[str(TRUST/'employee_release.py'),'install',str(S/'runtime.zip'),str(S/'employee.zip'),str(TRUST/'employee.der'),str(base)]);verify(base,b,want);(base/'release.json').write_bytes(canon(b));base.rename(current)
    return {'applied':want}
if __name__=='__main__':
    try:print(json.dumps(op(*sys.argv[1:]),sort_keys=True))
    except Exception as ex:
        code=str(ex) if type(ex) is ValueError and re.fullmatch('[A-Z_]{1,48}',str(ex)) else 'RECEIVER_ERROR';print(json.dumps({'error':code}));sys.exit(2)
