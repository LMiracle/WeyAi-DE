"""N1 disposable TLS rehearsal. No preview volumes or host Docker socket mounted."""
import argparse,hashlib,json,os,secrets,ssl,subprocess as sp,time,urllib.request as http
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]

def execute(image,agent,offline):
    tag='de-node-qa-'+secrets.token_hex(6)
    home=ROOT/'.de16'/tag;home.mkdir(parents=True,mode=0o700)
    agent=agent.resolve(strict=True)
    env=dict(os.environ,DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_INTERNAL_TOKEN=secrets.token_hex(32))
    password=secrets.token_urlsafe(32)
    def docker(*args,stdin=None):
        p=sp.run(['docker',*args],input=stdin,env=env,timeout=130,stdout=sp.PIPE,stderr=sp.PIPE)
        if p.returncode:raise RuntimeError('docker '+args[0]+' failed '+str(p.returncode))
        return p.stdout.decode().strip()
    pin=docker('image','inspect','-f','{{.Id}}',image)
    print('source',pin,'agent',hashlib.sha256(agent.read_bytes()).hexdigest(),flush=True)
    sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',home/'key.pem','-out',home/'ca.pem'],check=True,stderr=sp.DEVNULL)
    ctx=ssl.create_default_context(cafile=str(home/'ca.pem'));opener=http.build_opener(http.ProxyHandler({}),http.HTTPSHandler(context=ctx))
    cid=None;node=None
    try:
        cid=docker('run','-d','--pull','never','--name',tag,'-p','127.0.0.1::8080','-v','/data','-v',str(home)+':/qa:ro','-e','DE_BOOTSTRAP_TOKEN','-e','DE_INTERNAL_TOKEN','-e','DE_IM_URL=http://127.0.0.1:1','-e','DE_SLOTS=http://127.0.0.1:2','-e','DE_SERVER_TLS_CERT=/qa/ca.pem','-e','DE_SERVER_TLS_KEY=/qa/key.pem','-e','DE_SERVER_CA=/qa/ca.pem',pin)
        base='https://'+docker('port',cid,'8080/tcp')
        def ready():
            for _ in range(45):
                try:
                    with opener.open(base+'/health',timeout=2) as r:
                        if r.status==200:return
                except OSError:time.sleep(.5)
            raise RuntimeError('TLS server not ready')
        def post(op,**data):
            req=http.Request(base+'/api/'+op,json.dumps(data).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+session})
            with opener.open(req,timeout=10) as r:return json.load(r)
        ready();session=''
        docker('exec','-i',cid,'python3','-B','login16.py',stdin=(password+'\n').encode())
        session=post('login',username='admin',password=password)['session']
        tenant=post('createTenant',name='清泉测试')['id'];other=post('createTenant',name='隔离对照')['id']
        invite=post('nodeInvite',tenantId=tenant,name='DE-Linux')
        def loginfile():return json.dumps({k:invite[k] for k in ('tenantId','nodeId','token')}).encode()
        # The agent owns its writable identity volume; the server key is never mounted there.
        node=docker('run','-d','--pull','never','--network','container:'+cid,'--name',tag+'-agent','-v',str(agent)+':/bin-node:ro','-v',str(home/'ca.pem')+':/ca.pem:ro','--entrypoint','python3',pin,'-B','-c','import time;time.sleep(600)')
        docker('exec','-i',node,'python3','-B','-c',"import os,sys;os.umask(0o077);os.mkdir('/data/state');open('/data/enroll','xb').write(sys.stdin.buffer.read())",stdin=loginfile())
        def once(first=False):
            docker('exec',node,'/bin-node','-server','https://127.0.0.1:8080','-ca','/ca.pem','-state','/data/state','-once',*(['-enroll','/data/enroll'] if first else []))
        def read():
            rows=post('nodeList',tenantId=tenant)['nodes'];assert len(rows)==1 and rows[0]['nodeId']==invite['nodeId']
            assert not post('nodeList',tenantId=other)['nodes'];return rows[0]
        assert read()['status']=='pending';once(True);first=read();assert first['status']=='online'
        actual=json.loads(docker('exec',node,'python3','-B','-c',"import socket,os,json;print(json.dumps([socket.gethostname(),os.uname().release]))"))
        report=first['report'];assert [report['hostname'],report['kernel']]==actual and report['memoryTotal']>0 and report['cpuCount']>0
        print('PASS signed Linux report, scope, host/kernel',report['arch'],report['cpuCount'],flush=True)
        if offline:
            time.sleep(46);assert read()['status']=='offline';print('PASS offline')
        # Restart the actual management process while preserving its data mount.
        docker('stop',node);docker('restart',cid);docker('start',node)
        base='https://'+docker('port',cid,'8080/tcp');ready();session=post('login',username='admin',password=password)['session']
        once();again=read();assert again['status']=='online' and again['seq']>first['seq']
        post('nodeRevoke',tenantId=tenant,nodeId=invite['nodeId']);assert read()['status']=='revoked'
        try:once()
        except RuntimeError:pass
        else:raise AssertionError('revoked node accepted')
        assert read()['seq']==again['seq'];print('PASS reconnect, restart, revocation')
    finally:
        for ident in (node,cid):
            if ident:docker('rm','-fv',ident)
        for name in ('key.pem','ca.pem'):(home/name).unlink(missing_ok=True)
        home.rmdir()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--fixture',choices=['isolated'],required=True)
    parser.add_argument('--image',default='weyai-de16-server:node20');parser.add_argument('--agent',type=Path,default=ROOT/'dist/node20/de-node')
    parser.add_argument('--offline',action='store_true');args=parser.parse_args();execute(args.image,args.agent,args.offline)
