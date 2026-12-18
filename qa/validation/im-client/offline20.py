"""Cold rehearsal of the actual ZIP. QA key only. No production state."""
import sys,secrets,shutil,subprocess as sp,json,time,tempfile,urllib.request as http,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'deploy/enterprise16'))
from trusted16 import issue,engine,digest,stage
if not __debug__:raise SystemExit('assertions required')
archive=Path(sys.argv[1]).resolve(strict=True);expected=sys.argv[2]
if digest(archive)!=expected:raise SystemExit('ZIP_DIGEST')
uid=secrets.token_hex(6);a='de20pkg'+uid;b=a+'r';volume='de16backup-'+uid
report=ROOT/'dist'/('offline20-'+uid+'.json');events=[]
def record(event,**data):
    events.append(dict(event=event,**data));report.write_text(json.dumps(dict(sha=expected,events=events),indent=2));print(event,data,flush=True)
def docker(*args,stdin=None):return sp.run(['docker',*args],input=stdin,text=True,capture_output=True,check=True,timeout=180).stdout.strip()
def original():return sorted(docker('ps','--filter','label=com.docker.compose.project=weyai17preview','--format','{{.ID}}').splitlines())
def clean(name):
    return all(not docker(*args,'--filter','label=com.docker.compose.project='+name) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')])
identity=engine();old=original();assert clean(a) and clean(b)
record('preflight',originalCount=len(old),projects=[a,b],size=archive.stat().st_size)
with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp:
    base=Path(tmp);private=base/'test.pem';pub=base/'test.pub';sig=base/'test.sig';kit=base/'extracted'
    sp.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072','-out',private],check=True,stderr=sp.DEVNULL)
    pub.write_bytes(sp.check_output(['openssl','pkey','-in',private,'-pubout']))
    policy=dict(target=identity,expires=int(time.time())+3600,release='QA-DE20-'+uid,sha256=expected,issuer=digest(pub),revoked=[])
    issue(archive,policy,private,sig)
    for bad,reason in [(dict(expires=1),'EXPIRED'),(dict(revoked=[expected]),'REVOKED'),(dict(target='wrong'),'TARGET')]:
        try:stage(archive,{**policy,**bad},pub,sig,kit,identity)
        except ValueError as e:assert str(e)==reason and not kit.exists()
        else:raise AssertionError(reason)
    stage(archive,policy,pub,sig,kit,identity)
    manifest=json.loads((kit/'manifest.json').read_bytes());assert set(manifest['files'])|{'manifest.json'}==set(zipfile.ZipFile(archive).namelist())
    record('QA signature and negative policy',files=len(manifest['files']))
    def execute(action,name=a,*extra,fail=False):
        cmd=['cmd.exe','/d','/c','Start.cmd',action,'--project',name,'--port','18871' if name==a else '18881',*extra]
        result=sp.run(cmd,cwd=kit,capture_output=True,encoding='utf8',errors='replace',timeout=550)
        if fail:
            assert result.returncode!=0 and 'DIGEST' in result.stderr;return
        if result.returncode:raise RuntimeError(action+': '+result.stderr[-480:])
        record(action,project=name,lines=result.stdout.splitlines()[-6:])
    sample=kit/'OFFLINE.md';content=sample.read_bytes();sample.write_bytes(content+b'!');execute('check',fail=True);sample.write_bytes(content);record('payload tamper denied')
    execute('load')
    secret=secrets.token_urlsafe(24)
    def admin(port,op,token='',**body):
        req=http.Request('http://127.0.0.1:'+str(port)+'/api/'+op,json.dumps(body).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+token})
        with http.urlopen(req,timeout=15) as res:return json.load(res)
    def login(port):return admin(port,'login',username='admin',password=secret)['session']
    try:
        execute('up');server=docker('ps','-q','--filter','label=com.docker.compose.project='+a,'--filter','label=com.docker.compose.service=server');assert server
        docker('exec','-i',server,'python3','-B','/enterprise/login16.py',stdin=secret+'\n')
        session=login(18871);tenant=admin(18871,'createTenant',session,name='QA-'+uid)['id']
        dep=admin(18871,'createDepartment',session,tenantId=tenant,name='Test')['id']
        person=admin(18871,'createMember',session,tenantId=tenant,name='Test',department=dep)['id']
        execute('stop');execute('pack',a,'--backup',volume)
        shutil.copytree(kit/'.de16'/a,kit/'.de16'/b)
        execute('restore',b,'--backup',volume);execute('up',b)
        result=admin(18881,'state',login(18881),tenantId=tenant)
        assert result['members'][0]['id']==person and result['departments'][0]['id']==dep
        assert original()==old;record('restored login and exact org IDs',tenant=tenant)
        execute('stop',b)
    finally:
        for name in (a,b):
            if clean(name):continue
            sys.path.insert(0,str(kit/'deploy/enterprise20'));import candidate
            assert candidate.ROOT==kit and name.startswith('de20pkg'+uid)
            pins,compose=candidate.bundle(project=name,private=kit/'.de16'/name,images={k:manifest['images']['worker' if k.startswith('worker') else k] for k in candidate.IMAGES},port=18871 if name==a else 18881,initialize=False)
            compose('down','-v','--timeout','45');assert clean(name)
        if volume in docker('volume','ls','-q','--filter','label=de16.source='+a).splitlines():docker('volume','rm',volume)
        assert volume not in docker('volume','ls','-q').splitlines() and original()==old;record('cleanup and old stack verified')
print('PASS',report)
