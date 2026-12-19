"""Read-only probe against disposable TLS control and internal Docker network."""
import json,sys,os,secrets,subprocess as sp,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
def control():
    image='sha256:889da1b30b7efb9c6dbb7362f9812e1cfb88911c34b05f0c3b27e68b72f43e1c'
    env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32))
    def docker(*args,data=None):return sp.check_output(['docker',*args],input=data,env=env,timeout=60).decode().strip()
    assert docker('context','show')=='desktop-linux'
    with tempfile.TemporaryDirectory(dir=ROOT/'.de16',prefix='package-qa-') as tmp:
        home=Path(tmp);cert=home/'ca.pem'
        sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',home/'key.pem','-out',cert],check=True,stderr=sp.DEVNULL)
        cid=docker('run','--pull','never','-d','-p','127.0.0.1::8080','-v','/data','-v',tmp+':/qa:ro','-e','DE_BOOTSTRAP_TOKEN','-e','DE_INTERNAL_TOKEN','-e','DE_IM_URL=http://127.0.0.1:1','-e','DE_SLOTS=http://127.0.0.1:2','-e','DE_SERVER_TLS_CERT=/qa/ca.pem','-e','DE_SERVER_TLS_KEY=/qa/key.pem','-e','DE_SERVER_CA=/qa/ca.pem',image)
        network='denodeqa-check-'+secrets.token_hex(6)
        try:
            net=docker('network','create','--internal',network)
            try:
                for _ in range(35):
                    if docker('inspect','-f','{{.State.Health.Status}}',cid)=='healthy':break
                    time.sleep(1)
                else:raise RuntimeError('control health')
                def probe(*args):
                    p=sp.run(['wsl.exe','-d','Ubuntu-22.04','--','./dist/node20/node-check',*args],cwd=ROOT,capture_output=True,timeout=35)
                    assert p.returncode==1,(p.returncode,p.stderr[:150]);return json.loads(p.stdout)
                ca=cert.relative_to(ROOT).as_posix();base='https://'+docker('port',cid,'8080/tcp')
                r=probe('-server',base,'-ca',ca,'-network',network)
                print({k:r[k] for k in ['Native','Runtime','TLS','Network','Account','System']},flush=True)
                assert not r['Native'] and r['Runtime'] and r['Engine'] and r['Network'] and r['TLS'] and r['Image']=='sha256:d3d01196e9120a9b7a0be5625b6d444506178cbea31e8ba1bb0136509fe9cf02'
                file=home/'node.json';file.write_text(json.dumps(r));name=file.relative_to(ROOT).as_posix()
                pair=probe('-pair',name,name);assert pair['sameEngine'] and not pair['pass']
                print('PASS real TLS management, pinned image, internal bridge, Desktop and same engine rejected')
            finally:docker('network','rm',net)
        finally:docker('rm','-fv',cid)
if __name__=='__main__':control()
