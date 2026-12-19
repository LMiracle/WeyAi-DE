"""Exercise Linux bundle generation, preflight, staged install, real signed heartbeats and restart."""
import json,sys,os,secrets,subprocess as sp,ssl,tempfile,time,urllib.request as http
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]

def linux():
    import hashlib,shutil,stat
    assert os.geteuid()!=0
    config=json.load(sys.stdin);origin=config['server']
    with tempfile.TemporaryDirectory(prefix='node-package-') as tmp:
        work=Path(tmp);stage=work/'root';stage.mkdir(mode=0o700)
        binary=work/'de-node';shutil.copyfile(ROOT/'dist/node20/de-node-n2',binary)
        ca=work/'ca.pem';ca.write_text(config['ca'])
        invite=work/'invite.json';invite.touch(mode=0o600);invite.write_text(json.dumps(config['invite']))
        tools=ROOT/'deploy/enterprise20/linux'
        native=config.get('native',False)
        if native:
            if config.get('ssh'):raise ValueError('native and legacy ssh are separate tests')
            exe=work/'node-install';shutil.copyfile(ROOT/'dist/node20/node-install',exe);exe.chmod(0o700)
        target_env={'PATH':'/no-interpreters','HOME':str(work)} if native else None
        def pack(name,first):
            dest=work/name
            result=sp.check_output([sys.executable,'-IB',tools/'bundle.py','--agent',binary,'--server',origin,'--ca',ca,'--out',dest,*(['--enroll',invite] if first else [])],text=True)
            digest=result.strip();assert digest==hashlib.sha256((dest/'SHA256SUMS').read_bytes()).hexdigest()
            assert (dest/'enroll.json').exists()==first
            if first:assert stat.S_IMODE((dest/'enroll.json').stat().st_mode)==0o600
            return ([exe] if native else [sys.executable,'-IB',tools/'install.py'])+['--root',stage,'--bundle',dest,'--manifest-sha256',digest]
        args=pack('first',True);sp.run([*args,'--dry-run'],check=True,env=target_env);assert not list(stage.iterdir())
        if config.get('ssh'):
            helper=work/'upload.test';shutil.copyfile(ROOT/'dist/node20/upload.test',helper);helper.chmod(0o700)
            sp.run([helper,'-test.run=^TestUpload$','-test.v','-test.timeout=90s'],check=True,
                   env=dict(os.environ,NODE_QA_BUNDLE=str(work/'first'),NODE_QA_INSTALLER=str(tools/'install.py'),NODE_QA_STAGE=str(stage)))
        else:sp.run(args,check=True,env=target_env)
        state=stage/'var/lib/de-node';enroll=state/'enroll.json'
        report=[stage/'usr/local/bin/de-node','-state',state,'-server',origin,'-ca',stage/'etc/de-node/ca.pem','-enroll',enroll]
        proc=sp.Popen(report,env=target_env,stdout=sp.DEVNULL,stderr=sp.PIPE)
        try:
            for _ in range(70):
                if proc.poll() is not None:raise RuntimeError('reporter exited')
                if not enroll.exists():break
                time.sleep(.2)
            assert not enroll.exists()
            time.sleep(17)
        finally:
            proc.terminate();proc.wait(8)
        before=(state/'identity.json').read_bytes()
        sp.run(pack('upgrade',False),check=True,env=target_env);assert not enroll.exists() and before==(state/'identity.json').read_bytes()
        sp.run([*report,'-once'],check=True,env=target_env)
        assert (state/'identity.json').read_bytes()!=before
        print('PASS non-root staged install, continuous heartbeat, upgrade preserved identity')


def control():
    image='weyai-de16-server:nodegrant20'
    env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32))
    def docker(*args,data=None):return sp.check_output(['docker',*args],input=data,env=env,timeout=60).decode().strip()
    assert docker('context','show')=='desktop-linux'
    with tempfile.TemporaryDirectory(dir=ROOT/'.de16',prefix='package-qa-') as tmp:
        home=Path(tmp);cert=home/'ca.pem'
        sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',home/'key.pem','-out',cert],check=True,stderr=sp.DEVNULL)
        cid=docker('run','--pull','never','-d','-p','127.0.0.1::8080','-v','/data','-v',tmp+':/qa:ro','-e','DE_BOOTSTRAP_TOKEN','-e','DE_INTERNAL_TOKEN','-e','DE_IM_URL=http://127.0.0.1:1','-e','DE_SLOTS=http://127.0.0.1:2','-e','DE_SERVER_TLS_CERT=/qa/ca.pem','-e','DE_SERVER_TLS_KEY=/qa/key.pem','-e','DE_SERVER_CA=/qa/ca.pem',image)
        try:
            base='https://'+docker('port',cid,'8080/tcp');password=secrets.token_urlsafe(32)
            docker('exec','-i',cid,'python3','-B','login16.py',data=(password+'\n').encode())
            session='';opener=http.build_opener(http.ProxyHandler({}),http.HTTPSHandler(context=ssl.create_default_context(cafile=str(cert))))
            def post(op,**data):
                req=http.Request(base+'/api/'+op,json.dumps(data).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+session})
                with opener.open(req,timeout=10) as response:return json.load(response)
            session=post('login',username='admin',password=password)['session']
            tenant=post('createTenant',name='安装验证')['id'];inv=post('nodeInvite',tenantId=tenant,name='QA-Linux')
            payload=dict(native='--native' in sys.argv,ssh='--ssh' in sys.argv,server=base,ca=cert.read_text(),invite={k:inv[k] for k in ['tenantId','nodeId','token']})
            script='/mnt/'+ROOT.drive[0].lower()+Path(__file__).resolve().as_posix()[2:]
            sp.run(['wsl.exe','-d','Ubuntu-22.04','--','runuser','-u','nobody','--','python3','-IB',script,'--linux'],input=json.dumps(payload).encode(),timeout=90,check=True)
            nodes=post('nodeList',tenantId=tenant)['nodes'];assert len(nodes)==1
            row=nodes[0];assert row['nodeId']==inv['nodeId'] and row['status']=='online' and row['seq']>=3
            print('PASS DE-Server readback',row['status'],row['seq'],row['report']['arch'])
        finally:docker('rm','-fv',cid)

if __name__=='__main__':
    if sys.argv[1:]==['--linux']:linux()
    else:control()
