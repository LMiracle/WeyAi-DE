"""Run inside the clean target after installation, with no project tree and no credentials."""
import hashlib,importlib,json,os,runpy,sys,tempfile,threading
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
root=Path('/usr/lib/weyai-de');svc=root/'tenant-service';console=root/'tenant-console';hashfile=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
assert __debug__ and os.geteuid()!=0 and not Path('/mnt').exists() and not Path('/etc/weyai-de').exists()

def imports(directory,names):
    proof={}
    for name in names:
        m=importlib.import_module(name);where=Path(m.__file__).resolve(strict=True);assert where==directory/(name+'.py');proof[str(where).lstrip('/')]=hashfile(where)
    return proof

def service():
    # Loading the launcher runs its real imports without entering its credential-consuming main.
    p=svc/'tenant_group_launch.py';app=runpy.run_path(str(p),run_name='probe_launcher');assert app['SVC']==svc and app['CONSOLE']==console/'manage.py'; names=[f.stem for f in sorted(svc.glob('*.py'))];proof=imports(svc,names);assert {n[:-3] for n in app['READER_FILES']}<=set(names)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    import cryptography
    assert Ed25519PublicKey and cryptography.__file__.startswith('/usr/lib/python3/dist-packages/');return dict(loaded=proof,distro_crypto=cryptography.__version__)

def web():
    p=console/'manage.py';start=runpy.run_path(str(p),run_name='probe_manage');assert start['HERE']==console;names=[f.stem for f in sorted(console.glob('*.py'))];proof=imports(console,names)
    with tempfile.TemporaryDirectory(prefix='empty-group-console-') as tmp:
        s=start['Employees'](Path(tmp)/'fixture.sqlite');http,grant=start['make_server'](s,'local-operator',0);th=threading.Thread(target=http.serve_forever,daemon=True);th.start();port=http.server_port;origin=f'http://127.0.0.1:{port}'
        def request(path,data=None,cookie=''):
            with closing(HTTPConnection('127.0.0.1',port,timeout=4)) as c:
                c.request('POST' if data is not None else 'GET',path,None if data is None else json.dumps(data),{'Cookie':cookie,'Origin':origin,'Content-Type':'application/json'});r=c.getresponse();return r.status,r.read(),(r.getheader('Set-Cookie') or '').split(';')[0]
        try:
            assets={}
            for path,f in [('/','index.html'),('/app.js','app.js'),('/app.css','app.css')]:
                rc,body,_=request(path);assert rc==200 and body==(console/f).read_bytes();assets['usr/lib/weyai-de/tenant-console/'+f]=hashlib.sha256(body).hexdigest()
            assert request('/api/tenants')[0]==401;rc,_,cookie=request('/api/session',{'grant':grant});assert rc==200 and cookie;rc,body,_=request('/api/tenants',cookie=cookie);assert rc==200 and json.loads(body)=={'actor':'local-operator','tenants':[]}
        finally:http.shutdown();th.join(3);http.server_close()
    assert not Path(tmp).exists();return dict(loaded=proof,served_assets=assets,empty_directory_read=True)

print(json.dumps(service() if sys.argv[1]=='service' else web()))
